"""Metadata: MusicBrainz (public server or a local mirror) for artists, albums (release groups) and tracklists;
Cover Art Archive for covers; Deezer (no key) for artist photos; Wikipedia for overviews.

The discography resolver is the part Lidarr gets wrong. Rules:
  * one entry per MusicBrainz release GROUP (editions/reissues/remasters are releases inside it, never separate albums)
  * only groups that have at least one release with an allowed status (Official by default -> no bootlegs)
  * filtered by the metadata profile's primary + secondary types ("Studio" = no secondary type)
  * the tracklist comes from the most representative release (official, digital/CD, earliest, common track count)"""
import re
import threading
import time
import urllib.parse

from . import config
from .util import RateLimiter, http, HttpError, log, norm, similarity

L = log('metadata')
_limiters = {}
_lim_lock = threading.Lock()
_cache = {}
_cache_lock = threading.Lock()


def _limiter(kind, rate):
    with _lim_lock:
        k = (kind, rate)
        if k not in _limiters:
            _limiters[k] = RateLimiter(rate)
        return _limiters[k]


# MusicBrainz trouble must never stall Audarr: answers are kept (fresh for 10 min, usable for a day when MusicBrainz is
# down), searches give up quickly, and after repeated failures the server is left alone for a while ("circuit open")
# so a nightly refresh of hundreds of artists doesn't spend hours waiting on timeouts.
FRESH, STALE = 600, 86400
TRIP_AFTER, OPEN_FOR = 3, 120
_breaker = {}            # base url -> {'fails', 'until', 'error', 'since'}


def _br(base):
    return _breaker.setdefault(base, {'fails': 0, 'until': 0.0, 'error': '', 'since': 0.0})


def mb_status():
    """For the health check and the UI: is MusicBrainz answering right now?"""
    m = config.get('metadata')
    out = {'ok': True, 'error': '', 'retry_in': 0, 'since': 0}
    for base in {m['musicbrainz_url'].rstrip('/'), m['musicbrainz_search_url'].rstrip('/')}:
        b = _breaker.get(base)
        if b and (b['until'] > time.time() or b['fails'] >= TRIP_AFTER):
            out.update(ok=False, error=b['error'], retry_in=max(0, int(b['until'] - time.time())), since=b['since'])
    return out


def _mb(path, params, search=False):
    m = config.get('metadata')
    base = (m['musicbrainz_search_url'] if search else m['musicbrainz_url']).rstrip('/')
    rate = m['search_rate_limit'] if search else m['musicbrainz_rate_limit']
    params = dict(params or {}, fmt='json')
    url = '%s/%s?%s' % (base, path.lstrip('/'), urllib.parse.urlencode(params))
    with _cache_lock:
        hit = _cache.get(url)
    if hit and time.time() - hit[0] < FRESH:
        return hit[1]
    stale = hit[1] if hit and time.time() - hit[0] < STALE else None
    br = _br(base)
    if br['until'] > time.time():                                  # circuit open: don't wait on a server that's down
        if stale is not None:
            return stale
        raise HttpError('MusicBrainz is not answering (%s); trying again in %ds' % (br['error'] or 'no response', br['until'] - time.time()), None)
    last = None
    tries, timeout = (3, 8) if search else (4, 30)                 # a person is waiting on a search: quick tries
    for attempt in range(tries):
        _limiter(base, rate).wait()
        try:
            r = http(url, timeout=timeout)
            with _cache_lock:
                if len(_cache) > 4000:                             # drop the oldest half, keep the rest
                    for k in sorted(_cache, key=lambda k: _cache[k][0])[:2000]:
                        _cache.pop(k, None)
                _cache[url] = (time.time(), r)
            if br['fails'] >= TRIP_AFTER:
                L.info('MusicBrainz is answering again')
            br.update(fails=0, until=0.0, error='', since=0.0)
            return r
        except HttpError as e:
            last = e
            if e.status in (503, 429, 502, 504, 500) or e.status is None:
                if attempt + 1 < tries:
                    time.sleep((0.8 if search else 1.5) * (attempt + 1))   # "busy" (503) answers come back fast
                continue
            raise                                                  # 404 etc.: MusicBrainz answered, nothing to retry
    br['fails'] += 1
    br['error'] = str(last)[:160]
    if not br['since']:
        br['since'] = time.time()
    if br['fails'] >= TRIP_AFTER:
        br['until'] = time.time() + OPEN_FOR
        L.warning('MusicBrainz is not answering (%s): pausing lookups for %ds, using saved answers', br['error'], OPEN_FOR)
    if stale is not None:
        return stale
    raise last


# ------------------------------------------------------------------ search
def search_artist(term, limit=15):
    term = (term or '').strip()
    if not term:
        return []
    if term.lower().startswith('mbid:') or (len(term) == 36 and term.count('-') == 4):
        mbid = term.split(':', 1)[-1].strip()
        a = _mb('artist/%s' % mbid, {})
        return [_artist_summary(a, 100)]
    r = _mb('artist', {'query': term, 'limit': limit}, search=True) or {}
    out = [_artist_summary(a, a.get('score', 0)) for a in r.get('artists', [])]
    return out


def _artist_summary(a, score):
    return {'mbid': a.get('id'), 'name': a.get('name'), 'sort_name': a.get('sort-name'),
            'disambiguation': a.get('disambiguation') or '', 'type': a.get('type') or '',
            'country': a.get('country') or (a.get('area') or {}).get('name') or '',
            'score': int(score or 0), 'begin': (a.get('life-span') or {}).get('begin') or ''}


def artist(mbid):
    a = _mb('artist/%s' % mbid, {'inc': 'url-rels+aliases'})
    out = _artist_summary(a, 100)
    out['urls'] = [r.get('url', {}).get('resource') for r in a.get('relations', []) if r.get('url')]
    out['aliases'] = pick_aliases(a)
    return out


def pick_aliases(a):
    """Other names an artist releases under: former stage names first ("Kanye West" for Ye), then current stage-name
    variants and legal names. Search hints (typos), other scripts and one-letter names are left out."""
    name = norm(a.get('name'))
    rows = []
    for x in a.get('aliases') or []:
        t = x.get('type')
        if t not in ('Artist name', 'Legal name'):
            continue
        n = (x.get('name') or '').strip()
        if len(norm(n)) < 3 or not any('a' <= c <= 'z' for c in norm(n)):
            continue
        rows.append(((0 if t == 'Artist name' else 2) + (0 if x.get('ended') else 1), n))
    m = re.search(r'\b(?:formerly|previously|born|aka|a\.k\.a\.)\s+(?:known as\s+)?([^,;()]+)', a.get('disambiguation') or '', re.I)
    if m:
        rows.append((-1, m.group(1).strip()))            # "formerly Kanye West"
    out, seen = [], {name}
    for _r, n in sorted(rows, key=lambda r: r[0]):
        k = norm(n)
        if k and k not in seen:
            seen.add(k); out.append(n)
    return out[:8]


# ------------------------------------------------------------------ discography
def _browse(path, params, key):
    items, offset = [], 0
    while True:
        r = _mb(path, dict(params, limit=100, offset=offset)) or {}
        page = r.get(key, [])
        items.extend(page)
        total = r.get('%s-count' % key.rstrip('s')) or r.get('count') or len(items)
        offset += len(page)
        if not page or offset >= total or offset > 5000:
            break
    return items


def discography(mbid, profile):
    """Release groups for the artist that pass the metadata profile. Returns albums sorted by date."""
    statuses = set() if profile.get('any_status') else {s.lower() for s in profile.get('release_statuses') or ['Official']}
    prims = {p.lower() for p in profile.get('primary_types') or ['Album']}
    secs = {x.lower() for x in profile.get('secondary_types') or ['Studio']}
    groups = {}
    # all release groups (fast, gives types + first-release-date)
    for rg in _browse('release-group', {'artist': mbid, 'inc': 'artist-credits'}, 'release-groups'):
        groups[rg['id']] = {'rg': rg, 'statuses': set()}
    # which groups have a release with an allowed status (bootleg-only groups drop out)
    for rel in _browse('release', {'artist': mbid, 'inc': 'release-groups+artist-credits',
                                   'status': '|'.join(sorted(statuses)) or 'official'}, 'releases'):
        rg = rel.get('release-group') or {}
        if not rg.get('id'):
            continue
        if rg['id'] not in groups:
            groups[rg['id']] = {'rg': rg, 'statuses': set()}
        g = groups[rg['id']]
        g['statuses'].add((rel.get('status') or '').lower())
        if not g['rg'].get('artist-credit') and rel.get('artist-credit'):
            g['rg']['artist-credit'] = rel['artist-credit']        # groups only reachable via a release (band credits)
    out = []
    for gid, g in groups.items():
        rg = g['rg']
        prim = (rg.get('primary-type') or 'Other')
        sec = [x for x in (rg.get('secondary-types') or [])]
        if prim.lower() not in prims:
            continue
        if not sec and 'studio' not in secs:
            continue
        if sec and not all(x.lower() in secs for x in sec):
            continue
        if statuses and not (g['statuses'] & statuses):
            continue
        credit = ''.join((c.get('name') or '') + (c.get('joinphrase') or '') for c in rg.get('artist-credit') or [])
        out.append({'mbid': gid, 'title': rg.get('title'), 'disambiguation': rg.get('disambiguation') or '',
                    'artist_credit': credit,
                    'album_type': prim, 'secondary_types': sec, 'release_date': rg.get('first-release-date') or ''})
    out.sort(key=lambda a: (a['release_date'] or '9999', a['title']))
    return out


VIDEO_MEDIA = ('dvd', 'blu-ray', 'hd-dvd', 'vhs', 'videotape', 'laserdisc', 'vcd', 'svcd', 'umd', 'betamax')


def is_video_medium(m):
    """DVD-Video / Blu-ray discs in a CD+DVD edition hold videos, not songs (DVD-Audio is audio)."""
    f = (m.get('format') or '').lower()
    return any(v in f for v in VIDEO_MEDIA) and 'audio' not in f


def releases(rg_mbid):
    """All releases of a group with media/track counts (for picking the tracklist / letting the user choose)."""
    rels = _browse('release', {'release-group': rg_mbid, 'inc': 'media'}, 'releases')
    out = []
    for r in rels:
        media = r.get('media') or []
        audio = [m for m in media if not is_video_medium(m)] or media
        out.append({'mbid': r['id'], 'title': r.get('title'), 'status': r.get('status') or '',
                    'date': r.get('date') or '', 'country': r.get('country') or '',
                    'format': ', '.join(sorted({m.get('format') or '?' for m in media})),
                    # songs only: the DVD of a CD+DVD edition would make "the most common track count" a video count
                    'tracks': sum(m.get('track-count') or 0 for m in audio), 'media': len(audio),
                    'disambiguation': r.get('disambiguation') or ''})
    return out


def pick_release(rels):
    """Most representative release: official, then the most common track count, then digital/CD, then earliest."""
    if not rels:
        return None
    official = [r for r in rels if r['status'].lower() == 'official'] or rels
    counts = {}
    for r in official:
        counts[r['tracks']] = counts.get(r['tracks'], 0) + 1
    common = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    pool = [r for r in official if r['tracks'] == common] or official

    def key(r):
        fmt = r['format'].lower()
        pref = 0 if 'digital' in fmt else (1 if 'cd' in fmt else 2)
        ctry = 0 if r['country'] in ('XW', 'US', 'GB', 'XE') else 1
        return (pref, ctry, r['date'] or '9999', r['disambiguation'] != '')
    return sorted(pool, key=key)[0]


def tracklist(release_mbid):
    r = _mb('release/%s' % release_mbid, {'inc': 'recordings'}) or {}
    out = []
    media = r.get('media') or []
    keep = [m for m in media if not is_video_medium(m)] or media      # skip the DVD of a CD+DVD edition
    for mi, m in enumerate(media, 1):
        if m not in keep:
            continue
        for t in m.get('tracks') or []:
            try:
                num = int(t.get('position') or t.get('number') or 0)
            except ValueError:
                num = 0
            out.append({'mbid': (t.get('recording') or {}).get('id'), 'medium': m.get('position') or mi,
                        'number': num, 'title': t.get('title') or (t.get('recording') or {}).get('title') or '',
                        'duration': int((t.get('length') or 0) / 1000) or None})
    return out


# ------------------------------------------------------------------ images + overview
def cover_url(rg_mbid, size=500):
    return 'https://coverartarchive.org/release-group/%s/front-%d' % (rg_mbid, size)


# ------------------------------------------------------------------ Deezer: fast suggestions + fallback while MusicBrainz is down
# Deezer is only a helper: it is fast and keyless, but its catalogue is streaming-only, full of duplicate editions, and its
# artists are matched by NAME (no shared IDs). So it never decides what goes into the library: MusicBrainz does.
_DZ = 'https://api.deezer.com/'
_dz_cache = {}


def deezer_enabled():
    return config.get('metadata').get('use_deezer_fallback', True)


def _dz(path, ttl=3600):
    url = _DZ + path
    with _cache_lock:
        hit = _dz_cache.get(url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    _limiter('deezer', 8).wait()                                   # Deezer allows 50 requests / 5 s; stay well under
    r = http(url, timeout=6)
    if not isinstance(r, dict) or r.get('error'):
        raise HttpError('Deezer: %s' % ((r or {}).get('error', {}).get('message') if isinstance(r, dict) else 'bad answer'), None)
    with _cache_lock:
        if len(_dz_cache) > 1000:
            _dz_cache.clear()
        _dz_cache[url] = (time.time(), r)
    return r


def deezer_artists(term, limit=8):
    """Quick artist matches by name (no MusicBrainz ids). Never raises: [] when Deezer is off or not answering."""
    term = (term or '').strip()
    if len(term) < 2 or not deezer_enabled():
        return []
    try:
        r = _dz('search/artist?q=%s&limit=%d' % (urllib.parse.quote(term[:100]), max(1, min(int(limit), 15))))
    except Exception as e:
        L.debug('deezer search failed: %s', e)
        return []
    out = []
    for a in r.get('data') or []:
        pic = a.get('picture_medium') or ''
        out.append({'name': a.get('name') or '', 'deezer_id': a.get('id'), 'fans': a.get('nb_fan') or 0, 'albums': a.get('nb_album') or 0,
                    'picture': pic if pic.startswith('https://') and 'artist//' not in pic else ''})
    return [a for a in out if a['name']]


def deezer_new_albums(name, known_titles, newest_date):
    """Albums Deezer has for this artist that are newer than anything we know and not already in our list. Only
    trusted when the Deezer artist is clearly the same one: exact name AND at least two of our album titles appear in
    its catalogue (names alone are ambiguous: "Ye" found someone else). Never raises."""
    if not deezer_enabled() or not name or len(known_titles) < 2:
        return []
    try:
        cands = [a for a in _dz('search/artist?q=%s&limit=10' % urllib.parse.quote(name)).get('data') or [] if norm(a.get('name')) == norm(name)]
        known = {norm(t) for t in known_titles if norm(t)}
        for a in sorted(cands, key=lambda x: -(x.get('nb_fan') or 0))[:3]:
            albums = _dz('artist/%d/albums?limit=300' % int(a['id']), ttl=6 * 3600).get('data') or []
            titles = {norm(re.sub(r'\s*[\(\[].*?[\)\]]', '', x.get('title') or '')) for x in albums}
            if len(known & titles) < 2:
                continue                                           # not provably the same artist
            new, seen = [], set()
            for x in albums:
                t = re.sub(r'\s*[\(\[].*?[\)\]]', '', x.get('title') or '').strip()
                d = (x.get('release_date') or '')[:10]
                if x.get('record_type') not in ('album', 'ep') or not t or not d or d <= (newest_date or '9999') or norm(t) in known or norm(t) in seen:
                    continue
                seen.add(norm(t))
                new.append({'title': t, 'release_date': d, 'type': x.get('record_type')})
            return sorted(new, key=lambda x: x['release_date'])
    except Exception as e:
        L.debug('deezer new-album check failed for %s: %s', name, e)
    return []


def deezer_artist_image(name):
    if not config.get('metadata')['use_deezer_images']:
        return None
    try:
        r = http('https://api.deezer.com/search/artist?q=%s&limit=5' % urllib.parse.quote(name), timeout=10) or {}
        best = None
        for a in r.get('data') or []:
            if norm(a.get('name')) == norm(name):
                best = a; break
            if best is None and similarity(a.get('name'), name) >= 0.8:
                best = a
        if best and 'artist/images//' not in (best.get('picture_xl') or ''):
            return best.get('picture_xl') or best.get('picture_big')
    except HttpError:
        pass
    return None


def deezer_album_cover(artist_name, title):
    try:
        r = http('https://api.deezer.com/search/album?q=%s&limit=5' % urllib.parse.quote('%s %s' % (artist_name, title)),
                 timeout=10) or {}
        for a in r.get('data') or []:
            if similarity((a.get('artist') or {}).get('name'), artist_name) >= 0.6 and similarity(a.get('title'), title) >= 0.6:
                return a.get('cover_xl') or a.get('cover_big')
    except HttpError:
        pass
    return None


def wikipedia_overview(urls):
    if not config.get('metadata')['use_wikipedia_overview']:
        return None
    title = None
    for u in urls or []:
        if u and 'en.wikipedia.org/wiki/' in u:
            title = u.rsplit('/wiki/', 1)[1]
    if not title:
        for u in urls or []:
            if u and 'wikidata.org/wiki/' in u:
                qid = u.rstrip('/').rsplit('/', 1)[1]
                try:
                    wd = http('https://www.wikidata.org/wiki/Special:EntityData/%s.json' % qid, timeout=15) or {}
                    ent = (wd.get('entities') or {}).get(qid) or {}
                    title = ((ent.get('sitelinks') or {}).get('enwiki') or {}).get('title')
                except HttpError:
                    pass
    if not title:
        return None
    try:
        s = http('https://en.wikipedia.org/api/rest_v1/page/summary/%s' % urllib.parse.quote(title.replace(' ', '_')),
                 timeout=15) or {}
        return s.get('extract')
    except HttpError:
        return None


def normalize_mirror_url(url):
    """'192.168.1.10:5000' / 'http://host:5000/' / '.../ws/2' -> 'http://host:5000/ws/2'."""
    u = (url or '').strip().rstrip('/')
    if not u:
        raise ValueError('enter the mirror address, e.g. http://192.168.1.10:5000')
    if '://' not in u:
        u = 'http://' + u
    if not u.endswith('/ws/2'):
        u += '/ws/2'
    return u


def check_mirror(url):
    """Is this a working MusicBrainz web service? Used by Settings > Metadata before switching to it."""
    u = normalize_mirror_url(url)
    t0 = time.time()
    try:
        a = http('%s/artist/b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d?fmt=json' % u, timeout=15)        # The Beatles
    except HttpError as e:
        if e.status == 404:
            raise ValueError('%s answered, but not like MusicBrainz (is the port right? the web service is usually :5000)' % u)
        if e.status in (502, 503):
            raise ValueError('the mirror is up but not ready (still importing the database, or the web service is starting)')
        raise ValueError('cannot reach %s — %s' % (u, e))
    if not isinstance(a, dict) or a.get('name') != 'The Beatles':
        raise ValueError('%s did not return MusicBrainz data' % u)
    ms = int((time.time() - t0) * 1000)
    search_ok = False
    try:
        s = http('%s/artist?query=radiohead&limit=1&fmt=json' % u, timeout=15)
        search_ok = bool(isinstance(s, dict) and s.get('artists'))
    except HttpError:
        pass
    return {'ok': True, 'url': u, 'ms': ms, 'search': search_ok,
            'public': 'musicbrainz.org' in u}


def test():
    """Settings > Metadata 'Test' button."""
    t0 = time.time()
    a = artist('b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d')      # The Beatles
    t1 = time.time()
    s = search_artist('radiohead', limit=1)
    return {'ok': True, 'lookup_ms': int((t1 - t0) * 1000), 'search_ms': int((time.time() - t1) * 1000),
            'lookup_name': a.get('name'), 'search_hit': (s[0]['name'] if s else None)}
