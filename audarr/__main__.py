"""python -m audarr  — starts the API/UI server, the job workers and the scheduler."""
import argparse
import os
import signal
import sys
import time

from . import config, db, jobs, quality
from .util import setup_logging


def seed():
    if not db.q1('SELECT id FROM quality_profiles LIMIT 1'):
        for p in quality.DEFAULT_PROFILES:
            db.insert('quality_profiles', {'name': p['name'], 'items': db.json_dumps(p['items']), 'cutoff': p['cutoff'],
                                           'upgrade_allowed': p['upgrade_allowed']})
    if not db.q1('SELECT id FROM metadata_profiles LIMIT 1'):
        for p in quality.DEFAULT_METADATA_PROFILES:
            db.insert('metadata_profiles', {'name': p['name'], 'primary_types': db.json_dumps(p['primary_types']),
                                            'secondary_types': db.json_dumps(p['secondary_types']),
                                            'release_statuses': db.json_dumps(p['release_statuses'])})


def _bundled_tools():
    """The Windows build ships flac.exe and 7z.exe in a tools folder next to the app; put it on PATH."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for d in (os.path.join(here, 'tools'), os.path.join(os.path.dirname(here), 'tools'),
              os.path.join(here, 'tools', 'songrec'), os.path.join(os.path.dirname(here), 'tools', 'songrec')):
        if os.path.isdir(d):
            os.environ['PATH'] = d + os.pathsep + os.environ.get('PATH', '')


def main(argv=None):
    _bundled_tools()
    ap = argparse.ArgumentParser(prog='audarr')
    ap.add_argument('--config', help='config/data directory (default /config or $AUDARR_CONFIG)')
    ap.add_argument('--port', type=int)
    ap.add_argument('--no-jobs', action='store_true', help='serve the UI/API only (no background work)')
    args = ap.parse_args(argv)
    if args.config:
        config.CONFIG_DIR = os.path.abspath(args.config)
    os.makedirs(config.CONFIG_DIR, exist_ok=True)
    from . import restore
    restored = restore.apply_pending()                     # a backup restore staged before the restart
    cfg = config.load()
    if args.port:
        cfg['host']['port'] = args.port
    db.init(config.path('audarr.db'))
    L = setup_logging(cfg['host']['log_level'])
    seed()
    from . import api   # noqa: F401  (registers routes)
    if restored:
        L.info('Backup restored')
    srv = None
    for attempt in range(20 if os.environ.pop('AUDARR_RESTARTED', None) else 1):
        try:
            srv = api.bind()
            break
        except OSError as e:
            err = e
            time.sleep(0.5)                                # after a restart the old process may still hold the port
    if srv is None:
        e = err
        L.error('Cannot listen on port %s: %s (is another Audarr already running?)', cfg['host']['port'], e)
        sys.exit(1)
    if not args.no_jobs:
        jobs.start()
        from . import buddies
        buddies.start()
        from . import ripping
        ripping.start_local_station()                      # Windows only: rip with this PC's own drive
    try:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    except (ValueError, AttributeError):
        pass
    L.info('Config dir: %s', config.CONFIG_DIR)
    api.serve(srv)


if __name__ == '__main__':
    main()
