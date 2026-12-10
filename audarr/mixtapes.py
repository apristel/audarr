"""Local-library mixtapes: bounded generation, reviewed edits and durable playlists.

No provider, download, monitoring, tag or music-file writes occur here. Saved
recording identities are checked again when a mix is opened or played.
"""
from collections import Counter,defaultdict
import json
import os
import re
import secrets
import threading
import time

from . import db,playback
from .util import inside

_lock=threading.RLock()
KEY='mixtapes.saved.v1'
MAX_TRACKS=120
SQL='''SELECT t.id,t.title,t.duration,t.medium,t.number,t.mbid recording_mbid,
 al.id album_id,al.mbid album_mbid,al.title album,al.release_date,
 ar.id artist_id,ar.name artist,f.id file_id,f.path,f.quality,f.size
 FROM tracks t JOIN albums al ON al.id=t.album_id JOIN artists ar ON ar.id=al.artist_id
 JOIN track_files f ON f.id=t.track_file_id AND f.album_id=al.id AND f.artist_id=ar.id'''


def _ids(values,empty=False):
    if not isinstance(values,list) or not (0 if empty else 1)<=len(values)<=MAX_TRACKS or any(type(i) is not int or i<1 for i in values) or len(set(values))!=len(values):
        raise ValueError('Choose between 1 and 120 different library tracks')
    return values


def filters(body):
    if not isinstance(body,dict):raise ValueError('Choose mixtape filters')
    minutes=body.get('minutes',45);artist=body.get('artist_id');decade=body.get('decade');query=body.get('query','')
    if type(minutes) is not int or not 5<=minutes<=240:raise ValueError('Choose a length between 5 and 240 minutes')
    if artist is not None and (type(artist) is not int or artist<1):raise ValueError('Choose a library artist')
    if decade is not None and (type(decade) is not int or decade%10 or not 1900<=decade<=2090):raise ValueError('Choose a release decade')
    if not isinstance(query,str) or len(query)>100:raise ValueError('Keep the library filter under 100 characters')
    genre=body.get('genre','')
    if not isinstance(genre,str) or len(genre)>100:raise ValueError('Choose a valid genre')
    variety=body.get('variety',True)
    if type(variety) is not bool:raise ValueError('Choose artist variety on or off')
    return {'minutes':minutes,'artist_id':artist,'decade':decade,'query':query.strip(),'variety':variety,'genre':genre.strip()}


def options():
    artists=db.q('''SELECT ar.id,ar.name,COUNT(t.id) tracks FROM artists ar
      JOIN albums al ON al.artist_id=ar.id JOIN tracks t ON t.album_id=al.id
      JOIN track_files f ON f.id=t.track_file_id AND f.album_id=al.id AND f.artist_id=ar.id
      GROUP BY ar.id ORDER BY ar.name COLLATE NOCASE''')
    dates=db.q('SELECT DISTINCT substr(al.release_date,1,4) year FROM albums al JOIN tracks t ON t.album_id=al.id WHERE t.track_file_id IS NOT NULL')
    decades=sorted({int(r['year'])//10*10 for r in dates if re.fullmatch(r'(19|20)\d\d',r['year'] or '')},reverse=True)
    known=db.q1('SELECT COUNT(*) n FROM tracks t JOIN track_files f ON f.id=t.track_file_id WHERE t.duration>0')['n']
    albums=db.q('''SELECT DISTINCT al.id,al.title,al.artist_id,ar.name artist FROM albums al
        JOIN artists ar ON ar.id=al.artist_id JOIN tracks t ON t.album_id=al.id
        JOIN track_files f ON f.id=t.track_file_id AND f.album_id=al.id AND f.artist_id=ar.id
        ORDER BY ar.name COLLATE NOCASE,al.title COLLATE NOCASE''')
    return {'artists':artists,'albums':albums,'decades':decades,'catalogued_tracks':known,'library_tracks':sum(a['tracks'] for a in artists),'saved':saved_list()}


def browse(query):
    """Browse linked songs, including unknown durations and alternate editions."""
    text=query.get('query','');artist=query.get('artist_id');album=query.get('album_id');offset=query.get('offset',0)
    if not isinstance(text,str) or len(text)>100:raise ValueError('Keep the song search under 100 characters')
    try:
        offset=int(offset)
        artist=int(artist) if artist not in (None,'') else None
        album=int(album) if album not in (None,'') else None
    except (TypeError,ValueError):raise ValueError('Choose valid library filters') from None
    if not 0<=offset<=100000 or artist is not None and artist<1 or album is not None and album<1:raise ValueError('Invalid song browser page or filter')
    genre=query.get('genre','')
    if not isinstance(genre,str) or len(genre)>100:raise ValueError('Choose a genre')
    if genre:
        from . import mixtape_genres
        genre_ids=mixtape_genres.track_ids(genre)
    else:genre_ids=None
    conditions=[];params=[]
    if artist:conditions.append('ar.id=?');params.append(artist)
    if album:conditions.append('al.id=?');params.append(album)
    rows=db.q(SQL+(' WHERE '+' AND '.join(conditions) if conditions else '')+' ORDER BY ar.name COLLATE NOCASE,al.title COLLATE NOCASE,t.medium,t.number,t.id LIMIT 100001',params)
    if len(rows)>100000:raise ValueError('Choose an artist or album to browse this large library')
    text=text.strip().casefold();matched=[];paths=set()
    for row in rows:
        if genre_ids is not None and row['id'] not in genre_ids:continue
        if text and text not in (row['title']+' '+row['artist']+' '+row['album']).casefold():continue
        if os.path.splitext(row['path'])[1].lower() not in playback.MIME:continue
        key=os.path.normcase(os.path.abspath(row['path']))
        if key in paths:continue
        paths.add(key);matched.append(row)
    tracks=[]
    for row in matched[offset:offset+50]:
        try:playback.track_file(row['id']);available=True
        except (OSError,ValueError):available=False
        tracks.append(_public(row)|{'available':available})
    return {'tracks':tracks,'total':len(matched),'offset':offset,'limit':50}


def selection(body):
    f=filters(body.get('filters',{}));tracks,missing=resolve(body.get('track_ids'))
    if missing:raise ValueError('A selected song is no longer available. Your current mixtape was kept; review your selection.')
    return _result(tracks,f)


def _catalog(f):
    where=['t.duration>0','t.duration<=?'];params=[f['minutes']*60]
    if f['artist_id']:where.append('ar.id=?');params.append(f['artist_id'])
    if f['decade']:where.append('substr(al.release_date,1,4)>=? AND substr(al.release_date,1,4)<=?');params.extend([str(f['decade']),str(f['decade']+9)])
    rows=db.q(SQL+' WHERE '+' AND '.join(where)+" ORDER BY (f.quality IN ('flac','alac','wav','aiff')) DESC,f.size DESC,t.id LIMIT 100001",params)
    if len(rows)>100000:raise ValueError('Choose an artist or decade to narrow this large library')
    genre_ids=None
    if f['genre']:
        from . import mixtape_genres
        state=mixtape_genres.status()
        if state['running'] or not state['indexed']:raise ValueError('Wait for the genre scan to finish, then try again.')
        genre_ids=mixtape_genres.track_ids(f['genre'])
    query=f['query'].casefold();unique=[];paths=set()
    for row in rows:
        if genre_ids is not None and row['id'] not in genre_ids:continue
        if query and query not in (row['artist']+' '+row['album']+' '+row['title']).casefold():continue
        if os.path.splitext(row['path'])[1].lower() not in playback.MIME:continue
        path=os.path.normcase(os.path.abspath(row['path']))
        if path in paths:continue
        paths.add(path);unique.append(row)
    return unique


def _public(row):
    return {k:row.get(k) for k in ('id','title','duration','medium','number','album_id','album','artist_id','artist','release_date')}


def _pick(f,budget,exclude=(),limit=MAX_TRACKS,exclude_songs=()):
    rng=secrets.SystemRandom();groups=defaultdict(list);used=Counter();last=None;selected=[];attempts=0
    songs=set(exclude_songs);paths=set()
    for row in _catalog(f):
        if row['id'] not in exclude:groups[row['artist_id'] if f['variety'] else 0].append(row)
    for rows in groups.values():rng.shuffle(rows)
    pool=sum(map(len,groups.values()))
    while groups and len(selected)<limit and attempts<2000:
        available=list(groups);rng.shuffle(available)
        group=min(available,key=lambda a:(used[a],a==last)) if f['variety'] else 0
        while groups[group] and groups[group][-1]['duration']>budget:groups[group].pop()
        if not groups[group]:del groups[group];continue
        row=groups[group].pop()
        if not groups[group]:del groups[group]
        attempts+=1
        key=(row['artist_id'],re.sub(r'[^\w]','',row['title'].casefold()))
        if key in songs:continue
        try:_,path,_=playback.track_file(row['id'])
        except (OSError,ValueError):continue
        path=os.path.normcase(path)
        if path in paths:continue
        songs.add(key);paths.add(path)
        selected.append(_public(row));budget-=row['duration'];used[group]+=1;last=group
    return selected,pool


def _result(tracks,f,**extra):
    return {'tracks':tracks,'filters':f,'duration':sum(t['duration'] or 0 for t in tracks),
            'target_seconds':f['minutes']*60,'artist_count':len({t['artist_id'] for t in tracks}),**extra}


def generate(body):
    f=filters(body.get('filters',{}));tracks,pool=_pick(f,f['minutes']*60)
    if not tracks:raise ValueError('No available library files with known lengths fit these filters. Check your music folders or broaden the filters.')
    return _result(tracks,f,pool_count=pool,name='Your '+str(f['minutes'])+'-minute mix')


def resolve(ids):
    ids=_ids(ids);tracks=[];paths=set();missing=0
    for tid in ids:
        row=db.q1(SQL+' WHERE t.id=?',(tid,))
        if not row:missing+=1;continue
        try:_,path,_=playback.track_file(tid)
        except (OSError,ValueError):missing+=1;continue
        key=os.path.normcase(path)
        if key in paths:raise ValueError('A mixtape cannot contain the same audio file more than once')
        paths.add(key);tracks.append(_public(row))
    return tracks,missing


def swap(body):
    f=filters(body.get('filters',{}));ids=_ids(body.get('track_ids'));index=body.get('index')
    if type(index) is not int or not 0<=index<len(ids):raise ValueError('Choose a track to swap')
    tracks,missing=resolve(ids)
    if missing:raise ValueError('A mixtape file is no longer available. Reload or remove it before swapping.')
    budget=f['minutes']*60-sum(t['duration'] or 0 for i,t in enumerate(tracks) if i!=index)
    songs={(t['artist_id'],re.sub(r'[^\w]','',t['title'].casefold())) for t in tracks}
    replacement,_=_pick(f,budget,exclude=set(ids),limit=1,exclude_songs=songs)
    if not replacement:raise ValueError('No different track fits the remaining time with these filters. Your mix was kept.')
    tracks[index]=replacement[0];return _result(tracks,f)


def _saved():
    row=db.q1('SELECT value FROM meta WHERE key=?',(KEY,));data=db.jload(row['value'],{}) if row else {}
    return data if isinstance(data,dict) else {}


def _store(data):
    db.x('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)',(KEY,json.dumps(data)))


def saved_list():
    with _lock:
        return [{k:m.get(k) for k in ('id','name','updated','revision','duration','count')} for m in sorted(_saved().values(),key=lambda m:m['updated'],reverse=True)]


def save(body):
    name=body.get('name');ids=_ids(body.get('track_ids'));f=filters(body.get('filters',{}))
    if not isinstance(name,str) or not name.strip() or len(name)>80 or any(ord(c)<32 for c in name):raise ValueError('Give your mixtape a name of 1 to 80 characters')
    tracks,missing=resolve(ids)
    if missing:raise ValueError('Some tracks are no longer available. Reload the mix before saving; the saved copy was kept.')
    snapshots=[]
    for t in tracks:
        r=db.q1(SQL+' WHERE t.id=?',(t['id'],));snapshots.append({k:r[k] for k in ('id','album_mbid','recording_mbid','artist_id','title','medium','number')})
    with _lock:
        data=_saved();identity=body.get('id')
        if identity:
            if identity not in data or body.get('revision')!=data[identity]['revision']:raise ValueError('This saved mix changed in another window. Reload it before replacing it.')
        else:
            if len(data)>=100:raise ValueError('Keep up to 100 saved mixtapes. Remove an old mix to save another.')
            identity=secrets.token_hex(16)
        data[identity]={'id':identity,'name':name.strip(),'tracks':snapshots,'filters':f,'updated':time.time(),
                        'revision':secrets.token_hex(16),'duration':sum(t['duration'] or 0 for t in tracks),'count':len(tracks)}
        _store(data);return _result(tracks,f,**{k:data[identity][k] for k in ('id','name','revision','updated')},missing_count=0)


def _same(row,snapshot):
    return (row['artist_id']==snapshot['artist_id'] and row['album_mbid']==snapshot['album_mbid'] and
            (row['recording_mbid']==snapshot['recording_mbid'] if snapshot.get('recording_mbid') else
             all(row[k]==snapshot[k] for k in ('title','medium','number'))))


def load(identity):
    with _lock:value=_saved().get(identity)
    if not value:raise ValueError('Saved mixtape not found')
    tracks=[];seen=set();missing=0
    for snapshot in value['tracks']:
        row=db.q1(SQL+' WHERE t.id=?',(snapshot['id'],))
        if not row or not _same(row,snapshot):
            candidates=db.q(SQL+' WHERE ar.id=? AND al.mbid=? AND t.title=?',(snapshot['artist_id'],snapshot['album_mbid'],snapshot['title']))
            candidates=[r for r in candidates if _same(r,snapshot)];row=candidates[0] if len(candidates)==1 else None
        if row and row['id'] not in seen:
            try:playback.track_file(row['id'])
            except (OSError,ValueError):row=None
        else:row=None
        if row:tracks.append(_public(row));seen.add(row['id'])
        else:missing+=1
    return _result(tracks,value['filters'],**{k:value[k] for k in ('id','name','revision','updated')},missing_count=missing)


def remove(identity,revision):
    with _lock:
        data=_saved()
        if identity not in data or revision!=data[identity]['revision']:raise ValueError('This mixtape changed. Refresh the saved list before deleting it.')
        del data[identity];_store(data);return {'ok':True}


def export(body):
    tracks,missing=resolve(body.get('track_ids'))
    if missing:raise ValueError('Some tracks are unavailable. Reload the mix before exporting.')
    mode=body.get('mode','relative')
    if mode not in ('relative','server'):raise ValueError('Choose relative or server file paths')
    entries=[];roots=set();configured=[os.path.realpath(r['path']) for r in db.q('SELECT path FROM root_folders')]
    for track in tracks:
        _,path,_=playback.track_file(track['id'])
        root=next((r for r in sorted(configured,key=len,reverse=True) if inside(path,r)),None)
        if not root:raise ValueError('A song is outside the configured music folders')
        roots.add(root);location='./'+os.path.relpath(path,root).replace(os.sep,'/') if mode=='relative' else path
        if any(c in location for c in ('\r','\n','\0')):raise ValueError('A filename contains a line break and cannot be exported safely')
        label=(track['artist']+' - '+track['title']).replace('\r',' ').replace('\n',' ')
        entries.extend(['#EXTINF:'+str(track['duration'] or -1)+','+label,location])
    if mode=='relative' and len(roots)>1:raise ValueError('This mix uses multiple music roots. Export with server file paths instead.')
    name=re.sub(r'[^\w .-]','',str(body.get('name') or 'Audarr mixtape'))[:80].strip(' .') or 'Audarr mixtape'
    return {'filename':name+'.m3u8','content':'#EXTM3U\n'+'\n'.join(entries)+'\n','mode':mode}
