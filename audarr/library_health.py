"""On-demand library review. Never downloads, edits tags or removes files."""
import collections
import os
import threading
from . import artwork, config, db, jobs
from .util import norm

_lock = threading.Lock()
KEY = 'library_health_report'
LIMIT = 10000
CATEGORIES = {'storage': 'Storage unavailable', 'files': 'Files need attention',
              'missing': 'Incomplete albums', 'artwork': 'Missing artwork',
              'tags': 'Tags to review', 'duplicates': 'Possible duplicates', 'edition': 'Tracklist mismatch'}


def report(category='', term='', offset=0):
    saved = db.q1('SELECT value FROM meta WHERE key=?', (KEY,))
    value = db.jload(saved['value'], {}) if saved else {}
    rows = value.pop('issues', [])
    term = norm(str(term)[:200])
    rows = [r for r in rows if (not category or r['category'] == category) and
            (not term or term in norm(' '.join(str(r.get(k) or '') for k in ('artist', 'album', 'message', 'path'))))]
    active = db.q1("SELECT id,status,message FROM commands WHERE name='LibraryHealthScan' AND status IN ('queued','started') ORDER BY id DESC LIMIT 1")
    latest = db.q1("SELECT id,status,message FROM commands WHERE name='LibraryHealthScan' ORDER BY id DESC LIMIT 1")
    return {**value, 'categories': CATEGORIES, 'records': rows[max(0, offset):max(0, offset)+100],
            'total': len(rows), 'scan': active, 'last_scan': latest}


def enqueue():
    return {'id': jobs.enqueue('LibraryHealthScan'), 'status': 'queued'}


@jobs.handler('LibraryHealthScan')
def scan():
    if not _lock.acquire(False): return {'skipped': 'A library review is already running'}
    try: return _scan()
    finally: _lock.release()


def _scan():
    issues, counts = [], collections.Counter()
    def issue(category, message, album=None, path='', file_id=None):
        counts[category] += 1
        if len(issues) < LIMIT:
            album = album or {}
            issues.append({'category': category, 'message': message, 'artist': album.get('artist_name', ''),
                           'album': album.get('title', ''), 'album_id': album.get('id'),
                           'artist_id': album.get('artist_id'), 'path': path, 'file_id': file_id})

    roots = {}
    for root in db.q('SELECT id,path FROM root_folders'):
        try:
            with os.scandir(root['path']) as entries: next(entries, None)
            roots[root['id']] = True
        except OSError:
            roots[root['id']] = False
            issue('storage', 'Root folder is unavailable. File checks were skipped for this root.', path=root['path'])
    albums = db.q('''SELECT al.*,ar.name artist_name,ar.root_folder_id FROM albums al JOIN artists ar ON ar.id=al.artist_id
                       WHERE EXISTS(SELECT 1 FROM track_files f WHERE f.album_id=al.id) ORDER BY ar.name,al.title''')
    checked = 0
    for al in albums:
        files = db.q('SELECT * FROM track_files WHERE album_id=?', (al['id'],))
        tracks = db.q('SELECT * FROM tracks WHERE album_id=?', (al['id'],))
        accessible = roots.get(al['root_folder_id'], False)
        present, seen = set(), collections.defaultdict(list)
        for f in files:
            checked += 1
            if accessible:
                try:
                    stat = os.stat(f['path'])
                    if not os.path.isfile(f['path']): raise FileNotFoundError()
                    present.add(f['id'])
                    with open(f['path'], 'rb') as stream: stream.read(1)
                    if stat.st_size == 0: issue('files', 'Empty audio file; review or replace it.', al, f['path'], f['id'])
                    elif f.get('size') and stat.st_size != f['size']:
                        issue('files', 'File size changed since the last library scan. Refresh & scan this artist.', al, f['path'], f['id'])
                except FileNotFoundError: issue('files', 'File is missing from disk. Check storage, then refresh & scan.', al, f['path'], f['id'])
                except OSError: issue('files', 'File cannot be read. Check file permissions or storage.', al, f['path'], f['id'])
            if not f.get('tag_title') or not f.get('tag_track'):
                issue('tags', 'Stored title or track number is missing. Review tags and refresh & scan.', al, f['path'], f['id'])
            key = (f.get('tag_disc') or 1, f.get('tag_track'), norm(f.get('tag_title') or ''))
            if key[1] and key[2]: seen[key].append(f)
        for group in seen.values():
            if len(group) > 1:
                issue('duplicates', '%d files have the same disc, track number and title. Review before removing anything.' % len(group), al,
                      '\n'.join(f['path'] for f in group))
        if accessible and tracks:
            missing = [t for t in tracks if t.get('track_file_id') not in present]
            if missing: issue('missing', '%d of %d songs have no available file in this tracklist.' % (len(missing), len(tracks)), al)
            linked = {t.get('track_file_id') for t in tracks if t.get('track_file_id')}
            if len(files) >= 3 and len(linked) < min(len(files), len(tracks)) * .5 and not al.get('accept_files'):
                issue('edition', 'Most files do not match this tracklist. Review the edition or reconcile the album.', al)
        cover = config.path('MediaCover', 'album', al['mbid'] + '.jpg')
        if not al.get('cover_url') and not os.path.isfile(cover) and not os.path.isfile(artwork.path(al)):
            issue('artwork', 'No artwork source or cached cover. Choose artwork from the album screen.', al)
    value = {'checked_at': db.now(), 'albums_checked': len(albums), 'files_checked': checked,
             'counts': dict(counts), 'issues': issues, 'truncated': sum(counts.values()) > len(issues),
             'scope': 'Albums with library files. File availability, size and stored metadata; audio is not fully decoded.'}
    db.x('INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)', (KEY, db.json_dumps(value)))
    return {'albums': len(albums), 'files': checked, 'issues': sum(counts.values())}
