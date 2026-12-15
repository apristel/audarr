"""Restore a backup: check the zip, stage it, restart Audarr; the files are swapped in at startup before the
database is opened. The current state is backed up first, so a restore can itself be undone."""
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

from . import config, db
from .util import log

L = log('restore')
STAGE = 'restore-pending'


def _check(data):
    """Return (db bytes, config dict) from a backup zip, or raise ValueError with a plain reason."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError('that file is not a zip')
    names = [n for n in z.namelist() if not n.endswith('/') and '__MACOSX' not in n]
    base = {n: n.replace('\\', '/').rsplit('/', 1)[-1].lower() for n in names}
    dbs = [n for n in names if base[n] == 'audarr.db']
    if not dbs:
        if any(base[n] in ('lidarr.db', 'readarr.db', 'sonarr.db', 'radarr.db', 'prowlarr.db') for n in names):
            app = next(base[n] for n in names if base[n].endswith('arr.db'))[:-3].capitalize()
            raise ValueError('that is a %s backup, not an Audarr one. To bring a Lidarr setup over, use Library Import › '
                             'Import from Lidarr › Lidarr backup file.' % app if app == 'Lidarr' else
                             'that is a %s backup, not an Audarr one' % app)
        shown = ', '.join(sorted(base[n] for n in names)[:6]) or 'nothing'
        raise ValueError('that zip is not an Audarr backup: it has no audarr.db (it contains %s). Audarr backups are '
                         'named audarr_backup_<date>.zip — download one from System › Backup.' % shown)
    dbn = min(dbs, key=len)                                    # also accepts a backup re-zipped inside a folder
    folder = dbn[:len(dbn) - len('audarr.db')]
    raw_db = z.read(dbn)
    cfg = None
    cfgn = next((n for n in names if n.lower() == (folder + 'config.json').lower()), None)
    if cfgn:
        try:
            cfg = json.loads(z.read(cfgn))
        except ValueError:
            raise ValueError('the backup\'s config.json is damaged')
    fd, tmp = tempfile.mkstemp(suffix='.db')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw_db)
        c = sqlite3.connect(tmp)
        try:
            if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('the backup\'s database is damaged')
            ver = int((c.execute("SELECT value FROM meta WHERE key='schema'").fetchone() or [0])[0])
            n = c.execute('SELECT COUNT(*) FROM artists').fetchone()[0]
        except sqlite3.DatabaseError as e:
            raise ValueError('the backup\'s database cannot be read (%s)' % e)
        finally:
            c.close()
    finally:
        os.remove(tmp)
    if ver > db.SCHEMA_VERSION:
        raise ValueError('that backup is from a newer Audarr — update Audarr first')
    return raw_db, cfg, {'schema': ver, 'artists': n}


def _artwork(data):
    covers={};total=0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names=archive.namelist();databases=[name for name in names if name.replace('\\','/').rsplit('/',1)[-1].lower()=='audarr.db']
        prefix=min(databases,key=len)[:-len('audarr.db')]
        for entry in archive.infolist():
            relative=entry.filename[len(prefix):] if entry.filename.startswith(prefix) else ''
            if not re.fullmatch(r'Artwork/(?:Albums|Artists)/[1-9][0-9]{0,15}-[0-9a-f]{16}\.jpg',relative):continue
            total+=entry.file_size
            if entry.file_size>900000 or total>256*1024*1024:raise ValueError('The backup artwork is too large')
            raw=archive.read(entry)
            if not raw.startswith(b'\xff\xd8\xff'):raise ValueError('The backup contains invalid album artwork')
            covers[relative]=raw
    return covers


def stage(data):
    raw_db, cfg, info = _check(data)
    covers = _artwork(data)
    from . import sleeve_notes
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        database=min((n for n in archive.namelist() if n.replace('\\','/').rsplit('/',1)[-1].lower()=='audarr.db'),key=len)
        sleeves=sleeve_notes.restore_files(archive,database[:-len('audarr.db')])
    from . import jobs
    safety = jobs.backup(manual=True, label='_before_restore')['file']                       # undo point
    d = config.path(STAGE)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    with open(os.path.join(d, 'audarr.db'), 'wb') as f:
        f.write(raw_db)
    if cfg is not None:
        with open(os.path.join(d, 'config.json'), 'w', encoding='utf-8') as f:
            json.dump(cfg, f, indent=2)
    for kind in ('Albums','Artists'):os.makedirs(os.path.join(d,'Artwork',kind),exist_ok=True)
    for relative,raw in covers.items():
        with open(os.path.join(d,*relative.split('/')),'wb') as stream:stream.write(raw)
    for relative,raw in sleeves.items():
        destination=os.path.join(d,*relative.split('/'));os.makedirs(os.path.dirname(destination),exist_ok=True)
        with open(destination,'wb') as stream:stream.write(raw)
    L.info('Restore staged (%d artists, schema v%d); restarting. Previous state saved as %s', info['artists'], info['schema'], safety)
    threading.Thread(target=_restart, daemon=True).start()
    return dict(info, safety_backup=safety)


def apply_pending():
    """Called at startup before the database is opened."""
    d = config.path(STAGE)
    src = os.path.join(d, 'audarr.db')
    if not os.path.isfile(src):
        return False
    for ext in ('', '-wal', '-shm'):
        try:
            os.remove(config.path('audarr.db' + ext))
        except FileNotFoundError:
            pass
    shutil.move(src, config.path('audarr.db'))
    if os.path.isfile(os.path.join(d, 'config.json')):
        shutil.move(os.path.join(d, 'config.json'), config.path('config.json'))
    for kind in ('Albums','Artists'):
        current_artwork=config.path('Artwork',kind)
        shutil.rmtree(current_artwork,ignore_errors=True)
        staged_artwork=os.path.join(d,'Artwork',kind)
        if os.path.isdir(staged_artwork):
            os.makedirs(os.path.dirname(current_artwork),exist_ok=True)
            shutil.move(staged_artwork,current_artwork)
    # Validated album notes follow the restored database. Existing change snapshots
    # stay on the config volume; their hashes prevent undo against a different library.
    current_sleeves=config.path('SleeveNotes');shutil.rmtree(current_sleeves,ignore_errors=True)
    staged_sleeves=os.path.join(d,'SleeveNotes')
    if os.path.isdir(staged_sleeves):shutil.move(staged_sleeves,current_sleeves)
    shutil.rmtree(d, ignore_errors=True)
    return True


def _restart():
    time.sleep(1.5)                                                 # let the HTTP answer go out
    args = [sys.executable, '-m', 'audarr'] + sys.argv[1:]
    os.environ['AUDARR_RESTARTED'] = '1'
    if os.name != 'nt':
        os.execv(sys.executable, args)                              # same process (Docker PID 1 stays)
    if config.WINDOWS_SERVICE:
        os._exit(1)                                                 # the service wrapper restarts it in 10 s
    subprocess.Popen(args, cwd=os.getcwd(), close_fds=True,
                     creationflags=getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    os._exit(0)
