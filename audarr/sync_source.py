"""Read-only AudarrSync snapshots over the existing encrypted buddy channel."""
import hashlib
import os
import secrets
import threading
import time
from . import config, db
from .util import inside

_lock = threading.Lock()
_snapshots = {}
_building = set()
_errors = {}
TTL = 3600
PAGE = 250


def _allowed(buddy):
    from . import buddies
    buddies.enabled()
    row = buddies.get(buddy['id'])
    if row['status'] != 'active' or not row['share_all']:
        raise ValueError('AudarrSync needs an approved connection sharing the entire library')
    return row


def _scope(buddy, roots):
    raw = [buddy['room']] + [str(r['id']) + ':' + os.path.realpath(r['path']) for r in roots]
    return hashlib.sha256('|'.join(raw).encode()).hexdigest()


def _build(buddy):
    bid = buddy['id']
    try:
        roots = db.q('SELECT id,path FROM root_folders ORDER BY id')
        if not roots: raise ValueError('No library root folders are configured')
        for root in roots:
            with os.scandir(root['path']) as entries: next(entries, None)
        by_id = {r['id']: r for r in roots}
        rows = db.q('''SELECT f.id,f.path,f.size,ar.root_folder_id FROM track_files f JOIN artists ar ON ar.id=f.artist_id ORDER BY f.id''')
        if len(rows) > 100000: raise ValueError('The preview supports up to 100,000 managed audio files')
        files, keys, audio_folders, warnings = [], set(), {}, 0
        for row in rows:
            root = by_id.get(row['root_folder_id'])
            path = os.path.realpath(row['path'])
            if not root or not inside(path, os.path.realpath(root['path'])):
                raise ValueError('A library file is outside its root. Review the source library first.')
            try:
                stat = os.stat(path)
                unavailable = not os.path.isfile(path) or not stat.st_size
                size,mtime_ns=stat.st_size,stat.st_mtime_ns
            except OSError:
                unavailable=True;size=max(0,int(row.get('size') or 0));mtime_ns=0
            if unavailable:warnings+=1
            rel = os.path.relpath(path, os.path.realpath(root['path'])).replace('\\', '/')
            destination = str(root['id']) + '/' + rel
            key = hashlib.sha256(destination.encode()).hexdigest()
            if key in keys: continue
            keys.add(key)
            if not unavailable:audio_folders[os.path.dirname(path)] = root
            files.append({'key': key, 'path': destination, 'size': size, 'mtime_ns': mtime_ns,
                          'unavailable':unavailable, '_source': path})
        # Include ordinary album artwork/lyrics beside managed audio, never arbitrary
        # documents from the root or files reached through an escaping symlink.
        for folder, root in audio_folders.items():
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_symlink() or not entry.is_file() or os.path.splitext(entry.name)[1].lower() not in ('.jpg','.jpeg','.png','.webp','.lrc','.cue','.m3u','.m3u8'):
                        continue
                    path = os.path.realpath(entry.path)
                    if not inside(path, os.path.realpath(root['path'])): raise ValueError('Sidecar outside library root')
                    stat = entry.stat()
                    if not stat.st_size: continue
                    destination = str(root['id'])+'/'+os.path.relpath(path,os.path.realpath(root['path'])).replace('\\','/')
                    key = hashlib.sha256(destination.encode()).hexdigest()
                    if key in keys: continue
                    keys.add(key);files.append({'key':key,'path':destination,'size':stat.st_size,'mtime_ns':stat.st_mtime_ns,'_source':path})
        if len(files)>100000: raise ValueError('The preview supports up to 100,000 mirrored files')
        revision = hashlib.sha256(repr([(f['key'], f['size'], f['mtime_ns']) for f in files]).encode()).hexdigest()
        token = secrets.token_hex(24)
        value = {'buddy_id': bid, 'created': time.time(), 'scope': _scope(buddy, roots),
                 'revision': revision, 'files': files, 'by_key': {f['key']: f for f in files}, 'token': token,'warnings':warnings}
        _allowed(buddy)
        with _lock:
            for other in list(_snapshots):
                if time.time()-_snapshots[other]['created']>TTL:_snapshots.pop(other,None)
            while sum(len(s['files']) for key,s in _snapshots.items() if key!=bid)+len(files)>200000:
                other=min((key for key in _snapshots if key!=bid),key=lambda key:_snapshots[key]['created'],default=None)
                if other is None:break
                _snapshots.pop(other,None)
            _snapshots[bid] = value; _errors.pop(bid, None)
    except Exception:
        with _lock: _errors[bid] = 'Source inventory could not be completed. Check source storage and Library health; no mirror removals are allowed.'
    finally:
        with _lock: _building.discard(bid)
        connection = getattr(db._local, 'c', None)
        if connection is not None: connection.close(); db._local.c = None


def request(buddy, method, args):
    buddy = _allowed(buddy); bid = buddy['id']
    if method == 'sync_inventory':
        token = args.get('snapshot')
        with _lock:
            saved = _snapshots.get(bid)
            if token:
                if not saved or saved['token'] != token or time.time()-saved['created'] > TTL:
                    raise ValueError('Sync inventory expired. Refresh before copying or removing files.')
            elif args.get('start'):
                if bid not in _building:
                    if len(_building)>=2:raise ValueError('Two source inventories are already being prepared; retry shortly')
                    _building.add(bid); _errors.pop(bid, None)
                    threading.Thread(target=_build, args=(buddy,), daemon=True, name='sync-inventory').start()
                return {'state': 'building'}
            elif bid in _building: return {'state': 'building'}
            elif bid in _errors: return {'state': 'failed', 'message': _errors[bid]}
            if not saved: return {'state': 'empty'}
        roots = db.q('SELECT id,path FROM root_folders ORDER BY id')
        if saved['scope'] != _scope(buddy, roots): raise ValueError('Source root configuration changed. Refresh the inventory.')
        offset = args.get('offset', 0)
        if type(offset) is not int or offset < 0 or offset > len(saved['files']): raise ValueError('Invalid sync page')
        rows = [{k: v for k, v in f.items() if not k.startswith('_')} for f in saved['files'][offset:offset+PAGE]]
        return {'state': 'ready', 'snapshot': saved['token'], 'scope': saved['scope'], 'revision': saved['revision'],
                'total': len(saved['files']), 'offset': offset, 'files': rows, 'complete': offset+len(rows) == len(saved['files']),
                'source_warnings':saved['warnings'],'healthy':not saved['warnings']}
    with _lock: saved = _snapshots.get(bid)
    if not saved or saved['token'] != args.get('snapshot') or time.time()-saved['created'] > TTL:
        raise ValueError('Sync inventory expired. Refresh before continuing.')
    f = saved['by_key'].get(args.get('key'))
    if not f: raise ValueError('File is not in this sync inventory')
    if f.get('unavailable'):raise ValueError('This source file needs attention in Library health')
    stat = os.stat(f['_source'])
    roots = db.q('SELECT id,path FROM root_folders ORDER BY id')
    if (saved['scope'] != _scope(buddy, roots) or stat.st_size != f['size'] or stat.st_mtime_ns != f['mtime_ns'] or
        not any(inside(os.path.realpath(f['_source']), os.path.realpath(r['path'])) for r in roots)):
        raise ValueError('Source changed. Refresh the inventory before continuing.')
    from . import buddies
    if method == 'sync_manifest': return {**{k: v for k,v in f.items() if not k.startswith('_')}, 'sha256': buddies.file_digest(f['_source'])}
    if method == 'sync_chunk':
        offset = args.get('offset')
        if type(offset) is not int or not 0 <= offset < f['size']: raise ValueError('Invalid sync offset')
        if args.get('sha256') != buddies.file_digest(f['_source']): raise ValueError('Source file changed')
        with open(f['_source'], 'rb') as stream: stream.seek(offset); raw = stream.read(buddies.CHUNK)
        import base64
        return {'offset': offset, 'data': base64.b64encode(raw).decode()}
    raise ValueError('Unsupported sync operation')
