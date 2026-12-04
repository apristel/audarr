"""Small, policy-filtered searches; no MusicBrainz or indexers are contacted."""
import concurrent.futures
import threading
from . import buddies, config, db
from .util import fold
_search_slots=threading.BoundedSemaphore(2)


def shared(buddy, term):
    key=fold(str(term or '').strip()[:200])
    empty={'artists':[], 'albums':[], 'songs':[]}
    if not key:return empty
    ids=db.jload(buddy['artist_ids'],[])
    policy='' if buddy['share_all'] else ' AND ar.id IN (%s)' % (','.join('?' for _ in ids) or 'NULL')
    args=[] if buddy['share_all'] else ids
    db.conn().create_function('audarr_search_fold',1,lambda value:fold(str(value or '')),deterministic=True)
    artists=db.q('''SELECT ar.id,ar.name FROM artists ar WHERE
        (instr(audarr_search_fold(ar.name),?) OR instr(audarr_search_fold(ar.aliases),?) OR instr(audarr_search_fold(ar.extra_names),?))
        AND EXISTS(SELECT 1 FROM albums al JOIN track_files f ON f.album_id=al.id WHERE al.artist_id=ar.id)'''+policy+' ORDER BY ar.name,ar.id LIMIT 8',[key,key,key]+args)
    albums=db.q('''SELECT al.id,al.title,al.artist_id,ar.name artist FROM albums al JOIN artists ar ON ar.id=al.artist_id
        WHERE instr(audarr_search_fold(al.title),?) AND EXISTS(SELECT 1 FROM track_files f WHERE f.album_id=al.id)'''+policy+' ORDER BY al.title,al.id LIMIT 8',[key]+args)
    songs=db.q('''SELECT t.id,t.title,t.album_id,al.title album,al.artist_id,ar.name artist
        FROM tracks t JOIN track_files f ON f.id=t.track_file_id JOIN albums al ON al.id=t.album_id JOIN artists ar ON ar.id=al.artist_id
        WHERE instr(audarr_search_fold(t.title),?)'''+policy+' ORDER BY t.title,t.id LIMIT 8',[key]+args)
    return {'artists':artists,'albums':albums,'songs':songs}


def connected(term):
    term=str(term or '').strip()[:200]
    result={'buddies':[], 'disabled':False}
    if not term or not config.get('buddies')['enabled'] or not config.feature_enabled('buddies'):
        result['disabled']=True
        return result
    rows=db.q("SELECT * FROM buddies WHERE status='active' ORDER BY id")
    online=[]
    for row in rows:
        peer=buddies.public(row)
        if peer.get('kind')=='sync' or 'sync-client-v1' in peer.get('compatibility',{}).get('capabilities',[]):continue
        item={'id':row['id'],'name':peer['name'],'online':peer['online'],'artists':[],'albums':[],'songs':[],'error':''}
        result['buddies'].append(item)
        if peer['online']:online.append(item)
        else:item['error']='Offline; this library was not searched.'
    def run(item):
        try:
            try:data=buddies.request(item['id'],'search',{'term':term},timeout=5)
            except buddies.BuddyUnavailable as error:
                message=str(error).lower()
                legacy = message in ('this operation is not available to buddies',
                    'this item is unavailable, changed, or no longer shared. refresh the library and try again.')
                if 'unknown' not in message and 'not allowed' not in message and not legacy:raise
                old=buddies.request(item['id'],'catalog',{'search':term,'page':1},timeout=5)
                data={'artists':old['records'][:8],'albums':[],'songs':[]}
                item['limited']='This buddy needs an update to search albums and songs.'
            item.update(data)
        except Exception:
            item['error']='Could not search this library. Open Buddy Browser to retry.'
        finally:
            connection=getattr(db._local,'c',None)
            if connection is not None:connection.close();db._local.c=None
    # Small batches keep relay load bounded even when someone has many buddies.
    if not _search_slots.acquire(blocking=False):
        for item in online:item['error']='Buddy search is busy; try again shortly.'
        return result
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run,online[:20]))
    finally:_search_slots.release()
    for item in online[20:]:item['error']='Not searched; browse this buddy directly.'
    return result
