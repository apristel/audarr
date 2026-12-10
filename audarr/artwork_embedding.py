"""Background cover embedding on private file copies; commit only after successful tag writes."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import threading
import time
from . import artwork,config,db
from .util import inside

_lock=threading.RLock()
_album_locks={}

def _report_path(token):
    if not isinstance(token,str) or not re.fullmatch(r'[0-9a-f]{32}',token):raise ValueError('Artwork job not found')
    return config.path('Artwork','Jobs',token+'.json')

def _write(token,report):
    path=_report_path(token);os.makedirs(os.path.dirname(path),exist_ok=True)
    temporary=path+'.tmp'
    with open(temporary,'w',encoding='utf-8') as stream:json.dump(report,stream)
    os.replace(temporary,path)

def report(identity,token):
    try:
        with open(_report_path(token),encoding='utf-8') as stream:value=json.load(stream)
        if value['album_id']!=int(identity):raise ValueError()
        return value
    except (OSError,ValueError,KeyError):raise ValueError('Artwork job not found') from None

def request(identity):
    from . import jobs
    row=artwork.album(identity);cover=artwork.path(row)
    if not os.path.isfile(cover):raise ValueError('Choose and save album artwork first.')
    if not db.q1('SELECT id FROM track_files WHERE album_id=?',(row['id'],)):raise ValueError('This album has no music files to update yet.')
    digest=hashlib.sha256(Path(cover).read_bytes()).hexdigest()
    with _lock:
        for cmd in db.q("SELECT id,body FROM commands WHERE name='EmbedArtwork' AND status IN ('queued','started')"):
            body=db.jload(cmd['body'],{})
            if body.get('album_id')==row['id'] and body.get('cover_hash')==digest:return {'command_id':cmd['id'],'token':body['job_token']}
        token=secrets.token_hex(16)
        _write(token,{'album_id':row['id'],'state':'queued','items':[],'done':0,'total':0,'message':'Waiting to embed artwork'})
        cid=jobs.enqueue('EmbedArtwork',{'album_id':row['id'],'job_token':token,'cover_hash':digest})
        return {'command_id':cid,'token':token}

def _cover_tag(audio,jpeg,width,height):
    from mutagen.flac import FLAC,Picture
    from mutagen.mp3 import MP3
    from mutagen.wave import WAVE
    from mutagen.aiff import AIFF
    from mutagen.mp4 import MP4,MP4Cover
    from mutagen.oggvorbis import OggVorbis
    from mutagen.oggopus import OggOpus
    picture=Picture();picture.type=3;picture.mime='image/jpeg';picture.desc='Front cover';picture.data=jpeg;picture.width=width;picture.height=height;picture.depth=24
    if isinstance(audio,FLAC):
        fronts=[p for p in audio.pictures if p.type==3]
        if len(fronts)==1 and fronts[0].data==jpeg:return False
        keep=[p for p in audio.pictures if p.type!=3];audio.clear_pictures()
        for old in keep:audio.add_picture(old)
        audio.add_picture(picture)
    elif isinstance(audio,(MP3,WAVE,AIFF)):
        from mutagen.id3 import APIC
        if audio.tags is None:audio.add_tags()
        fronts=[p for p in audio.tags.getall('APIC') if p.type==3]
        if len(fronts)==1 and fronts[0].data==jpeg:return False
        for key in [key for key,value in audio.tags.items() if isinstance(value,APIC) and value.type==3]:del audio.tags[key]
        descriptions={p.desc for p in audio.tags.getall('APIC')};description='Front cover'
        while description in descriptions:description+=' (Audarr)'
        audio.tags.add(APIC(encoding=3,mime='image/jpeg',type=3,desc=description,data=jpeg))
    elif isinstance(audio,MP4):
        if audio.tags is None:audio.add_tags()
        covers=audio.tags.get('covr',[])
        if covers and bytes(covers[0])==jpeg:return False
        audio.tags['covr']=[MP4Cover(jpeg,imageformat=MP4Cover.FORMAT_JPEG)]+covers[1:]
    elif isinstance(audio,(OggVorbis,OggOpus)):
        keep=[];fronts=[]
        for value in audio.get('metadata_block_picture',[]):
            try:
                old=Picture(base64.b64decode(value))
                if old.type==3:fronts.append(old)
                else:keep.append(value)
            except Exception:keep.append(value)
        if len(fronts)==1 and fronts[0].data==jpeg:return False
        audio['metadata_block_picture']=keep+[base64.b64encode(picture.write()).decode('ascii')]
        for key in ('coverart','coverartmime'):
            if key in audio:del audio[key]
    else:raise NotImplementedError('Embedded covers are supported for FLAC, MP3, M4A/ALAC, Ogg Vorbis, Opus, WAV and AIFF.')
    return True

def _copy(source,destination):
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        # CopyFileW carries file security; a normal stream copy can inherit broader folder permissions.
        os.unlink(destination)
        copy=ctypes.WinDLL('kernel32',use_last_error=True).CopyFileW
        copy.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.BOOL];copy.restype=wintypes.BOOL
        if not copy(source,destination,True):raise ctypes.WinError(ctypes.get_last_error())
    else:
        shutil.copy2(source,destination)
        before=os.stat(source);after=os.stat(destination)
        if (before.st_uid,before.st_gid)!=(after.st_uid,after.st_gid):os.chown(destination,before.st_uid,before.st_gid)

def _replace(source,replacement):
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        replace=ctypes.WinDLL('kernel32',use_last_error=True).ReplaceFileW
        replace.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD,ctypes.c_void_p,ctypes.c_void_p];replace.restype=wintypes.BOOL
        if not replace(source,replacement,None,0,None,None):raise ctypes.WinError(ctypes.get_last_error())
    else:os.replace(replacement,source)

def embed_file(row,jpeg,dimensions,token,history=None):
    if history is None:
        from .time_machine import Operation
        with Operation('Embed artwork in track tags',album_id=row.get('album_id')) as operation:
            return embed_file(row,jpeg,dimensions,token,operation)
    import mutagen
    source=row['path'];real=os.path.realpath(source)
    if os.path.islink(source) or not row.get('artist_path') or not row.get('root_path') or not inside(real,os.path.realpath(row['artist_path'])) or not inside(real,os.path.realpath(row['root_path'])):
        raise ValueError('The file is outside its configured music folder or is a symbolic link.')
    before=os.stat(source)
    audio=mutagen.File(source)
    if audio is None:raise NotImplementedError('This audio format cannot store supported embedded artwork.')
    if not _cover_tag(audio,jpeg,*dimensions):return 'already_set'
    if shutil.disk_usage(os.path.dirname(source)).free<before.st_size+5*1024*1024:raise ValueError('Not enough free space to update this file safely.')
    suffix=os.path.splitext(source)[1]
    prefix='.audarr-artwork-'+token+'-'
    # Remove only this resumed job's abandoned private temporary files.
    for old in Path(os.path.dirname(source)).glob(prefix+'*'+suffix):
        if old.is_file():old.unlink()
    fd,temporary=tempfile.mkstemp(dir=os.path.dirname(source),prefix=prefix,suffix=suffix);os.close(fd)
    try:
        _copy(source,temporary)
        tagged=mutagen.File(temporary);version=getattr(tagged.tags,'version',(2,4,0)) if tagged else (2,4,0)
        _cover_tag(tagged,jpeg,*dimensions)
        from mutagen.mp3 import MP3
        from mutagen.wave import WAVE
        from mutagen.aiff import AIFF
        if isinstance(tagged,(MP3,WAVE,AIFF)):tagged.save(v2_version=3 if version[1]==3 else 4)
        else:tagged.save()
        # A complete re-read must recognize the new picture before the original can be replaced.
        verified=mutagen.File(temporary)
        if verified is None or _cover_tag(verified,jpeg,*dimensions):raise ValueError('The embedded artwork could not be verified.')
        current=os.stat(source)
        if (before.st_size,before.st_mtime_ns,before.st_ino)!=(current.st_size,current.st_mtime_ns,current.st_ino):raise ValueError('The music file changed during the update. Retry when other library work is finished.')
        os.utime(temporary,ns=(before.st_atime_ns,before.st_mtime_ns))
        with history.change('rewrite',source,file_id=row['id'],album_id=row.get('album_id'),replacement=temporary):
            current=os.stat(source)
            if (before.st_size,before.st_mtime_ns,before.st_ino)!=(current.st_size,current.st_mtime_ns,current.st_ino):raise ValueError('The music file changed while its undo snapshot was being saved. Retry when other library work is finished.')
            _replace(source,temporary)
            db.update('track_files',row['id'],{'size':os.path.getsize(source)})
        return 'updated'
    finally:
        if os.path.exists(temporary):os.unlink(temporary)

def run(album_id,job_token,cover_hash):
    with _lock:guard=_album_locks.setdefault(int(album_id),threading.Lock())
    from .time_machine import Operation
    with guard, Operation('Embed album artwork in track tags',album_id=int(album_id)) as history:
        report={'album_id':int(album_id),'state':'working','items':[],'done':0,'total':0,'message':'Reading album files'}
        try:
            _write(job_token,report);jpeg=Path(artwork.path(artwork.album(album_id))).read_bytes()
            if hashlib.sha256(jpeg).hexdigest()!=cover_hash:raise ValueError('The cover changed. Start embedding again to use the new artwork.')
            from PIL import Image
            import io
            with Image.open(io.BytesIO(jpeg)) as image:dimensions=image.size
            rows=db.q('''SELECT f.*,ar.path artist_path,rf.path root_path FROM track_files f
                LEFT JOIN artists ar ON ar.id=f.artist_id LEFT JOIN root_folders rf ON rf.id=ar.root_folder_id WHERE f.album_id=? ORDER BY f.id''',(int(album_id),))
            report['total']=len(rows)
            for row in rows:
                item={'file_id':row['id'],'name':os.path.basename(row['path'])}
                report['message']='Updating '+item['name'];_write(job_token,report)
                try:item['status']=embed_file(row,jpeg,dimensions,job_token,history)
                except NotImplementedError as error:item.update(status='unsupported',message=str(error))
                except Exception as error:item.update(status='failed',message=str(error)[:240])
                report['items'].append(item);report['done']+=1;_write(job_token,report)
            counts={status:sum(item['status']==status for item in report['items']) for status in ('updated','already_set','unsupported','failed')}
            report.update(state='complete',message='Artwork embedding finished',**counts);_write(job_token,report)
            return counts
        except Exception as error:
            report.update(state='error',message=str(error)[:300]);_write(job_token,report);raise
