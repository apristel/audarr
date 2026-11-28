"""python -m audarr  — starts the API/UI server, the job workers and the scheduler."""
import argparse
import os
import signal
import sys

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


def main(argv=None):
    ap = argparse.ArgumentParser(prog='audarr')
    ap.add_argument('--config', help='config/data directory (default /config or $AUDARR_CONFIG)')
    ap.add_argument('--port', type=int)
    ap.add_argument('--no-jobs', action='store_true', help='serve the UI/API only (no background work)')
    args = ap.parse_args(argv)
    if args.config:
        config.CONFIG_DIR = os.path.abspath(args.config)
    os.makedirs(config.CONFIG_DIR, exist_ok=True)
    cfg = config.load()
    if args.port:
        cfg['host']['port'] = args.port
    db.init(config.path('audarr.db'))
    L = setup_logging(cfg['host']['log_level'])
    seed()
    from . import api   # noqa: F401  (registers routes)
    try:
        srv = api.bind()
    except OSError as e:
        L.error('Cannot listen on port %s: %s (is another Audarr already running?)', cfg['host']['port'], e)
        sys.exit(1)
    if not args.no_jobs:
        jobs.start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    L.info('Config dir: %s', config.CONFIG_DIR)
    api.serve(srv)


if __name__ == '__main__':
    main()
