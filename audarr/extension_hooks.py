"""Library-safe inputs and review-only outputs for optional feature providers."""
import hashlib
import json
import os
from pathlib import Path
import re
import time

from . import config, db, extensions, importer, playback, recognition
from .util import inside


def _snapshot(path):
    s=os.stat(path)
    return [s.st_size,str(s.st_mtime_ns)]


def lrc_lines(text):
    """Handle multiple timestamps and the global millisecond offset."""
    offset=re.search(r'\[offset:([+-]?\d+)\]',text,re.I)
    offset=int(offset[1])/1000 if offset else 0
    lines=[]
    for line in text.splitlines()[:10000]:
        stamps=re.findall(r'\[(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?\]',line)
        content=re.sub(r'\[[^\]]*\]','',line).strip()
        for minutes,seconds,fraction in stamps:
            lines.append({'time':max(0,int(minutes)*60+int(seconds)+float('0.'+(fraction or '0'))+offset),'text':content})
    return sorted(lines,key=lambda line:line['time'])[:10000]


def _lyric_context(tid):
    row,path,_=playback.track_file(tid)
    snapshot=_snapshot(path)
    key=hashlib.sha256(json.dumps([tid,path,snapshot,row['title'],row['artist'],row['album'],row['duration']]).encode()).hexdigest()
    cache=extensions.root()/'lyrics-cache';cache.mkdir(mode=0o700,exist_ok=True)
    if cache.is_symlink():raise ValueError('Lyrics cache cannot be a symbolic link')
    return row,Path(path),snapshot,key,cache/(key+'.json')


def lyrics(tid,refresh=False):
    row,path,snapshot,key,cache=_lyric_context(tid)
    for suffix in ('.lrc','.lyrics.txt'):
        sidecar=path.with_suffix(suffix)
        if sidecar.is_symlink():continue
        if sidecar.is_file() and sidecar.stat().st_size<=200000:
            text=sidecar.read_text(encoding='utf-8-sig',errors='replace')
            return {'found':True,'text':text,'lines':lrc_lines(text) if suffix=='.lrc' else [],'source':'Local lyrics','local':True,'can_save':False}
    cached=extensions._read(cache,None)
    plugin=extensions.available('lyrics.lookup')
    if not plugin:
        return {'found':False,'needs_plugin':True,'message':'Install Synced lyrics in Plugins to look up lyrics. Local .lrc files work without a plugin.'}
    if refresh or not cached or time.time()-cached.get('created',0)>(604800 if cached.get('found') else 3600):
        result=extensions.call('lyrics.lookup',{'track':{'artist_name':row['artist'],'track_name':row['title'],'album_name':row['album'],'duration':row['duration']}})
        text=result.get('text','')
        if not isinstance(text,str) or len(text.encode('utf-8'))>200000:raise ValueError('Invalid lyrics response')
        if _snapshot(path)!=snapshot:raise ValueError('The song changed during lookup. Try again.')
        cached={'found':bool(result.get('found')),'text':text,'synced':bool(result.get('synced')),'instrumental':bool(result.get('instrumental')),
                'source':str(result.get('source',plugin['title']))[:100],'created':time.time(),'provider_id':result['provider_id']}
        extensions._write(cache,cached)
        # Bound disk use, keeping the most recent 1,000 lookups.
        files=sorted(cache.parent.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
        for old in files[1000:]:old.unlink(missing_ok=True)
    return cached|{'lines':lrc_lines(cached['text']) if cached.get('synced') else [],'local':False,
                   'can_save':bool(cached.get('text')),'receipt':key}


def save_lyrics(tid,receipt):
    _,path,_,key,cache=_lyric_context(tid)
    if receipt!=key:raise ValueError('The song changed. Reload its lyrics before saving.')
    data=extensions._read(cache,None)
    if not data or not data.get('text'):raise ValueError('Look up this song’s lyrics before saving.')
    # Exclusive creation also refuses pre-existing symbolic links; no client text or paths accepted.
    destination=path.with_suffix('.lrc' if data.get('synced') else '.lyrics.txt')
    try:
        with open(destination,'x',encoding='utf-8',newline='\n') as stream:stream.write(data['text'])
    except FileExistsError:raise ValueError('A lyrics file already exists. Your existing file was kept.') from None
    return {'ok':True,'filename':destination.name}


def identify(album_id,source,file,selection=None):
    if not isinstance(file,dict):raise ValueError('Choose a source file')
    review=importer.track_review(album_id,source,selection)
    candidate=next((f for f in review['files'] if f['path']==file.get('path')),None)
    if not candidate or candidate['size']!=file.get('size') or str(candidate['mtime_ns'])!=str(file.get('mtime_ns')):
        raise ValueError('The source file changed. Reopen track matching.')
    if os.path.isdir(source) and not inside(os.path.realpath(candidate['path']),os.path.realpath(source)):
        raise ValueError('The source file is outside this import selection')
    if review.get('executables'):raise ValueError('This folder contains executables. Identification is blocked.')
    ffmpeg,songrec=recognition.tools()
    if not ffmpeg or not songrec:raise ValueError('Audio identification needs FFmpeg and SongRec installed on the Audarr server')
    result=extensions.call('audio.identify',{'path':os.path.abspath(candidate['path']),'duration':candidate.get('duration'),
                                          'tools':{'ffmpeg':ffmpeg,'songrec':songrec}})
    if _snapshot(candidate['path'])!=[candidate['size'],str(candidate['mtime_ns'])]:
        raise ValueError('The source file changed during identification. Reopen track matching.')
    normalize=lambda value:re.sub(r'[^\w]','',str(value).casefold())
    title=str(result.get('title',''))[:500];artist=str(result.get('artist',''))[:500]
    matches=[t['id'] for t in review['tracks'] if title and normalize(t['title'])==normalize(title)]
    return {'found':bool(result.get('found')),'title':title,'artist':artist,'album':str(result.get('album',''))[:500],
            'source':str(result.get('source',''))[:100],'suggested_track_id':matches[0] if len(matches)==1 else None,
            'message':'Check the artist and recording before applying this suggestion.'}
