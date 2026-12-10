"""Durable, conflict-checked undo for changes Audarr makes to existing library files.

Moves keep hashes; replacements keep private, byte-exact originals. This is a change
journal, not recovery for files deleted outside Audarr or a substitute for backups.
"""
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tempfile
import threading
import time

from . import config, db
from .util import inside, same_path

_mutation=threading.RLock()
_active=set()
LIMIT=2*1024**3


def root():
    folder=Path(config.path('TimeMachine'));folder.mkdir(mode=0o700,exist_ok=True)
    if folder.is_symlink():raise ValueError('Time Machine storage cannot be a symbolic link')
    return folder


def _folder(token):
    if not re.fullmatch('[0-9a-f]{32}',str(token)):raise ValueError('Change not found')
    folder=root()/token
    if folder.is_symlink():raise ValueError('Linked history folders are not supported')
    return folder


def _write(folder,value):
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=folder,delete=False) as stream:
        temp=Path(stream.name);json.dump(value,stream,ensure_ascii=True);stream.flush();os.fsync(stream.fileno())
    try:os.chmod(temp,0o600);os.replace(temp,folder/'manifest.json')
    finally:temp.unlink(missing_ok=True)


def _read(token):
    path=_folder(token)/'manifest.json'
    if path.is_symlink() or not path.is_file() or path.stat().st_size>16*1024**2:raise ValueError('Change not found or damaged')
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        if value['id']!=token or not isinstance(value['items'],list):raise ValueError()
        return value
    except (ValueError,KeyError,TypeError):raise ValueError('Change history is damaged') from None


def fingerprint(path):
    if os.path.islink(path):raise ValueError('Symbolic links are not supported for undo')
    before=os.stat(path)
    if not stat.S_ISREG(before.st_mode):raise ValueError('Only regular files can be recorded')
    digest=hashlib.sha256()
    with open(path,'rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    after=os.stat(path)
    if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):raise ValueError('A file changed while it was being checked. Try again when other library work is finished.')
    return {'size':after.st_size,'sha256':digest.hexdigest(),'mtime_ns':str(after.st_mtime_ns)}


def _matches(path,expected):
    if expected is None:return not os.path.lexists(path)
    try:
        actual=fingerprint(path)
        return actual['size']==expected['size'] and actual['sha256']==expected['sha256']
    except (OSError,ValueError):return False


def _usage():
    total=0
    for folder in root().iterdir():
        if not folder.is_dir() or folder.is_symlink() or not re.fullmatch('[0-9a-f]{32}',folder.name):continue
        for p in folder.glob('*.bin'):
            if not p.is_symlink():total+=p.stat().st_size
    return total


def settings():
    value=config.get('time_machine')
    return {'enabled':bool(value.get('enabled',True)),'limit_bytes':int(value.get('max_mb',2048))*1024**2,
            'used_bytes':_usage(),'free_bytes':shutil.disk_usage(root()).free,'active':bool(_active)}


def configure(body):
    if type(body.get('enabled')) is not bool or type(body.get('max_mb')) is not int or not 64<=body['max_mb']<=32768:
        raise ValueError('Choose recording on/off and a storage limit between 64 and 32768 MB')
    config.get('time_machine').update(enabled=body['enabled'],max_mb=body['max_mb']);config.save()
    return settings()


class Operation:
    def __init__(self,title,artist_id=None,album_id=None):
        self.data={'id':secrets.token_hex(16),'title':title,'artist_id':artist_id,'album_id':album_id,'created':time.time(),'state':'recording','items':[]}
        self.enabled=bool(config.get('time_machine').get('enabled',True));self.folder=None
    def __enter__(self):
        _mutation.acquire()
        try:
            if self.enabled:
                self.folder=_folder(self.data['id']);self.folder.mkdir(mode=0o700);_active.add(self.data['id']);self.save()
            return self
        except BaseException:_active.discard(self.data['id']);_mutation.release();raise
    def save(self):
        if self.enabled:_write(self.folder,self.data)
    def __exit__(self,kind,error,tb):
        try:
            if self.enabled:
                self.data['state']='failed' if error else 'complete';self.data['finished']=time.time()
                if error:self.data['message']=str(error)[:300]
                self.save();_active.discard(self.data['id'])
                if not self.data['items']:
                    (self.folder/'manifest.json').unlink(missing_ok=True)
                    try:self.folder.rmdir()
                    except OSError:pass
        finally:_active.discard(self.data['id']);_mutation.release()
    @contextmanager
    def change(self,kind,source,destination=None,file_id=None,album_id=None,replacement=None):
        if not self.enabled:
            yield;return
        source=os.path.abspath(source);destination=os.path.abspath(destination or source)
        before=fingerprint(source) if os.path.lexists(source) else None
        if kind=='move' and before is None:raise ValueError('Source file no longer exists')
        after=before if kind=='move' else fingerprint(replacement)
        item={'kind':kind,'old':source,'new':destination,'file_id':file_id,'album_id':album_id,
              'before':before,'after':after,'state':'pending'}
        if kind!='move' and before:
            limit=int(config.get('time_machine').get('max_mb',2048))*1024**2
            if _usage()+before['size']>limit:raise ValueError('Time Machine snapshot storage is full. Free history space or raise its limit in System → Time Machine before changing this file.')
            if shutil.disk_usage(root()).free<before['size']+50*1024**2:raise ValueError('Not enough free space for an undo snapshot; the original file was kept.')
            snapshot=str(len(self.data['items']))+'.bin';target=self.folder/snapshot
            try:
                shutil.copyfile(source,target);os.chmod(target,0o600)
                with open(target,'rb+') as stream:os.fsync(stream.fileno())
                if not _matches(target,before) or not _matches(source,before):raise ValueError('The file changed while its undo snapshot was being saved')
            except BaseException:target.unlink(missing_ok=True);raise
            item['snapshot']=snapshot
        self.data['items'].append(item);self.save()
        try:
            if not _matches(source,before):raise ValueError('The file changed after its undo snapshot was recorded; nothing was replaced.')
            yield
        finally:
            # A persisted intent also allows recovery if the process stops after replacement.
            item['state']='applied' if _matches(destination,after) and (kind!='move' or same_path(source,destination) or not os.path.exists(source)) else 'not_applied'
            self.save()


def listing(album_id=None,artist_id=None,offset=0):
    entries=[]
    for p in root().iterdir():
        if not re.fullmatch('[0-9a-f]{32}',p.name):continue
        try:value=_read(p.name)
        except (OSError,ValueError):continue
        if album_id and value.get('album_id')!=album_id and not any(i.get('album_id')==album_id for i in value['items']):continue
        if artist_id and value.get('artist_id')!=artist_id:continue
        applied=[i for i in value['items'] if i['state'] in ('applied','pending','undo_pending') and (p.name in _active or _recovery(i)!='skip')]
        entries.append({k:value.get(k) for k in ('id','title','created','finished','state','album_id','artist_id','message')}|
                       {'count':len(applied),'total':len(value['items']),'active':p.name in _active,'snapshot_bytes':sum(i.get('before',{}).get('size',0) for i in value['items'] if i.get('snapshot'))})
    offset=max(0,int(offset));ordered=sorted(entries,key=lambda e:e['created'],reverse=True)
    return {'settings':settings(),'entries':ordered[offset:offset+200],'offset':offset,'total':len(ordered)}


def _allowed(item,path):
    if os.path.islink(path):return False
    real=os.path.realpath(path)
    if item['kind']=='cover':
        from . import artwork
        try:return same_path(real,artwork.path(artwork.album(item['album_id'])))
        except (ValueError,TypeError):return False
    return any(inside(real,os.path.realpath(r['path'])) and not same_path(real,r['path']) for r in db.q('SELECT path FROM root_folders'))


def _recovery(item):
    """Interpret durable intents after a process stops between a file and DB commit."""
    if item['state'] in ('pending','undo_pending'):
        if item['state']=='undo_pending' and item['kind']=='move' and not same_path(item['old'],item['new']):
            try:
                if os.path.samefile(item['old'],item['new']) and _matches(item['old'],item['before']):return 'finish_link'
            except OSError:pass
        restored=_matches(item['old'],item['before']) and (item['kind']!='move' or same_path(item['old'],item['new']) or not os.path.lexists(item['new']))
        if restored:return 'finish' if item['state']=='undo_pending' else 'skip'
    return 'apply'


def _move_back(source,destination,expected):
    from .util import rename_case_safe
    if os.name=='nt' or same_path(source,destination):
        rename_case_safe(source,destination);return
    # Link/unlink refuses an occupied destination atomically on POSIX.
    try:os.link(source,destination,follow_symlinks=False)
    except OSError as error:
        if error.errno not in (errno.EXDEV,errno.EPERM,errno.EOPNOTSUPP,errno.ENOSYS):raise
        if shutil.disk_usage(os.path.dirname(destination)).free<expected['size']+5*1024**2:raise ValueError('Not enough free space to restore the original folder')
        with open(source,'rb') as incoming,open(destination,'xb') as outgoing:
            shutil.copyfileobj(incoming,outgoing,1024*1024);outgoing.flush();os.fsync(outgoing.fileno())
        shutil.copystat(source,destination)
        if not _matches(destination,expected) or not _matches(source,expected):raise ValueError('A file changed during the folder restore. Both copies were kept for review.')
    os.unlink(source)


def preview(token):
    value=_read(token);rows=[];conflicts=[]
    if token in _active:conflicts.append('This change is still running. Wait for it to finish.')
    for index,item in reversed(list(enumerate(value['items']))):
        if item['state'] not in ('applied','pending','undo_pending'):continue
        mode=_recovery(item)
        if mode=='skip':continue
        problem=None
        if not _allowed(item,item['old']) or not _allowed(item,item['new']):problem='A path is no longer in its configured library location'
        elif mode!='finish' and not _matches(item['new'],item['after']):problem='The current file was changed, moved or removed after this operation'
        elif mode=='apply' and item['kind']=='move' and not same_path(item['old'],item['new']) and os.path.lexists(item['old']):problem='The original filename is already occupied'
        elif mode!='finish' and item.get('snapshot'):
            if not re.fullmatch(r'\d+\.bin',item['snapshot']) or not _matches(_folder(token)/item['snapshot'],item['before']):problem='The original snapshot is missing or damaged'
        if item.get('file_id'):
            file=db.q1('SELECT path,album_id FROM track_files WHERE id=?',(item['file_id'],))
            if (not file or not any(same_path(file['path'],p) for p in (item['new'],item['old']))
                    or item.get('album_id') and file['album_id']!=item['album_id']):problem='The library file link changed after this operation'
        if problem:conflicts.append(os.path.basename(item['new'])+': '+problem)
        rows.append({'index':index,'kind':'finish_link' if mode=='finish_link' else 'finish_undo' if mode=='finish' else item['kind'],'from':item['new'],'to':item['old'],'conflict':problem,
                     'action':'Finish interrupted undo' if mode.startswith('finish') else 'Restore original name' if item['kind']=='move' else 'Restore original file' if item['before'] else 'Remove this cover override'})
    receipt=hashlib.sha256(json.dumps([value,rows,conflicts],sort_keys=True).encode()).hexdigest()
    return {'id':token,'title':value['title'],'items':rows,'conflicts':conflicts,'can_undo':bool(rows) and not conflicts,'receipt':receipt}


def undo(token,receipt):
    if not _mutation.acquire(blocking=False):raise ValueError('Another library change is running. Try again when it finishes.')
    try:
        plan=preview(token)
        if plan['receipt']!=receipt or not plan['can_undo']:raise ValueError('The undo plan changed or has conflicts. Review it again; nothing was changed.')
        value=_read(token);value['state']='undoing';_active.add(token);_write(_folder(token),value)
        try:
            from .artwork_embedding import _copy,_replace
            for row in plan['items']:
                item=value['items'][row['index']];current=item['new'];destination=item['old']
                if row['kind']!='finish_undo' and not _matches(current,item['after']):raise ValueError('A file changed during undo. Remaining files were kept.')
                item['state']='undo_pending';_write(_folder(token),value)
                if row['kind']=='finish_undo':pass
                elif row['kind']=='finish_link':
                    if not os.path.samefile(current,destination):raise ValueError('The interrupted folder restore changed. Review it again.')
                    os.unlink(current)
                elif item['kind']=='move':
                    if os.path.lexists(destination) and not same_path(current,destination):raise ValueError('An original filename became occupied during undo')
                    os.makedirs(os.path.dirname(destination),exist_ok=True)
                    _move_back(current,destination,item['before'])
                elif item['before'] is None:os.unlink(current)
                else:
                    if shutil.disk_usage(os.path.dirname(current)).free<item['before']['size']+5*1024**2:raise ValueError('Not enough free space to restore the original file safely')
                    fd,temp=tempfile.mkstemp(prefix='.audarr-undo-',suffix=Path(current).suffix,dir=os.path.dirname(current));os.close(fd)
                    try:
                        _copy(current,temp);shutil.copyfile(_folder(token)/item['snapshot'],temp)
                        os.utime(temp,ns=(int(item['before']['mtime_ns']),int(item['before']['mtime_ns'])))
                        if not _matches(temp,item['before']):raise ValueError('The restored copy could not be verified')
                        if not _matches(current,item['after']):raise ValueError('The file changed while its original was being restored. The current file was kept.')
                        _replace(current,temp)
                    finally:
                        if os.path.exists(temp):os.unlink(temp)
                if item.get('file_id'):db.update('track_files',item['file_id'],{'path':destination,'size':os.path.getsize(destination)})
                if item['kind']=='cover':db.update('albums',item['album_id'],{'artwork_version':int(time.time()*1000)})
                item['state']='undone';_write(_folder(token),value)
            value['state']='undone';value['undone']=time.time();_write(_folder(token),value)
            return {'ok':True,'restored':len(plan['items'])}
        except BaseException:
            value['state']='partial_undo';_write(_folder(token),value);raise
        finally:_active.discard(token)
    finally:_mutation.release()


def forget(token):
    if not _mutation.acquire(blocking=False):raise ValueError('A library change is running. Try again shortly.')
    try:
        if token in _active:raise ValueError('This change is still running')
        value=_read(token);folder=_folder(token)
        for item in value['items']:
            name=item.get('snapshot')
            if name and re.fullmatch(r'\d+\.bin',name):
                path=folder/name
                if path.is_symlink():raise ValueError('Linked history files cannot be removed')
                path.unlink(missing_ok=True)
        (folder/'manifest.json').unlink();
        try:folder.rmdir()
        except OSError:pass
        return {'ok':True}
    finally:_mutation.release()
