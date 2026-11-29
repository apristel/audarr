"""Restore a backup: check the zip, stage it, restart Audarr; the files are swapped in at startup before the
database is opened. The current state is backed up first, so a restore can itself be undone."""
import io
import json
import os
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
    names = set(z.namelist())
    if 'audarr.db' not in names:
        raise ValueError('that zip is not an Audarr backup (no audarr.db inside)')
    raw_db = z.read('audarr.db')
    cfg = None
    if 'config.json' in names:
        try:
            cfg = json.loads(z.read('config.json'))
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


def stage(data):
    raw_db, cfg, info = _check(data)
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
