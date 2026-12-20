"""Identify existing artist/album folders and adopt a reviewed edition in place."""
from collections import Counter
import hashlib
import hmac
import json
import os
import re
import threading
import uuid
from urllib.parse import urlsplit

from . import config, db, library, metadata, naming, tags
from .util import inside, norm, same_path, title_match, year_of

VA = '89ad4ac3-39f7-470e-963a-56509c546377'
_adopt_lock = threading.Lock()
_DISC = re.compile(r'(?i)^(?:cd|disc|disk)\s*\d+(?:\b|$)')


def _uuid(value):
    try: return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError): raise ValueError('Enter a valid MusicBrainz ID') from None


def _folder(path):
    if not isinstance(path, str) or not os.path.isabs(path): raise ValueError('Choose a library folder')
    path = os.path.normpath(path)
    root = next((r for r in db.q('SELECT * FROM root_folders')
                 if same_path(os.path.dirname(path), r['path']) and inside(os.path.realpath(path), os.path.realpath(r['path']))
                 and not same_path(os.path.realpath(path), os.path.realpath(r['path']))), None)
    if not root or not os.path.isdir(path): raise ValueError('Choose an existing folder directly inside a library root')
    return path, root


def _info(path):
    info = tags.read(path)
    try:
        import mutagen
        media = mutagen.File(path, easy=True)
        values = media.tags if media and media.tags else {}
        for dest, keys in {'album_artist': ('albumartist', 'album artist'), 'date': ('date', 'originaldate'),
                           'release_mbid': ('musicbrainz_albumid', 'musicbrainz album id'),
                           'rg_mbid': ('musicbrainz_releasegroupid', 'musicbrainz release group id')}.items():
            for key in keys:
                value = values.get(key)
                if value:
                    info[dest] = str(value[0] if isinstance(value, (list, tuple)) else value); break
    except Exception:
        pass
    return info


def facts(path):
    path, root = _folder(path)
    entries = sorted(os.scandir(path), key=lambda e: e.name.casefold())
    extensions = set(config.get('media')['allowed_extensions'])
    direct = [e.path for e in entries if e.is_file(follow_symlinks=False) and os.path.splitext(e.name)[1].lower() in extensions]
    children = [e for e in entries if e.is_dir(follow_symlinks=False) and not e.name.startswith('.')]
    discs = [e for e in children if _DISC.match(e.name)]
    files = list(direct)
    for disc in discs:
        files.extend(library._audio_files(disc.path))
    files = sorted(set(files))
    if len(files) > 2000: raise ValueError('This folder has too many loose audio files; choose an album folder')
    if any(not inside(os.path.realpath(p), os.path.realpath(path)) for p in files):
        raise ValueError('Audio links outside this folder cannot be adopted')
    infos = [_info(p) for p in files[:48]]
    top = lambda key: Counter(str(i[key]).strip() for i in infos if i.get(key)).most_common(1)
    get = lambda key: top(key)[0][0] if top(key) else ''
    album_tags = {norm(i['album']) for i in infos if i.get('album')}
    mixed = bool(files and (len(children) != len(discs) or len(album_tags) > 1))
    kind = 'mixed' if mixed else 'album' if files else 'artist'
    name = os.path.basename(path)
    title = get('album') or re.sub(r'^\s*\d{4}\s*[-–—]\s*', '', name)
    title = re.sub(r'\s*[\[(](?:\d{4}|FLAC|MP3|320|lossless)[\])]\s*$', '', title, flags=re.I).strip()
    snapshots = [(os.path.relpath(p, path), os.stat(p).st_size, str(os.stat(p).st_mtime_ns)) for p in files]
    return {'path': path, 'root_folder_id': root['id'], 'folder': name, 'kind': kind, 'title': title,
            'album_artist': get('album_artist'), 'year': year_of(get('date')) or year_of(name),
            'release_mbid': get('release_mbid'), 'rg_mbid': get('rg_mbid'), 'files': files,
            'titles': [i.get('title') or '' for i in infos], 'file_count': len(files),
            'fingerprint': hashlib.sha256(json.dumps(snapshots, ensure_ascii=True).encode()).hexdigest()}


def _reference(term, default):
    term = str(term or '').strip()
    if term.startswith(('https://', 'http://')):
        u = urlsplit(term)
        if u.hostname not in ('musicbrainz.org', 'www.musicbrainz.org'): raise ValueError('Paste a MusicBrainz link')
        parts = u.path.strip('/').split('/')
        if len(parts) != 2 or parts[0] not in ('artist', 'release', 'release-group'): raise ValueError('Paste an artist, release or release-group link')
        return parts[0], _uuid(parts[1])
    m = re.fullmatch(r'(artist|release|release-group|mbid):\s*(.+)', term, re.I)
    if m: return (default if m[1].lower() == 'mbid' else m[1].lower()), _uuid(m[2])
    if re.fullmatch(r'[0-9a-fA-F-]{36}', term): return default, _uuid(term)
    return None, term


def _candidate(rel, group=None):
    group = group or rel.get('release-group') or {}
    credits = rel.get('artist-credit') or group.get('artist-credit') or []
    artists = [c.get('artist') for c in credits if isinstance(c, dict) and c.get('artist')]
    artist = next((a for a in artists if a.get('id') == VA), artists[0] if artists else {})
    artist_id = artist.get('id')
    credit = ''.join((c.get('name') or (c.get('artist') or {}).get('name') or '') + (c.get('joinphrase') or '')
                     for c in credits if isinstance(c, dict))
    media = [m for m in rel.get('media') or [] if not metadata.is_video_medium(m)]
    return {'kind': 'album', 'release_mbid': rel.get('id'), 'rg_mbid': group.get('id'), 'title': rel.get('title') or group.get('title') or '',
            'artist_mbid': artist_id, 'artist': 'Various Artists' if artist_id == VA else artist.get('name') or credit,
            'artist_credit': credit, 'date': rel.get('date') or '', 'year': year_of(rel.get('date')),
            'country': rel.get('country') or '', 'format': ', '.join(sorted({m.get('format') or '?' for m in media})),
            'tracks': sum(m.get('track-count') or len(m.get('tracks') or []) for m in media),
            'disambiguation': rel.get('disambiguation') or '', 'album_type': group.get('primary-type') or 'Album',
            'secondary_types': group.get('secondary-types') or [], 'reasons': []}


def _release(release_id):
    rel = metadata._mb('release/' + _uuid(release_id), {'inc': 'artist-credits+release-groups+recordings'})
    candidate = _candidate(rel)
    if not candidate['rg_mbid'] or not candidate['artist_mbid']: raise ValueError('The release is missing its album or artist credit')
    return candidate


def match(path, term=None, kind=None):
    f = facts(path)
    if term is not None and (not isinstance(term,str) or len(term)>500): raise ValueError('Search text is too long')
    if kind not in (None, 'artist', 'album'): raise ValueError('Choose Artist or Album / compilation')
    mode = kind or ('album' if f['kind'] == 'album' else 'artist' if f['kind'] == 'artist' else None)
    ref, query = _reference(term, 'artist' if mode == 'artist' else 'release')
    if ref: mode = 'artist' if ref == 'artist' else 'album'
    result = {k: f[k] for k in ('folder', 'kind', 'file_count', 'fingerprint', 'title', 'album_artist', 'year')}
    result.update(match_kind=mode, candidates=[], explicit_match=bool(ref))
    if not mode:
        result['message'] = 'This folder mixes albums or loose songs. Choose what you want to match.'; return result
    if mode == 'artist':
        rows = metadata.search_artist('mbid:' + query if ref else query or f['folder'], limit=8)
        for c in rows:
            c['kind'] = 'artist'; c['exact_name'] = norm(c['name']) == norm(f['folder'])
        result['candidates'] = rows; return result
    if not f['files']: raise ValueError('No audio files were found at album level or in its CD folders')
    if ref == 'release': rows = [_release(query)]
    elif ref == 'release-group' or (not query and f['rg_mbid'] and not f['release_mbid']):
        gid = _uuid(query if ref else f['rg_mbid'])
        group = metadata._mb('release-group/' + gid, {'inc': 'artist-credits'})
        editions = metadata.releases(gid)
        editions.sort(key=lambda r: (abs(r['tracks'] - f['file_count']), r.get('status') != 'Official'))
        rows = []
        for rel in editions[:12]:
            c = _candidate({'id': rel['mbid'], 'title': rel['title'], 'date': rel['date'], 'country': rel['country']}, group)
            c.update(tracks=rel['tracks'], format=rel['format'], disambiguation=rel['disambiguation']); rows.append(c)
    elif not query and f['release_mbid']:
        rows = [_release(f['release_mbid'])]
    else:
        escaped = re.sub(r'([\\"+\-!(){}\[\]^~*?:/])', r'\\\1', query or f['title'])
        data = metadata._mb('release', {'query': 'release:"' + escaped + '"', 'limit': 20}, search=True) or {}
        rows = [_candidate(r) for r in data.get('releases') or []]
    for c in rows:
        reasons = c['reasons']
        if norm(c['title']) == norm(f['title']): reasons.append('Album title matches tags or folder')
        if f['year'] and c['year'] == f['year']: reasons.append('Year matches')
        if c['tracks'] == f['file_count']: reasons.append('Track count matches')
        if f['album_artist'] and norm(c['artist']) == norm(f['album_artist']): reasons.append('Album artist matches')
        if c['release_mbid'] == f['release_mbid']: reasons.append('MusicBrainz release ID matches tags')
    rows = [r for r in rows if r['rg_mbid'] and r['artist_mbid']]
    rows.sort(key=lambda c: (-len(c['reasons']), -title_match(c['title'], query or f['title']), c['date']))
    result['candidates'] = rows[:12]; return result


def review(path, release_id):
    f = facts(path)
    if not f['files']: raise ValueError('No audio files found in this album folder')
    c = _release(release_id)
    tracks = metadata.tracklist(c['release_mbid'])
    if not tracks: raise ValueError('This edition has no audio tracklist; choose another edition')
    titles = list(f['titles']); matched = 0
    for t in tracks:
        best = max(range(len(titles)), key=lambda i: title_match(titles[i], t['title']), default=None)
        if best is not None and title_match(titles[best], t['title']) >= 0.75:
            matched += 1; titles.pop(best)
    return {'album': c, 'tracks': tracks, 'file_count': f['file_count'], 'sampled_files': len(f['titles']),
            'matched_titles': matched, 'fingerprint': f['fingerprint'],
            'warning': '' if matched == len(tracks) == f['file_count'] else 'Some titles or track counts differ. Verify the edition; uncertain files will remain unmatched.'}


def plan_album(body):
    if not body.get('fingerprint'): raise ValueError('Review the edition before importing')
    r = review(body.get('path'), body.get('release_mbid'))
    if body['fingerprint'] != r['fingerprint']: raise ValueError('The folder changed; review it again')
    qp, mp = body.get('quality_profile_id'), body.get('metadata_profile_id')
    if type(qp) is not int or type(mp) is not int or not library.quality_profile(qp) or not library.metadata_profile(mp):
        raise ValueError('Choose valid quality and metadata profiles')
    plan = dict(path=os.path.normpath(body['path']), fingerprint=r['fingerprint'], album=r['album'], tracks=r['tracks'],
                root_folder_id=_folder(body['path'])[1]['id'], quality_profile_id=qp, metadata_profile_id=mp)
    plan['signature'] = _signature(plan)
    return plan


def _signature(plan):
    raw=json.dumps({k:v for k,v in plan.items() if k!='signature'},sort_keys=True,separators=(',',':')).encode()
    return hmac.new(config.get('host')['session_secret'].encode(),raw,hashlib.sha256).hexdigest()


def adopt_album(plan):
    with library._scan_lock:
        return _adopt_album(plan)


def _adopt_album(plan):
    with _adopt_lock:
        if not isinstance(plan,dict) or not isinstance(plan.get('signature'),str) or not hmac.compare_digest(plan['signature'],_signature(plan)):
            raise ValueError('The import plan changed; review the edition again')
        f = facts(plan['path']); path, root = _folder(plan['path'])
        if root['id']!=plan['root_folder_id'] or not library.quality_profile(plan['quality_profile_id']) or not library.metadata_profile(plan['metadata_profile_id']):
            raise ValueError('Import settings changed; review the edition again')
        if f['fingerprint'] != plan['fingerprint']: raise ValueError('The folder changed; review it again')
        album = plan['album']
        existing = db.q1('SELECT * FROM albums WHERE source_path=?', (path,))
        if existing:
            if existing['release_mbid'] == album['release_mbid']: return {'album_id': existing['id'], 'already_imported': True}
            raise ValueError('This folder already belongs to another album; change its edition from the album page')
        if db.q1('SELECT id FROM artists WHERE path=?', (path,)): raise ValueError('This folder already belongs to an artist')
        for file in f['files']:
            if db.q1('SELECT id FROM track_files WHERE path=?', (file,)): raise ValueError('Files in this folder already belong to the library')
        ar = db.q1('SELECT * FROM artists WHERE mbid=?', (album['artist_mbid'],))
        if ar and db.q1('SELECT id FROM albums WHERE artist_id=? AND mbid=?', (ar['id'], album['rg_mbid'])):
            raise ValueError('This album is already in the library; use Manual Import on its album page')
        # Resolve before opening a write transaction. Never browse the whole VA catalogue.
        info = metadata.artist(album['artist_mbid']) if not ar else None
        with db.tx() as c:
            if not ar:
                row = {'mbid': album['artist_mbid'], 'name': 'Various Artists' if album['artist_mbid'] == VA else info['name'],
                       'sort_name': info.get('sort_name'), 'root_folder_id': root['id'],
                       'quality_profile_id': plan['quality_profile_id'], 'metadata_profile_id': plan['metadata_profile_id'],
                       'monitored': 0, 'monitor_new': 'none', 'added': db.now(), 'status': 'ok',
                       'aliases': db.json_dumps(info.get('aliases') or [])}
                row['path'] = library.find_existing_artist_folder(root['path'], row['name']) or os.path.join(root['path'], naming.artist_folder(config.get('media'), row))
                keys = list(row)
                aid = c.execute('INSERT INTO artists (' + ','.join(keys) + ') VALUES (' + ','.join('?' for _ in keys) + ')', [row[k] for k in keys]).lastrowid
            else: aid = ar['id']
            alid = c.execute('''INSERT INTO albums(artist_id,mbid,title,album_type,secondary_types,release_date,artist_credit,
                              monitored,pinned,added,cover_url,source_path,release_mbid,track_count)
                              VALUES(?,?,?,?,?,?,?,0,1,?,?,?,?,?)''',
                             (aid, album['rg_mbid'], album['title'], album['album_type'], db.json_dumps(album['secondary_types']),
                              album['date'], album['artist_credit'], db.now(), metadata.cover_url(album['rg_mbid']), path,
                              album['release_mbid'], len(plan['tracks']))).lastrowid
            c.executemany('INSERT INTO tracks(album_id,mbid,medium,number,title,duration) VALUES(?,?,?,?,?,?)',
                          [(alid, t['mbid'], t['medium'], t['number'], t['title'], t['duration']) for t in plan['tracks']])
            for file in f['files']:
                q, i = library.file_quality(file)
                c.execute('''INSERT INTO track_files(album_id,artist_id,path,size,quality,bits,bitrate,tag_title,tag_track,tag_disc,added)
                             VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                          (alid, aid, file, os.path.getsize(file), q, i.get('bits'), i.get('bitrate'), i.get('title'), i.get('track'), i.get('disc'), db.now()))
            c.execute('DELETE FROM unmapped_folders WHERE path=?', (path,))
            if facts(path)['fingerprint'] != plan['fingerprint']: raise ValueError('The folder changed during import; review it again')
        library.link_tracks(alid)
        return {'artist_id': aid, 'album_id': alid, 'files': len(f['files'])}


def collection_album(body):
    """Add one MusicBrainz release to a local, explicitly curated collection."""
    name = str(body.get('collection') or '').strip()
    if not name or len(name) > 100 or naming.clean_component(name) != name:
        raise ValueError('Use a valid folder name of up to 100 characters')
    kind, ident = _reference(body.get('reference'), body.get('kind', 'release-group'))
    if kind not in ('release', 'release-group'):
        raise ValueError('Enter a MusicBrainz release or release-group link or ID')
    root = library.root_folder(body.get('root_folder_id'))
    quality = library.quality_profile(body.get('quality_profile_id'))
    profile = library.metadata_profile(body.get('metadata_profile_id'))
    if not root or not quality or not profile:
        raise ValueError('Select a library root and profiles')
    if kind == 'release-group':
        edition = metadata.pick_release(metadata.releases(ident))
        if not edition:
            raise ValueError('No edition found for this release group')
        release = _release(edition['mbid'])
        if release['rg_mbid'] != ident:
            raise ValueError('Unexpected release group')
    else:
        release = _release(ident)
    tracks = metadata.tracklist(release['release_mbid'])
    if not tracks:
        raise ValueError('MusicBrainz has no tracks for this edition')
    key = 'collection-' + uuid.uuid5(uuid.NAMESPACE_URL, name.casefold()).hex
    folder = os.path.join(root['path'], name)
    with db.tx() as c:
        artist = c.execute('SELECT * FROM artists WHERE mbid=?', (key,)).fetchone()
        if artist:
            if artist['root_folder_id'] != root['id']:
                raise ValueError('Choose the original root for this collection')
            aid = artist['id']
        else:
            if os.path.lexists(folder) or c.execute('SELECT 1 FROM artists WHERE path=? COLLATE NOCASE', (folder,)).fetchone():
                raise ValueError('A folder or artist already uses that name')
            aid = c.execute("""INSERT INTO artists(mbid,name,sort_name,artist_type,path,root_folder_id,
                quality_profile_id,metadata_profile_id,monitored,monitor_new,added,status)
                VALUES(?,?,?,'Collection',?,?,?,?,0,'none',?,'ok')""",
                (key, name, name, folder, root['id'], quality['id'], profile['id'], db.now())).lastrowid
        if c.execute('SELECT 1 FROM albums WHERE artist_id=? AND mbid=?',(aid, release['rg_mbid'])).fetchone():
            raise ValueError('This album is already in the collection')
        alid = c.execute("""INSERT INTO albums(artist_id,mbid,title,album_type,secondary_types,release_date,
            artist_credit,monitored,pinned,added,cover_url,release_mbid,track_count)
            VALUES(?,?,?,?,?,?,?,0,1,?,?,?,?)""",
            (aid, release['rg_mbid'], release['title'], release['album_type'], db.json_dumps(release['secondary_types']),
             release['date'], release['artist_credit'], db.now(), metadata.cover_url(release['rg_mbid']),
             release['release_mbid'], len(tracks))).lastrowid
        c.executemany('INSERT INTO tracks(album_id,mbid,medium,number,title,duration) VALUES(?,?,?,?,?,?)',
                      [(alid, t['mbid'], t['medium'], t['number'], t['title'], t['duration']) for t in tracks])
    return {'artist_id': aid, 'album_id': alid, 'title': release['title'], 'tracks': len(tracks)}
