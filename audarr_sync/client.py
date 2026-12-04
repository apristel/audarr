"""Independent sync client. Imports only Audarr's stable encrypted envelope codec."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
import websocket
from audarr_protocol import wire

RELAY = 'https://audarr-buddies.asecomputerrepair.com'
CLIENT_VERSION = '0.1.0-preview'


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''): h.update(block)
    return h.hexdigest()


def save_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    with temp.open('w', encoding='utf-8') as stream: json.dump(value, stream, indent=2)
    try: os.chmod(temp, 0o600)
    except OSError: pass
    os.replace(temp, path)


def pair(code, folder, name, relay=RELAY):
    try:
        if not code.startswith('audarr-buddy-v1.') or len(code) > 4096: raise ValueError()
        value = json.loads(wire.decode(code.split('.', 1)[1]))
        if value['v'] != 1 or not re.fullmatch('[a-f0-9]{64}', value['room']): raise ValueError()
        if not re.fullmatch('[A-Za-z0-9_-]{43}', value['token']): raise ValueError()
        wire.decode(value['secret'], 32); wire.decode(value['public'], 32)
        if not time.time() < float(value['expires']) <= time.time()+90000: raise ValueError()
        if value['relay'].rstrip('/') != relay.rstrip('/') or not relay.startswith('https://'):
            raise ValueError('Invitation relay does not match the explicitly configured HTTPS relay.')
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('Invalid or expired invitation. Create a fresh Audarr buddy invitation sharing the entire library.') from error
    folder = Path(folder).expanduser().resolve()
    if not str(name).strip(): raise ValueError('Give this mirror a name')
    private, _ = wire.keypair()
    return {'room': value['room'], 'role': 1, 'relay_token': value['token'], 'relay_url': relay.rstrip('/'),
            'invite_secret': value['secret'], 'peer_public': value['public'], 'private_key': private,
            'expires': value['expires'], 'approved': False, 'folder': str(folder), 'name': str(name).strip()[:100],
            'interval': 900}


class Transport:
    def __init__(self, config, persist=lambda: None):
        self.config = config; self.persist = persist
        self.socket = None; self.stop = threading.Event(); self.online = threading.Event()
        self.send_lock = threading.Lock(); self.lock = threading.Lock(); self.pending = {}; self.seen = {}
        self.message = 'Connecting to Audarr'; self.peer = {}

    def send(self, body, pairing=False):
        packet = wire.seal(self.config, body, pairing)
        with self.send_lock:
            if not self.socket: raise ConnectionError('Source is offline; reconnecting automatically')
            try:self.socket.send(packet, opcode=websocket.ABNF.OPCODE_BINARY)
            except (OSError,websocket.WebSocketException):
                self.online.clear()
                try:self.socket.close()
                except Exception:pass
                raise ConnectionError('Connection interrupted; reconnecting and resuming automatically') from None

    def request(self, method, args):
        if not self.online.is_set(): raise ConnectionError(self.message)
        ident = secrets.token_hex(16); event = threading.Event(); result = {}
        with self.lock: self.pending[ident] = (event, result)
        try:
            self.send({'kind': 'request', 'id': ident, 'method': method, 'args': args})
            if not event.wait(90): raise ConnectionError('Source did not respond; the next pass will resume')
            if result.get('error'): raise ConnectionError(str(result['error'])[:300])
            return result['data']
        finally:
            with self.lock: self.pending.pop(ident, None)

    def receive(self, packet):
        body, pairing = wire.unseal(self.config, packet)
        if pairing: return
        packet_id = hashlib.sha256(packet).digest()
        if packet_id in self.seen: return
        now = time.monotonic()
        self.seen = {k:v for k,v in self.seen.items() if now-v < 360}
        if len(self.seen) >= 8192: self.seen.pop(next(iter(self.seen)))
        self.seen[packet_id] = now
        kind = body.get('kind')
        if kind == 'approved':
            if not self.config.get('approved') and time.time() > self.config['expires']: return
            self.config['approved'] = True; self.persist()
        if not self.config.get('approved'): return
        self.online.set(); self.message = 'Connected and encrypted'
        if kind == 'response':
            data = body.get('data')
            if isinstance(data, dict) and data.get('buddy_protocol') == 1: self.peer = data
            with self.lock:
                pending = self.pending.get(body.get('id'))
                if pending: pending[1].update(body); pending[0].set()
        elif kind == 'request':
            if body.get('method') == 'ping':
                self.send({'kind': 'response', 'id': body['id'], 'data': {'ok': True, 'buddy_protocol': 1,
                           'version': CLIENT_VERSION, 'capabilities': ['sync-client-v1']}})
            else:
                self.send({'kind': 'response', 'id': body['id'], 'error': 'AudarrSync is receive-only; it does not share a library.'})

    def run(self):
        backoff = 1
        while not self.stop.is_set():
            try:
                c = self.config
                self.socket = websocket.create_connection(c['relay_url'].replace('https://','wss://',1)+'/v1/rooms/'+c['room']+'/1',
                    header={'Authorization': 'Bearer '+c['relay_token'], 'User-Agent': 'AudarrSync/'+CLIENT_VERSION},
                    timeout=5, suppress_origin=True, redirect_limit=0, enable_multithread=True)
                self.message = 'Waiting for approval in Audarr'; last = 0; received = time.monotonic(); backoff = 1
                while not self.stop.is_set():
                    now = time.monotonic()
                    if now-received > 75: raise ConnectionError('Source heartbeat stopped')
                    if now-last > 20:
                        self.send({'kind': 'hello', 'public': wire.public(c['private_key']), 'name': c['name']}, pairing=True)
                        if c.get('approved'):
                            self.send({'kind': 'request', 'id': secrets.token_hex(16), 'method': 'ping', 'args': {}})
                        last = now
                    try:
                        packet = self.socket.recv()
                        if not packet: break
                        self.receive(packet); received = time.monotonic()
                    except websocket.WebSocketTimeoutException: continue
            except Exception:
                self.message = 'Source offline or unreachable. Reconnecting; your mirror is kept.'
            finally:
                self.online.clear()
                if self.socket:
                    try: self.socket.close()
                    except Exception: pass
                self.socket = None
                with self.lock:
                    for event, result in self.pending.values(): result['error'] = 'Connection interrupted; will resume'; event.set()
            if self.stop.wait(backoff): break
            backoff = min(backoff*2, 60)


class Mirror:
    def __init__(self, config, state_path, transport):
        self.config = config; self.state_path = Path(state_path); self.transport = transport
        self.root = Path(config['folder']).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.internal = self.root / '.audarrsync'
        self.internal.mkdir(exist_ok=True)
        if self.internal.is_symlink() or self.internal.resolve().parent != self.root: raise ValueError('Unsafe sync working directory')
        self.state = json.loads(self.state_path.read_text(encoding='utf-8')) if self.state_path.exists() else {'files': {}}
        self.case_sensitive = os.name != 'nt'
        self.message = 'Ready'; self.progress = {}; self.stop = threading.Event(); self.allow_large_removal = False

    def target(self, relative):
        if not isinstance(relative, str) or len(relative) > 4000: raise ValueError('Invalid source path')
        parts = relative.split('/')
        if any(not p or p in ('.','..','.audarrsync') or '\\' in p or ':' in p or '\x00' in p for p in parts):
            raise ValueError('Unsafe source path')
        path = self.root.joinpath(*parts)
        if not path.resolve().is_relative_to(self.root) or path.is_symlink(): raise ValueError('Source path leaves the mirror folder')
        return path

    def save(self): save_json(self.state_path, self.state)

    def inventory(self):
        info = self.transport.request('ping', {})
        if not isinstance(info, dict) or 'sync-inventory-v1' not in info.get('capabilities', []):
            raise ValueError('This source supports older buddy features but needs an update for AudarrSync. Existing buddy copies can still be used.')
        self.transport.request('sync_inventory', {'start': True})
        deadline = time.monotonic()+900
        while not self.stop.is_set():
            page = self.transport.request('sync_inventory', {})
            if page.get('state') == 'ready': break
            if page.get('state') == 'failed': raise ValueError(page.get('message', 'Source inventory failed'))
            if time.monotonic() > deadline: raise TimeoutError('Source inventory took too long')
            self.message = 'Preparing a complete source inventory'
            if self.stop.wait(1): raise InterruptedError('Stopped')
        else: raise InterruptedError('Stopped')
        token, scope, revision, total = (page[k] for k in ('snapshot','scope','revision','total'))
        if type(total) is not int or not 0 <= total <= 100000: raise ValueError('Invalid source inventory count')
        files = {}
        while True:
            if (page.get('scope'),page.get('revision'),page.get('snapshot'),page.get('total'),page.get('offset')) != (scope,revision,token,total,len(files)):
                raise ValueError('Source inventory changed or paging is inconsistent')
            rows = page.get('files')
            if not isinstance(rows,list) or len(rows) > 250: raise ValueError('Invalid source inventory page')
            for f in rows:
                if not re.fullmatch('[a-f0-9]{64}', str(f.get('key',''))) or f['key'] in files: raise ValueError('Duplicate or invalid source identity')
                if type(f.get('size')) is not int or not 0 <= f['size'] <= 2**40 or type(f.get('mtime_ns')) is not int: raise ValueError('Invalid file metadata')
                if f['size']==0 and f.get('unavailable') is not True:raise ValueError('Empty source file was not flagged for review')
                self.target(f['path']); files[f['key']] = f
            if page.get('complete') is True:
                if len(files) != total: raise ValueError('Incomplete source inventory; removals are disabled')
                break
            if not rows or len(files) >= total: raise ValueError('Incomplete source inventory; removals are disabled')
            page = self.transport.request('sync_inventory', {'snapshot':token,'offset':len(files)})
        claimed={}
        def destination_key(path):
            value=str(self.target(path));return value if self.case_sensitive else value.casefold()
        for key,old in self.state['files'].items():
            name=destination_key(old['path'])
            if name in claimed:raise ValueError('Stored mirror paths conflict; review this mirror before continuing')
            claimed[name]=key
        for key in sorted(files):
            f=files[key];old=self.state['files'].get(key)
            destination=old['path'] if old else f['path']
            if not old and destination_key(destination) in claimed:
                folder,_,leaf=destination.rpartition('/');stem,ext=os.path.splitext(leaf);n=0
                while True:
                    suffix=key[:12]+('-'+str(n) if n else '')
                    destination=(folder+'/' if folder else '')+stem+' ['+suffix+']'+ext
                    if destination_key(destination) not in claimed:break
                    n+=1
            claimed[destination_key(destination)]=key;f['destination_path']=destination
        return token, scope, files

    def trash(self, path, old):
        if not path.exists(): return
        if path.is_symlink() or digest(path) != old['sha256']:
            raise ValueError('A mirrored file was edited locally. Resolve the conflict before replacing or removing it: '+str(path))
        recovery = self.internal / 'recovery' / (str(time.time_ns())+'-'+secrets.token_hex(4)) / old['path']
        recovery.parent.mkdir(parents=True, exist_ok=True)
        if not recovery.parent.resolve().is_relative_to(self.internal): raise ValueError('Unsafe recovery directory')
        os.replace(path, recovery)

    def cycle(self):
        token, scope, files = self.inventory()
        warnings=sum(f.get('unavailable') is True for f in files.values())
        testing = bool(self.config.get('test_max_files'))
        if testing:
            pinned=self.state.get('test_selection')
            chosen={};size=0
            if pinned is None:
                for key,f in files.items():
                    if f.get('unavailable'):continue
                    if len(chosen)>=int(self.config['test_max_files']):break
                    if size+f['size']>int(self.config.get('test_max_bytes',150_000_000)):continue
                    chosen[key]=f;size+=f['size']
                if not chosen:raise ValueError('No source files fit within the limited test budget')
                self.state['test_selection']={key:{'size':f['size'],'mtime_ns':f['mtime_ns']} for key,f in chosen.items()}
            else:
                chosen={key:files[key] for key,value in pinned.items() if key in files and
                        not files[key].get('unavailable') and files[key]['size']==value['size'] and files[key]['mtime_ns']==value['mtime_ns']}
            files=chosen;scope+='-limited-test'
        if self.state.get('scope') not in (None, scope): raise ValueError('Source roots or pairing changed. Review and reconnect before syncing this mirror.')
        if self.state.get('folder') not in (None, str(self.root)): raise ValueError('Destination changed. Choose a new empty sync state for this destination.')
        self.state.update(scope=scope, folder=str(self.root)); self.save()
        owned = self.state['files']; removals = [] if testing or warnings else [k for k in owned if k not in files]
        removal_plan=hashlib.sha256(repr((scope,sorted((k,owned[k]['path'],owned[k]['sha256']) for k in removals))).encode()).hexdigest()
        self.progress = {'source_files':len(files),'planned_removals':len(removals),'copied':0,'unchanged':0,'source_warnings':warnings,
                         'removal_paths':[owned[k]['path'] for k in removals[:100]],'removal_plan':removal_plan}
        if len(removals) > max(10, len(owned)*.2) and self.allow_large_removal != removal_plan:
            raise ValueError('%d source removals need review. Approve these removals in AudarrSync; files will go to recovery.' % len(removals))
        self.allow_large_removal = False
        for key, f in files.items():
            if f.get('unavailable'):continue
            if self.stop.is_set(): raise InterruptedError('Stopped')
            destination=f.get('destination_path',f['path'])
            path = self.target(destination); old = owned.get(key)
            if old and path.is_file() and old.get('source_size')==f['size'] and old.get('source_mtime_ns')==f['mtime_ns']:
                stat=path.stat()
                if stat.st_size==old.get('local_size') and stat.st_mtime_ns==old.get('local_mtime_ns'):
                    self.progress['unchanged']+=1; continue
            if path.exists() and not old: raise ValueError('Destination already contains an unmanaged file; choose an empty folder: '+str(path))
            args={'snapshot':token,'key':key}; manifest=self.transport.request('sync_manifest',args)
            if any(manifest.get(k)!=f[k] for k in ('key','path','size','mtime_ns')) or not re.fullmatch('[a-f0-9]{64}',str(manifest.get('sha256',''))):
                raise ValueError('Source changed or returned an invalid file manifest')
            sha=manifest['sha256']; part=self.internal/(key+'-'+sha+'.part')
            if old and path.is_file() and digest(path)==sha:
                stat=path.stat();owned[key]={'path':destination,'sha256':sha,'source_size':f['size'],'source_mtime_ns':f['mtime_ns'],
                                           'local_size':stat.st_size,'local_mtime_ns':stat.st_mtime_ns}
                self.save();self.progress['unchanged']+=1;continue
            if part.is_symlink(): raise ValueError('Unsafe partial file')
            offset=part.stat().st_size if part.exists() else 0
            if offset>f['size']: part.unlink();offset=0
            free=shutil.disk_usage(self.root).free
            if free < f['size']-offset+10*1024*1024: raise ValueError('Not enough free space in the mirror destination')
            self.message='Copying '+f['path']
            with part.open('ab') as stream:
                while offset<f['size']:
                    if self.stop.is_set(): raise InterruptedError('Stopped')
                    chunk=self.transport.request('sync_chunk',{**args,'offset':offset,'sha256':sha})
                    raw=base64.b64decode(chunk['data'],validate=True)
                    if chunk.get('offset')!=offset or not 0<len(raw)<=min(512*1024,f['size']-offset): raise ValueError('Invalid file chunk')
                    stream.write(raw);stream.flush();offset+=len(raw)
                    self.progress.update(file_bytes=offset,file_size=f['size'])
            if digest(part)!=sha:
                part.unlink();raise ValueError('File verification failed; the next pass will fetch a clean copy')
            path.parent.mkdir(parents=True,exist_ok=True); self.target(destination)
            if old and path.exists(): self.trash(path,old)
            os.replace(part,path)
            stat=path.stat();owned[key]={'path':destination,'sha256':sha,'source_size':f['size'],'source_mtime_ns':f['mtime_ns'],
                                       'local_size':stat.st_size,'local_mtime_ns':stat.st_mtime_ns}
            self.save();self.progress['copied']+=1
        # Never interpret failed/offline/revoked access as an empty source.
        if not testing:
            confirmation=self.transport.request('sync_inventory',{'snapshot':token,'offset':len(files)})
            if not confirmation.get('complete') or confirmation.get('scope')!=scope or confirmation.get('total')!=len(files):
                raise ValueError('Could not confirm the complete source inventory; removals are postponed')
            if confirmation.get('healthy') is False:removals=[]
        for key in removals:
            self.trash(self.target(owned[key]['path']),owned[key]);del owned[key];self.save()
        self.progress['removed_to_recovery']=len(removals)
        self.state['last_success']=time.time();self.save()
        self.message='Up to date · %d files · %d copied · %d moved to recovery' % (len(files),self.progress['copied'],len(removals))
        if warnings:self.message+=' · %d source files need attention; removals postponed'%warnings
        return self.progress
