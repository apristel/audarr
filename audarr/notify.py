"""Connections: Webhook (JSON POST) and Plex (library refresh after import). Failures never break an import."""
import threading
import urllib.parse

from . import db
from .util import http, HttpError, log

L = log('notify')
KINDS = ['webhook', 'plex']


def _payload(event, album_id=None, **kw):
    al = db.q1('SELECT al.id, al.title, al.mbid, al.release_date, ar.id artist_id, ar.name artist, ar.mbid artist_mbid, ar.path '
               'FROM albums al JOIN artists ar ON ar.id=al.artist_id WHERE al.id=?', (album_id,)) if album_id else None
    p = {'eventType': event, 'instance': 'Audarr'}
    if al:
        p.update({'artist': {'id': al['artist_id'], 'name': al['artist'], 'mbid': al['artist_mbid'], 'path': al['path']},
                  'album': {'id': al['id'], 'title': al['title'], 'mbid': al['mbid'],
                            'year': (al['release_date'] or '')[:4]}})
    p.update(kw)
    return p


def _send_one(n, event, payload):
    s = db.jload(n['settings'], {})
    if n['kind'] == 'webhook':
        http(s['url'], data=payload, method=s.get('method') or 'POST', timeout=15,
             headers={'Authorization': s['auth_header']} if s.get('auth_header') else None)
    elif n['kind'] == 'plex' and event in ('import', 'test'):
        base = s['url'].rstrip('/')
        tok = urllib.parse.quote(s.get('token', ''))
        secs = http('%s/library/sections?X-Plex-Token=%s' % (base, tok), timeout=15) or {}
        dirs = ((secs.get('MediaContainer') or {}).get('Directory') or []) if isinstance(secs, dict) else []
        music = [d for d in dirs if d.get('type') == 'artist']
        if event == 'test':
            if not dirs:
                raise HttpError('Plex answered but listed no libraries (token?)')
            return {'music_libraries': [d.get('title') for d in music]}
        for d in music:
            http('%s/library/sections/%s/refresh?X-Plex-Token=%s' % (base, d['key'], tok), timeout=15)


def send(event, **kw):
    col = {'grab': 'on_grab', 'import': 'on_import', 'rip': 'on_import', 'failure': 'on_failure'}.get(event)
    rows = db.q('SELECT * FROM notifications WHERE enabled=1 AND %s=1' % col) if col else []
    if not rows:
        return
    payload = _payload(event, **kw)

    def run():
        for n in rows:
            try:
                _send_one(n, event, payload)
            except Exception as e:
                L.warning('notification "%s" failed: %s', n['name'], e)
    threading.Thread(target=run, daemon=True).start()


def test(n):
    return _send_one(n, 'test', {'eventType': 'test', 'instance': 'Audarr', 'message': 'Test from Audarr'}) or {'ok': True}
