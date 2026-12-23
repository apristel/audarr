"""Artists, albums, tracks and track files: add, refresh from metadata, monitor, scan disk, statistics."""
import os
import re
import shutil
import threading

from . import config, db, metadata, naming, quality, tags
from .util import core_title, credit_names, fix_mojibake, inside, log, norm, same_path, similarity, title_match, tokens, year_of

L = log('library')
_refresh_lock = threading.Lock()
_scan_lock = threading.RLock()


# ------------------------------------------------------------------ profiles / roots
def quality_profile(pid):
    p = db.q1('SELECT * FROM quality_profiles WHERE id=?', (pid,))
    if p:
        p['items'] = db.jload(p['items'], [])
    return p


def metadata_profile(pid):
    p = db.q1('SELECT * FROM metadata_profiles WHERE id=?', (pid,))
    if p:
        for k in ('primary_types', 'secondary_types', 'release_statuses'):
            p[k] = db.jload(p[k], [])
    return p


def root_folder(rid):
    return db.q1('SELECT * FROM root_folders WHERE id=?', (rid,))


# ------------------------------------------------------------------ artists
def add_artist(mbid, root_folder_id, quality_profile_id, metadata_profile_id, monitor='all', search=True,
               monitor_new='all', tags_=None, name_hint=None, refresh=True):
    """monitor: all | future | missing | existing | first | latest | none"""
    if config.library_only():
        monitor, monitor_new, search = 'none', 'none', False
    if db.q1('SELECT id FROM artists WHERE mbid=?', (mbid,)):
        raise ValueError('artist is already in the library')
    rf = root_folder(root_folder_id)
    if not rf:
        raise ValueError('root folder not found')
    if not quality_profile(quality_profile_id) or not metadata_profile(metadata_profile_id):
        raise ValueError('profile not found')
    a = metadata.artist(mbid)
    row = {'mbid': mbid, 'name': a['name'], 'sort_name': a.get('sort_name'), 'disambiguation': a.get('disambiguation'),
           'artist_type': a.get('type'), 'country': a.get('country'), 'root_folder_id': rf['id'],
           'quality_profile_id': quality_profile_id, 'metadata_profile_id': metadata_profile_id,
           'monitored': 0 if monitor == 'none' else 1, 'monitor_new': monitor_new, 'tags': db.json_dumps(tags_ or []),
           'added': db.now(), 'status': 'refreshing', 'aliases': db.json_dumps(a.get('aliases') or [])}
    media = config.get('media')
    existing = find_existing_artist_folder(rf['path'], a['name'], a.get('aliases'))
    row['path'] = existing or os.path.join(rf['path'], naming.artist_folder(media, row))
    aid = db.insert('artists', row)
    refresh_command_id = None
    if refresh:
        from . import jobs
        refresh_command_id = jobs.enqueue('RefreshArtist', {'artist_id': aid, 'initial_monitor': monitor, 'search': bool(search)},
                                          trigger='add')
    result = get_artist(aid)
    if refresh_command_id is not None:
        result['refresh_command_id'] = refresh_command_id
    return result


def find_existing_artist_folder(root, name, aliases=()):
    """Reuse an existing folder for the artist (case/accents/punctuation-insensitive) instead of making a twin, also one
    under a former name ("Kanye West" for Ye) so a renamed artist's library stays in one place."""
    try:
        dirs = [f for f in os.listdir(root) if os.path.isdir(os.path.join(root, f))]
    except OSError:
        return None
    for want in [name] + list(aliases or []):
        w = norm(want)
        for f in dirs:
            if w and norm(f) == w:
                return os.path.join(root, f)
    return None


VA_NAMES = ('various artists', 'various', 'va')


def artist_names(a, credit=None):
    """Every name the artist goes by: current name, MusicBrainz aliases, names added by hand, and (for one album) the
    name it was credited to when it came out. Used to search and to recognise releases ("Kanye West - Graduation" is Ye)."""
    names = [a.get('name') or '']
    for k in ('extra_names', 'aliases'):
        try:
            names += [n for n in (db.jload(a.get(k), []) if isinstance(a.get(k), str) else (a.get(k) or [])) if isinstance(n, str)]
        except Exception:
            pass
    if credit and norm(credit) not in VA_NAMES:
        names.extend(credit_names(credit))
    out, seen = [], set()
    for n in names:
        k = norm(n)
        if k and k not in seen:
            seen.add(k); out.append(n.strip())
    return out


def refresh_artist(aid, initial_monitor=None):
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if not a:
        return
    if a.get('artist_type') == 'Collection' and a['mbid'].startswith('collection-'):
        db.update('artists', aid, {'last_refreshed': db.now(), 'status': 'ok'})
        return 0
    with _refresh_lock:
        info = metadata.artist(a['mbid'])
        prof = metadata_profile(a['metadata_profile_id']) or metadata_profile(1)
        # This special-purpose artist has a huge shared catalogue. Only albums
        # explicitly added by the user belong in this library.
        disc = [] if a['mbid'] == '89ad4ac3-39f7-470e-963a-56509c546377' else metadata.discography(a['mbid'], prof)
        upd = {'name': info['name'], 'sort_name': info.get('sort_name'), 'disambiguation': info.get('disambiguation'),
               'artist_type': info.get('type'), 'country': info.get('country'), 'last_refreshed': db.now(),
               'status': 'ok', 'aliases': db.json_dumps(info.get('aliases') or [])}
        if not a.get('overview'):
            try:
                upd['overview'] = metadata.wikipedia_overview(info.get('urls'))
            except Exception:
                pass
        if not a.get('image_url'):
            upd['image_url'] = metadata.deezer_artist_image(info['name'])
        db.update('artists', aid, upd)
        have = {r['mbid']: r for r in db.q('SELECT * FROM albums WHERE artist_id=?', (aid,))}
        wanted_ids = {d['mbid'] for d in disc}
        new_count = 0
        for d in disc:
            row = {'title': d['title'], 'disambiguation': d['disambiguation'], 'album_type': d['album_type'],
                   'secondary_types': db.json_dumps(d['secondary_types']), 'release_date': d['release_date'],
                   'artist_credit': d.get('artist_credit') or ''}
            if d['mbid'] in have:
                db.update('albums', have[d['mbid']]['id'], row)
            else:
                mon = _initial_album_monitor(initial_monitor, a, d, disc)
                row.update({'artist_id': aid, 'mbid': d['mbid'], 'monitored': mon, 'added': db.now(),
                            'cover_url': metadata.cover_url(d['mbid'])})
                db.insert('albums', row)
                new_count += 1
        # albums no longer in the (profile-filtered) discography: drop them unless they have files
        for mbid, r in have.items():
            if mbid not in wanted_ids:
                if r.get('pinned'):
                    continue                                   # kept on purpose (picked by hand / from Lidarr)
                if db.q1('SELECT id FROM track_files WHERE album_id=? LIMIT 1', (r['id'],)):
                    continue
                if db.q1("SELECT id FROM rip_jobs WHERE album_id=? AND state IN ('queued','ripping','finalizing')", (r['id'],)):
                    continue                                   # a CD of it is being ripped right now
                db.x('DELETE FROM albums WHERE id=?', (r['id'],))
        # tracklists for albums that don't have one yet
        for al in db.q('SELECT * FROM albums WHERE artist_id=? AND (release_mbid IS NULL OR track_count=0)', (aid,)):
            try:
                load_tracks(al)
            except Exception as e:
                L.warning('tracklist for %s - %s failed: %s', a['name'], al['title'], e)
        scan_artist(aid)
        L.info('Refreshed %s: %d albums (%d new)', info['name'], len(disc), new_count)
        return new_count


def _initial_album_monitor(mode, artist, album, disc):
    if mode is None:                                   # later refresh: new release -> per artist "monitor new"
        if not artist['monitored']:
            return 0
        return 1 if artist.get('monitor_new', 'all') == 'all' else 0
    if mode in ('all', 'missing', 'existing'):
        return 1
    if mode == 'none':
        return 0
    y = year_of(album.get('release_date'))
    if mode == 'future':
        import datetime
        return 1 if (album.get('release_date') or '') >= datetime.date.today().isoformat() else 0
    dated = [d for d in disc if d.get('release_date')]
    if mode == 'latest' and dated:
        return 1 if album['mbid'] == max(dated, key=lambda d: d['release_date'])['mbid'] else 0
    if mode == 'first' and dated:
        return 1 if album['mbid'] == min(dated, key=lambda d: d['release_date'])['mbid'] else 0
    return 1 if y else 0


def load_tracks(album, release_mbid=None):
    if release_mbid:
        if db.q1("SELECT id FROM downloads WHERE album_id=? AND status IN ('queued','downloading','completed','importing')", (album['id'],)) or db.q1("SELECT id FROM buddy_transfers WHERE album_id=? AND status IN ('queued','downloading','waiting','importing')", (album['id'],)):
            raise ValueError('Wait for active album transfers to finish before changing its tracklist')
    rels = metadata.releases(album['mbid'])
    rel = next((r for r in rels if r['mbid'] == release_mbid), None) if release_mbid else metadata.pick_release(rels)
    if not rel:
        if release_mbid: raise ValueError('This edition does not belong to this album')
        return
    tl = metadata.tracklist(rel['mbid'])
    with db.tx() as c:
        # keep file links when switching release: re-match afterwards via scan
        c.execute('DELETE FROM tracks WHERE album_id=?', (album['id'],))
        c.executemany('INSERT INTO tracks(album_id,mbid,medium,number,title,duration) VALUES(?,?,?,?,?,?)',
                      [(album['id'], t['mbid'], t['medium'], t['number'], t['title'], t['duration']) for t in tl])
        c.execute('UPDATE albums SET release_mbid=?, track_count=?, releases=? WHERE id=?',
                  (rel['mbid'], len(tl), db.json_dumps(rels[:60]), album['id']))
    link_tracks(album['id'])


def get_artist(aid):
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if a:
        a['tags'] = db.jload(a['tags'], [])
        a['statistics'] = artist_stats(aid)
    return a


def artist_stats(aid):
    r = db.q1('''SELECT COUNT(*) albums, SUM(monitored) monitored,
                 (SELECT COUNT(*) FROM track_files WHERE artist_id=?) files,
                 (SELECT COALESCE(SUM(size),0) FROM track_files WHERE artist_id=?) size,
                 (SELECT COUNT(*) FROM tracks t JOIN albums al ON al.id=t.album_id WHERE al.artist_id=? AND al.monitored=1) tracks,
                 (SELECT COUNT(*) FROM tracks t JOIN albums al ON al.id=t.album_id
                    WHERE al.artist_id=? AND al.monitored=1 AND t.track_file_id IS NOT NULL) have
                 FROM albums WHERE artist_id=?''', (aid, aid, aid, aid, aid)) or {}
    return {'albums': r.get('albums') or 0, 'monitored_albums': r.get('monitored') or 0, 'track_files': r.get('files') or 0,
            'size': r.get('size') or 0, 'tracks': r.get('tracks') or 0, 'tracks_have': r.get('have') or 0}


def album_status(al, files=None, profile=None):
    """downloaded | partial | missing | unmonitored | upcoming (+ cutoff info)"""
    import datetime
    have = al.get('tracks_have') or 0
    total = al.get('track_count') or 0
    nfiles = al.get('file_count') or 0
    if nfiles >= 3 and total and have < 0.5 * min(nfiles, total) and not al.get('accept_files'):
        st = 'mismatch'                      # files are there but don't match the tracklist: probably the wrong album
    elif nfiles and (not total or have >= total or nfiles >= total):
        st = 'downloaded'
    elif nfiles:
        st = 'partial'
    elif (al.get('release_date') or '9999') > datetime.date.today().isoformat():
        st = 'upcoming'
    elif not al.get('monitored'):
        st = 'unmonitored'
    else:
        st = 'missing'
    return st


ALBUM_SQL = '''SELECT al.*, ar.name artist_name, ar.quality_profile_id,
    (SELECT COUNT(*) FROM track_files f WHERE f.album_id=al.id) file_count,
    (SELECT COALESCE(SUM(size),0) FROM track_files f WHERE f.album_id=al.id) size_on_disk,
    (SELECT COUNT(*) FROM tracks t WHERE t.album_id=al.id AND t.track_file_id IS NOT NULL) tracks_have,
    COALESCE((SELECT f.quality FROM tracks t JOIN track_files f ON f.id=t.track_file_id WHERE t.album_id=al.id
               GROUP BY f.quality ORDER BY COUNT(*) DESC LIMIT 1),
             (SELECT f.quality FROM track_files f WHERE f.album_id=al.id GROUP BY f.quality ORDER BY COUNT(*) DESC LIMIT 1)) quality,
    (SELECT COUNT(*) FROM track_files f WHERE f.album_id=al.id AND f.id NOT IN
       (SELECT track_file_id FROM tracks t WHERE t.album_id=al.id AND t.track_file_id IS NOT NULL)) extra_count,
    (SELECT d.status FROM downloads d WHERE d.album_id=al.id AND d.status IN ('queued','downloading','completed','importing','blocked')
       ORDER BY d.id DESC LIMIT 1) download_status
    FROM albums al JOIN artists ar ON ar.id=al.artist_id'''


def decorate_album(al, profiles=None):
    al['secondary_types'] = db.jload(al.get('secondary_types'), [])
    al['releases'] = None
    al['status'] = album_status(al)
    prof = (profiles or {}).get(al.get('quality_profile_id')) if profiles is not None else quality_profile(al.get('quality_profile_id'))
    q = al.get('quality')
    al['quality_title'] = quality.title(q) if q else None
    al['cutoff_met'] = bool(q and prof and quality.cutoff_met(prof, q))
    return al


def albums_for(aid):
    profs = {p['id']: dict(p, items=db.jload(p['items'], [])) for p in db.q('SELECT * FROM quality_profiles')}
    rows = db.q(ALBUM_SQL + ' WHERE al.artist_id=? ORDER BY al.release_date DESC, al.title', (aid,))
    return [decorate_album(r, profs) for r in rows]


def get_album(alid, with_tracks=True):
    al = db.q1(ALBUM_SQL + ' WHERE al.id=?', (alid,))
    if not al:
        return None
    rels = db.jload(al.get('releases'), [])
    decorate_album(al)
    al['releases'] = rels
    if with_tracks:
        al['tracks'] = db.q('''SELECT t.*, f.path file_path, f.size file_size, f.quality file_quality, f.bits, f.bitrate
                               FROM tracks t LEFT JOIN track_files f ON f.id=t.track_file_id
                               WHERE t.album_id=? ORDER BY t.medium, t.number''', (alid,))
        for t in al['tracks']:
            t['file_quality_title'] = quality.title(t['file_quality']) if t.get('file_quality') else None
            t['file_missing'] = bool(t.get('file_path') and not os.path.isfile(t['file_path']))
        linked = {t['track_file_id'] for t in al['tracks'] if t.get('track_file_id')}
        al['extra_files'] = [f for f in db.q('SELECT * FROM track_files WHERE album_id=? ORDER BY path', (alid,))
                             if f['id'] not in linked]
        al['folder'] = album_folder_on_disk(alid)
        art = db.q1('SELECT * FROM artists WHERE id=?', (al['artist_id'],))
        al['expected_folder'] = album_target_folder(art, al)
    return al


def album_target_folder(artist, album):
    """Where an album's files belong. When two of the artist's releases would get the same folder name (the "Butterfly"
    single and album, both 1997), the non-album one gets its type added: "Butterfly (1997) [Single]"."""
    source = album.get('source_path')
    if source and _managed_album_source(source):
        return source
    media = config.get('media')
    name = naming.album_folder(media, artist, album)
    if (album.get('album_type') or 'Album') != 'Album':
        for o in db.q('SELECT * FROM albums WHERE artist_id=? AND id<>?', (artist['id'], album['id'])):
            if naming.album_folder(media, artist, o) == name:
                name = naming.clean_component('%s [%s]' % (name, album['album_type']), media['colon_replacement'])
                break
    return os.path.join(artist['path'], name)


def album_folder_on_disk(alid):
    r = db.q('SELECT path FROM track_files WHERE album_id=?', (alid,))
    dirs = {}
    for f in r:
        d = os.path.dirname(f['path'])
        if re.match(r'(?i)^(cd|disc|disk)\s*\d+$', os.path.basename(d)):
            d = os.path.dirname(d)
        dirs[d] = dirs.get(d, 0) + 1
    return max(dirs.items(), key=lambda kv: kv[1])[0] if dirs else None



def _album_folder_removable(folder, artist_id):
    """Only a folder strictly inside the artist's folder may be deleted as "the album folder" — never the artist folder
    itself, a root folder, or anything outside the library."""
    ar = db.q1('SELECT path FROM artists WHERE id=?', (artist_id,))
    if not ar or not ar['path']:
        return False
    if same_path(folder, ar['path']) or not inside(folder, ar['path']):
        return False
    return not any(same_path(folder, r['path']) or inside(r['path'], folder) for r in db.q('SELECT path FROM root_folders'))


# ------------------------------------------------------------------ disk scan
def _audio_files(folder):
    exts = tuple(config.get('media')['allowed_extensions'])
    out = []
    for root, _dirs, files in os.walk(folder):
        for fn in files:
            if fn.lower().endswith(exts) and not fn.startswith('._'):
                out.append(os.path.join(root, fn))
    return sorted(out)


def file_quality(path, info=None):
    info = info or tags.read(path)
    ext = os.path.splitext(path)[1].lower()
    return quality.from_file(ext, info.get('bits'), info.get('bitrate'), info.get('vbr'), info.get('codec')), info


def match_album_folder(folder_name, albums, artist_name):
    """Which of the artist's albums does a folder hold? Handles 'Album (Year)', 'Artist - Album (Year)', '[FLAC]'..."""
    n = re.sub(r'\s*[\[(](\d{4}|flac|mp3|320|v0|24bit|web|cd|deluxe edition|remaster(ed)?)[\])]', '', folder_name, flags=re.I)
    if norm(n).startswith(norm(artist_name)) and ' - ' in n:
        n = n.split(' - ', 1)[1]
    n = re.sub(r'^\d{4}\s*-\s*', '', n)                      # "1995 - Album"
    mk = re.search(r'(?i)\b(ep|single|cds|maxi[- ]single)\b\s*[\])]?\s*$', n)
    # A type suffix may be part of the actual release title (Infinite vs Infinite EP).
    literal = norm(n) if mk else None
    marker = ('EP' if mk.group(1).lower() == 'ep' else 'Single') if mk else None
    n = re.sub(r'(?i)\s*[\[(-]?\s*\b(ep|single|cds|maxi[- ]single)\b\s*[\])]?\s*$', '', n).strip() or n   # "Honey EP"
    y = re.search(r'\((\d{4})\)', folder_name)
    stripped = core_title(n).strip()
    if stripped and stripped != n:
        alt = match_album_folder(stripped, albums, artist_name) if '(' not in stripped else None
    else:
        alt = None
    best, bs = None, 0.0
    for al in albums:
        if literal and norm(al['title']) == literal:
            sc = 1.15
        elif norm(al['title']) == norm(n):
            sc = 1.0
        else:
            sc = similarity(al['title'], n)
            a_, b_ = norm(al['title']), norm(n)
            if a_ and b_ and (a_ in b_ or b_ in a_):
                short, long_ = sorted((len(a_), len(b_)))
                # "Abbey Road (Remastered)" ~ "Abbey Road", but NOT "Coltrane" ~ "Coltrane Plays the Blues"
                if short >= 4 and short / float(long_) >= 0.6:
                    sc = max(sc, 0.85)
        if y and (al.get('release_date') or '')[:4] == y.group(1):
            sc += 0.05
        typ = al.get('album_type') or 'Album'
        if marker:
            sc += 0.03 if typ == marker else -0.03       # "Butterfly (1997) [Single]" is the single
        elif typ == 'Album':
            sc += 0.01                                    # plain "Butterfly (1997)" is the album
        if sc > bs:
            best, bs = al, sc
    if bs < 0.8 and alt is not None:
        return alt                                    # "Album (World Tour Edition)" -> "Album"
    return best if bs >= 0.8 else None


ALL_TYPES = {'primary_types': ['Album', 'EP', 'Single', 'Broadcast', 'Other'],
             'secondary_types': ['Studio', 'Compilation', 'Soundtrack', 'Spokenword', 'Interview', 'Audiobook', 'Audio drama',
                                 'Live', 'Remix', 'DJ-mix', 'Mixtape/Street', 'Demo', 'Field recording'],
             'any_status': True}


def available_artist_albums(aid):
    artist = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if not artist:
        raise ValueError('Artist not found')
    existing = {r['mbid']: r['id'] for r in db.q('SELECT id,mbid FROM albums WHERE artist_id=?', (aid,))}
    return [{**album, 'library_id': existing.get(album['mbid'])}
            for album in metadata.discography(artist['mbid'], ALL_TYPES)]


def add_artist_album(aid, mbid):
    """Keep one artist release group regardless of the metadata profile."""
    with _refresh_lock:
        options = available_artist_albums(aid)
        album = next((item for item in options if item['mbid'] == mbid), None)
        if not album:
            raise ValueError('Album was not found in this artist’s discography')
        existing = db.q1('SELECT * FROM albums WHERE artist_id=? AND mbid=?', (aid, mbid))
        if existing:
            db.update('albums', existing['id'], {'pinned': 1})
            return existing['id']
        row = {'artist_id': aid, 'mbid': mbid, 'title': album['title'],
               'disambiguation': album.get('disambiguation') or '', 'album_type': album['album_type'],
               'secondary_types': db.json_dumps(album['secondary_types']), 'release_date': album['release_date'],
               'artist_credit': album.get('artist_credit') or '', 'monitored': 0, 'pinned': 1,
               'added': db.now(), 'cover_url': metadata.cover_url(mbid)}
        album_id = db.insert('albums', row)
        try:
            load_tracks(db.q1('SELECT * FROM albums WHERE id=?', (album_id,)))
        except Exception as exc:
            L.warning('Tracklist for selected album %s could not be loaded: %s', album['title'], exc)
        return album_id


def _folder_options(name, cands, artist_name, limit=6):
    """Every release group the folder name fits (best first) — several when titles repeat (single vs compilation)."""
    out, pool = [], list(cands)
    while pool and len(out) < limit:
        m = match_album_folder(name, pool, artist_name)
        if not m:
            break
        out.append(m)
        pool = [c for c in pool if c['mbid'] != m['mbid']]
    return out


def _best_by_tracklist(options, files):
    """Pick the release group whose tracklist matches the folder's files best."""
    titles = [(tags.read(f).get('title') or os.path.basename(f)) for f in files[:60]]
    best, bs = options[0], -1.0
    for o in options:
        try:
            rel = metadata.pick_release(metadata.releases(o['mbid']))
            tl = metadata.tracklist(rel['mbid']) if rel else []
        except Exception:
            continue
        if not tl:
            continue
        hits = sum(1 for t in titles if any(title_match(t, x['title']) >= 0.6 for x in tl))
        score = hits / float(max(len(titles), len(tl)))          # penalise both missing and surplus tracks
        if score > bs:
            best, bs = o, score
    return best


def adopt_owned(a, dirs):
    """Folders that match no album in the metadata profile are often albums outside it (EPs, singles, live,
    compilations). If the artist's FULL discography has the album, add it as an owned (unmonitored) album."""
    try:
        full = metadata.discography(a['mbid'], ALL_TYPES)
    except Exception as e:
        L.warning('full discography for %s failed: %s', a['name'], e)
        return 0
    have = {r['mbid'] for r in db.q('SELECT mbid FROM albums WHERE artist_id=?', (a['id'],))}
    cands = [d for d in full if d['mbid'] not in have]
    added = 0
    for d in sorted(dirs):
        name = os.path.basename(d)
        files = _audio_files(d)
        # same title as a single AND a compilation ("Without You")? a folder with a few files is the single/EP
        small = len(files) <= 6 or re.search(r'(?i)\b(ep|single)\b', name)
        pref = [c for c in cands if (c['album_type'] in ('Single', 'EP')) == bool(small)]
        options = _folder_options(name, pref, a['name']) or _folder_options(name, cands, a['name'])
        if not options:
            info = tags.read(files[0]) if files else {}
            if info.get('album'):
                options = _folder_options(info['album'], pref, a['name']) or _folder_options(info['album'], cands, a['name'])
        if not options:
            continue
        m = options[0] if len(options) == 1 else _best_by_tracklist(options, files)
        cands = [c for c in cands if c['mbid'] != m['mbid']]
        alid = db.insert('albums', {'artist_id': a['id'], 'mbid': m['mbid'], 'title': m['title'],
                                    'disambiguation': m['disambiguation'], 'album_type': m['album_type'],
                                    'secondary_types': db.json_dumps(m['secondary_types']),
                                    'release_date': m['release_date'], 'artist_credit': m.get('artist_credit') or '',
                                    'monitored': 0, 'added': db.now(), 'cover_url': metadata.cover_url(m['mbid'])})
        try:
            load_tracks(db.q1('SELECT * FROM albums WHERE id=?', (alid,)))
        except Exception as e:
            L.warning('tracklist for %s failed: %s', m['title'], e)
        added += 1
        L.info('Adopted owned %s "%s" (%s) for %s from folder %s', m['album_type'], m['title'],
               ', '.join(m['secondary_types']) or 'studio', a['name'], name)
    return added


def _managed_album_source(path):
    return any(inside(os.path.realpath(path), os.path.realpath(r['path']))
               and not same_path(os.path.realpath(path), os.path.realpath(r['path']))
               for r in db.q('SELECT path FROM root_folders'))


def scan_artist(aid, adopt=True):
    """Register an artist's files without overlapping another library scan."""
    with _scan_lock:
        return _scan_artist(aid, adopt)


def _scan_artist(aid, adopt=True):
    """Register every audio file under the artist folder, attach it to an album, and link tracks."""
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if not a:
        return {'files': 0}
    albums = db.q('SELECT * FROM albums WHERE artist_id=?', (aid,))
    explicit = [(al['source_path'], al) for al in albums if al.get('source_path')
                and _managed_album_source(al['source_path']) and os.path.isdir(al['source_path'])]
    if not os.path.isdir(a['path']) and not explicit:
        db.x('DELETE FROM track_files WHERE artist_id=? AND path LIKE ?', (aid, (a or {}).get('path', '') + '%'))
        return {'files': 0}
    by_id = {al['id']: al for al in albums}
    known = {f['path']: f for f in db.q('SELECT * FROM track_files WHERE artist_id=?', (aid,))}
    seen = set()
    unmatched_dirs = set()
    folders = explicit + [(os.path.join(a['path'], entry), None) for entry in
                          (sorted(os.listdir(a['path'])) if os.path.isdir(a['path']) else [])
                          if not any(same_path(os.path.join(a['path'], entry), p) for p, _ in explicit)]
    for full, chosen in folders:
        entry = os.path.basename(full)
        if not os.path.isdir(full):
            continue
        files = [p for p in _audio_files(full) if not chosen or inside(os.path.realpath(p), os.path.realpath(full))]
        if not files:
            continue
        al = chosen or match_album_folder(entry, albums, a['name'])
        if not al:
            # fall back to the album tag of the first file
            info = tags.read(files[0])
            if info.get('album'):
                al = match_album_folder(info['album'], albums, a['name'])
        inferred = al
        if not inferred and not any(known.get(p, {}).get('album_id') in by_id for p in files):
            unmatched_dirs.add(full)
            continue
        for p in files:
            if p in seen:
                continue  # overlapping adopted folders can enumerate the same path twice
            k = known.get(p)
            # Explicit folder assignments win. Otherwise keep an existing import
            # for this exact path, even when a folder or tag match is ambiguous.
            al = chosen or (by_id.get(k['album_id']) if k else None) or inferred
            if not al:
                continue
            seen.add(p)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            if k and k['size'] == size and k['album_id'] == al['id']:
                continue
            q, info = file_quality(p)
            row = {'album_id': al['id'], 'artist_id': aid, 'path': p, 'size': size, 'quality': q,
                   'bits': info.get('bits'), 'bitrate': info.get('bitrate'), 'tag_title': fix_mojibake(info.get('title')),
                   'tag_track': info.get('track'), 'tag_disc': info.get('disc'), 'added': db.now()}
            # Other import workers can register the path after our initial snapshot.
            # Check ownership and write under the same database lock. Never move a
            # file record away from a different artist merely because paths overlap.
            with db.tx() as c:
                existing = c.execute('SELECT id,artist_id FROM track_files WHERE path=?', (p,)).fetchone()
                if existing and existing['artist_id'] != aid:
                    L.warning('Scan skipped a file already registered to another artist: %s', p)
                    continue
                if existing:
                    keys = list(row)
                    c.execute('UPDATE track_files SET %s WHERE id=?' % ','.join(key+'=?' for key in keys),
                              [row[key] for key in keys] + [existing['id']])
                else:
                    keys = list(row)
                    c.execute('INSERT INTO track_files (%s) VALUES (%s)' % (','.join(keys), ','.join('?' for _ in keys)),
                              [row[key] for key in keys])
    gone = [f['id'] for p, f in known.items() if p not in seen]
    if gone:
        with db.tx() as c:
            c.executemany('UPDATE tracks SET track_file_id=NULL WHERE track_file_id=?', [(i,) for i in gone])
            c.executemany('DELETE FROM track_files WHERE id=?', [(i,) for i in gone])
    for al in albums:
        link_tracks(al['id'])
    with db.tx() as c:
        c.execute("DELETE FROM unmapped_folders WHERE artist_id=?", (aid,))
        for d in unmatched_dirs:
            c.execute('INSERT OR REPLACE INTO unmapped_folders(path,root_folder_id,kind,artist_id,files,found) '
                      'VALUES(?,?,?,?,?,?)', (d, a['root_folder_id'], 'album', aid, len(_audio_files(d)), db.now()))
    if adopt and unmatched_dirs and adopt_owned(a, unmatched_dirs):
        return scan_artist(aid, adopt=False)
    return {'files': len(seen), 'unmatched_folders': len(unmatched_dirs)}


def link_tracks(alid):
    """Attach track files to tracks: (disc, number) first, then title similarity."""
    tracks = db.q('SELECT * FROM tracks WHERE album_id=? ORDER BY medium, number', (alid,))
    files = db.q('SELECT * FROM track_files WHERE album_id=? ORDER BY path', (alid,))
    files.sort(key=lambda f: -quality.rank(f.get('quality')))      # duplicates: the better file wins the track
    if not tracks:
        return
    media = {t['medium'] for t in tracks}
    assign = {}
    free = {f['id']: f for f in files}
    by_pos = {(t['medium'], t['number']): t for t in tracks}
    # 1) by disc+track number (disc defaults to the CDn/Disc n folder, else 1)
    for f in list(free.values()):
        disc = f.get('tag_disc') or _disc_from_path(f['path']) or 1
        num = f.get('tag_track')
        if len(media) == 1:
            disc = min(media)
        t = by_pos.get((disc, num))
        if t and t['id'] not in assign and (not f.get('tag_title') or title_match(f['tag_title'], t['title']) >= 0.5
                                            or not t['title']):
            assign[t['id']] = f['id']; free.pop(f['id'])
    # 2) by title
    for f in list(free.values()):
        best, bs = None, 0.0
        for t in tracks:
            if t['id'] in assign:
                continue
            sc = title_match(f.get('tag_title') or os.path.basename(f['path']), t['title'])
            if sc > bs:
                best, bs = t, sc
        if best and bs >= 0.6:
            assign[best['id']] = f['id']; free.pop(f['id'])
    # 3) safety net: the album clearly matches, a file has a track number whose slot is still empty -> it's that
    #    track even if its title doesn't compare (garbled characters, translated or misspelt titles)
    if len(assign) >= 0.6 * len(tracks):
        for f in list(free.values()):
            disc = f.get('tag_disc') or _disc_from_path(f['path']) or 1
            if len(media) == 1:
                disc = min(media)
            t = by_pos.get((disc, f.get('tag_track')))
            if t and t['id'] not in assign:
                assign[t['id']] = f['id']; free.pop(f['id'])
    with db.tx() as c:
        c.execute('UPDATE tracks SET track_file_id=NULL WHERE album_id=?', (alid,))
        c.executemany('UPDATE tracks SET track_file_id=? WHERE id=?', [(fid, tid) for tid, fid in assign.items()])
    return len(assign)


def _disc_from_path(p):
    m = re.search(r'(?i)(?:^|[\\/])(?:cd|disc|disk)\s*(\d+)[\\/]', p)
    return int(m.group(1)) if m else None


def delete_artist(aid, delete_files=False):
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if not a:
        return
    if delete_files and a['path'] and os.path.isdir(a['path']):
        roots = [r['path'] for r in db.q('SELECT path FROM root_folders')]
        if not any(inside(a['path'], r) and not same_path(a['path'], r) for r in roots) \
                or any(inside(r, a['path']) for r in roots):
            raise ValueError("not deleting %s: it is not an artist folder inside a root folder" % a['path'])
        if any(inside(o['path'], a['path']) or inside(a['path'], o['path'])
               for o in db.q('SELECT path FROM artists WHERE id<>?', (aid,)) if o['path']):
            raise ValueError("not deleting %s: another artist's files are in it" % a['path'])
        from .importer import recycle
        recycle(a['path'])
    db.x('DELETE FROM track_files WHERE artist_id=?', (aid,))
    db.x('DELETE FROM artists WHERE id=?', (aid,))
    db.x('DELETE FROM unmapped_folders WHERE artist_id=?', (aid,))


def wanted_missing(limit=200, offset=0, include_unmonitored=False):
    import datetime
    today = datetime.date.today().isoformat()
    cond = '' if include_unmonitored else ' AND al.monitored=1 AND ar.monitored=1'
    rows = db.q(ALBUM_SQL + ''' WHERE (al.release_date IS NULL OR al.release_date='' OR al.release_date<=?) %s
                 AND (SELECT COUNT(*) FROM track_files f WHERE f.album_id=al.id)=0
                 ORDER BY al.release_date DESC LIMIT ? OFFSET ?''' % cond, (today, limit, offset))
    total = db.q1('''SELECT COUNT(*) n FROM albums al JOIN artists ar ON ar.id=al.artist_id
                     WHERE (al.release_date IS NULL OR al.release_date='' OR al.release_date<=?) %s
                     AND NOT EXISTS (SELECT 1 FROM track_files f WHERE f.album_id=al.id)''' % cond, (today,))['n']
    return [decorate_album(r) for r in rows], total


def wanted_cutoff(limit=200, offset=0):
    profs = {p['id']: dict(p, items=db.jload(p['items'], [])) for p in db.q('SELECT * FROM quality_profiles')}
    rows = db.q(ALBUM_SQL + ' WHERE al.monitored=1 AND ar.monitored=1 AND EXISTS (SELECT 1 FROM track_files f WHERE f.album_id=al.id) '
                'ORDER BY ar.sort_name, al.release_date')
    out = []
    for r in rows:
        decorate_album(r, profs)
        prof = profs.get(r['quality_profile_id'])
        if prof and prof.get('upgrade_allowed') and not r['cutoff_met']:
            out.append(r)
    return out[offset:offset + limit], len(out)


def rename_preview(aid):
    """What renaming would do to the artist's files (Lidarr's 'Preview Rename')."""
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    media = config.get('media')
    out = []
    for al in db.q('SELECT * FROM albums WHERE artist_id=?', (aid,)):
        medium_count = (db.q1('SELECT MAX(medium) m FROM tracks WHERE album_id=?', (al['id'],)) or {}).get('m') or 1
        folder = album_target_folder(a, al)
        for t in db.q('''SELECT t.*, f.path, f.quality, f.id fid FROM tracks t JOIN track_files f ON f.id=t.track_file_id
                         WHERE t.album_id=?''', (al['id'],)):
            ext = os.path.splitext(t['path'])[1]
            new = os.path.join(folder, naming.track_filename(media, a, al, t, t['quality'], ext, medium_count))
            if new != t['path']:
                out.append({'track_file_id': t['fid'], 'album_id': al['id'], 'album': al['title'],
                            'existing': t['path'], 'new': new})
    return out


def wanted_mismatch(limit=200, offset=0):
    rows = db.q(ALBUM_SQL + ' WHERE EXISTS (SELECT 1 FROM track_files f WHERE f.album_id=al.id) ORDER BY ar.sort_name, al.release_date')
    out = [r for r in (decorate_album(x) for x in rows) if r['status'] == 'mismatch']
    return out[offset:offset + limit], len(out)


def organize_preview(aid, include_mismatch=False):
    """What "Organize" would do for an artist: every matched album ends up in ONE folder named by the album
    folder format, with tracks named by the track format. Duplicate folders of the same album are merged.
    Albums whose files don't match their tracklist ("Wrong files?") are left alone."""
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if not a:
        return {'albums': [], 'unmatched': []}
    media = config.get('media')
    out = []
    for al in db.q(ALBUM_SQL + ' WHERE al.artist_id=?', (aid,)):
        if not al['file_count']:
            continue
        al = decorate_album(al)
        if al['status'] == 'mismatch' and not include_mismatch:
            continue
        medium_count = (db.q1('SELECT MAX(medium) m FROM tracks WHERE album_id=?', (al['id'],)) or {}).get('m') or 1
        target = album_target_folder(a, al)
        linked = {t['track_file_id']: t for t in db.q('SELECT * FROM tracks WHERE album_id=? AND track_file_id IS NOT NULL',
                                                       (al['id'],))}
        moves, used = [], set()
        for f in db.q('SELECT * FROM track_files WHERE album_id=? ORDER BY path', (al['id'],)):
            ext = os.path.splitext(f['path'])[1]
            t = linked.get(f['id'])
            if media['rename_tracks'] and t:
                name = naming.track_filename(media, a, al, t, f['quality'], ext, medium_count)
            elif media['rename_tracks'] and f.get('tag_track') and f.get('tag_title'):
                name = naming.track_filename(media, a, al, {'number': f['tag_track'], 'title': f['tag_title'],
                                                            'medium': f.get('tag_disc') or 1}, f['quality'], ext, medium_count)
            else:
                name = os.path.basename(f['path'])
            new = os.path.join(target, name)
            taken = new in used or (new != f['path'] and os.path.exists(new) and not same_path(new, f['path']))
            if taken and os.path.dirname(f['path']) == target:
                used.add(f['path'])                       # already in place; its ideal name is a duplicate's -> leave it
                continue
            n = 2
            while new in used or (new != f['path'] and os.path.exists(new) and not same_path(new, f['path'])):
                new = os.path.join(target, '%s (%d)%s' % (os.path.splitext(name)[0], n, ext)); n += 1
            used.add(new)
            if new != f['path']:
                moves.append({'track_file_id': f['id'], 'old': f['path'], 'new': new})
        sources = sorted({os.path.dirname(m['old']) for m in moves} - {target})
        if moves:
            out.append({'album_id': al['id'], 'album': al['title'], 'target': target, 'sources': sources,
                        'files': moves})
    unmatched = [u['path'] for u in db.q("SELECT path FROM unmapped_folders WHERE artist_id=? AND kind='album'", (aid,))]
    return {'artist_id': aid, 'artist': a['name'], 'albums': out, 'unmatched': unmatched,
            'folders': sum(len(x['sources']) for x in out), 'files': sum(len(x['files']) for x in out)}



# ------------------------------------------------------------------ Wrong Files -> Reconcile
def _fit(titles, tracklist):
    """How well a folder's track titles fit a tracklist: matched / max(files, tracks) (0..1)."""
    if not titles or not tracklist:
        return 0.0
    used, hits = set(), 0
    for t in titles:
        for i, x in enumerate(tracklist):
            if i not in used and title_match(t, x['title']) >= 0.6:
                used.add(i); hits += 1
                break
    return hits / float(max(len(titles), len(tracklist)))


def _folder_facts(alid):
    files = db.q('SELECT * FROM track_files WHERE album_id=? ORDER BY path', (alid,))
    titles, albums, artists = [], {}, {}
    for f in files:
        titles.append(f.get('tag_title') or tags.from_filename(os.path.basename(f['path'])).get('title') or '')
    for f in files[:6]:
        info = tags.read(f['path']) if os.path.exists(f['path']) else {}
        if info.get('album'):
            albums[info['album']] = albums.get(info['album'], 0) + 1
        if info.get('artist'):
            artists[info['artist']] = artists.get(info['artist'], 0) + 1
    top = lambda d: max(d.items(), key=lambda kv: kv[1])[0] if d else ''
    return files, titles, top(albums), top(artists)


def _best_release_fit(rg_mbid, titles, limit=12):
    """Best-fitting release (edition) of a release group for these titles -> (fit, release dict, tracklist)."""
    best = (0.0, None, [])
    try:
        rels = metadata.releases(rg_mbid)
    except Exception:
        return best
    # look at the most distinct track counts first (editions differ mostly by length)
    seen, order = set(), []
    for r in sorted(rels, key=lambda r: (abs(r['tracks'] - len(titles)), r['status'] != 'Official')):
        if r['tracks'] not in seen or len(order) < 4:
            order.append(r); seen.add(r['tracks'])
        if len(order) >= limit:
            break
    for r in order:
        try:
            tl = metadata.tracklist(r['mbid'])
        except Exception:
            continue
        f = _fit(titles, tl)
        if f > best[0]:
            best = (f, r, tl)
        if f >= 0.95:
            break
    return best


def reconcile_album(alid):
    """Work out what an album folder whose files don't match really holds, and what to do about it."""
    al = db.q1(ALBUM_SQL + ' WHERE al.id=?', (alid,))
    if not al:
        raise ValueError('album not found')
    ar = db.q1('SELECT * FROM artists WHERE id=?', (al['artist_id'],))
    files, titles, tag_album, tag_artist = _folder_facts(alid)
    have_q = max((f['quality'] for f in files), key=quality.rank) if files else None
    out = {'album_id': alid, 'album': al['title'], 'artist': ar['name'], 'files': len(files), 'quality': have_q,
           'tag_album': tag_album, 'tag_artist': tag_artist, 'folder': album_folder_on_disk(alid),
           'sample': titles[:8], 'monitored': al['monitored']}
    # 1) another artist entirely? (any of the artist's names counts: files tagged "Kanye West" are Ye's)
    names = artist_names(ar, al.get('artist_credit'))
    if tag_artist and not any(norm(n) in norm(tag_artist) or norm(tag_artist) in norm(n) or similarity(tag_artist, n) >= 0.5
                              for n in names if norm(n)):
        out.update(kind='other_artist', action='delete', confidence=0.8,
                   summary='These files are by "%s", not %s.' % (tag_artist, ar['name']),
                   plan='Move them to the recycle bin and search for the real "%s".' % al['title'])
        return out
    # 2) the same album, different edition?
    fit, rel, _tl = _best_release_fit(al['mbid'], titles)
    cur_fit = _fit(titles, db.q('SELECT title FROM tracks WHERE album_id=?', (alid,)))
    if rel and fit >= 0.7 and fit > cur_fit + 0.15:
        out.update(kind='edition', action='edition', confidence=fit, release_mbid=rel['mbid'],
                   summary='It is "%s", but the %s edition (%d tracks%s).' % (
                       al['title'], (rel['date'] or '')[:4] + ' ' + (rel['country'] or '') if rel.get('date') else (rel['country'] or 'other'),
                       rel['tracks'], ', ' + rel['disambiguation'] if rel.get('disambiguation') else ''),
                   plan='Switch the album to that edition\'s tracklist. No files move.')
        return out
    # 3) another album of this artist? candidates from the album tag, then from the whole discography by title words
    try:
        full = metadata.discography(ar['mbid'], ALL_TYPES)
    except Exception:
        full = []
    cands = [d for d in full if d['mbid'] != al['mbid']]
    opts = []
    if tag_album and norm(tag_album) != norm(al['title']):
        opts += _folder_options(tag_album, cands, ar['name'])
    folder = out['folder'] and os.path.basename(out['folder'])
    if folder:
        opts += [o for o in _folder_options(folder, cands, ar['name']) if o not in opts]
    if tag_album and len(opts) < 3:
        # shortened tag titles: "Private Investigations The Best Of" -> "Private Investigations: The Best of Dire Straits…"
        tt = [w for w in tokens(core_title(tag_album)) if w not in ('the', 'a', 'of', 'and')]
        scored = []
        for c in cands:
            ct = set(tokens(c['title']))
            if len(tt) >= 2:
                hit = sum(1 for w in tt if w in ct) / float(len(tt))
                if hit >= 0.75:
                    scored.append((hit, c))
        opts += [c for _h, c in sorted(scored, key=lambda x: -x[0])[:5] if c not in opts]
    best = (0.0, None, None)
    for o in opts[:6]:
        f, r, _ = _best_release_fit(o['mbid'], titles, limit=6)
        if f > best[0]:
            best = (f, o, r)
    if best[1] and best[0] >= 0.6:
        y, rel = best[1], best[2]
        yrow = db.q1(ALBUM_SQL + ' WHERE al.artist_id=? AND al.mbid=?', (ar['id'], y['mbid']))
        y_have = decorate_album(yrow) if yrow else None
        out.update(kind='other_album', confidence=best[0], target_mbid=y['mbid'], target_title=y['title'],
                   target_type=y['album_type'], target_release=rel['mbid'] if rel else None,
                   target_album_id=yrow['id'] if yrow else None)
        if y_have and y_have['file_count'] and y_have['status'] in ('downloaded', 'partial'):
            better = quality.rank(have_q) > quality.rank(y_have.get('quality')) or \
                (y_have['status'] == 'partial' and len(files) > y_have['file_count'])
            if better:
                out.update(action='replace', summary='These files are "%s" — better than the copy you have (%s, %d files).' % (
                    y['title'], y_have.get('quality_title') or '?', y_have['file_count']),
                    plan='Replace your copy of "%s" with these (old copy to the recycle bin), then search for the real "%s".' % (
                        y['title'], al['title']))
            else:
                out.update(action='duplicate', summary='These files are "%s", which you already have (%s, %d files).' % (
                    y['title'], y_have.get('quality_title') or '?', y_have['file_count']),
                    plan='They\'re a duplicate: recycle them and search for the real "%s".' % al['title'])
        else:
            out.update(action='move', summary='These files are "%s" (%s%s).' % (
                y['title'], y['album_type'], ', ' + ', '.join(y['secondary_types']) if y['secondary_types'] else ''),
                plan='Move them into "%s"%s, then search for the real "%s".' % (
                    y['title'], ' (added to your library)' if not yrow else '', al['title']))
        return out
    out.update(kind='unknown', action=None, confidence=0.0,
               summary='Couldn\'t identify these files on MusicBrainz' + (' (tagged "%s")' % tag_album if tag_album else '') + '.',
               plan='Keep them as they are, or delete them and search for "%s".' % al['title'])
    return out


def apply_reconcile(r, action=None):
    """Carry out a reconcile plan. action overrides r['action'] (keep | delete | edition | move | replace | duplicate)."""
    from . import importer, jobs
    action = action or r.get('action')
    alid = r['album_id']
    al = db.q1('SELECT * FROM albums WHERE id=?', (alid,))
    search_x = False
    if action == 'keep':
        db.x('UPDATE albums SET accept_files=1 WHERE id=?', (alid,))
        return {'done': 'kept as is'}
    if action == 'edition':
        load_tracks(al, r['release_mbid'])
        return {'done': 'switched edition'}
    files = db.q('SELECT * FROM track_files WHERE album_id=?', (alid,))
    folder = album_folder_on_disk(alid)
    if action in ('delete', 'duplicate', 'purge'):
        for f in files:
            if os.path.exists(f['path']):
                if action == 'purge':
                    os.remove(f['path'])                     # permanent: skips the recycle bin
                else:
                    importer.recycle(f['path'])
        _drop_files(files)
        search_x = True
    elif action in ('move', 'replace'):
        y_id = r.get('target_album_id')
        if not y_id:
            src = {'mbid': r['target_mbid'], 'title': r['target_title']}
            full = {d['mbid']: d for d in metadata.discography(
                db.q1('SELECT mbid FROM artists WHERE id=?', (al['artist_id'],))['mbid'], ALL_TYPES)}
            d = full.get(r['target_mbid'], src)
            y_id = db.insert('albums', {'artist_id': al['artist_id'], 'mbid': d['mbid'], 'title': d['title'],
                                        'disambiguation': d.get('disambiguation') or '', 'album_type': d.get('album_type') or 'Album',
                                        'secondary_types': db.json_dumps(d.get('secondary_types') or []),
                                        'release_date': d.get('release_date') or '', 'artist_credit': d.get('artist_credit') or '',
                                        'monitored': 0, 'added': db.now(), 'cover_url': metadata.cover_url(d['mbid'])})
        y = db.q1('SELECT * FROM albums WHERE id=?', (y_id,))
        if action == 'replace':
            old = db.q('SELECT * FROM track_files WHERE album_id=?', (y_id,))
            for f in old:
                if os.path.exists(f['path']):
                    importer.recycle(f['path'])
            _drop_files(old)
        load_tracks(y, r.get('target_release'))
        with db.tx() as c:
            c.execute('UPDATE track_files SET album_id=? WHERE album_id=?', (y_id, alid))
        link_tracks(y_id)
        # put them in the target album's folder (named by the album folder format)
        prev = organize_preview(al['artist_id'], include_mismatch=True)
        prev['albums'] = [x for x in prev['albums'] if x['album_id'] == y_id]
        importer.organize_apply(prev)
        search_x = True
    else:
        raise ValueError('nothing to do for this album')
    if folder and os.path.isdir(folder) and not _album_folder_removable(folder, al['artist_id']):
        folder = None                                   # loose files in the artist / root folder: never remove those
    if folder and os.path.isdir(folder):
        if action in ('delete', 'duplicate', 'purge') and not _audio_files(folder):
            if action == 'purge':
                shutil.rmtree(folder, ignore_errors=True)   # cover.jpg / .cue / .log leftovers go too
            else:
                importer.recycle(folder)
        else:
            importer._remove_if_empty(folder)
    link_tracks(alid)
    if search_x and al['monitored']:
        jobs.enqueue('AlbumSearch', {'album_id': alid}, trigger='reconcile')
    db.insert('history', {'date': db.now(), 'event': 'reconciled', 'artist_id': al['artist_id'], 'album_id': alid,
                          'source_title': r.get('summary') or '', 'quality': None,
                          'data': db.json_dumps({'action': action, 'plan': r.get('plan'), 'target': r.get('target_title')})})
    return {'done': action, 'searching': bool(search_x and al['monitored'])}


def _drop_files(files):
    with db.tx() as c:
        for f in files:
            c.execute('UPDATE tracks SET track_file_id=NULL WHERE track_file_id=?', (f['id'],))
            c.execute('DELETE FROM track_files WHERE id=?', (f['id'],))
