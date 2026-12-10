"""Background, read-only genre index for the mixtape picker."""
import os
import re
import threading
from collections import Counter
from . import db, playback

_lock=threading.RLock()
_state={'running':False,'done':0,'total':0,'error':None,'indexed':False}
_cache={}

def status():
    with _lock:
        counts=Counter()
        for entry in _cache.values():counts.update(set(entry[2]))
        return {**_state,'genres':[{'name':name,'count':counts[name]} for name in sorted(counts,key=str.casefold)]}

def _run():
    try:
        import mutagen
        rows=db.q('SELECT DISTINCT id FROM tracks WHERE track_file_id IS NOT NULL ORDER BY id')
        with _lock:_state['total']=len(rows)
        active=set()
        for row in rows:
            tid=row['id'];active.add(tid)
            try:
                _,path,_=playback.track_file(tid);st=os.stat(path);signature=(path,st.st_mtime_ns,st.st_size)
                with _lock:old=_cache.get(tid)
                if not old or old[:2]!=(signature[0],signature[1:]):
                    media=mutagen.File(path,easy=True);tags=media.get('genre',[]) if media else []
                    if isinstance(tags,str):tags=[tags]
                    values=tuple(dict.fromkeys(part.strip()[:100] for t in tags for part in re.split(r'[;\x00]',str(t)) if part.strip()))
                    with _lock:_cache[tid]=(signature[0],signature[1:],values)
            except (OSError,ValueError,TypeError,KeyError):
                with _lock:_cache.pop(tid,None)
            except Exception:
                with _lock:_cache.pop(tid,None)
            with _lock:_state['done']+=1
        with _lock:
            for tid in set(_cache)-active:del _cache[tid]
            _state['indexed']=True
    except Exception:
        with _lock:_state['error']='Genre scan could not finish. Please try again.'
    finally:
        connection=getattr(db._local,'c',None)
        if connection:connection.close();db._local.c=None
        with _lock:_state['running']=False

def start():
    with _lock:
        if not _state['running']:
            _state.update(running=True,done=0,total=0,error=None)
            threading.Thread(target=_run,name='mixtape-genre-scan',daemon=True).start()
    return status()

def track_ids(genre):
    if not isinstance(genre,str) or len(genre)>100:raise ValueError('Choose a genre')
    with _lock:return {tid for tid,item in _cache.items() if any(g.casefold()==genre.casefold() for g in item[2])}
