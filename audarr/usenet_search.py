"""Explicit, read-only fallback search on configured audio indexers."""
import concurrent.futures,threading
from . import config,db,indexers
from .util import http,clean_query
_slots=threading.BoundedSemaphore(2)


def search(term):
    if config.library_only():raise ValueError('Usenet searches are off in Library Only mode')
    term=str(term or '').strip()[:200]
    if len(term)<2:raise ValueError('Enter at least two characters')
    rows=db.q('SELECT * FROM indexers WHERE enabled=1 AND search=1 ORDER BY priority,id')
    if not _slots.acquire(blocking=False):raise ValueError('Another indexer search is running. Try again shortly.')
    def run(row):
        try:
            settings=indexers._settings(row)
            query={'t':'search','q':clean_query(term),'cat':','.join(str(c) for c in (settings.get('categories') or indexers.DEFAULT_CATS))}
            feed=http(indexers._url(row,query),headers={'Accept':'application/xml'},timeout=10)
            releases=indexers._parse(feed,row['name'])[:100]
            return {'releases':[{key:release.get(key) for key in ('title','indexer','size','age_days')} for release in releases]}
        except Exception as error:return {'error':row['name']+': '+str(error)[:300]}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(run,rows[:8]))
    finally:_slots.release()
    return {'term':term,'releases':[release for result in results for release in result.get('releases',[])][:200],
            'errors':[result['error'] for result in results if result.get('error')], 'indexers':len(rows[:8]),'truncated_indexers':len(rows)>8}
