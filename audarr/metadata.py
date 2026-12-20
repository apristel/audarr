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


def _mb(path, params, search=False):
    m = config.get('metadata')
    base = (m['musicbrainz_search_url'] if search else m['musicbrainz_url']).rstrip('/')
    rate = m['search_rate_limit'] if search else m['musicbrainz_rate_limit']
    params = dict(params or {}, fmt='json')
    url = '%s/%s?%s' % (base, path.lstrip('/'), urllib.parse.urlencode(params))
    with _cache_lock:
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
    last = None
    attempts = 3 if search else 4
    for attempt in range(attempts):
        _limiter(base, rate).wait()
        try:
            r = http(url, timeout=12 if search else 30)
            if not isinstance(r, dict):
                raise HttpError('MusicBrainz returned an unreadable response')
            with _cache_lock:
                if len(_cache) > 2000:
                    _cache.clear()
                _cache[url] = (time.time(), r)
            return r
        except HttpError as e:
            last = e
            if e.status in (503, 429, 502, 504) or e.status is None:
                if attempt+1 < attempts:time.sleep(1.5 * (attempt + 1))
                continue
            raise
    if search:
        public = urllib.parse.urlsplit(base).hostname == 'musicbrainz.org'
        source = 'Public MusicBrainz artist search' if public else 'Your configured MusicBrainz artist-search service'
        L.warning('%s unavailable after %d attempts (upstream status %s)', source, attempts, last.status)
        raise HttpError(source + ' is temporarily unavailable. Try search again in a moment.' +
                        (' Your local mirror can still handle album and artist lookups.' if public and config.get('metadata')['musicbrainz_url'] != base else ''), last.status) from None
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
    if str(mbid).startswith('collection-'):
        return []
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
def cover_url(mbid, size=500, release=False):
    kind = 'release' if release else 'release-group'
    return 'https://coverartarchive.org/%s/%s/front-%d' % (kind, mbid, size)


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


def deezer_album_cover(names, title):
    artist_names = {norm(name) for name in names}
    title_key = norm(title)
    for name in list(names)[:3]:
        try:
            r = http('https://api.deezer.com/search/album?q=%s&limit=5' % urllib.parse.quote('%s %s' % (name, title)),
                     timeout=5) or {}
        except HttpError:
            continue
        for album in r.get('data') or []:
            if norm((album.get('artist') or {}).get('name')) not in artist_names:
                continue
            if norm(album.get('title')) == title_key:
                cover = album.get('cover_xl') or album.get('cover_big')
                if cover:
                    return cover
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
