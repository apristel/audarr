"""Private album notes, normalized sleeve images and downloadable PDF booklets."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time

from . import artwork,config,db

_lock=threading.RLock()
MAX_FILE=8*1024**2
MAX_TOTAL=256*1024**2


def root():
    folder=Path(config.path('SleeveNotes'));folder.mkdir(mode=0o700,exist_ok=True)
    if folder.is_symlink():raise ValueError('Sleeve Notes storage cannot be a symbolic link')
    return folder


def _folder(identity):
    album=artwork.album(identity);key=str(album['id'])+'-'+hashlib.sha256(album['mbid'].encode()).hexdigest()[:16]
    folder=root()/key
    if folder.is_symlink():raise ValueError('Linked album notes are not supported')
    folder.mkdir(mode=0o700,exist_ok=True)
    return folder


def validate(value):
    if not isinstance(value,dict) or value.get('schema')!=1 or not isinstance(value.get('revision'),str) or not re.fullmatch('[0-9a-f]{32}',value['revision']):raise ValueError('Invalid sleeve notes')
    if not isinstance(value.get('notes'),str) or len(value['notes'])>20000 or not isinstance(value.get('files'),list) or len(value['files'])>16:raise ValueError('Invalid sleeve notes')
    seen=set()
    for item in value['files']:
        if not isinstance(item,dict) or not re.fullmatch('[0-9a-f]{32}',str(item.get('id',''))) or item['id'] in seen:raise ValueError('Invalid sleeve attachment ID')
        seen.add(item['id'])
        if item.get('mime') not in ('image/jpeg','application/pdf') or type(item.get('size')) is not int or not 0<item['size']<=MAX_FILE:raise ValueError('Invalid sleeve attachment')
        if not isinstance(item.get('name'),str) or len(item['name'])>150 or not re.fullmatch('[0-9a-f]{64}',str(item.get('sha256',''))):raise ValueError('Invalid sleeve attachment metadata')
    return value


def _load(folder):
    path=folder/'notes.json'
    if path.is_symlink():raise ValueError('Linked notes are not supported')
    if not path.exists():return {'schema':1,'revision':'0'*32,'notes':'','files':[]}
    if path.stat().st_size>150000:raise ValueError('Notes data is too large')
    return validate(json.loads(path.read_text(encoding='utf-8')))


def _save(folder,value):
    from .extensions import _write
    value['revision']=secrets.token_hex(16);value['updated']=time.time();_write(folder/'notes.json',value)
    return value


def get(identity):
    with _lock:return _load(_folder(identity))


def save(identity,body):
    notes=body.get('notes')
    if not isinstance(notes,str) or len(notes)>20000:raise ValueError('Use at most 20,000 characters for album notes')
    with _lock:
        folder=_folder(identity);value=_load(folder)
        if body.get('revision')!=value['revision']:raise ValueError('These notes changed in another window. Reload them before saving; your text has not been overwritten.')
        value['notes']=notes;return _save(folder,value)


def upload(identity,body):
    encoded=body.get('data')
    if not isinstance(encoded,str) or len(encoded)>MAX_FILE*4//3+8:raise ValueError('Choose an image or PDF smaller than 8 MB')
    try:raw=base64.b64decode(encoded,validate=True)
    except (ValueError,TypeError):raise ValueError('The attachment could not be read') from None
    if not raw or len(raw)>MAX_FILE:raise ValueError('Choose an image or PDF smaller than 8 MB')
    if raw.startswith(b'%PDF-'):mime,extension='application/pdf','.pdf'
    else:raw,_=artwork.normalize(raw);mime,extension='image/jpeg','.jpg'
    name=str(body.get('name') or 'Sleeve attachment').replace('\\','/').rsplit('/',1)[-1]
    name=re.sub(r'[\x00-\x1f\x7f]','',name)[:140] or 'Sleeve attachment'
    if not name.lower().endswith(extension):name=Path(name).stem+extension
    with _lock:
        folder=_folder(identity);value=_load(folder)
        if body.get('revision')!=value['revision']:raise ValueError('Album notes changed. Reload them before uploading.')
        if len(value['files'])>=16:raise ValueError('An album can have up to 16 sleeve attachments')
        used=sum(p.stat().st_size for p in root().glob('*/*') if p.is_file() and not p.is_symlink())
        if used+len(raw)>MAX_TOTAL:raise ValueError('Sleeve Notes storage has reached 256 MB. Remove unused attachments before adding more.')
        identity=secrets.token_hex(16);path=folder/(identity+extension)
        with open(path,'xb') as stream:stream.write(raw)
        os.chmod(path,0o600)
        value['files'].append({'id':identity,'name':name,'mime':mime,'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'created':time.time()})
        try:return _save(folder,value)
        except BaseException:path.unlink(missing_ok=True);raise


def attachment(identity,file_id):
    if not re.fullmatch('[0-9a-f]{32}',str(file_id)):raise ValueError('Attachment not found')
    with _lock:
        folder=_folder(identity);item=next((i for i in _load(folder)['files'] if i['id']==file_id),None)
        if not item:raise ValueError('Attachment not found')
        path=folder/(file_id+('.pdf' if item['mime']=='application/pdf' else '.jpg'))
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=item['size']:raise ValueError('The attachment is missing or damaged')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=item['sha256']:raise ValueError('The attachment is damaged')
        return raw,item


def remove(identity,file_id,revision):
    with _lock:
        folder=_folder(identity);value=_load(folder)
        if revision!=value['revision']:raise ValueError('Album notes changed. Reload them before removing an attachment.')
        _,item=attachment(identity,file_id)
        # Commit the catalogue first: an interrupted cleanup can leave an unused blob, never a broken visible attachment.
        value['files']=[i for i in value['files'] if i['id']!=file_id];_save(folder,value)
        (folder/(file_id+('.pdf' if item['mime']=='application/pdf' else '.jpg'))).unlink(missing_ok=True)
        return value


def backup_files():
    with _lock:
        files={}
        for folder in root().iterdir():
            if folder.is_symlink() or not folder.is_dir() or not re.fullmatch(r'[1-9][0-9]{0,15}-[0-9a-f]{16}',folder.name):continue
            value=_load(folder)
            manifest=folder/'notes.json'
            if manifest.exists():files['SleeveNotes/'+folder.name+'/notes.json']=manifest.read_bytes()
            for item in value['files']:
                name=item['id']+('.pdf' if item['mime']=='application/pdf' else '.jpg');path=folder/name
                if path.is_symlink():raise ValueError('Cannot back up a linked sleeve attachment')
                raw=path.read_bytes()
                if len(raw)!=item['size'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:raise ValueError('A sleeve attachment is damaged; the backup was not completed')
                files['SleeveNotes/'+folder.name+'/'+name]=raw
        if sum(map(len,files.values()))>MAX_TOTAL+16*1024**2:raise ValueError('Sleeve Notes backup is too large')
        return files


def restore_files(archive,prefix):
    files={};total=0
    for entry in archive.infolist():
        relative=entry.filename[len(prefix):] if entry.filename.startswith(prefix) else ''
        if not relative.startswith('SleeveNotes/'):continue
        if not re.fullmatch(r'SleeveNotes/[1-9][0-9]{0,15}-[0-9a-f]{16}/(?:notes\.json|[0-9a-f]{32}\.(?:jpg|pdf))',relative):raise ValueError('Invalid sleeve attachment path in backup')
        total+=entry.file_size
        if entry.file_size>MAX_FILE or total>MAX_TOTAL+16*1024**2 or relative in files:raise ValueError('Sleeve Notes backup is too large or contains duplicates')
        files[relative]=archive.read(entry)
    for name,raw in files.items():
        if not name.endswith('/notes.json'):continue
        value=validate(json.loads(raw));folder=name.rsplit('/',1)[0]
        for item in value['files']:
            path=folder+'/'+item['id']+('.pdf' if item['mime']=='application/pdf' else '.jpg');blob=files.get(path)
            if blob is None or len(blob)!=item['size'] or hashlib.sha256(blob).hexdigest()!=item['sha256']:raise ValueError('The backup contains missing or damaged sleeve attachments')
            if not blob.startswith(b'%PDF-' if item['mime']=='application/pdf' else b'\xff\xd8\xff'):raise ValueError('Invalid sleeve attachment in backup')
    return files
