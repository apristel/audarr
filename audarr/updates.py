"""Updates: is there a newer Audarr on GitHub, what's in it, and (on Windows) install it in one click.

The check is one anonymous request to GitHub's public API (no account, nothing about this install is sent) once a day,
and can be switched off in Settings > General. On Windows, Install downloads AudarrSetup-<version>.exe from the
GitHub release, checks it against that release's SHA256SUMS.txt, and runs it silently; the installer stops Audarr,
replaces the program files (settings and library are untouched) and starts it again. Docker and source installs get
the exact commands instead: a container can't safely replace itself.
"""
import base64
import hashlib
import json
import os
import re
import secrets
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
_lock = threading.RLock()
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
    _sync_install()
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
        if _install['state'] in ('downloading', 'verifying', 'starting', 'elevating', 'installing'):
            raise ValueError('an update is already being installed')
        _install.clear()
        _install.update(state='downloading', message='Downloading Audarr %s…' % s['latest'], at=time.time(), version=s['latest'], owner_pid=os.getpid())
        _persist_install()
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
        _persist_install()
        got = hashlib.sha256(body).hexdigest()
        if got != want:
            raise RuntimeError('the download does not match its checksum; not installed')
        exe = os.path.join(d, name)
        with open(exe, 'wb') as f:
            f.write(body)
        _install.update(state='starting', message='Starting the installer for Audarr %s…' % lat.get('version'), at=time.time(),
                        receipt=config.path('updates', 'result-'+secrets.token_hex(16)+'.json'))
        _persist_install()
        L.info('update: starting %s', name)
        time.sleep(1.5)                                             # let the page see "starting"
        _launch(exe)
    except Exception as e:
        L.warning('update install failed: %s', e)
        _install.update(state='error', message=str(e)[:300])
        _persist_install()


def _install_file():
    return config.path('update-install.json')


def _persist_install():
    with _lock:
        temporary = _install_file() + '.tmp'
        with open(temporary, 'w', encoding='utf-8') as stream:
            json.dump(_install, stream)
        os.replace(temporary, _install_file())


def _process_running(pid):
    """A supervisor/installer PID only; never enumerate or terminate another process."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return None if ctypes.get_last_error() == 5 else False
    try:
        code = wintypes.DWORD()
        return code.value == 259 if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) else None
    finally:
        kernel.CloseHandle(handle)


def _sync_install():
    with _lock:
        try:
            with open(_install_file(), encoding='utf-8') as stream:
                saved = json.load(stream)
            _install.update(saved)
        except (OSError, ValueError, TypeError):
            pass
        state = _install.get('state')
        if state not in ('downloading', 'verifying', 'starting', 'elevating', 'installing'):
            return
        target = _install.get('version')
        if target and vtuple(config.VERSION) >= vtuple(target):
            _install.update(state='complete', message='Audarr %s is installed.' % config.VERSION)
            _persist_install()
            return
        if state in ('downloading', 'verifying', 'elevating') and _install.get('owner_pid', os.getpid()) != os.getpid():
            _install.update(state='error', message='The download was interrupted by a restart. You can retry the installation.')
            _persist_install()
            return
        receipt = {}
        try:
            with open(_install.get('receipt', ''), encoding='utf-8-sig') as stream:
                receipt = json.load(stream)
        except (OSError, ValueError, TypeError):
            pass
        if receipt.get('state') == 'error':
            _install.update(state='error', message=str(receipt.get('message') or 'The installer failed.')[:300])
        elif receipt.get('state') == 'complete':
            _install.update(state='error', message='The installer finished, but Audarr is still running %s. Restart Audarr; if the version stays the same, run the installer manually.' % config.VERSION)
        elif receipt.get('state') == 'installing':
            _install.update(state='installing', message='Installing Audarr %s. Audarr will restart automatically…' % target)
            if config.WINDOWS and receipt.get('pid') and _process_running(receipt['pid']) is False:
                child = receipt.get('installer_pid')
                if not child or _process_running(child) is False:
                    _install.update(state='error', message='The installer stopped before reporting success. You can retry, or run the downloaded installer manually.')
        elif state == 'elevating' and _install.get('owner_pid') == os.getpid():
            return  # Windows owns the permission prompt until it is approved or cancelled.
        elif time.time() - _install.get('at', 0) > (60 if state == 'starting' else 900):
            _install.update(state='error', message='The installer did not start. You can retry, or run the downloaded installer manually.' if state == 'starting' else 'The update was interrupted. You can retry the installation.')
        _persist_install()


def busy():
    _sync_install()
    return _install['state'] in ('downloading', 'verifying', 'starting', 'elevating', 'installing')


def _ps_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def _supervisor_script(exe, receipt):
    # The supervisor outlives the service and captures the actual installer's exit status.
    # Keep it out of the installation directory: StopRunning replaces that directory.
    return r"""$ErrorActionPreference = 'Stop'
$receipt = RECEIPT
$result = @{state='installing';pid=$PID;installer_pid=0;message='Installing'}
function Save-Result {
 $tmp = $receipt + '.tmp'
 [IO.File]::WriteAllText($tmp, ($result | ConvertTo-Json -Compress), (New-Object Text.UTF8Encoding($false)))
 Move-Item -LiteralPath $tmp -Destination $receipt -Force
}
try {
 Save-Result
 $p = Start-Process -FilePath INSTALLER -ArgumentList '/S' -PassThru -WindowStyle Hidden
 $result.installer_pid = $p.Id
 Save-Result
 $p.WaitForExit()
 if ($p.ExitCode -ne 0) { throw ('Windows installer exited with code ' + $p.ExitCode + '. Retry or run the installer manually.') }
 $result.state = 'complete'; $result.message = 'Installer finished'
} catch {
 $result.state = 'error'; $result.message = $_.Exception.Message
} finally { Save-Result }
""".replace('RECEIPT', _ps_literal(receipt)).replace('INSTALLER', _ps_literal(exe))


def _launch(exe):
    powershell = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    script = _supervisor_script(exe, _install['receipt'])
    encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    arguments = ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-EncodedCommand', encoded]
    if config.WINDOWS_SERVICE:
        # WMI creates the supervisor under the service's existing identity, independently
        # of WinSW's process tree. A detached child alone is still killed by WinSW.
        command = subprocess.list2cmdline([powershell] + arguments)
        launcher = "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=" + _ps_literal(command) + "}; if ($r.ReturnValue -ne 0) { throw ('Could not start installer: Windows error ' + $r.ReturnValue) }"
        try:
            subprocess.run([powershell, '-NoProfile', '-NonInteractive', '-Command', launcher],
                           check=True, capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired:
            # The supervisor may have started just before the launcher timed out.
            # Its receipt (or the handoff deadline) resolves this without a duplicate install.
            return
        except subprocess.CalledProcessError as error:
            details=(error.stderr or b'').decode('utf-8',errors='replace').strip().splitlines()
            raise RuntimeError('Windows could not start the installer. '+(details[0][:180] if details else 'Check WMI and run the downloaded installer manually.')) from None
    else:
        # A declined elevation prompt raises OSError and becomes a retryable error.
        _install.update(state='elevating', message='Approve the Windows administrator prompt to install Audarr.', owner_pid=os.getpid())
        _persist_install()
        os.startfile(powershell, 'runas', subprocess.list2cmdline(arguments))
        _install.update(state='starting', at=time.time(), message='Starting the Windows installer…')
        _persist_install()
