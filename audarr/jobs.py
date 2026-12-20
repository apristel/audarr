"""Durable command queue + scheduler. Commands live in SQLite, so a restart resumes them instead of losing work
(the prototype's biggest failure). A small worker pool runs them; the scheduler enqueues recurring tasks."""
import glob
import os
import shutil
import sqlite3
import threading
import time
import traceback
import zipfile

from . import config, db
from .util import log

L = log('jobs')
WORKERS = 3
_wake = threading.Event()
_started = False
_running = {}            # command id -> name
HANDLERS = {}

# name -> (interval minutes, description); intervals for search/rss/refresh come from settings at runtime
TASKS = {
    'CheckDownloads': (1, 'Check download clients, import finished downloads'),
    'RssSync': (30, 'Grab wanted albums from indexer RSS feeds'),
    'MissingAlbumSearch': (720, 'Search for missing albums and cutoff upgrades'),
    'RefreshAllArtists': (1440, 'Refresh artist metadata and discographies'),
    'RescanLibrary': (720, 'Rescan root folders for added/removed files'),
    'Housekeeping': (1440, 'Trim logs/history, empty old recycle-bin items'),
    'Backup': (10080, 'Back up the database and settings'),
    'UpdateCheck': (1440, 'Check GitHub for a newer Audarr (Settings > General can turn this off)'),
    'BuddySync': (15, 'Copy new music from buddies with BuddySync explicitly enabled'),
}
DOWNLOAD_COMMANDS = {'CheckDownloads', 'RssSync', 'MissingAlbumSearch', 'AlbumSearch', 'ArtistSearch', 'PluginDownload', 'SoulseekDownload'}
UNIQUE = {'OrganizeAll', 'OrganizeArtist', 'CheckDownloads', 'RssSync', 'MissingAlbumSearch', 'RefreshAllArtists', 'RescanLibrary', 'Housekeeping',
          'Backup', 'RefreshArtist', 'AlbumSearch', 'ArtistSearch', 'UpdateCheck', 'BuddyTransfer', 'BuddyArtistCopy', 'LibraryHealthScan', 'BuddySync'}


def handler(name):
    def deco(fn):
        HANDLERS[name] = fn
        return fn
    return deco


def enqueue(name, body=None, trigger='manual'):
    if config.library_only() and name in DOWNLOAD_COMMANDS:
        raise ValueError('Downloads are off in Library Only mode. Change the mode in Settings > General to enable them.')
    bj = db.json_dumps(body or {})
    if name in UNIQUE:
        dup = db.q1("SELECT id FROM commands WHERE name=? AND body=? AND status IN ('queued','started')", (name, bj))
        if dup:
            return dup['id']
    cid = db.insert('commands', {'name': name, 'body': bj, 'status': 'queued', 'queued': db.now(), 'trigger': trigger})
    _wake.set()
    return cid


def _claim(buddy=None):
    if buddy=='soulseek':
        if not db.q1("SELECT id FROM commands WHERE name='SoulseekDownload' AND status='queued' LIMIT 1"):return None
        # Keep network calls outside the database write lock.
        from . import soulseek
        try:slots=soulseek.slot_limit()
        except (OSError,ValueError,TypeError,KeyError):slots=4
    with db.tx() as c:
        lane = ('' if buddy is None else " AND name='PluginDownload'" if buddy == 'plugin' else
                " AND name='SoulseekDownload'" if buddy == 'soulseek' else
                " AND name='BuddyTransfer'" if buddy else " AND name NOT IN ('BuddyTransfer','PluginDownload','SoulseekDownload')")
        r = c.execute("SELECT * FROM commands WHERE status='queued'" + lane + " ORDER BY "
                      "CASE name WHEN 'CheckDownloads' THEN 0 WHEN 'AlbumSearch' THEN 1 WHEN 'RefreshArtist' THEN 2 ELSE 3 END, id "
                      "LIMIT 1").fetchone()
        if not r:
            return None
        if buddy=='soulseek':
            # Keep work durable in Audarr instead of timing out in slskd's local queue.
            busy=c.execute("SELECT count(*) FROM downloads WHERE download_id LIKE 'soulseek:%' AND status='downloading'").fetchone()[0]
            if busy>=max(1,slots):
                did=db.jload(r['body'],{}).get('download_id')
                if c.execute("SELECT id FROM downloads WHERE id=? AND status='queued'",(did,)).fetchone():
                    return None
        c.execute("UPDATE commands SET status='started', started=? WHERE id=?", (time.time(), r['id']))
        return dict(r)


def _worker(buddy=False):
    while True:
        cmd = None
        try:
            cmd = _claim(buddy)
        except sqlite3.Error as e:
            L.warning('queue error: %s', e)
        if not cmd:
            _wake.wait(5)
            _wake.clear()
            continue
        _execute(cmd)


def _execute(cmd):
    _running[cmd['id']] = cmd['name']
    fn = HANDLERS.get(cmd['name'])
    t0 = time.time()
    try:
        if not fn:
            raise ValueError('unknown command %s' % cmd['name'])
        # Provider handlers must update their durable download row when a queued
        # download becomes disabled; silently completing its command strands it.
        res = {'skipped': 'Library Only mode'} if config.library_only() and cmd['name'] in DOWNLOAD_COMMANDS - {'PluginDownload','SoulseekDownload'} else fn(**db.jload(cmd['body'], {}))
        msg = _summ(res)
        db.update('commands', cmd['id'], {'status': 'completed', 'ended': time.time(), 'message': msg})
    except Exception as e:
        L.error('%s failed: %s\n%s', cmd['name'], e, traceback.format_exc(limit=4))
        db.update('commands', cmd['id'], {'status': 'failed', 'ended': time.time(), 'message': str(e)[:500]})
    finally:
        _running.pop(cmd['id'], None)
        if cmd['name'] in TASKS:
            db.x('INSERT OR REPLACE INTO tasks(name,interval_min,last_run,last_duration) VALUES(?,?,?,?)',
                 (cmd['name'], interval(cmd['name']), t0, time.time() - t0))


def run_queued(limit=100):
    """Run queued commands in this thread until the queue is empty (tests / one-shot CLI use)."""
    done = []
    for _ in range(limit):
        cmd = _claim()
        if not cmd:
            break
        _execute(cmd)
        done.append(db.q1('SELECT name, status, message FROM commands WHERE id=?', (cmd['id'],)))
    return done


def _summ(res):
    if res is None:
        return 'done'
    if isinstance(res, dict):
        return ', '.join('%s: %s' % (k, v) for k, v in res.items() if not isinstance(v, (list, dict)))[:500]
    return str(res)[:500]


def _floor(v, lo):
    """0 (or less) = off; otherwise at least lo minutes."""
    v = int(v or 0)
    return 0 if v <= 0 else max(lo, v)


def interval(name):
    if name == 'BuddySync' and (not config.get('buddies')['enabled'] or not config.feature_enabled('buddies') or
                               not db.q1('SELECT buddy_id FROM buddy_sync WHERE enabled=1 LIMIT 1')):
        return 0
    if config.library_only() and name in DOWNLOAD_COMMANDS:
        return 0
    s, m, d = config.get('search'), config.get('metadata'), config.get('download')
    return {
        'CheckDownloads': max(1, int(d['check_interval_s'] / 60)),
        'RssSync': _floor(s['rss_interval_min'], 10),                       # indexers ban faster RSS polling
        'MissingAlbumSearch': _floor(int(s['missing_search_interval_h'] * 60), 60),
        'RefreshAllArtists': int(m['refresh_interval_h'] * 60),
        'Backup': int(config.get('backup')['interval_days'] * 1440),
    }.get(name, TASKS[name][0])


def _scheduler():
    while True:
        try:
            last = {r['name']: r for r in db.q('SELECT * FROM tasks')}
            for name in TASKS:
                try:
                    iv = interval(name)
                except Exception as e:                 # one bad setting must not stop every other task
                    L.warning('scheduler: bad interval for %s: %s', name, e)
                    continue
                if iv <= 0:
                    continue
                lr = (last.get(name) or {}).get('last_run') or 0
                if time.time() - lr >= iv * 60:
                    if not db.q1("SELECT id FROM commands WHERE name=? AND status IN ('queued','started')", (name,)):
                        enqueue(name, trigger='scheduled')
                        # record a provisional run so a crash loop doesn't re-enqueue every tick
                        db.x('INSERT OR REPLACE INTO tasks(name,interval_min,last_run,last_duration) VALUES(?,?,?,?)',
                             (name, iv, time.time(), (last.get(name) or {}).get('last_duration')))
        except Exception as e:
            L.warning('scheduler: %s', e)
        time.sleep(20)


def start():
    global _started
    if _started:
        return
    _started = True
    # commands interrupted by a restart go back to the queue
    db.x("UPDATE commands SET status='queued', started=NULL WHERE status='started'")
    # first run: don't fire every long task immediately; stagger them
    if not db.q1('SELECT name FROM tasks LIMIT 1'):
        now = time.time()
        for i, name in enumerate(TASKS):
            delay = {'CheckDownloads': 0, 'RssSync': 5, 'RescanLibrary': 2}.get(name, 30 + i * 10)
            db.x('INSERT OR REPLACE INTO tasks(name,interval_min,last_run) VALUES(?,?,?)',
                 (name, interval(name), now - interval(name) * 60 + delay * 60))
    for _ in range(WORKERS):
        threading.Thread(target=_worker, daemon=True).start()
    # Large remote copies must not occupy the workers that check/import NZB downloads.
    threading.Thread(target=_worker, args=(True,), daemon=True, name='buddy-transfers').start()
    threading.Thread(target=_worker, args=('plugin',), daemon=True, name='plugin-downloads').start()
    threading.Thread(target=_worker, args=('soulseek',), daemon=True, name='soulseek-downloads').start()
    threading.Thread(target=_scheduler, daemon=True).start()


def status():
    last = {r['name']: r for r in db.q('SELECT * FROM tasks')}
    out = []
    for name, (_iv, desc) in TASKS.items():
        if config.library_only() and name in DOWNLOAD_COMMANDS:
            continue
        r = last.get(name) or {}
        iv = interval(name)
        out.append({'name': name, 'description': desc, 'interval_min': iv, 'last_run': r.get('last_run'),
                    'last_duration': r.get('last_duration'),
                    'next_run': (r.get('last_run') or time.time()) + iv * 60,
                    'running': name in _running.values()})
    return out


def recent(limit=50):
    return db.q('SELECT * FROM commands ORDER BY id DESC LIMIT ?', (limit,))


# ------------------------------------------------------------------ handlers
@handler('CheckDownloads')
def _check_downloads():
    from . import search
    search.check_downloads()


@handler('RssSync')
def _rss():
    from . import search
    return search.rss_sync()


@handler('MissingAlbumSearch')
def _missing():
    from . import search
    return search.search_missing()


@handler('AlbumSearch')
def _album_search(album_id=None, album_ids=None):
    from . import search
    ids = album_ids or [album_id]
    grabbed = 0
    for i in ids:
        r = search.search_album(i)
        grabbed += 1 if r.get('grabbed') else 0
    return {'albums': len(ids), 'grabbed': grabbed}


@handler('ArtistSearch')
def _artist_search(artist_id):
    from . import search
    rows = db.q('''SELECT al.id FROM albums al WHERE al.artist_id=? AND al.monitored=1
                   AND NOT EXISTS (SELECT 1 FROM track_files f WHERE f.album_id=al.id)''', (artist_id,))
    grabbed = 0
    for r in rows:
        if search.active_download(r['id']):
            continue
        try:
            grabbed += 1 if search.search_album(r['id']).get('grabbed') else 0
        except Exception as e:
            L.warning('search failed: %s', e)
    return {'albums': len(rows), 'grabbed': grabbed}


@handler('RefreshArtist')
def _refresh_artist(artist_id, initial_monitor=None, search=False):
    from . import library
    n = library.refresh_artist(artist_id, initial_monitor)
    if search and not config.library_only():
        enqueue('ArtistSearch', {'artist_id': artist_id}, trigger='add')
    return {'new_albums': n}


@handler('ImportLibraryAlbum')
def _import_library_album(plan):
    from . import library_import
    return library_import.adopt_album(plan)


@handler('ImportLidarr')
def _import_lidarr(plan, search=False):
    from . import lidarr

    def progress(msg):
        db.x("UPDATE commands SET message=? WHERE name='ImportLidarr' AND status='started'", (msg,))
    return lidarr.import_artists(plan, search, progress)


@handler('RefreshAllArtists')
def _refresh_all():
    from . import library
    n = 0
    for a in db.q('SELECT id FROM artists ORDER BY last_refreshed'):
        try:
            library.refresh_artist(a['id'])
            n += 1
        except Exception as e:
            L.warning('refresh failed for artist %s: %s', a['id'], e)
    return {'artists': n}


@handler('RescanLibrary')
def _rescan(artist_id=None):
    from . import library
    ids = [artist_id] if artist_id else [a['id'] for a in db.q('SELECT id FROM artists')]
    files = 0
    for i in ids:
        files += library.scan_artist(i).get('files', 0)
    find_unmapped()
    return {'artists': len(ids), 'files': files}


@handler('RenameArtist')
def _rename(artist_id):
    return _organize(artist_id)


@handler('OrganizeArtist')
def _organize(artist_id):
    from . import importer, library
    r = importer.organize_apply(library.organize_preview(artist_id))
    library.scan_artist(artist_id)
    return r


@handler('OrganizeAll')
def _organize_all():
    from . import importer, library
    moved = removed = 0
    for a in db.q('SELECT id FROM artists ORDER BY sort_name'):
        try:
            r = importer.organize_apply(library.organize_preview(a['id']))
            library.scan_artist(a['id'])
            moved += r['moved']; removed += r['folders_removed']
        except Exception as e:
            L.warning('organize failed for artist %s: %s', a['id'], e)
    return {'files_moved': moved, 'folders_removed': removed}


@handler('ManualImport')
def _manual_import(album_id, path, force=True, file_matches=None, cue_stamp=None):
    from . import importer
    from .util import last_part
    if cue_stamp is not None:
        from . import library
        with library._scan_lock:
            importer.verify_cue(path,cue_stamp)
            r=importer._import_album(album_id,path,last_part(path),force=False,mode='copy')
    else:
        r = importer.import_album(album_id, path, last_part(path), force=force, file_matches=file_matches)
    return {'imported': r['imported'], 'folder': r['folder']}


@handler('MatchedImport')
def _matched_import(download_id, file_matches):
    from . import search
    d = db.q1('SELECT * FROM downloads WHERE id=?', (download_id,))
    if not d or d['status'] != 'importing':
        return {'skipped':'download no longer waiting for import'}
    row, cli = search.clients.get(d['client_id'])
    return search._import(d, d['output_path'], cli if config.get('download')['remove_completed'] else None,
                          file_matches=file_matches)


@handler('PluginDownload')
def _plugin_download(download_id):
    from . import download_plugins
    return download_plugins.download(download_id)


@handler('SoulseekDownload')
def _soulseek_download(download_id):
    from . import soulseek
    return soulseek.start(download_id)


@handler('UpdateCheck')
def _update_check():
    from . import updates
    if not updates.enabled():
        return 'update checks are turned off'
    s = updates.check(force=True)
    if s['error']:
        return 'could not reach GitHub: %s' % s['error']
    return 'Audarr %s is available' % s['latest'] if s['available'] else 'up to date (%s)' % s['current']


@handler('Housekeeping')
def _housekeeping():
    cutoff = time.time() - 30 * 86400
    db.x('DELETE FROM logs WHERE time<?', (cutoff,))
    db.x('DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 20000)')
    db.x("DELETE FROM commands WHERE ended<? AND status IN ('completed','failed')", (time.time() - 7 * 86400,))
    db.x("DELETE FROM downloads WHERE status IN ('imported','failed','removed') AND updated<?", (time.time() - 30 * 86400,))
    m = config.get('media')
    removed = 0
    if m.get('recycle_bin') and os.path.isdir(m['recycle_bin']) and m.get('recycle_bin_days'):
        lim = time.time() - m['recycle_bin_days'] * 86400
        for p in glob.glob(os.path.join(m['recycle_bin'], '*')):
            try:
                if os.path.getmtime(p) < lim:
                    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
                    removed += 1
            except OSError:
                pass
    db.conn().execute('PRAGMA optimize')
    return {'recycle_removed': removed}


@handler('Backup')
def backup(manual=False, label=''):
    d = config.path('Backups', 'manual' if manual else 'scheduled')
    os.makedirs(d, exist_ok=True)
    stem = 'audarr_backup_%s%s' % (time.strftime('%Y.%m.%d_%H.%M.%S'), label)
    name, n = os.path.join(d, stem + '.zip'), 2
    while os.path.exists(name):                        # never overwrite (two backups in the same second)
        name = os.path.join(d, '%s_%d.zip' % (stem, n)); n += 1
    tmpdb = config.path('backup.db.tmp')
    src = sqlite3.connect(config.path('audarr.db'))
    dst = sqlite3.connect(tmpdb)
    src.backup(dst)
    dst.close(); src.close()
    with zipfile.ZipFile(name, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(tmpdb, 'audarr.db')
        z.write(config.path('config.json'), 'config.json')
        for kind in ('Albums','Artists'):
            for cover in glob.glob(config.path('Artwork',kind,'*.jpg')):
                if os.path.isfile(cover):
                    z.write(cover, 'Artwork/'+kind+'/'+os.path.basename(cover))
        from . import sleeve_notes
        for relative,raw in sleeve_notes.backup_files().items():z.writestr(relative,raw)
    os.remove(tmpdb)
    keep = time.time() - config.get('backup')['retention_days'] * 86400
    for p in glob.glob(config.path('Backups', 'scheduled', '*.zip')):
        if os.path.getmtime(p) < keep:
            os.remove(p)
    return {'file': os.path.basename(name)}


def find_unmapped():
    """Root-folder sub-folders that belong to no artist (for Library Import)."""
    from .util import norm
    known = {norm(os.path.basename(a['path'])) for a in db.q('SELECT path FROM artists')}
    known_paths = {a['path'] for a in db.q('SELECT path FROM artists')}
    known_paths.update(a['source_path'] for a in db.q('SELECT source_path FROM albums WHERE source_path IS NOT NULL'))
    with db.tx() as c:
        c.execute("DELETE FROM unmapped_folders WHERE kind='artist'")
        for rf in db.q('SELECT * FROM root_folders'):
            try:
                entries = os.listdir(rf['path'])
            except OSError:
                continue
            for e in entries:
                p = os.path.join(rf['path'], e)
                if e.startswith('.') or not os.path.isdir(p) or p in known_paths or norm(e) in known:
                    continue
                c.execute('INSERT OR REPLACE INTO unmapped_folders(path,root_folder_id,kind,artist_id,files,found) '
                          'VALUES(?,?,?,?,?,?)', (p, rf['id'], 'artist', None, None, time.time()))


@handler('RipFinalize')
def _rip_finalize(job_id):
    from . import ripping
    try:
        return ripping.finalize(job_id)
    except Exception as e:
        db.update('rip_jobs', job_id, {'state': 'failed', 'message': str(e)[:400], 'updated': time.time()})
        raise


@handler('EmbedArtwork')
def _embed_artwork(album_id,job_token,cover_hash):
    from . import artwork_embedding
    return artwork_embedding.run(album_id,job_token,cover_hash)


@handler('BuddyArtistCopy')
def _buddy_artist_copy(artists,settings,report_id):
    from . import buddy_batch
    return buddy_batch.run(artists,settings,report_id)


@handler('LibraryHealthScan')
def _library_health_scan():
    from . import library_health
    return library_health.scan()


@handler('BuddySync')
def _buddy_sync(buddy_id=None):
    from . import buddy_sync
    return buddy_sync.run(buddy_id)
