"""Updates: is there a newer Audarr on GitHub, what's in it, and (on Windows) install it in one click.

The check is one anonymous request to GitHub's public API (no account, nothing about this install is sent) once a day,
and can be switched off in Settings > General. On Windows, Install downloads AudarrSetup-<version>.exe from the
GitHub release, checks it against that release's SHA256SUMS.txt, and runs it silently; the installer stops Audarr,
replaces the program files (settings and library are untouched) and starts it again. Docker and source installs get
the exact commands instead: a container can't safely replace itself.
"""
import hashlib
import json
import os
import re
import subprocess
import threading
import time

from . import config
from .util import http, log

L = log('updates')
LATEST = 'https://api.github.com/repos/apristel/audarr/releases/latest'
RELEASES_PAGE = 'https://github.com/apristel/audarr/releases/latest'
IMAGE = 'ghcr.io/apristel/audarr'
_ALLOWED_DL = re.compile(r'^https://(github\.com/apristel/audarr/releases/download/|objects\.githubusercontent\.com/|release-assets\.githubusercontent\.com/)')
_lock = threading.Lock()
_install = {'state': 'idle', 'message': '', 'at': 0}


def _file():
    return config.path('update.json')


def _load():
    try:
        with open(_file(), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save(d):
    tmp = _file() + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(d, f)
    os.replace(tmp, _file())


def vtuple(v):
    """'v0.9.10' -> (0, 9, 10); anything after the numbers ('-beta') sorts before the plain release."""
    m = re.match(r'^\s*v?(\d+(?:\.\d+)*)(.*)$', str(v or ''))
    if not m:
        return (0,)
    nums = tuple(int(x) for x in m.group(1).split('.'))
    nums = nums + (0,) * (4 - len(nums))
    return nums + ((0,) if m.group(2).strip() else (1,))


def kind():
    if config.WINDOWS:
        return 'windows-service' if config.WINDOWS_SERVICE else 'windows'
    if os.path.exists('/.dockerenv') or os.environ.get('AUDARR_DOCKER') == '1':
        return 'docker'
    return 'source'


def enabled():
    return bool(config.get('host').get('update_check', True))


def check(force=False):
    """Ask GitHub for the latest release (at most every 6 hours unless forced). Never raises."""
    st = _load()
    cached = st.get('latest') or {}
    # An upgrade can leave a fresh cache for an older release on the config volume.
    # Retry once per running version, while retaining the normal failure backoff.
    upgraded = vtuple(cached.get('version')) < vtuple(config.VERSION) and st.get('checked_for') != config.VERSION
    if not force and not upgraded and time.time() - st.get('checked', 0) < 6 * 3600 and cached:
        return status()
    try:
        r = http(LATEST, headers={'Accept': 'application/vnd.github+json'}, timeout=20)
        assets = {a['name']: a['browser_download_url'] for a in r.get('assets') or []}
        st.update(checked=time.time(), error='', latest={
            'version': str(r.get('tag_name') or '').lstrip('v'), 'name': r.get('name') or '', 'notes': (r.get('body') or '')[:20000],
            'url': r.get('html_url') or RELEASES_PAGE, 'published': r.get('published_at') or '', 'assets': assets})
    except Exception as e:
        st.update(checked=time.time(), error=str(e)[:200])
        L.info('update check failed: %s', e)
    st['checked_for'] = config.VERSION
    _save(st)
    return status()


def status():
    st = _load()
    lat = st.get('latest') or {}
    cur = config.VERSION
    avail = bool(lat.get('version')) and vtuple(lat['version']) > vtuple(cur)
    k = kind()
    installer = next((n for n in (lat.get('assets') or {}) if re.match(r'^AudarrSetup-[\d.]+\.exe$', n)), None)
    steps = {
        'docker': ['docker pull %s:latest' % IMAGE,
                   'docker compose up -d        # or: docker stop audarr && docker rm audarr, then your usual docker run'],
        'source': ['git pull', 'then restart Audarr (python3 -m audarr)'],
    }.get(k, [])
    return {'current': cur, 'latest': lat.get('version') or None, 'available': avail, 'checked': st.get('checked'),
            'cached_release_older': bool(lat.get('version')) and vtuple(lat['version']) < vtuple(cur),
            'error': st.get('error') or '', 'notes': lat.get('notes') or '', 'name': lat.get('name') or '',
            'url': lat.get('url') or RELEASES_PAGE, 'published': lat.get('published') or '', 'kind': k,
            'can_install': avail and k.startswith('windows') and bool(installer), 'steps': steps,
            'enabled': enabled(), 'install': dict(_install)}


def health_notice():
    s = status()
    if s['enabled'] and s['available']:
        return {'type': 'notice', 'source': 'Updates', 'message': 'Audarr %s is available (you have %s). See System > Updates.' % (s['latest'], s['current']),
                'wikiUrl': '#/system/updates'}
    return None


# ------------------------------------------------------------------ Windows: download, verify, hand over to the installer
def install():
    s = status()
    if not s['can_install']:
        raise ValueError('nothing to install here' if not s['available'] else 'install it the usual way for %s' % s['kind'])
    with _lock:
        if _install['state'] in ('downloading', 'verifying', 'starting'):
            raise ValueError('an update is already being installed')
        _install.update(state='downloading', message='Downloading Audarr %s…' % s['latest'], at=time.time())
    threading.Thread(target=_install_run, args=(_load().get('latest') or {},), daemon=True).start()
    return dict(_install)


def _install_run(lat):
    try:
        assets = lat.get('assets') or {}
        name = next(n for n in assets if re.match(r'^AudarrSetup-[\d.]+\.exe$', n))
        url, sums_url = assets[name], assets.get('SHA256SUMS.txt')
        if not _ALLOWED_DL.match(url) or (sums_url and not _ALLOWED_DL.match(sums_url)):
            raise RuntimeError('the download is not from Audarr\'s GitHub releases; not installed')
        if not sums_url:
            raise RuntimeError('the release has no checksum file, so it is not installed automatically')
        d = config.path('updates')
        os.makedirs(d, exist_ok=True)
        for old in os.listdir(d):
            if old.startswith('AudarrSetup-') and old != name:
                try:
                    os.remove(os.path.join(d, old))
                except OSError:
                    pass
        sums = http(sums_url, timeout=60, raw=True)
        sums = sums[0] if isinstance(sums, tuple) else sums
        want = next((ln.split()[0].lower() for ln in sums.decode('utf-8', 'replace').splitlines()
                     if ln.strip().endswith(name) and len(ln.split()[0]) == 64), None)
        if not want:
            raise RuntimeError('%s is not in the release checksums' % name)
        body = http(url, timeout=600, raw=True)
        body = body[0] if isinstance(body, tuple) else body
        _install.update(state='verifying', message='Checking the download…')
        got = hashlib.sha256(body).hexdigest()
        if got != want:
            raise RuntimeError('the download does not match its checksum; not installed')
        exe = os.path.join(d, name)
        with open(exe, 'wb') as f:
            f.write(body)
        _install.update(state='starting', message='Installing Audarr %s: Audarr restarts in a minute…' % lat.get('version'))
        L.info('update: starting %s', name)
        time.sleep(1.5)                                             # let the page see "starting"
        _launch(exe)
    except Exception as e:
        L.warning('update install failed: %s', e)
        _install.update(state='error', message=str(e)[:300])


def _launch(exe):
    """Start the installer so it outlives Audarr: the installer stops this process (and the service wrapper stops
    its whole process tree), so it is started through a short-lived cmd.exe and has no living parent."""
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if config.WINDOWS_SERVICE:
        # running as a service (LocalSystem): the installer runs elevated without a prompt
        cmd = ['cmd.exe', '/c', 'start', '""', '/b', exe, '/S']
        try:
            subprocess.Popen(cmd, close_fds=True, creationflags=flags | getattr(subprocess, 'CREATE_BREAKAWAY_FROM_JOB', 0))
        except OSError:
            subprocess.Popen(cmd, close_fds=True, creationflags=flags)
    else:
        # runs as the signed-in user: Windows asks once for permission (the installer needs admin rights)
        os.startfile(exe, 'runas', '/S')
