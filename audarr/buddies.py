"""Opt-in, app-scoped library sharing over outbound encrypted relay connections.

The remote protocol deliberately has no filesystem, URL-fetch, shell, configuration
or write operation. Every catalogue/file request rechecks the local sharing policy.
"""
import base64
import concurrent.futures
import collections
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, db, importer, jobs, library, naming, quality
from .util import USER_AGENT, inside, norm, log

CHUNK = 512 * 1024
MAX_FILE = 2 * 1024 ** 3
AUDIO_EXTENSIONS = frozenset(config.DEFAULTS['media']['allowed_extensions'])
ACTIVE = ('queued', 'downloading', 'waiting', 'importing', 'blocked')
_connections = {}
_lock = threading.RLock()
_started = False
_hashes = {}
L = log('buddies')


class BuddyDisconnected(ValueError):
    """Temporary transport failure; keep partial files and retry automatically."""
    pass


class BuddyUnavailable(ValueError):
    pass


def wire():
    from . import buddy_wire
    return buddy_wire


def enabled():
    if not config.get('buddies')['enabled']:
        raise ValueError('Enable Audarr Buddies in Settings first')
    if not config.feature_enabled('buddies'):
        raise ValueError('Buddies is off in Settings > Library Only')


def validate_relay(url):
    p = urllib.parse.urlsplit(str(url))
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.query or p.fragment or p.path not in ('', '/'):
        raise ValueError('The relay must be an HTTPS address without a path, credentials or query')
    if p.port not in (None, 443):
        raise ValueError('The relay must use HTTPS port 443')
    return str(url).rstrip('/')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('The relay redirected the connection; check its address')


def relay_call(buddy, action):
    url = validate_relay(buddy['relay_url']) + '/v1/rooms/' + buddy['room'] + '/' + action
    headers = {'Authorization': 'Bearer ' + buddy['relay_token'], 'Content-Type': 'application/json', 'User-Agent': USER_AGENT}
    if action == 'register':
        headers['X-Buddy-Guest'] = buddy['guest_token']
    req = urllib.request.Request(url, data=b'{}', headers=headers, method='POST')
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=15) as response:
            return json.loads(response.read(4096))
    except (urllib.error.URLError, OSError):
        raise ValueError('Cannot reach the buddy relay. Check the relay address and try again.') from None


def get(bid):
    buddy = db.q1('SELECT * FROM buddies WHERE id=?', (int(bid),))
    if not buddy or buddy['status'] == 'revoked':
        raise ValueError('Buddy connection not found')
    return buddy


def policy(body):
    ids = body.get('artist_ids') or []
    if not isinstance(ids, list) or len(ids) > 10000:
        raise ValueError('Choose artists to share')
    ids = sorted(set(int(i) for i in ids))
    if any(not db.q1('SELECT id FROM artists WHERE id=?', (i,)) for i in ids):
        raise ValueError('One of the selected artists no longer exists')
    return {'share_all': int(body.get('share_all') is True), 'artist_ids': db.json_dumps(ids)}


def display_name(buddy):
    return buddy.get('nickname') or buddy['name']


def nickname(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Enter a buddy name between 1 and 100 characters, without control characters')
    return value.strip()


def public(buddy):
    from . import buddy_avatar
    connection = _connections.get(buddy['id'])
    sync = db.q1('SELECT enabled,status,last_run,report_id FROM buddy_sync WHERE buddy_id=?', (buddy['id'],))
    return {**{k: buddy[k] for k in ('id', 'name', 'status', 'share_all', 'expires', 'created', 'last_seen')},
            'name': display_name(buddy), 'peer_name': buddy['name'], 'nickname': buddy.get('nickname') or '',
            'artist_ids': db.jload(buddy['artist_ids'], []),
            'online': bool(connection and connection.online and buddy.get('last_seen') and time.time()-buddy['last_seen'] < 70),
            'connection_message': connection.connection_message if connection else 'Connecting securely',
            'fingerprint': wire().fingerprint(buddy['private_key'], buddy['peer_public']) if buddy['peer_public'] else None,
            'transport': 'Encrypted relay', 'avatar_hash': buddy_avatar.digest(buddy['id']),
            'compatibility': getattr(connection, 'peer_info', {}) if connection else {}, 'sync': sync,
            'kind':buddy.get('kind','buddy')}


def state():
    from . import buddy_avatar
    enabled(); start()
    return {'profile': buddy_avatar.profile(), 'buddies': [public(b) for b in db.q("SELECT * FROM buddies WHERE status!='revoked' ORDER BY created")],
            'transfers': db.q('SELECT id,buddy_id,status,message,done,total,title,created,updated,artist_id,album_id FROM buddy_transfers ORDER BY id DESC LIMIT 50')}


def invite(body):
    enabled()
    kind=body.get('kind','buddy')
    if kind not in ('buddy','sync'):raise ValueError('Choose a buddy or sync connection')
    if kind=='sync' and body.get('share_all') is not True:raise ValueError('AudarrSync requires sharing the entire library')
    local_name = nickname(body['name']) if 'name' in body else ''
    if db.q1("SELECT COUNT(*) n FROM buddies WHERE status!='revoked'")['n'] >= 20:
        raise ValueError('Twenty buddy connections is the current limit. Remove an old invitation first.')
    private, pub = wire().keypair()
    row = {'room': secrets.token_hex(32), 'role': 0, 'relay_url': validate_relay(config.get('buddies')['relay_url']),
           'relay_token': secrets.token_urlsafe(32), 'guest_token': secrets.token_urlsafe(32),
           'invite_secret': wire().encode(os.urandom(32)), 'private_key': private,
           'name': 'Waiting for your buddy', 'nickname': local_name, 'status': 'inviting', 'created': db.now(),
           'expires': db.now() + 86400, 'kind':kind, **policy(body)}
    relay_call(row, 'register')
    bid = db.insert('buddies', row)
    data = {'v': 1, 'room': row['room'], 'relay': row['relay_url'], 'token': row['guest_token'],
            'secret': row['invite_secret'], 'public': pub, 'expires': row['expires'],
            'name': str(config.get('host')['instance_name'])[:100]}
    start()
    return {'buddy': public(get(bid)), 'code': 'audarr-buddy-v1.' + wire().encode(json.dumps(data).encode())}


def join(body):
    enabled()
    local_name = nickname(body['name']) if 'name' in body else ''
    try:
        code = str(body['code']).strip()
        if not code.startswith('audarr-buddy-v1.') or len(code) > 4096:
            raise ValueError()
        data = json.loads(wire().decode(code.split('.', 1)[1]))
        if data['v'] != 1 or not re.fullmatch('[a-f0-9]{64}', data['room']) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', data['token']):
            raise ValueError()
        wire().decode(data['secret'], 32); wire().decode(data['public'], 32)
        if not db.now() < float(data['expires']) <= db.now() + 90000:
            raise ValueError()
        relay = validate_relay(data['relay'])
        # A pasted invite cannot redirect this installation's encrypted traffic to an
        # unreviewed relay. Custom relays must first be chosen explicitly in Settings.
        if relay != validate_relay(config.get('buddies')['relay_url']):
            raise ValueError('This invitation uses a different relay. Review its address in Settings first.')
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        if 'different relay' in str(error):
            raise
        raise ValueError('Invalid or expired invitation. Ask your buddy for a fresh code.') from None
    if db.q1('SELECT id FROM buddies WHERE room=?', (data['room'],)):
        raise ValueError('This invitation is already connected to this instance')
    if db.q1("SELECT COUNT(*) n FROM buddies WHERE status!='revoked'")['n'] >= 20:
        raise ValueError('Twenty buddy connections is the current limit')
    private, _ = wire().keypair()
    bid = db.insert('buddies', {'room': data['room'], 'role': 1, 'relay_url': relay,
                             'relay_token': data['token'], 'invite_secret': data['secret'],
                             'private_key': private, 'peer_public': data['public'],
                             'name': str(data.get('name') or 'Your buddy')[:100], 'nickname': local_name, 'status': 'waiting',
                             'expires': float(data['expires']), 'created': db.now(), **policy(body)})
    start()
    return public(get(bid))


def approve(bid):
    enabled(); buddy = get(bid)
    if buddy['role'] != 0 or buddy['status'] != 'pending' or buddy['expires'] < db.now():
        raise ValueError('This invitation cannot be approved. Create a fresh one if it expired.')
    db.update('buddies', buddy['id'], {'status': 'active'})
    connection = _connections.get(buddy['id'])
    if connection:
        connection.approval()
    return public(get(bid))


def update_policy(bid, body):
    enabled(); buddy = get(bid)
    db.update('buddies', buddy['id'], policy(body))
    return public(get(bid))


def rename(bid, body):
    enabled(); buddy = get(bid)
    db.update('buddies', buddy['id'], {'nickname': nickname(body.get('name'))})
    return public(get(bid))


def revoke(bid):
    from . import buddy_avatar
    buddy = get(bid)
    buddy_avatar.remove(buddy['id'])
    db.update('buddies', buddy['id'], {'status': 'revoked'})
    db.x("UPDATE buddy_sync SET enabled=0,status='Buddy connection removed; music is kept',updated=? WHERE buddy_id=?", (db.now(), buddy['id']))
    transfers = db.q("SELECT id FROM buddy_transfers WHERE buddy_id=? AND status IN ('queued','downloading','waiting','blocked')", (buddy['id'],))
    db.x("UPDATE buddy_transfers SET status='cancelled',message='Buddy connection removed',updated=? WHERE buddy_id=? AND status IN ('queued','downloading','waiting','blocked')", (db.now(), buddy['id']))
    for transfer in transfers:
        jobs.enqueue('BuddyTransfer', {'transfer_id': transfer['id']}, trigger='buddy-cleanup')
    connection = _connections.get(buddy['id'])
    if connection:
        connection.stop.set(); connection.close()
    try:
        relay_call(buddy, 'revoke')
    except ValueError:
        pass  # local access is already revoked, even when the relay is offline
    return {'ok': True}


def _shared(buddy, artist_id):
    enabled()
    current = get(buddy['id'])
    if current['status'] != 'active' or (not current['share_all'] and int(artist_id) not in db.jload(current['artist_ids'], [])):
        raise ValueError('This artist is not shared with this buddy')


def _artist(aid):
    row = db.q1('SELECT id,mbid,name,sort_name,country,disambiguation FROM artists WHERE id=?', (int(aid),))
    if not row:
        raise ValueError('Artist not found')
    return row


def _album(buddy, aid):
    al = db.q1('SELECT id,artist_id,mbid,title,release_date,release_mbid,album_type,secondary_types,track_count FROM albums WHERE id=?', (int(aid),))
    if not al:
        raise ValueError('Album not found')
    _shared(buddy, al['artist_id'])
    al['artist'] = _artist(al['artist_id'])
    al['tracks'] = db.q('''SELECT t.id,t.mbid,t.medium,t.number,t.title,t.duration,f.quality,f.size,
                          CASE WHEN f.id IS NULL THEN 0 ELSE 1 END available FROM tracks t
                          LEFT JOIN track_files f ON f.id=t.track_file_id WHERE t.album_id=? ORDER BY t.medium,t.number''', (al['id'],))
    return al


def _file(buddy, tid):
    row = db.q1('''SELECT f.*,t.id track_id,ar.path artist_path,rf.path root_path FROM tracks t
                   JOIN track_files f ON f.id=t.track_file_id JOIN artists ar ON ar.id=f.artist_id
                   JOIN root_folders rf ON rf.id=ar.root_folder_id WHERE t.id=?''', (int(tid),))
    if not row:
        raise ValueError('Song file is no longer available')
    _shared(buddy, row['artist_id'])
    real = os.path.realpath(row['path'])
    if (not inside(real, os.path.realpath(row['root_path'])) or not inside(real, os.path.realpath(row['artist_path']))
            or os.path.splitext(real)[1].lower() not in AUDIO_EXTENSIONS or not os.path.isfile(real)):
        raise ValueError('This file is outside the shared music library')
    row['path'] = real
    return row


def file_digest(path):
    st = os.stat(path); key = (path, st.st_size, st.st_mtime_ns)
    with _lock:
        cached = _hashes.get(key)
    if cached:
        return cached
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    if (os.stat(path).st_size, os.stat(path).st_mtime_ns) != (st.st_size, st.st_mtime_ns):
        raise ValueError('Song changed during verification; try again')
    with _lock:
        if len(_hashes) > 512:
            _hashes.clear()
        _hashes[key] = digest.hexdigest()
    return digest.hexdigest()


def protocol_info():
    # App versions are informational. The encrypted v1 envelope and established
    # RPC shapes stay stable; new operations are optional, additive capabilities.
    return {'buddy_protocol': 1, 'version': config.VERSION,
            'capabilities': ['catalog', 'album', 'manifest', 'chunk', 'search', 'avatar', 'sync-inventory-v1']}


def serve_request(buddy, method, args):
    """The complete remote allowlist. It is never the application's REST router."""
    enabled(); buddy = get(buddy['id'])
    if buddy['status'] != 'active':
        raise ValueError('Both people must approve this connection first')
    if method == 'ping':
        return {'ok': True, **protocol_info()}
    if method in ('sync_inventory', 'sync_manifest', 'sync_chunk'):
        from . import sync_source
        return sync_source.request(buddy, method, args)
    if method == 'search':
        from . import buddy_search
        return buddy_search.shared(buddy,args.get('term',''))
    if method == 'catalog':
        ids = db.jload(buddy['artist_ids'], [])
        where = '' if buddy['share_all'] else ' AND ar.id IN (%s)' % (','.join('?' for _ in ids) or 'NULL')
        term = str(args.get('search') or '')[:100]
        page = max(1, min(100000, int(args.get('page') or 1)))
        params = ([] if buddy['share_all'] else ids) + ['%' + term + '%']
        base = ''' FROM artists ar WHERE EXISTS(SELECT 1 FROM tracks t JOIN albums al ON al.id=t.album_id
                   JOIN track_files f ON f.id=t.track_file_id WHERE al.artist_id=ar.id)''' + where + ' AND ar.name LIKE ?'
        count = db.q1('SELECT COUNT(*) total' + base, params)['total']
        rows = db.q('SELECT ar.id,ar.mbid,ar.name,ar.country,ar.disambiguation' + base + ' ORDER BY ar.name LIMIT 48 OFFSET ?', params + [(page-1)*48])
        return {'records': rows, 'total': count, 'page': page}
    if method == 'artist':
        aid = int(args['id']); _shared(buddy, aid)
        return {'artist': _artist(aid), 'albums': db.q('''SELECT al.id,al.mbid,al.title,al.release_date,al.album_type,
                    COUNT(t.id) track_count,SUM(CASE WHEN f.id IS NOT NULL THEN 1 ELSE 0 END) available,COALESCE(SUM(f.size),0) size
                    FROM albums al LEFT JOIN tracks t ON t.album_id=al.id LEFT JOIN track_files f ON f.id=t.track_file_id
                    WHERE al.artist_id=? GROUP BY al.id HAVING available>0 ORDER BY al.release_date DESC LIMIT 2000''', (aid,))}
    if method == 'album':
        return _album(buddy, args['id'])
    if method == 'manifest':
        al = _album(buddy, args['id'])
        ids = args.get('tracks')
        if not isinstance(ids, list) or not 1 <= len(ids) <= 500:
            raise ValueError('Choose between 1 and 500 songs')
        ids = set(int(i) for i in ids)
        if not ids.issubset({t['id'] for t in al['tracks'] if t['available']}):
            raise ValueError('Some selected songs are no longer available')
        files = []
        for tid in sorted(ids):
            f = _file(buddy, tid); length = os.path.getsize(f['path'])
            if not 0 < length <= MAX_FILE:
                raise ValueError('A song exceeds the 2 GB per-file limit or is empty')
            files.append({'track_id': tid, 'size': length, 'sha256': file_digest(f['path']), 'ext': os.path.splitext(f['path'])[1].lower()})
        return {'album': al, 'files': files}
    if method == 'chunk':
        f = _file(buddy, args['id'])
        offset = int(args['offset'])
        if offset < 0 or offset >= os.path.getsize(f['path']) or args['sha256'] != file_digest(f['path']):
            raise ValueError('Song changed during transfer; retry with a fresh selection')
        with open(f['path'], 'rb') as stream:
            stream.seek(offset); data = stream.read(CHUNK)
        return {'data': base64.b64encode(data).decode(), 'offset': offset}
    if method == 'cover':
        kind = args.get('kind')
        if kind == 'artist':
            row = _artist(args['id']); _shared(buddy, row['id'])
        elif kind == 'album':
            row = _album(buddy, args['id'])
        else:
            raise ValueError('Unknown cover kind')
        ident = row['mbid']
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', ident):
            return {'data': None}
        path = config.path('MediaCover', kind, ident + '.jpg')
        if kind == 'album':
            from . import artwork
            custom=artwork.path({'id':int(args['id']),'mbid':ident})
            if os.path.isfile(custom):path=custom
        if not os.path.isfile(path) or os.path.getsize(path) > 900000:
            return {'data': None}
        with open(path, 'rb') as stream:
            return {'data': base64.b64encode(stream.read()).decode()}
    raise ValueError('This operation is not available to buddies')


class Connection:
    def __init__(self, bid):
        self.bid = bid; self.stop = threading.Event(); self.online = False; self.socket = None
        self.pending = {}; self.send_lock = threading.Lock(); self.pending_lock = threading.Lock()
        self.seen = {}; self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix='buddy-rpc')
        self.inflight = threading.BoundedSemaphore(4)
        self.last_packet = 0
        self.connection_message = 'Connecting securely'
        self.peer_info = {}

    def close(self):
        self.online = False
        if self.socket:
            try: self.socket.close()
            except Exception: pass

    def send(self, body, pairing=False):
        import websocket
        if not self.socket:
            raise BuddyDisconnected('Waiting for your buddy. The copy will resume automatically.')
        packet = wire().seal(get(self.bid), body, pairing)
        try:
            with self.send_lock:
                self.socket.send(packet, opcode=websocket.ABNF.OPCODE_BINARY)
        except (OSError, websocket.WebSocketException):
            self.close()
            raise BuddyDisconnected('Connection interrupted. Reconnecting and resuming automatically.') from None

    def approval(self):
        try: self.send({'kind': 'approved', 'name': str(config.get('host')['instance_name'])[:100]})
        except Exception: pass  # hello retries approval after either end reconnects

    def request(self, method, args, timeout=60, disconnect_on_timeout=True):
        enabled()
        if get(self.bid)['status'] != 'active':
            raise ValueError('Both people must approve this connection first')
        if not self.online:
            raise BuddyDisconnected('Waiting for your buddy. The copy will resume automatically.')
        ident = secrets.token_hex(16); event = threading.Event(); result = {}
        with self.pending_lock:
            if len(self.pending) >= 8:
                raise ValueError('This buddy connection is busy. Try again shortly.')
            self.pending[ident] = (event, result)
        try:
            self.send({'kind': 'request', 'id': ident, 'method': method, 'args': args})
            if not event.wait(timeout):
                if disconnect_on_timeout:self.close()
                raise BuddyDisconnected('Connection timed out. Reconnecting and resuming automatically.')
            if result.get('disconnected'):
                raise BuddyDisconnected('Connection interrupted. Reconnecting and resuming automatically.')
            if result.get('error'):
                raise BuddyUnavailable(str(result['error'])[:300])
            return result['data']
        finally:
            with self.pending_lock:
                self.pending.pop(ident, None)

    def respond(self, body):
        try:
            data = serve_request(get(self.bid), body['method'], body.get('args') or {})
            self.send({'kind': 'response', 'id': body['id'], 'data': data})
        except Exception:
            try: self.send({'kind': 'response', 'id': body['id'], 'error': 'This item is unavailable, changed, or no longer shared. Refresh the library and try again.'})
            except Exception: pass
        finally:
            self.inflight.release()

    def receive(self, packet):
        buddy = get(self.bid)
        body, pairing = wire().unseal(buddy, packet)
        self.last_packet = time.monotonic()
        nonce = hashlib.sha256(packet).digest()
        if nonce in self.seen:
            return
        if len(self.seen) >= 8192:
            self.seen = {k: t for k, t in self.seen.items() if time.monotonic()-t < 360}
            if len(self.seen) >= 8192:
                # All protocol requests are read-only or idempotent, and responses
                # also require a live random request ID. Bound memory at high speeds.
                self.seen.pop(next(iter(self.seen)))
        self.seen[nonce] = time.monotonic()
        kind = body.get('kind')
        if pairing:
            if kind != 'hello' or buddy['role'] != 0:
                return
            peer_public = body.get('public'); wire().decode(peer_public, 32)
            if buddy['status'] in ('inviting', 'pending') and buddy['expires'] > db.now():
                if buddy['peer_public'] and peer_public != buddy['peer_public']:
                    return
                db.update('buddies', self.bid, {'peer_public': peer_public, 'name': str(body.get('name') or 'Your buddy')[:100],
                                              'status': 'pending', 'last_seen': db.now()})
            elif buddy['status'] == 'active' and buddy['peer_public'] == peer_public:
                self.approval()
            return
        if kind == 'approved' and buddy['role'] == 1 and buddy['status'] in ('waiting', 'active'):
            if buddy['status'] == 'waiting' and buddy['expires'] < db.now():
                return
            db.update('buddies', self.bid, {'status': 'active', 'name': str(body.get('name') or buddy['name'])[:100], 'last_seen': db.now()})
            return
        if buddy['status'] != 'active':
            return
        if kind == 'profile':
            from . import buddy_avatar
            try: buddy_avatar.receive(self.bid, body)
            except ValueError: L.info('Buddy %d sent an invalid profile image; keeping the current avatar', self.bid)
        elif kind == 'profile_request':
            # The other socket may have joined after our initial profile was
            # sent. Each reconnect requests a fresh copy in both directions.
            from . import buddy_avatar
            self.send(buddy_avatar.packet())
        self.connection_message = 'Connected and encrypted'
        db.update('buddies', self.bid, {'last_seen': db.now()})
        if kind == 'response':
            info = body.get('data')
            if isinstance(info, dict) and info.get('buddy_protocol') == 1:
                capabilities = info.get('capabilities')
                if not isinstance(capabilities, list): capabilities = []
                self.peer_info = {'protocol': 1, 'version': str(info.get('version') or '')[:50],
                                  'capabilities': [v for v in capabilities[:32] if isinstance(v, str) and len(v) < 64]}
                if 'sync-client-v1' in self.peer_info['capabilities']:
                    db.update('buddies',self.bid,{'kind':'sync'})
            with self.pending_lock:
                pending = self.pending.get(body.get('id'))
                if pending:
                    pending[1].update(body); pending[0].set()
        elif kind == 'request' and isinstance(body.get('id'), str) and len(body['id']) == 32 and self.inflight.acquire(False):
            self.pool.submit(self.respond, body)

    def run(self):
        import websocket
        backoff = 1
        try:
            while not self.stop.is_set() and config.get('buddies')['enabled']:
                buddy = get(self.bid)
                if buddy['status'] != 'active' and buddy['expires'] < db.now():
                    break
                try:
                    url = validate_relay(buddy['relay_url']).replace('https://', 'wss://', 1)
                    self.socket = websocket.create_connection(url+'/v1/rooms/'+buddy['room']+'/'+str(buddy['role']),
                        header={'Authorization': 'Bearer '+buddy['relay_token'], 'User-Agent': USER_AGENT}, timeout=10,
                        suppress_origin=True, redirect_limit=0, enable_multithread=True)
                    self.online = True; backoff = 1; last_hello = 0; sent_profile = None
                    self.last_packet = time.monotonic()
                    self.connection_message = 'Connected to relay; waiting for your buddy'
                    while not self.stop.is_set() and config.get('buddies')['enabled']:
                        buddy = get(self.bid)
                        if buddy['status'] != 'active' and buddy['expires'] < db.now():
                            break
                        if time.monotonic()-self.last_packet > 75:
                            raise BuddyDisconnected('Peer heartbeat timed out')
                        if time.monotonic()-last_hello > 20:
                            if buddy['role'] == 1:
                                self.send({'kind': 'hello', 'public': wire().public(buddy['private_key']),
                                           'name': str(config.get('host')['instance_name'])[:100]}, pairing=True)
                            if buddy['status'] == 'active':
                                from . import buddy_avatar
                                profile = buddy_avatar.packet()
                                if profile['avatar_hash'] != sent_profile:
                                    if sent_profile is None:
                                        self.send({'kind': 'profile_request'})
                                    self.send(profile); sent_profile = profile['avatar_hash']
                                self.send({'kind': 'request', 'id': secrets.token_hex(16), 'method': 'ping', 'args': {}})
                            last_hello = time.monotonic()
                        try:
                            packet = self.socket.recv()
                            if not packet:
                                break
                            self.receive(packet)
                        except websocket.WebSocketTimeoutException:
                            continue
                except Exception as error:
                    # Never log exception text: handshake errors can include headers.
                    code = getattr(error, 'status_code', None)
                    self.connection_message = ('Relay temporarily unavailable (HTTP %d); retrying' % code
                                               if type(code) is int else 'Connection interrupted; reconnecting automatically')
                    L.info('Buddy %d reconnecting (%s%s)', self.bid, type(error).__name__,
                           ', HTTP %d' % code if type(code) is int else '')
                finally:
                    self.close()
                    with self.pending_lock:
                        for event, result in self.pending.values():
                            result['disconnected'] = True; event.set()
                if self.stop.wait(backoff):
                    break
                backoff = min(backoff*2, 60)
        finally:
            self.close(); self.pool.shutdown(wait=False, cancel_futures=True)
            connection = getattr(db._local, 'c', None)
            if connection is not None:
                connection.close(); db._local.c = None


def start():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_supervise, daemon=True, name='audarr-buddies').start()


def _supervise():
    while True:
        try:
            with _lock:
                rows = db.q("SELECT * FROM buddies WHERE status!='revoked'") if config.get('buddies')['enabled'] and config.feature_enabled('buddies') else []
                ids = {b['id'] for b in rows if b['status'] == 'active' or b['expires'] > db.now()}
                for bid, connection in list(_connections.items()):
                    if bid not in ids:
                        connection.stop.set(); connection.close(); del _connections[bid]
                for bid in ids:
                    connection = _connections.get(bid)
                    if not connection or not connection.thread.is_alive():
                        connection = Connection(bid)
                        connection.thread = threading.Thread(target=connection.run, daemon=True, name='buddy-'+str(bid))
                        _connections[bid] = connection; connection.thread.start()
                if config.get('buddies')['enabled'] and config.feature_enabled('buddies'):
                    _resume_waiting()
        except Exception:
            pass
        time.sleep(3)


def _resume_waiting():
    # Older previews misclassified a transport disconnect as an import block.
    db.x("UPDATE buddy_transfers SET status='waiting' WHERE status='blocked' AND message=?",
         ('Buddy disconnected. Resume when they are back online.',))
    for transfer in db.q("SELECT id,buddy_id FROM buddy_transfers WHERE status='waiting' AND updated<?", (db.now()-10,)):
        buddy = _connections.get(transfer['buddy_id'])
        peer = db.q1('SELECT status,last_seen FROM buddies WHERE id=?', (transfer['buddy_id'],))
        if (buddy and buddy.online and peer and peer['status'] == 'active' and peer['last_seen']
                and db.now()-peer['last_seen'] < 70):
            jobs.enqueue('BuddyTransfer', {'transfer_id': transfer['id']}, trigger='buddy-resume')


def request(bid, method, args, timeout=None):
    enabled(); start(); buddy = get(bid)
    connection = _connections.get(buddy['id'])
    if not connection:
        raise BuddyDisconnected('Connecting to your buddy. The copy will resume automatically.')
    return clean_remote(method, connection.request(method, args, **({'timeout':timeout,'disconnect_on_timeout':False} if timeout is not None else {})))


def _number(value, maximum=2**53-1):
    if type(value) is not int or not 0 < value <= maximum:
        raise ValueError('Invalid buddy metadata number')
    return value


def _record(row, title='title'):
    if not isinstance(row, dict) or not isinstance(row.get(title), str) or not 0 < len(row[title]) <= 500:
        raise ValueError('Invalid buddy metadata')
    _number(row['id'])
    for key in ('mbid', 'release_mbid', 'release_date', 'country', 'disambiguation', 'album_type', 'quality'):
        if row.get(key) is not None and (not isinstance(row[key], str) or len(row[key]) > 500):
            raise ValueError('Invalid buddy metadata text')
    for key in ('mbid', 'release_mbid'):
        if row.get(key) and not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', row[key]):
            raise ValueError('Invalid buddy MusicBrainz identity')
    return row


def clean_remote(method, data):
    if not isinstance(data, dict): raise ValueError('Invalid buddy response')
    if method == 'search':
        cleaned={}
        for kind in ('artists','albums','songs'):
            rows=data.get(kind)
            if not isinstance(rows,list) or len(rows)>8:raise ValueError('Invalid buddy search results')
            for row in rows:
                _record(row,'name' if kind=='artists' else 'title')
                if kind!='artists':
                    _number(row['artist_id'])
                    if not isinstance(row.get('artist'),str) or len(row['artist'])>500:raise ValueError('Invalid artist credit')
                if kind=='songs':
                    _number(row['album_id'])
                    if not isinstance(row.get('album'),str) or len(row['album'])>500:raise ValueError('Invalid album credit')
            keys=('id','name') if kind=='artists' else ('id','title','artist_id','artist') if kind=='albums' else ('id','title','album_id','album','artist_id','artist')
            cleaned[kind]=[{key:row[key] for key in keys} for row in rows]
        return cleaned
    elif method == 'catalog':
        if not isinstance(data.get('records'), list) or len(data['records']) > 48: raise ValueError('Invalid buddy catalogue')
        if type(data.get('total')) is not int or not 0 <= data['total'] <= 10000000: raise ValueError('Invalid catalogue count')
        for artist in data['records']: _record(artist, 'name')
    elif method == 'artist':
        _record(data['artist'], 'name')
        if not isinstance(data.get('albums'), list) or len(data['albums']) > 2000: raise ValueError('Invalid shared albums')
        for album in data['albums']:
            _record(album)
            for key in ('available', 'track_count'): _number(album[key], 100000)
    elif method == 'album':
        _record(data); _record(data['artist'], 'name'); _number(data['artist_id'])
        if not isinstance(data.get('tracks'), list) or len(data['tracks']) > 500: raise ValueError('Invalid tracklist')
        for track in data['tracks']:
            _record(track); _number(track['number'], 9999); _number(track['medium'], 999)
            if track.get('duration') is not None and (type(track['duration']) is not int or not 0 <= track['duration'] <= 86400000):
                raise ValueError('Invalid track duration')
            if track.get('size') is not None and (type(track['size']) is not int or not 0 <= track['size'] <= MAX_FILE):
                raise ValueError('Invalid song size')
            if track.get('available') not in (0, 1, False, True): raise ValueError('Invalid song availability')
    return data


def local_track(remote, album_id):
    rows = db.q('SELECT * FROM tracks WHERE album_id=?', (album_id,))
    exact = [t for t in rows if remote.get('mbid') and t['mbid'] == remote['mbid']]
    positioned = [t for t in exact if t['medium'] == remote['medium'] and t['number'] == remote['number']]
    if len(positioned) == 1: return positioned[0]
    if len(exact) == 1: return exact[0]
    matches = [t for t in rows if norm(t['title']) == norm(remote['title']) and
               (not remote.get('duration') or not t['duration'] or abs(t['duration']-remote['duration']) <= 3)]
    return matches[0] if len(matches) == 1 else None


def annotate_album(al):
    artist = db.q1('SELECT id FROM artists WHERE mbid=?', (al['artist']['mbid'],))
    local = db.q1('SELECT id FROM albums WHERE artist_id=? AND mbid=?', (artist['id'], al['mbid'])) if artist else None
    profile_row = db.q1('SELECT quality_profile_id FROM artists WHERE id=?', (artist['id'],)) if artist else None
    profile = library.quality_profile(profile_row['quality_profile_id']) if profile_row else None
    for track in al['tracks']:
        t = local_track(track, local['id']) if local else None
        f = db.q1('SELECT path,quality FROM track_files WHERE id=?', (t['track_file_id'],)) if t and t['track_file_id'] else None
        track['owned'] = bool(f and os.path.isfile(f['path']))
        track['local_quality'] = f['quality'] if track['owned'] else None
        track['edition_mismatch'] = bool(local and not t)
        track['upgrade_available'] = bool(track['owned'] and quality.rank(track.get('quality')) > quality.rank(f['quality']) > 0
                                          and profile and quality.allowed(profile, track.get('quality')))
        track['copy_action'] = ('unavailable' if not track.get('available') else 'edition' if track['edition_mismatch']
                                else 'upgrade' if track['upgrade_available'] else 'owned' if track['owned'] else 'missing')
    al['copy_summary'] = dict(collections.Counter(t['copy_action'] for t in al['tracks']))
    return al


def _settings(body):
    row = {k: int(body.get(k) or 0) for k in ('root_folder_id', 'quality_profile_id', 'metadata_profile_id')}
    if not library.root_folder(row['root_folder_id']) or not library.quality_profile(row['quality_profile_id']) or not library.metadata_profile(row['metadata_profile_id']):
        raise ValueError('Choose a root folder, quality profile and metadata profile')
    row['upgrades'] = body.get('upgrades') is True
    return row


def queue_transfer(bid, body):
    enabled(); buddy = get(bid)
    if buddy['status'] != 'active': raise ValueError('Approve the buddy connection first')
    settings = _settings(body)
    ids = body.get('track_ids')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 500: raise ValueError('Choose between 1 and 500 songs')
    ids = sorted(set(int(i) for i in ids)); album_id = int(body['album_id'])
    # Check availability and show/queue only an explicit snapshot, never an automatic subscription.
    manifest = request(bid, 'manifest', {'id': album_id, 'tracks': ids})
    _validate_manifest(manifest, album_id, ids)
    annotated = annotate_album(manifest['album'])
    chosen = [t for t in annotated['tracks'] if int(t['id']) in ids]
    if any(t['edition_mismatch'] for t in chosen):
        raise ValueError('Some selected songs do not match your local tracklist. Choose the matching edition first.')
    permitted = {t['id'] for t in chosen if not t['owned'] or (settings['upgrades'] and t['upgrade_available'])}
    if not permitted: raise ValueError('These songs are already owned; no better allowed quality is available')
    ids = sorted(permitted)
    manifest['files'] = [f for f in manifest['files'] if f['track_id'] in permitted]
    with db.tx() as conn:
        if conn.execute("SELECT id FROM buddy_transfers WHERE buddy_id=? AND remote_album=? AND status IN ('queued','downloading','waiting','importing','blocked')", (buddy['id'], album_id)).fetchone():
            raise ValueError('This album already has a buddy transfer in Activity')
        tid = db.insert('buddy_transfers', {'buddy_id': buddy['id'], 'remote_album': album_id,
            'selection': db.json_dumps(ids), 'settings': db.json_dumps(settings), 'manifest': db.json_dumps(manifest),
            'status': 'queued', 'title': manifest['album']['artist']['name']+' — '+manifest['album']['title'],
            'created': db.now(), 'updated': db.now(), 'total': sum(f['size'] for f in manifest['files'])})
    jobs.enqueue('BuddyTransfer', {'transfer_id': tid}, trigger='buddy')
    return {'id': tid, 'status': 'queued'}


def _validate_manifest(manifest, album_id, selected):
    if not isinstance(manifest, dict): raise ValueError('Invalid buddy manifest')
    al = manifest['album']; tracks = al['tracks']; files = manifest['files']
    clean_remote('album', al)
    if int(al['id']) != album_id or not 1 <= len(tracks) <= 500 or not 1 <= len(files) <= 500:
        raise ValueError('Invalid album manifest')
    if len({int(t['id']) for t in tracks}) != len(tracks) or {int(f['track_id']) for f in files} != set(selected):
        raise ValueError('Buddy returned a different song selection')
    if not set(selected).issubset({int(t['id']) for t in tracks}): raise ValueError('Track is not on the album')
    for obj in (al, al['artist'], *tracks):
        for key in ('title', 'name', 'mbid', 'release_mbid', 'release_date'):
            if key in obj and obj[key] is not None and (not isinstance(obj[key], str) or len(obj[key]) > 500):
                raise ValueError('Invalid buddy metadata')
    if not al.get('mbid') or not al['artist'].get('mbid') or not al['artist'].get('name') or not al.get('title'):
        raise ValueError('Buddy album is missing its identity')
    for track in tracks:
        if not track.get('title') or not 1 <= int(track['number']) <= 9999 or not 1 <= int(track['medium']) <= 999:
            raise ValueError('Invalid track metadata')
    for f in files:
        if (not isinstance(f['size'], int) or not 0 < f['size'] <= MAX_FILE or
                not re.fullmatch('[a-f0-9]{64}', f['sha256']) or
                f['ext'] not in AUDIO_EXTENSIONS):
            raise ValueError('Invalid buddy file manifest')
    return manifest


def _prepare_album(al, settings):
    with db.tx():
        ar = db.q1('SELECT * FROM artists WHERE mbid=?', (al['artist']['mbid'],))
        if not ar:
            rf = library.root_folder(settings['root_folder_id']); remote = al['artist']
            ar = {'mbid': remote['mbid'], 'name': remote['name'], 'root_folder_id': rf['id'],
                  'quality_profile_id': settings['quality_profile_id'], 'metadata_profile_id': settings['metadata_profile_id'],
                  'monitored': 0, 'monitor_new': 'none', 'added': db.now(), 'status': 'ready'}
            ar['path'] = os.path.join(rf['path'], naming.artist_folder(config.get('media'), ar))
            if not inside(os.path.realpath(ar['path']), os.path.realpath(rf['path'])):
                raise ValueError('Invalid destination artist folder')
            ar['id'] = db.insert('artists', ar)
        local = db.q1('SELECT * FROM albums WHERE artist_id=? AND mbid=?', (ar['id'], al['mbid']))
        if not local:
            local = {k: al.get(k) for k in ('mbid', 'title', 'release_date', 'release_mbid', 'album_type')}
            local.update(artist_id=ar['id'], monitored=0, secondary_types='[]', track_count=len(al['tracks']), added=db.now())
            local['id'] = db.insert('albums', local)
            for track in al['tracks']:
                db.insert('tracks', {**{k: track.get(k) for k in ('mbid', 'medium', 'number', 'title', 'duration')}, 'album_id': local['id']})
        return ar, local


def cancel_transfer(tid):
    row = db.q1('SELECT * FROM buddy_transfers WHERE id=?', (int(tid),))
    if not row: raise ValueError('Transfer not found')
    if row['status'] == 'importing': raise ValueError('Import is finishing. Let it complete before removing it.')
    if row['status'] in ('completed', 'cancelled'): return {'ok': True}
    db.update('buddy_transfers', row['id'], {'status': 'cancelled', 'message': 'Cancelled', 'updated': db.now()})
    jobs.enqueue('BuddyTransfer', {'transfer_id': row['id']}, trigger='buddy-cleanup')
    return {'ok': True}


def retry_transfer(tid):
    enabled(); row = db.q1('SELECT * FROM buddy_transfers WHERE id=?', (int(tid),))
    if not row or row['status'] not in ('blocked', 'waiting', 'failed'):
        raise ValueError('This transfer cannot be resumed')
    if get(row['buddy_id'])['status'] != 'active': raise ValueError('This buddy is no longer connected')
    db.update('buddy_transfers', row['id'], {'status': 'queued', 'message': 'Resuming', 'updated': db.now()})
    jobs.enqueue('BuddyTransfer', {'transfer_id': row['id']}, trigger='buddy-resume')
    return {'ok': True}


def _check_transfer(tid):
    enabled(); row = db.q1('SELECT * FROM buddy_transfers WHERE id=?', (tid,))
    if not row or row['status'] == 'cancelled' or get(row['buddy_id'])['status'] != 'active':
        raise ValueError('Transfer cancelled or buddy disconnected')
    return row


def _staging(tid):
    root = os.path.realpath(config.path('buddy-staging'))
    configuration = os.path.realpath(config.CONFIG_DIR)
    if root == configuration or not inside(root, configuration):
        raise ValueError('Buddy staging must stay inside the Audarr configuration folder')
    target = os.path.realpath(os.path.join(root, str(int(tid))))
    if target == root or not inside(target, root): raise ValueError('Invalid staging folder')
    return target


@jobs.handler('BuddyTransfer')
def run_transfer(transfer_id):
    tid = int(transfer_id); row = db.q1('SELECT * FROM buddy_transfers WHERE id=?', (tid,))
    stage = _staging(tid)
    if not row or row['status'] in ('cancelled', 'completed'):
        if row and os.path.isdir(stage): shutil.rmtree(stage)
        return {'skipped': True}
    try:
        _check_transfer(tid)
        manifest = _validate_manifest(db.jload(row['manifest'], {}), row['remote_album'], db.jload(row['selection'], []))
        settings = db.jload(row['settings'], {}); _settings(settings)
        ar, al = _prepare_album(manifest['album'], settings)
        db.update('buddy_transfers', tid, {'artist_id': ar['id'], 'album_id': al['id']})
        selected = []; files = []
        for f in manifest['files']:
            remote = next(t for t in manifest['album']['tracks'] if int(t['id']) == f['track_id'])
            track = local_track(remote, al['id'])
            if not track: raise importer.ImportBlocked('This song belongs to a different edition. Choose the matching edition in your library first.')
            old = db.q1('SELECT * FROM track_files WHERE id=?', (track['track_file_id'],)) if track.get('track_file_id') else None
            if old and os.path.isfile(old['path']):
                profile = library.quality_profile(ar['quality_profile_id'])
                if not settings.get('upgrades') or not (quality.rank(remote.get('quality')) > quality.rank(old['quality']) > 0
                                                        and quality.allowed(profile, remote.get('quality'))): continue
            files.append((f, track)); selected.append(track)
        if not files:
            db.update('buddy_transfers', tid, {'status': 'completed', 'message': 'All selected songs are already in your library', 'updated': db.now()})
            return {'already_owned': True}
        total = sum(f['size'] for f, _ in files)
        if not importer.free_space_ok(config.CONFIG_DIR, total) or not importer.free_space_ok(ar['path'], total):
            raise importer.ImportBlocked('Not enough free disk space for this transfer')
        os.makedirs(stage, exist_ok=True); done = 0
        db.update('buddy_transfers', tid, {'status': 'downloading', 'message': 'Copying from your buddy', 'total': total, 'updated': db.now()})
        for f, track in files:
            # The remote never chooses a local path; names are made locally from known track metadata.
            filename = naming.clean_component('%03d-%03d - %s' % (track['medium'], track['number'], track['title']), 'dash') + f['ext']
            path = os.path.join(stage, filename)
            if not inside(os.path.realpath(path), os.path.realpath(stage)) or os.path.islink(path):
                raise ValueError('Invalid staged song path')
            offset = os.path.getsize(path) if os.path.exists(path) else 0
            if offset > f['size']:
                os.remove(path); offset = 0
            if offset == f['size'] and file_digest(path) != f['sha256']:
                os.remove(path); offset = 0
            done += offset
            with open(path, 'ab') as stream:
                while offset < f['size']:
                    _check_transfer(tid)
                    chunk = request(row['buddy_id'], 'chunk', {'id': f['track_id'], 'offset': offset, 'sha256': f['sha256']})
                    raw = base64.b64decode(chunk['data'], validate=True)
                    if chunk['offset'] != offset or not 0 < len(raw) <= min(CHUNK, f['size']-offset):
                        raise ValueError('Invalid buddy transfer chunk')
                    stream.write(raw); offset += len(raw); done += len(raw)
                    db.update('buddy_transfers', tid, {'done': done, 'updated': db.now()})
            if file_digest(path) != f['sha256']:
                os.remove(path)
                raise importer.ImportBlocked('Song verification failed. Resume to fetch a clean copy.')
        _check_transfer(tid)
        db.update('buddy_transfers', tid, {'status': 'importing', 'message': 'Verified. Importing selected songs', 'updated': db.now()})
        result = importer.import_album(al['id'], stage, release_title='Audarr Buddies · '+display_name(get(row['buddy_id'])),
                                       mode='copy', selected_tracks=selected)
        db.update('buddy_transfers', tid, {'status': 'completed', 'message': '%d song%s imported' % (result['imported'], '' if result['imported'] == 1 else 's'), 'done': total, 'updated': db.now()})
        shutil.rmtree(stage)
        return {'imported': result['imported']}
    except Exception as error:
        current = db.q1('SELECT status FROM buddy_transfers WHERE id=?', (tid,))
        if current and current['status'] != 'cancelled':
            status = 'blocked' if isinstance(error, (importer.ImportBlocked, BuddyUnavailable)) else 'waiting'
            db.update('buddy_transfers', tid, {'status': status, 'message': str(error)[:300], 'updated': db.now()})
            return {'status': status}
        elif current and current['status'] == 'cancelled' and os.path.isdir(stage):
            shutil.rmtree(stage)
        return {'status': current['status'] if current else 'cancelled'}


def activity():
    rows = db.q("SELECT t.*,COALESCE(NULLIF(b.nickname,''),b.name) buddy_name,ar.name artist_name,al.title album_title FROM buddy_transfers t JOIN buddies b ON b.id=t.buddy_id LEFT JOIN artists ar ON ar.id=t.artist_id LEFT JOIN albums al ON al.id=t.album_id WHERE t.status IN ('queued','downloading','waiting','importing','blocked') ORDER BY t.id DESC")
    for row in rows:
        row.update(id='buddy-'+str(row['id']), buddy_transfer=True, indexer='Audarr Buddies',
                   progress=round(100*row['done']/row['total'], 1) if row['total'] else 0,
                   size=row['total'], status_message=row['message'],
                   status='blocked' if row['status'] in ('waiting','blocked') else row['status'],
                   quality_title='From '+row['buddy_name'])
    return rows
