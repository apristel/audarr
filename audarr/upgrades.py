"""Explicit, review-only upgrade searches. Offers stay server-side until approved."""
import os
import secrets
import threading
import time

from . import config, db, indexers, library, quality, search, soulseek

_lock = threading.Lock()
_offers = {}


def sources():
    if config.library_only():
        raise ValueError('Upgrade searches are off in Library Only mode')
    enabled = {'torrent' if ix.get('kind') == 'torznab' else 'usenet'
               for ix in indexers.enabled('search')}
    if soulseek.settings().get('enabled'):
        enabled.add('soulseek')
    return [s for s in config.get('search')['source_priority'] if s in enabled]


def eligible(album_id):
    album = db.q1('''SELECT a.id,a.title,a.mbid,r.name,r.quality_profile_id FROM albums a
                     JOIN artists r ON r.id=a.artist_id WHERE a.id=?''', (album_id,))
    if not album:
        raise ValueError('Album unavailable')
    profile = library.quality_profile(album['quality_profile_id'])
    rows = db.q('''SELECT t.id,t.title,t.mbid,t.medium,t.number,f.path,f.quality
                   FROM tracks t JOIN track_files f ON f.id=t.track_file_id AND f.album_id=t.album_id
                   WHERE t.album_id=? ORDER BY t.medium,t.number''', (album_id,))
    tracks = [t for t in rows if profile and any(quality.is_upgrade(profile,t['quality'],q)
              for q in profile['items']) and os.path.isfile(t['path'])]
    return album, profile, tracks


def plan(body):
    order = sources()
    kind = body.get('kind')
    ids = body.get('ids')
    if kind not in ('artist','album') or not isinstance(ids,list) or not 1 <= len(ids) <= 500 or any(type(i)!=int for i in ids):
        raise ValueError('Choose artists or albums first')
    field = 'artist_id' if kind == 'artist' else 'id'
    rows = db.q('SELECT id FROM albums WHERE '+field+' IN ('+','.join('?' for _ in ids)+') '
                'AND EXISTS (SELECT 1 FROM track_files f WHERE f.album_id=albums.id) ORDER BY title',ids)
    albums = []
    for row in rows:
        album, _, tracks = eligible(row['id'])
        if tracks:
            albums.append(dict(id=album['id'],title=album['title'],artist=album['name'],
                               tracks=[dict(id=t['id'],title=t['title'],quality=quality.title(t['quality'])) for t in tracks]))
    return dict(albums=albums,sources=order)


def remember(album, tracks, source, candidate, qid):
    key = secrets.token_urlsafe(24)
    now = time.monotonic()
    with _lock:
        for k in list(_offers):
            if _offers[k][0] <= now:
                del _offers[k]
        if len(_offers) >= 5000:
            raise ValueError('Review outstanding matches before searching more')
        _offers[key] = (now+3500,album,tracks,source,candidate,qid)
    return dict(key=key,title=candidate['title'],source=source,quality=quality.title(qid),
                provider=candidate.get('username') or candidate.get('indexer',''),
                tracks=[dict(id=t['id'],title=t['title'],quality=quality.title(t['quality'])) for t in tracks])


def find(body):
    source = body.get('source')
    if type(body.get('album_id')) is not int:
        raise ValueError('Invalid album')
    if source not in sources():
        raise ValueError('Source disabled')
    album, profile, tracks = eligible(body.get('album_id'))
    ids = body.get('tracks',[])
    if not isinstance(ids,list) or any(type(i)!=int for i in ids):
        raise ValueError('Invalid track selection')
    tracks = [t for t in tracks if t['id'] in ids]
    if not tracks:
        return {}
    if search.active_download(album['id']):
        raise ValueError('Album already downloading')
    if source == 'soulseek':
        if len(tracks)!=1:
            raise ValueError('Choose one recording')
        for candidate in soulseek.find_sources(tracks[0]['id'])['candidates']:
            qid = candidate.get('quality_id')
            if candidate['suggested'] and quality.is_upgrade(profile,tracks[0]['quality'],qid):
                return remember(album,tracks,source,candidate,qid)
    else:
        result = search.search_album(album['id'],interactive=True,_source=source,_review=True)
        for candidate in result['releases']:
            if not candidate['approved'] or candidate.get('protocol','usenet') != source:
                continue
            qid = candidate['quality']
            better = [t for t in tracks if quality.is_upgrade(profile,t['quality'],qid)]
            if better:
                return remember(album,better,source,candidate,qid)
        if result['errors'] or result['limited']:
            raise ValueError('Indexer search incomplete. Try again later.')
    return {}


def approve(body):
    if not isinstance(body.get('key'),str):
        raise ValueError('Choose a current match')
    with _lock:
        offer = _offers.pop(body.get('key'),None)
    if not offer or offer[0] <= time.monotonic():
        raise ValueError('Match expired. Check again.')
    _, album, original, source, candidate, qid = offer
    current, profile, rows = eligible(album['id'])
    ids = body.get('tracks')
    if not isinstance(ids,list) or not ids or any(type(i)!=int for i in ids):
        raise ValueError('Choose tracks to upgrade')
    selected = [t for t in original if t['id'] in ids]
    if (source not in sources() or current!=album or len(selected)!=len(ids) or
            any(t not in rows or not quality.is_upgrade(profile,t['quality'],qid) for t in selected)):
        raise ValueError('Library or settings changed. Check again.')
    if source == 'soulseek':
        result = soulseek.queue_batch([dict(track_id=ids[0],token=candidate['token'])],allow_upgrade=True)
        if not result['queued']:
            raise ValueError('Track already queued')
    else:
        search.grab(album['id'],candidate,qid=qid,track_ids=ids,upgrade_only=True)
    return {'queued':len(ids)}
