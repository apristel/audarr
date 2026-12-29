"""HTTP server: REST API (/api/v1/...), the web UI, login, cover cache. Pure stdlib (ThreadingHTTPServer)."""
import datetime
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import time
import traceback
from tempfile import NamedTemporaryFile
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import (buddies, clients, config, db, discover, importer, indexers, jobs, library, metadata, music_sources, naming, notify, quality, search, two_factor, youtube_oauth)
from .util import HttpError, http, inside, last_part, log, norm

L = log('api')
WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
STARTED = time.time()
ROUTES = []
STATIC_TYPES = {'.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml',
                '.png': 'image/png', '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.json': 'application/json',
                '.webmanifest': 'application/manifest+json', '.exe': 'application/vnd.microsoft.portable-executable'}


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status


def route(method, pattern):
    rx = re.compile('^' + re.sub(r'\{(\w+)\}', r'(?P<\1>[^/]+)', pattern) + '$')

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn
    return deco


def _int(v, d=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def need(body, *keys):
    for k in keys:
        if body.get(k) in (None, ''):
            raise ApiError(400, '%s is required' % k)


# ================================================================== auth
def _sign(user, exp):
    h = config.get('host')
    sec = (h['session_secret'] + '|' + (h.get('password_hash') or '') + ('|' + two_factor.revision() if two_factor.revision() else '')).encode()
    return hmac.new(sec, ('%s|%d' % (user, exp)).encode(), hashlib.sha256).hexdigest()


_FAILS = {}                                          # ip -> [failure times]; 10 failures in 15 min locks that address
_CHALLENGES = {}                                     # short-lived password-verified logins; never an app session


def _login_csrf_token():
    value = secrets.token_urlsafe(32) + '.' + str(int(time.time()) + 1800)
    signature = hmac.new(config.get('host')['session_secret'].encode(), ('login-csrf|' + value).encode(), hashlib.sha256).hexdigest()
    return value + '.' + signature


def _valid_login_csrf(token):
    if not isinstance(token, str) or len(token) > 200:
        return False
    try:
        nonce, expiry, signature = token.split('.')
        if not nonce or not time.time() < int(expiry) <= time.time() + 1800:
            return False
        expected = hmac.new(config.get('host')['session_secret'].encode(), ('login-csrf|' + nonce + '.' + expiry).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError):
        return False


def _locked(ip):
    now = time.time()
    _FAILS[ip] = [t for t in _FAILS.get(ip, []) if now - t < 900]
    return len(_FAILS[ip]) >= 10


def make_session(user):
    exp = int(time.time()) + 30 * 86400
    return '%s|%d|%s' % (urllib.parse.quote(user), exp, _sign(user, exp))


def valid_session(cookie):
    try:
        user, exp, sig = cookie.split('|')
        user = urllib.parse.unquote(user)
        exp = int(exp)
        return (exp > time.time() and user == config.get('host')['username']
                and hmac.compare_digest(sig, _sign(user, exp)))
    except (ValueError, AttributeError):
        return False


def is_local(ip):
    try:
        a = ipaddress.ip_address(ip)
        return a.is_private or a.is_loopback or a.is_link_local
    except ValueError:
        return False


# ================================================================== handler
class Handler(BaseHTTPRequestHandler):
    server_version = 'Audarr'
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _forwarded(self):
        """Addresses named by proxy headers — believed only when the connection itself comes from the home network (the
        proxy). A visitor can write these headers too, so they can only ever make a request look LESS local."""
        if not is_local(self.client_address[0]):
            return []
        out = [x.strip() for x in (self.headers.get('X-Forwarded-For') or '').split(',') if x.strip()]
        out += [(self.headers.get(k) or '').strip() for k in ('X-Real-IP', 'CF-Connecting-IP')]
        return [x for x in out if x]

    def _client_ip(self):
        """The visitor's address, for messages and lockouts: Cloudflare's, else the one the nearest proxy added."""
        if is_local(self.client_address[0]):
            cf = (self.headers.get('CF-Connecting-IP') or '').strip()
            xff = [x.strip() for x in (self.headers.get('X-Forwarded-For') or '').split(',') if x.strip()]
            return cf or (xff[-1] if xff else '') or (self.headers.get('X-Real-IP') or '').strip() or self.client_address[0]
        return self.client_address[0]

    def _is_local(self):
        """On the home network: the connection AND every forwarded address are private (so a proxied internet visitor,
        or a forged header behind a proxy, never counts as home)."""
        return is_local(self.client_address[0]) and all(is_local(x) for x in self._forwarded())

    def _cookies(self):
        out = {}
        for part in (self.headers.get('Cookie') or '').split(';'):
            if '=' in part:
                k, v = part.strip().split('=', 1)
                out[k] = urllib.parse.unquote(v)
        return out

    def _api_key_ok(self):
        key = self.headers.get('X-Api-Key') or urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('apikey', [''])[0]
        return bool(key) and hmac.compare_digest(key, config.get('host')['api_key'])

    def _authed(self, api):
        h = config.get('host')
        if self._api_key_ok():
            return True
        if two_factor.enabled():
            return valid_session(self._cookies().get('audarr_session', ''))
        if h['auth_method'] == 'none' or not h.get('password_hash'):
            return self._is_local()                         # no login configured: home network only, never the internet
        if h['auth_required'] == 'disabled_for_local' and self._is_local():
            return True
        if h['auth_method'] == 'basic':
            import base64
            auth = self.headers.get('Authorization') or ''
            if auth.startswith('Basic '):
                try:
                    u, p = base64.b64decode(auth[6:]).decode().split(':', 1)
                    return u == h['username'] and config.check_password(p, h['password_hash'])
                except Exception:
                    return False
            return False
        return valid_session(self._cookies().get('audarr_session', ''))

    def _send(self, status, body, ctype='application/json', headers=None):
        # Rejecting a request before reading its body requires closing the
        # connection. On Windows, closing with unread data can reset the socket
        # before the client receives the response, so finish it gracefully.
        early_rejection = (status >= 400 and not getattr(self, '_body_consumed', False)
                           and (_int(self.headers.get('Content-Length'), 0) > 0
                                or bool(self.headers.get('Transfer-Encoding'))))
        if early_rejection:
            self.close_connection = True
        if isinstance(body, (dict, list)) or body is None:
            body = json.dumps(body, default=str).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        if early_rejection:
            self.send_header('Connection', 'close')
        path = self._path()
        if path in ('/login', '/api/v1/login') or path.startswith(('/api/v1/security/two-factor',
                                                                 '/api/v1/music/identify/history')):
            self.send_header('Cache-Control', 'no-store')
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)
        if early_rejection:
            self._finish_early_rejection()

    def _finish_early_rejection(self):
        # Deliver the response first; then discard only a small, time-bounded
        # amount already in flight. Never parse or process the rejected body.
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + 0.1
            remaining = 64 * 1024
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                self.connection.settimeout(timeout)
                data = self.connection.recv(min(remaining, 8192))
                if not data:
                    break
                remaining -= len(data)
        except OSError:
            pass

    def _body(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            raise ApiError(400, 'bad Content-Length')
        if not n:
            return {}
        ct = self.headers.get('Content-Type') or ''
        cap = (1 << 30) if ('zip' in ct or 'octet-stream' in ct) else (32 << 20)   # backup zips up to 1 GB, JSON 32 MB
        if n < 0 or n > cap:
            self.close_connection = True
            raise ApiError(413, 'request too large (limit %d MB)' % (cap >> 20))
        raw = self.rfile.read(n)
        self._body_consumed = True
        if 'application/zip' in ct or 'application/octet-stream' in ct:
            return {'_raw': raw}
        if 'application/x-www-form-urlencoded' in ct:
            return {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
        try:
            body = json.loads(raw or b'{}')
        except ValueError:
            raise ApiError(400, 'invalid JSON body')
        if not isinstance(body, dict):
            raise ApiError(400, 'the request body must be a JSON object')
        return body

    def _path(self):
        p = urllib.parse.urlsplit(self.path).path
        base = config.get('host')['url_base'].rstrip('/')
        if base and p.startswith(base):
            p = p[len(base):] or '/'
        return p

    def do_GET(self):
        self._dispatch('GET')

    def do_HEAD(self):
        self._dispatch('GET')

    def do_POST(self):
        self._dispatch('POST')

    def do_PUT(self):
        self._dispatch('PUT')

    def do_DELETE(self):
        self._dispatch('DELETE')

    def _dispatch(self, method):
        self._body_consumed = False
        path = self._path()
        query = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
        try:
            if path.startswith('/rest/'):
                return self._music_assistant(method,path,query)
            if path in ('/login', '/api/v1/login') and method == 'POST':
                return self._login()
            if path == '/logout':
                return self._send(302, '', headers={'Location': config.get('host')['url_base'] + '/login',
                                                    'Set-Cookie': 'audarr_session=; Path=/; Max-Age=0'})
            if path == '/login':
                return self._static('login.html')
            if path in ('/app.css', '/logo.svg', '/manifest.webmanifest', '/sw.js') or path.startswith('/icons/'):
                return self._static(path.lstrip('/'))         # public: the login page and app install need them
            if path == '/ping':
                return self._send(200, {'status': 'OK'})
            if path == '/api/v1/rip/pair' and method == 'POST':
                from . import ripping
                try:
                    return self._send(200, ripping.pair(self._body()))
                except ValueError as e:
                    return self._send(403, {'error': str(e)})
            if path == '/rip/AudarrRipper.exe':
                # one identical program for everyone (a per-download file looks like malware to antivirus)
                with open(os.path.join(WEB, 'AudarrRipper.exe'), 'rb') as f:
                    return self._send(200, f.read(), 'application/vnd.microsoft.portable-executable',
                                      {'Cache-Control': 'no-cache', 'Content-Disposition': 'attachment; filename="AudarrRipper.exe"'})
            if re.match(r'^/api/v1/rip/agent/(hello|disc|next|progress|track|done)$', path):
                return self._rip_agent(method, path, query)
            api = path.startswith('/api/')
            if api and method in ('POST', 'PUT', 'DELETE') and not self._api_key_ok():
                site = (self.headers.get('Sec-Fetch-Site') or '').lower()
                ctype = (self.headers.get('Content-Type') or '').lower()
                if site == 'cross-site' or ctype.startswith(('application/x-www-form-urlencoded', 'multipart/form-data', 'text/plain')):
                    return self._send(403, {'error': 'cross-site request refused (use the X-Api-Key header for scripts)'})
            if not self._authed(api):
                h = config.get('host')
                if (h['auth_method'] == 'none' or not h.get('password_hash')) and not self._is_local():
                    msg = ('Audarr has no login set, so it only answers on your home network. Set a username and '
                           'password in Settings > General (from home), then try again.')
                    return self._send(403, {'error': msg} if api else
                                      '<!doctype html><meta name=viewport content="width=device-width"><body style="font:16px system-ui;'
                                      'background:#1b1e23;color:#e6e9ee;padding:40px;max-width:520px;margin:auto"><h2>Audarr</h2><p>%s</p>' % msg,
                                      'application/json' if api else 'text/html; charset=utf-8')
                if api:
                    return self._send(401, {'error': 'Unauthorized'})
                return self._send(302, '', headers={'Location': config.get('host')['url_base'] + '/login'})
            if not api:
                return self._static(path.lstrip('/') or 'index.html')
            audio = re.fullmatch(r'/api/v1/playback/track/(\d+)/stream', path)
            if audio and method == 'GET':
                from . import playback
                return playback.stream(self, int(audio[1]))
            if path == '/api/v1/music/identify' and method == 'POST':
                return self._identify_song()
            for m, rx, fn in ROUTES:
                if m == method:
                    mt = rx.match(path[len('/api/v1'):])
                    if mt:
                        feature=('discover' if path.startswith('/api/v1/discover') else 'calendar' if path=='/api/v1/calendar' else
                                 'youtube' if path.startswith(('/api/v1/music/youtube','/api/v1/music/collections')) else
                                 'rip' if path.startswith('/api/v1/rip') else None)
                        if feature and not config.feature_enabled(feature):
                            raise ApiError(409,'This feature is off in Library Only settings (Settings > Library Only).')
                        body = self._body() if method in ('POST', 'PUT', 'DELETE') else {}
                        res = fn(self, query, body, **mt.groupdict())
                        if isinstance(res, tuple) and len(res) == 3 and isinstance(res[0], bytes):
                            return self._send(200, res[0], res[1], res[2])
                        return self._send(201 if method == 'POST' and isinstance(res, dict) and res.get('_created') else 200, res)
            return self._send(404, {'error': 'Not found: %s %s' % (method, path)})
        except ApiError as e:
            return self._send(e.status, {'error': str(e)})
        except (ValueError, KeyError, importer.ImportBlocked) as e:
            return self._send(400, {'error': str(e)})
        except HttpError as e:
            return self._send(502, {'error': str(e)})
        except sqlite3.IntegrityError as e:
            msg = str(e)
            return self._send(409, {'error': 'that already exists' if 'UNIQUE' in msg else 'missing or invalid field (%s)' % msg})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            L.error('API error %s %s: %s\n%s', method, path, e, traceback.format_exc(limit=6))
            return self._send(500, {'error': 'Internal error: %s' % e})

    def _music_assistant(self, method, path, query):
        from . import music_assistant as ma, playback
        def response(data=None,error=None):
            body={'status':'failed' if error else 'ok','version':'1.16.1','type':'audarr','serverVersion':config.VERSION,'openSubsonic':True}
            if error:body['error']={'code':error[0],'message':error[1]}
            if data:body.update(data)
            return self._send(200,{'subsonic-response':body},headers={'Cache-Control':'no-store'})
        if method!='GET' or not self._is_local() or not ma.authorized(query):return response(error=(40,'Access denied'))
        command=path[6:].removesuffix('.view')
        if command=='stream':
            try:return playback.stream(self,ma._numeric(query.get('id'),'t'))
            except ValueError:return response(error=(70,'Song not found'))
        if command=='getCoverArt':
            try:
                value=query.get('id','');identity=ma._numeric(value,value[:1])
                if value.startswith('b'):data,ctype,headers=cover_album(self,{}, {},str(identity))
                elif value.startswith('a'):data,ctype,headers=cover_artist(self,{}, {},str(identity))
                else:raise ValueError()
                return self._send(200,data,ctype,headers)
            except (ValueError,ApiError):return response(error=(70,'Artwork not found'))
        try:return response(ma.dispatch(command,query))
        except (ValueError,TypeError,KeyError):return response(error=(70,'Item not found or operation not supported'))

    def _identify_song(self):
        from . import recognition

        length = _int(self.headers.get('Content-Length'), 0)
        audio_format = recognition.FORMATS.get(self.headers.get_content_type())
        if self.headers.get('Transfer-Encoding') or length <= 0 or length > recognition.MAX_BYTES or not audio_format:
            self.close_connection = True
            if length > recognition.MAX_BYTES:
                raise ApiError(413, 'The recording is too large. Try a shorter sample.')
            if not audio_format:
                raise ApiError(415, 'This browser’s audio format is unsupported.')
            raise ApiError(400, 'A microphone recording is required.')
        ffmpeg, songrec = recognition.tools()
        if not ffmpeg or not songrec:
            self.close_connection = True
            raise ApiError(503, 'Song recognition requires FFmpeg and SongRec on the Audarr server.')
        if not recognition.SLOTS.acquire(blocking=False):
            self.close_connection = True
            raise ApiError(429, 'Song recognition is busy. Try again in a moment.')
        try:
            previous_timeout = self.connection.gettimeout()
            self.connection.settimeout(10)
            try:
                sample = self.rfile.read(length)
                self._body_consumed = True
            except TimeoutError as error:
                self.close_connection = True
                raise ApiError(408, 'The recording took too long to upload.') from error
            finally:
                self.connection.settimeout(previous_timeout)
            if len(sample) != length:
                self.close_connection = True
                raise ApiError(400, 'The recording upload was incomplete.')
            track = recognition.identify(sample, audio_format, ffmpeg, songrec)
            if track:
                recognition.save_match(track)
            return self._send(200, {'track': track, 'matches': recognition.library_matches(track) if track else []},
                              headers={'Cache-Control': 'no-store'})
        except recognition.RecognitionError as error:
            raise ApiError(error.status, str(error)) from error
        finally:
            recognition.SLOTS.release()

    def _rip_agent(self, method, path, query):
        from . import ripping
        tok = self.headers.get('X-Rip-Token') or query.get('t')
        agent = ripping.agent_by_token(tok)
        if not agent:
            return self._send(401, {'error': 'unknown ripping station — add it again in Audarr > Rip CD'})
        sub = path[len('/api/v1/rip/agent/'):]
        if sub == 'track' and method == 'POST':
            return self._send(200, ripping.upload_track(agent, query, self.rfile, int(self.headers.get('Content-Length') or 0)))
        body = self._body() if method == 'POST' else {}
        fn = {('POST', 'hello'): ripping.hello, ('POST', 'disc'): ripping.disc, ('POST', 'progress'): ripping.progress,
              ('POST', 'done'): ripping.done}.get((method, sub))
        if fn:
            return self._send(200, fn(agent, body))
        if (method, sub) == ('GET', 'next'):
            return self._send(200, ripping.next_action(agent))
        return self._send(404, {'error': 'unknown agent call'})

    def _login(self):
        b = self._body()
        origin = self.headers.get('Origin')
        hosts = {(self.headers.get('Host') or '').lower()}
        if is_local(self.client_address[0]):
            forwarded_host = (self.headers.get('X-Forwarded-Host') or '').split(',')[0].strip().lower()
            if forwarded_host:
                hosts.add(forwarded_host)
        cross_site = ((self.headers.get('Sec-Fetch-Site') or '').lower() == 'cross-site'
                      or (origin and urllib.parse.urlsplit(origin).netloc.lower() not in hosts))
        token = b.get('login_csrf')
        token_ok = (_valid_login_csrf(token) and hmac.compare_digest(token.encode(), self._cookies().get('audarr_login_csrf', '').encode()))
        if (token is not None and not token_ok) or (cross_site and not token_ok):
            return self._send(403, {'error': 'This sign-in page expired or could not be verified. Refresh the page and try again.'})
        with config._lock:
            return self._login_locked(b)

    def _session_cookie(self, remember=True):
        host = config.get('host')
        secure = '; Secure' if (self.headers.get('X-Forwarded-Proto') == 'https' or 'https' in self.headers.get('CF-Visitor', '')) else ''
        return 'audarr_session=%s; Path=%s; HttpOnly; SameSite=Lax%s%s' % (
            urllib.parse.quote(make_session(host['username'])), '/', secure,
            '; Max-Age=%d' % (30 * 86400) if remember else '')

    def _login_locked(self, b):
        h = config.get('host')
        ip = self._client_ip()
        if _locked(ip):
            return self._send(429, {'error': 'Too many failed sign-ins — try again in 15 minutes'})
        now = time.time()
        for token in list(_CHALLENGES):
            if _CHALLENGES[token]['expires'] < now:
                _CHALLENGES.pop(token, None)
        remember = b.get('remember') not in (False, 'false', '0', '', None) if 'remember' in b else True
        authenticated = False
        if b.get('challenge'):
            token = b['challenge'] if isinstance(b['challenge'], str) else ''
            pending = _CHALLENGES.get(token)
            if (two_factor.enabled() and pending and pending['ip'] == ip and pending['attempts'] < 5
                    and hmac.compare_digest(pending['fingerprint'], two_factor.fingerprint())):
                pending['attempts'] += 1
                authenticated = two_factor.verify(b.get('code'))
                remember = pending['remember']
                if authenticated or pending['attempts'] >= 5:
                    _CHALLENGES.pop(token, None)
        elif (isinstance(b.get('password'), str) and b.get('username') == h['username']
              and config.check_password(b['password'], h['password_hash'])):
            if two_factor.enabled():
                if len(_CHALLENGES) >= 1000:
                    _CHALLENGES.pop(next(iter(_CHALLENGES)))
                token = secrets.token_urlsafe(32)
                _CHALLENGES[token] = {'expires': now+300, 'ip': ip, 'remember': remember,
                                      'fingerprint': two_factor.fingerprint(), 'attempts': 0}
                return self._send(200, {'two_factor_required': True, 'challenge': token, 'expires_in': 300})
            authenticated = True
        if authenticated:
            ck = self._session_cookie(remember)
            if 'json' in (self.headers.get('Content-Type') or ''):
                return self._send(200, {'ok': True}, headers={'Set-Cookie': ck})
            return self._send(302, '', headers={'Location': h['url_base'] + '/', 'Set-Cookie': ck})
        _FAILS.setdefault(ip, []).append(time.time())
        L.warning('Failed sign-in from %s', ip)
        time.sleep(1)
        if 'json' in (self.headers.get('Content-Type') or ''):
            return self._send(401, {'error': 'Invalid or expired verification code. Try again or start over.' if b.get('challenge') else 'Invalid username or password'})
        return self._send(302, '', headers={'Location': h['url_base'] + '/login?failed=1'})

    def _static(self, rel):
        rel = rel.split('?')[0]
        full = os.path.realpath(os.path.join(WEB, rel))
        if not inside(full, os.path.realpath(WEB)) or not os.path.isfile(full):
            full = os.path.join(WEB, 'index.html')            # SPA fallback (deep links)
        # fixed table first: on Windows mimetypes reads the registry, where .js is often "text/plain", and with
        # X-Content-Type-Options: nosniff the browser would then refuse to run the app's scripts
        ctype = STATIC_TYPES.get(os.path.splitext(full)[1].lower()) or mimetypes.guess_type(full)[0] or 'application/octet-stream'
        with open(full, 'rb') as f:
            data = f.read()
        headers = {}
        if full.endswith('index.html') or full.endswith('login.html'):
            data = data.replace(b'__URL_BASE__', config.get('host')['url_base'].encode())
            # cache-busting: scripts/styles are versioned by their newest change, so updates show up immediately
            v = int(max(os.path.getmtime(os.path.join(WEB, f)) for f in os.listdir(WEB) if f.endswith(('.js', '.css'))))
            data = data.replace(b'__V__', str(v).encode())
            cache = 'no-cache'
            if full.endswith('login.html'):
                token = self._cookies().get('audarr_login_csrf', '')
                if not _valid_login_csrf(token):
                    token = _login_csrf_token()
                data = data.replace(b'__LOGIN_CSRF__', token.encode())
                secure = '; Secure' if (self.headers.get('X-Forwarded-Proto') == 'https' or 'https' in self.headers.get('CF-Visitor', '')) else ''
                headers['Set-Cookie'] = 'audarr_login_csrf=%s; Path=/; Max-Age=1800; HttpOnly; SameSite=Lax%s' % (token, secure)
        elif full.endswith(('sw.js', '.webmanifest')):
            cache = 'no-cache'                                # service worker updates must be picked up at once
        else:
            cache = 'public, max-age=300'
        self._send(200, data, ctype + ('; charset=utf-8' if ctype.startswith('text') or 'javascript' in ctype else ''),
                   {**headers, 'Cache-Control': cache})


# ================================================================== two-factor authentication
@route('GET', '/security/two-factor')
def two_factor_status(h, q, b):
    return two_factor.status()


@route('POST', '/security/two-factor/{action}')
def two_factor_manage(h, q, b, action):
    if action not in ('start', 'confirm', 'cancel', 'disable', 'recovery'):
        raise ApiError(404, 'Unknown two-factor action')
    with config._lock:
        ip = h._client_ip()
        if _locked(ip):
            raise ApiError(429, 'Too many failed attempts — try again in 15 minutes')
        try:
            if action == 'start':
                return two_factor.start(b.get('password'))
            if action == 'cancel':
                two_factor.cancel(b.get('setup_token'))
                return {'ok': True}
            if action == 'confirm':
                result = {'recovery_codes': two_factor.confirm(b.get('setup_token'), b.get('code'))}
            else:
                result = two_factor.manage(action, b.get('password'), b.get('code'))
        except ValueError as error:
            _FAILS.setdefault(ip, []).append(time.time())
            raise ApiError(400, str(error))
        return json.dumps({**two_factor.status(), **result}).encode(), 'application/json', {'Set-Cookie': h._session_cookie()}


# ================================================================== system
def _learn_public_url(h):
    """Remember the https address Audarr is reached at through the owner's proxy (Cloudflare / IIS / nginx), so 'Install
    app' on the LAN http address can offer it. Only from signed-in requests arriving through a proxy on the home network."""
    if not is_local(h.client_address[0]):
        return
    https = (h.headers.get('X-Forwarded-Proto') or '').lower() == 'https' or 'https' in (h.headers.get('CF-Visitor') or '')
    host = (h.headers.get('X-Forwarded-Host') or h.headers.get('Host') or '').split(',')[0].strip()
    if not https or not re.match(r'^[A-Za-z0-9.-]+(:\d+)?$', host) or is_local(host.split(':')[0]):
        return
    url = 'https://' + host + config.get('host')['url_base']
    if config.get('host').get('public_url') != url:
        config.update('host', {'public_url': url})


@route('GET', '/system/status')
def system_status(h, q, b):
    from . import artwork
    import platform
    import sys
    try:
        _learn_public_url(h)
    except Exception:
        pass
    return {'publicUrl': config.get('host').get('public_url') or '',
            'appName': 'Audarr', 'instanceName': config.get('host')['instance_name'], 'version': config.VERSION,
            'artworkRevision': artwork.revision(), 'startTime': STARTED, 'uptime': time.time() - STARTED, 'python': sys.version.split()[0],
            'os': platform.platform(), 'configDir': config.CONFIG_DIR, 'urlBase': config.get('host')['url_base'],
            'database': os.path.getsize(config.path('audarr.db')) if os.path.exists(config.path('audarr.db')) else 0,
            'authentication': config.get('host')['auth_method'], 'platform': 'windows' if config.WINDOWS else 'linux',
            'windows_mode': ('service' if config.WINDOWS_SERVICE else 'signin') if config.WINDOWS else None}


@route('GET', '/summary')
def summary(h, q, b):
    """Everything a dashboard (Home Assistant, a widget) needs in ONE call: status, health, library numbers, the live
    queue, recent imports, upcoming releases and ripping stations."""
    from . import ripping
    stats_ = stats(h, q, b)
    _, cutoff = library.wanted_cutoff(limit=1)
    _, mism = library.wanted_mismatch(limit=0)
    today = datetime.date.today().isoformat()
    up = db.q(library.ALBUM_SQL + ' WHERE al.release_date>? AND al.monitored=1 ORDER BY al.release_date LIMIT 10', (today,))
    recent = db.q("""SELECT h.date, h.event, h.source_title, h.quality, h.album_id, h.artist_id, al.title album, ar.name artist,
                     substr(al.release_date,1,4) year FROM history h LEFT JOIN albums al ON al.id=h.album_id
                     LEFT JOIN artists ar ON ar.id=h.artist_id WHERE h.event IN ('imported','ripped')
                     ORDER BY h.id DESC LIMIT 12""")
    q_ = [{k: d.get(k) for k in ('id', 'album_id', 'artist_id', 'artist_name', 'album_title', 'title', 'status', 'progress',
                                 'eta', 'size', 'left', 'quality_title', 'status_message', 'indexer')} for d in search.queue()]
    rip = ripping.state()
    stations = [{'id': a['id'], 'name': a['name'], 'online': a['online'], 'outdated': a['outdated'],
                 'job': ({k: a['jobs'][0].get(k) for k in ('id', 'state', 'message', 'album_id', 'artist_id')}
                         if a['jobs'] else None),
                 'progress': (lambda t: round(100.0 * sum(1 for x in t.values() if x.get('state') in ('uploaded', 'encoded'))
                                              / len(t)) if t else None)(a['jobs'][0]['tracks'] if a['jobs'] else {})}
                for a in rip['agents']]
    hl = health(h, q, b)
    sharing = bool(config.get('buddies')['enabled'] and config.feature_enabled('buddies'))
    peers = [buddies.public(row) for row in db.q("SELECT * FROM buddies WHERE status!='revoked' ORDER BY created")] if sharing else []
    return {'version': config.VERSION, 'instance': config.get('host')['instance_name'],
            'features': {'library_only': config.library_only(), **{key:config.feature_enabled(key) for key in ('calendar','rip','youtube','discover')}},
            'buddies': {'enabled': sharing, 'connections': [{k: row[k] for k in ('id','name','peer_name','status','online','last_seen','connection_message','avatar_hash')} for row in peers]},
            'health': hl, 'healthy': not any(x['type'] in ('error', 'warning') for x in hl),
            'library': dict(stats_, cutoff_unmet=cutoff, wrong_files=mism),
            'queue': q_, 'downloading': sum(1 for d in q_ if d['status'] in ('queued', 'downloading')),
            'recent': recent, 'upcoming': [{k: a.get(k) for k in ('id', 'artist_id', 'title', 'artist_name', 'release_date',
                                                                   'album_type')} for a in up],
            'ripping': {'stations': stations, 'active': any(s['job'] and s['job']['state'] in
                                                            ('queued', 'ripping', 'rereading', 'finalizing') for s in stations)},
            'time': time.time()}


@route('GET', '/health')
def health(h, q, b):
    from . import soulseek
    out = []
    soulseek_enabled=bool(soulseek.settings().get('enabled'))
    if not config.library_only() and not soulseek_enabled and not db.q1('SELECT id FROM indexers WHERE enabled=1'):
        out.append({'type': 'warning', 'source': 'Indexers', 'message': 'No indexers are enabled — Audarr cannot find releases.'})
    if not config.library_only() and not soulseek_enabled and not db.q1('SELECT id FROM download_clients WHERE enabled=1'):
        out.append({'type': 'warning', 'source': 'Download clients', 'message': 'No download client is enabled.'})
    rfs = db.q('SELECT * FROM root_folders')
    if not rfs:
        out.append({'type': 'warning', 'source': 'Root folders', 'message': 'Add a root folder (Settings > Media Management).'})
    for rf in rfs:
        if not os.path.isdir(rf['path']):
            out.append({'type': 'error', 'source': 'Root folders', 'message': 'Root folder missing: %s' % rf['path']})
        elif not os.access(rf['path'], os.W_OK):
            out.append({'type': 'error', 'source': 'Root folders', 'message': 'Root folder not writable: %s' % rf['path']})
    if config.get('host')['auth_method'] != 'none' and not config.get('host').get('password_hash'):
        out.append({'type': 'notice', 'source': 'Security',
                    'message': 'No login is set — anyone on the network can use Audarr. Set one in Settings > General.'})
    blocked = db.q1("SELECT COUNT(*) n FROM downloads WHERE status='blocked'")['n']
    if blocked and not config.library_only():
        out.append({'type': 'warning', 'source': 'Queue',
                    'message': '%d download(s) need attention (import blocked) — see Activity > Queue.' % blocked})
    _, mism = library.wanted_mismatch(limit=0)
    if mism:
        out.append({'type': 'notice', 'source': 'Library',
                    'message': '%d album folder(s) hold files that don\'t match the album\'s tracklist (wrong album downloaded?) '
                               '— Wanted > Wrong Files can reconcile them.' % mism})
    n_art = db.q1('SELECT COUNT(*) n FROM artists')['n']
    if n_art >= 100 and 'musicbrainz.org' in (config.get('metadata')['musicbrainz_url'] or ''):
        out.append({'type': 'notice', 'source': 'Metadata',
                    'message': '%d artists on the public MusicBrainz server (1 lookup a second): refreshes are slow. Your own '
                               'mirror makes them instant — Settings > Metadata.' % n_art})
    recent_fail = db.q1("SELECT message FROM commands WHERE name='CheckDownloads' AND status='failed' AND ended>? "
                        "ORDER BY id DESC LIMIT 1", (time.time() - 600,))
    if recent_fail and not config.library_only():
        out.append({'type': 'error', 'source': 'Download clients', 'message': recent_fail['message']})
    from . import updates
    up = updates.health_notice()
    if up:
        out.append(up)
    destinations = {'Indexers': '#/settings/indexers', 'Download clients': '#/settings/clients',
                    'Root folders': '#/settings/media', 'Security': '#/settings/general',
                    'Queue': '#/activity/queue', 'Library': '#/wanted/mismatch',
                    'Metadata': '#/settings/metadata', 'Updates': '#/system/updates'}
    for item in out:
        item['wikiUrl'] = destinations.get(item['source'], '#/system/logs')
    return out


@route('GET', '/system/update')
def update_status(h, q, b):
    from . import updates
    current = updates.status()
    return updates.check() if updates.enabled() and current['cached_release_older'] else current


@route('POST', '/system/update/check')
def update_check(h, q, b):
    from . import updates
    return updates.check(force=True)


@route('POST', '/system/update/install')
def update_install(h, q, b):
    from . import updates
    try:
        return updates.install()
    except ValueError as e:
        raise ApiError(400, str(e))


@route('POST', '/system/restart')
def system_restart(h, q, b):
    from . import lifecycle
    try:
        return lifecycle.restart()
    except ValueError as e:
        raise ApiError(409, str(e))


@route('GET', '/setup')
def setup_status(h,q,b):
    from . import setup_wizard
    return setup_wizard.status()


@route('PUT', '/setup')
def setup_save(h,q,b):
    from . import setup_wizard
    try:
        return setup_wizard.save(b)
    except ValueError as e:
        raise ApiError(400,str(e))


@route('POST', '/setup/test')
def setup_test(h,q,b):
    from . import setup_wizard
    try:
        return setup_wizard.test_connection(b.get('kind'),b.get('id'))
    except (ValueError,TypeError) as e:
        raise ApiError(400,str(e))


@route('GET', '/system/task')
def tasks(h, q, b):
    return {'tasks': jobs.status(), 'commands': jobs.recent(30)}


@route('GET', '/log')
def logs(h, q, b):
    page, size = _int(q.get('page'), 1), min(_int(q.get('pageSize'), 100), 500)
    lvl = q.get('level')
    where, args = '', []
    if lvl in ('warning', 'error'):
        where = "WHERE level IN ('warning','error')" if lvl == 'warning' else "WHERE level='error'"
    rows = db.q('SELECT * FROM logs %s ORDER BY id DESC LIMIT ? OFFSET ?' % where, args + [size, (page - 1) * size])
    total = db.q1('SELECT COUNT(*) n FROM logs %s' % where, args)['n']
    return {'records': rows, 'total': total, 'page': page, 'pageSize': size}


@route('GET', '/system/backup')
def backups(h, q, b):
    out = []
    for kind in ('scheduled', 'manual'):
        d = config.path('Backups', kind)
        if os.path.isdir(d):
            for f in sorted(os.listdir(d), reverse=True):
                p = os.path.join(d, f)
                out.append({'name': f, 'type': kind, 'size': os.path.getsize(p), 'time': os.path.getmtime(p)})
    return sorted(out, key=lambda x: -x['time'])


@route('POST', '/system/backup')
def backup_now(h, q, b):
    return jobs.backup(manual=True)


_BACKUP_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*\.zip$')


def _backup_path(kind, name):
    if kind not in ('scheduled', 'manual') or not _BACKUP_NAME.match(name or ''):
        raise ApiError(400, 'bad backup name')
    return config.path('Backups', kind, name)


@route('GET', '/system/backup/{kind}/{name}')
def backup_file(h, q, b, kind, name):
    p = _backup_path(kind, name)
    if not os.path.isfile(p):
        raise ApiError(404, 'not found')
    with open(p, 'rb') as f:
        return (f.read(), 'application/zip', {'Content-Disposition': 'attachment; filename="%s"' % name})


@route('POST', '/system/backup/restore')
def backup_restore(h, q, b):
    """Restore a stored backup ({type, name}) or an uploaded zip (Content-Type: application/zip). Audarr restarts."""
    from . import restore
    if b.get('_raw') is not None:
        data = b['_raw']
    else:
        p = _backup_path(b.get('type'), b.get('name'))
        if not os.path.isfile(p):
            raise ApiError(404, 'backup not found')
        with open(p, 'rb') as f:
            data = f.read()
    try:
        return restore.stage(data)
    except ValueError as e:
        raise ApiError(400, str(e))


@route('DELETE', '/system/backup/{kind}/{name}')
def backup_delete(h, q, b, kind, name):
    p = _backup_path(kind, name)
    if os.path.isfile(p):
        os.remove(p)
    return {'ok': True}


@route('POST', '/system/windows/signin-mode')
def windows_signin_mode(h, q, b):
    """Windows service -> start at sign-in (so Audarr runs as the user and can see NAS shares). A one-time scheduled
    task does the work, because Audarr cannot remove the service it is running in."""
    import subprocess
    if not config.WINDOWS_SERVICE:
        raise ApiError(400, 'Audarr is not running as a Windows service')
    inst = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))      # ...\Audarr\python\python.exe
    lnk = '$ws=New-Object -ComObject WScript.Shell; ' + '; '.join(
        "$s=$ws.CreateShortcut('%s'); $s.TargetPath='%s\\python\\pythonw.exe'; $s.Arguments='-m audarr'; "
        "$s.WorkingDirectory='%s\\app'; $s.IconLocation='%s\\audarr.ico'; $s.Save()" % (target, inst, inst, inst)
        for target in (os.path.join(os.environ.get('ProgramData', r'C:\ProgramData'), r'Microsoft\Windows\Start Menu\Programs\StartUp\Audarr.lnk'),
                       os.path.join(os.environ.get('ProgramData', r'C:\ProgramData'), r'Microsoft\Windows\Start Menu\Programs\Audarr\Start Audarr.lnk')))
    script = config.path('switch-to-signin.cmd')
    with open(script, 'w', newline='') as f:              # exact \r\n line endings for cmd.exe
        f.write('@echo off\r\ntimeout /t 3 /nobreak >nul\r\n'
                'powershell -NoProfile -Command "%s"\r\n'
                '"%s\\AudarrService.exe" stop\r\n"%s\\AudarrService.exe" uninstall\r\n'
                'del /q "%s\\AudarrService.exe" "%s\\AudarrService.xml"\r\n'
                'schtasks /delete /tn AudarrSwitch /f\r\n' % (lnk, inst, inst, inst, inst))
    subprocess.run(['schtasks', '/create', '/tn', 'AudarrSwitch', '/tr', 'cmd /c "%s"' % script, '/sc', 'once',
                    '/st', '23:59', '/ru', 'SYSTEM', '/f'], check=True, capture_output=True, timeout=30)
    subprocess.run(['schtasks', '/run', '/tn', 'AudarrSwitch'], check=True, capture_output=True, timeout=30)
    L.info('Switching to sign-in mode: service will be removed in a few seconds')
    return {'ok': True}


@route('GET', '/stats')
def stats(h, q, b):
    r = db.q1('''SELECT (SELECT COUNT(*) FROM artists) artists, (SELECT COUNT(*) FROM albums) albums,
                 (SELECT COUNT(*) FROM albums WHERE monitored=1) monitored,
                 (SELECT COUNT(*) FROM track_files) files, (SELECT COALESCE(SUM(size),0) FROM track_files) size,
                 (SELECT COUNT(*) FROM downloads WHERE status IN ('queued','downloading','completed','importing')) queue,
                 (SELECT COUNT(*) FROM downloads WHERE status='blocked') blocked''')
    buddy_counts = db.q1("SELECT COUNT(*) n FROM buddy_transfers WHERE status IN ('queued','downloading','waiting','importing','blocked')")
    r['queue'] += buddy_counts['n']
    _, r['missing'] = library.wanted_missing(limit=1)
    return r


# ================================================================== artists
@route('GET', '/artist')
def artists(h, q, b):
    rows = db.q('''SELECT ar.*, qp.name quality_profile, mp.name metadata_profile,
          (SELECT COUNT(*) FROM albums al WHERE al.artist_id=ar.id) album_count,
          (SELECT COUNT(*) FROM albums al WHERE al.artist_id=ar.id AND al.monitored=1) monitored_count,
          (SELECT COUNT(DISTINCT f.album_id) FROM track_files f WHERE f.artist_id=ar.id) albums_with_files,
          (SELECT COUNT(*) FROM tracks t JOIN albums al ON al.id=t.album_id WHERE al.artist_id=ar.id AND al.monitored=1) track_count,
          (SELECT COUNT(*) FROM tracks t JOIN albums al ON al.id=t.album_id WHERE al.artist_id=ar.id AND al.monitored=1
             AND t.track_file_id IS NOT NULL) track_file_count,
          (SELECT COALESCE(SUM(size),0) FROM track_files f WHERE f.artist_id=ar.id) size_on_disk,
          (SELECT MAX(release_date) FROM albums al WHERE al.artist_id=ar.id AND release_date<=date('now')) last_album
          FROM artists ar LEFT JOIN quality_profiles qp ON qp.id=ar.quality_profile_id
          LEFT JOIN metadata_profiles mp ON mp.id=ar.metadata_profile_id ORDER BY COALESCE(ar.sort_name, ar.name)''')
    for r in rows:
        r['tags'] = db.jload(r['tags'], [])
    return rows


@route('GET', '/library/search')
def library_search(h,q,b):
    from . import library_search as lookup
    return lookup.search(q.get('term',''))


@route('GET', '/library/buddy-search')
def library_buddy_search(h,q,b):
    from . import buddy_search
    return buddy_search.connected(q.get('term',''))


@route('GET', '/artist/lookup')
def artist_lookup(h, q, b):
    term = q.get('term', '')
    local = db.q('SELECT id,mbid,name,sort_name,disambiguation,artist_type,country,aliases,extra_names FROM artists')
    have = {row['mbid']: row['id'] for row in local}
    term_key = norm(term)
    exact = [row for row in local if term_key in music_sources.artist_credit_names(row)]
    candidates = [{key: row[key] for key in ('mbid','name','sort_name','disambiguation','country')} |
                  {'in_library':row['id'],'type':row['artist_type'],'score':100,'matched_alias':term}
                  for row in exact]
    if len(exact) == 1 and q.get('preferLocal') == 'true':
        return candidates
    try:
        remote = metadata.search_artist(term)
    except HttpError:
        if exact:
            return candidates
        raise
    local_ids = {row['mbid'] for row in exact}
    for row in remote:
        if row['mbid'] not in local_ids:
            candidates.append({**row, 'in_library':have.get(row['mbid'])})
    return candidates


@route('GET', '/artist/{aid}')
def artist_get(h, q, b, aid):
    a = library.get_artist(_int(aid))
    if not a:
        raise ApiError(404, 'artist not found')
    a['albums'] = library.albums_for(a['id'])
    a['quality_profile'] = (library.quality_profile(a['quality_profile_id']) or {}).get('name')
    a['metadata_profile'] = (library.metadata_profile(a['metadata_profile_id']) or {}).get('name')
    a['unmapped'] = db.q('SELECT * FROM unmapped_folders WHERE artist_id=?', (a['id'],))
    a['path_exists'] = os.path.isdir(a['path'])
    a['aliases'] = db.jload(a.get('aliases'), []) or []            # other names from MusicBrainz ("Kanye West" for Ye)
    a['extra_names'] = db.jload(a.get('extra_names'), []) or []    # names added by hand
    return a


@route('GET', '/artist/{aid}/available-albums')
def artist_available_albums(h, q, b, aid):
    try:
        return library.available_artist_albums(_int(aid))
    except ValueError as e:
        raise ApiError(404, str(e))


@route('POST', '/artist/{aid}/available-albums')
def artist_add_available_album(h, q, b, aid):
    need(b, 'mbid')
    try:
        return {'id': library.add_artist_album(_int(aid), b['mbid'])}
    except ValueError as e:
        raise ApiError(400, str(e))


def _artist_add_settings(b, default_search=True):
    if config.library_only():
        return ('none', False, 'none')
    mode = b.get('add_mode', 'all')
    if mode not in ('all', 'albums', 'songs'):
        raise ApiError(400, 'unknown artist download choice')
    picking = mode in ('albums', 'songs')
    return ('none' if picking else b.get('monitor', 'all'),
            False if picking else bool(b.get('search', default_search)),
            'none' if picking else b.get('monitor_new', 'all'))


@route('POST', '/collection/album')
def collection_album(h, q, b):
    from . import library_import
    return library_import.collection_album(b)


@route('POST', '/artist')
def artist_add(h, q, b):
    need(b, 'mbid', 'root_folder_id', 'quality_profile_id', 'metadata_profile_id')
    a = library.add_artist(b['mbid'], _int(b['root_folder_id']), _int(b['quality_profile_id']),
                           _int(b['metadata_profile_id']), *_artist_add_settings(b), tags_=b.get('tags'))
    a['_created'] = True
    return a


@route('PUT', '/artist/editor')
def artist_editor(h, q, b):
    ids = [_int(i) for i in b.get('ids') or []]
    albums = 0
    for i in ids:
        _artist_update(i, b)
        albums += _monitor_albums(i, b.get('albums'))
    return {'updated': len(ids), 'albums': albums}


def _monitor_albums(aid, mode):
    """albums: 'all' monitor every album · 'missing' monitor albums that have no files · 'none' unmonitor all."""
    if mode not in ('all', 'missing', 'none'):
        return 0
    if mode == 'none':
        n = db.q1('SELECT COUNT(*) n FROM albums WHERE artist_id=? AND monitored=1', (aid,))['n']
        db.x('UPDATE albums SET monitored=0 WHERE artist_id=? AND monitored=1', (aid,))
        return n
    where = 'artist_id=? AND monitored=0' + (' AND NOT EXISTS (SELECT 1 FROM track_files f WHERE f.album_id=albums.id)'
                                             if mode == 'missing' else '')
    n = db.q1('SELECT COUNT(*) n FROM albums WHERE ' + where, (aid,))['n']
    db.x('UPDATE albums SET monitored=1 WHERE ' + where, (aid,))
    db.x('UPDATE artists SET monitored=1 WHERE id=?', (aid,))     # monitored albums of an unmonitored artist do nothing
    return n


@route('PUT', '/artist/{aid}')
def artist_put(h, q, b, aid):
    return _artist_update(_int(aid), b)


def _artist_update(aid, b):
    a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
    if not a:
        raise ApiError(404, 'artist not found')
    upd = {}
    for k in ('monitored',):
        if k in b:
            upd[k] = 1 if b[k] else 0
    for k in ('quality_profile_id', 'metadata_profile_id', 'root_folder_id'):
        if b.get(k) is not None:
            upd[k] = _int(b[k])
    if b.get('monitor_new') in ('all', 'none'):
        upd['monitor_new'] = b['monitor_new']
    if 'tags' in b:
        upd['tags'] = db.json_dumps(b['tags'] or [])
    if 'extra_names' in b:                      # other names to search and recognise releases by (comma list in the UI)
        names = b['extra_names'] if isinstance(b['extra_names'], list) else str(b['extra_names'] or '').split(',')
        clean = []
        for n in names:
            n = re.sub(r'\s+', ' ', str(n)).strip()[:80]
            if len(norm(n)) >= 2 and norm(n) not in [norm(x) for x in clean] and norm(n) != norm(a['name']):
                clean.append(n)
        upd['extra_names'] = db.json_dumps(clean[:10])
    new_path = b.get('path')
    if 'root_folder_id' in upd and not new_path:
        rf = library.root_folder(upd['root_folder_id'])
        if rf:
            new_path = os.path.join(rf['path'], os.path.basename(a['path']))
    if new_path and new_path != a['path']:
        if b.get('move_files') and os.path.isdir(a['path']):
            if os.path.exists(new_path):
                raise ApiError(400, 'destination already exists: %s' % new_path)
            shutil.move(a['path'], new_path)
            db.x('UPDATE track_files SET path=?||SUBSTR(path,?) WHERE artist_id=?', (new_path, len(a['path']) + 1, aid))
        upd['path'] = new_path
    db.update('artists', aid, upd)
    if 'metadata_profile_id' in upd and upd['metadata_profile_id'] != a['metadata_profile_id']:
        jobs.enqueue('RefreshArtist', {'artist_id': aid})
    if 'path' in upd:
        jobs.enqueue('RescanLibrary', {'artist_id': aid})
    return library.get_artist(aid)


@route('DELETE', '/artist/{aid}')
def artist_delete(h, q, b, aid):
    library.delete_artist(_int(aid), delete_files=q.get('deleteFiles') in ('1', 'true'))
    return {'ok': True}


@route('GET', '/organize')
def organize_all_preview(h, q, b):
    out = []
    for a in db.q('SELECT id FROM artists ORDER BY sort_name'):
        p = library.organize_preview(a['id'])
        if p['files'] or p['unmatched']:
            out.append({'artist_id': a['id'], 'artist': p['artist'], 'albums': len(p['albums']), 'folders': p['folders'],
                        'files': p['files'], 'unmatched': len(p['unmatched'])})
    return out


@route('GET', '/artist/{aid}/organize')
def artist_organize_preview(h, q, b, aid):
    return library.organize_preview(_int(aid))


@route('GET', '/artist/{aid}/rename')
def artist_rename_preview(h, q, b, aid):
    return library.rename_preview(_int(aid))


# ================================================================== albums
@route('GET', '/time-machine')
def time_machine_list(h,q,b):
    from . import time_machine
    return time_machine.listing(_int(q['albumId']) if q.get('albumId') else None,_int(q['artistId']) if q.get('artistId') else None,_int(q.get('offset'),0))


@route('PUT', '/time-machine/settings')
def time_machine_settings(h,q,b):
    from . import time_machine
    return time_machine.configure(b)


@route('POST', '/time-machine/{token}/preview')
def time_machine_preview(h,q,b,token):
    from . import time_machine
    return time_machine.preview(token)


@route('POST', '/time-machine/{token}/undo')
def time_machine_undo(h,q,b,token):
    from . import time_machine
    return time_machine.undo(token,b.get('receipt'))


@route('DELETE', '/time-machine/{token}')
def time_machine_forget(h,q,b,token):
    from . import time_machine
    return time_machine.forget(token)


@route('GET', '/album/{alid}/sleeve')
def sleeve_get(h,q,b,alid):
    from . import sleeve_notes
    return sleeve_notes.get(_int(alid))


@route('PUT', '/album/{alid}/sleeve')
def sleeve_save(h,q,b,alid):
    from . import sleeve_notes
    return sleeve_notes.save(_int(alid),b)


@route('POST', '/album/{alid}/sleeve')
def sleeve_upload(h,q,b,alid):
    from . import sleeve_notes
    return sleeve_notes.upload(_int(alid),b)


@route('GET', '/album/{alid}/sleeve/{file_id}')
def sleeve_download(h,q,b,alid,file_id):
    from . import sleeve_notes
    raw,item=sleeve_notes.attachment(_int(alid),file_id)
    disposition='attachment' if item['mime']=='application/pdf' else 'inline'
    return raw,item['mime'],{'Content-Disposition':disposition+"; filename*=UTF-8''"+urllib.parse.quote(item['name'],safe=''),
        'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; sandbox"}


@route('DELETE', '/album/{alid}/sleeve/{file_id}')
def sleeve_remove(h,q,b,alid,file_id):
    from . import sleeve_notes
    return sleeve_notes.remove(_int(alid),file_id,b.get('revision'))


@route('GET', '/playback/album/{alid}')
def playback_album(h, q, b, alid):
    from . import playback
    try:
        return playback.album_queue(_int(alid))
    except FileNotFoundError as error:
        raise ApiError(404, str(error)) from None


@route('GET', '/album')
def albums(h, q, b):
    if q.get('artistId'):
        return library.albums_for(_int(q['artistId']))
    rows = db.q(library.ALBUM_SQL + ' ORDER BY al.release_date DESC LIMIT 500')
    return [library.decorate_album(r) for r in rows]


@route('GET', '/album/{alid}')
def album_get(h, q, b, alid):
    al = library.get_album(_int(alid))
    if not al:
        raise ApiError(404, 'album not found')
    al['history'] = db.q('SELECT * FROM history WHERE album_id=? ORDER BY date DESC LIMIT 50', (al['id'],))
    for x in al['history']:
        x['data'] = db.jload(x['data'], {})
        x['quality_title'] = quality.title(x['quality']) if x.get('quality') else None
    return al


@route('PUT', '/album/monitor')
def album_monitor(h, q, b):
    if not isinstance(b.get('ids') or [], list):
        raise ApiError(400, 'ids must be a list')
    ids = [i for i in (_int(x) for x in b.get('ids') or []) if i]
    with db.tx() as c:
        c.executemany('UPDATE albums SET monitored=? WHERE id=?', [(1 if b.get('monitored') else 0, i) for i in ids])
    return {'updated': len(ids)}


@route('PUT', '/album/{alid}/release')
def album_release(h, q, b, alid):
    need(b, 'release_mbid')
    al = db.q1('SELECT * FROM albums WHERE id=?', (_int(alid),))
    if not al:
        raise ApiError(404, 'album not found')
    library.load_tracks(al, b['release_mbid'])
    return library.get_album(al['id'])


@route('POST', '/trackfile/delete')
def trackfile_delete(h, q, b):
    if not isinstance(b.get('ids') or [], list):
        raise ApiError(400, 'ids must be a list')
    n = 0
    for i in b.get('ids') or []:
        f = db.q1('SELECT * FROM track_files WHERE id=?', (_int(i),))
        if not f:
            continue
        if os.path.exists(f['path']):
            importer.recycle(f['path'])
        db.x('UPDATE tracks SET track_file_id=NULL WHERE track_file_id=?', (f['id'],))
        db.x('DELETE FROM track_files WHERE id=?', (f['id'],))
        db.insert('history', {'date': db.now(), 'event': 'fileDeleted', 'artist_id': f['artist_id'],
                              'album_id': f['album_id'], 'source_title': os.path.basename(f['path']),
                              'quality': f['quality'], 'data': db.json_dumps({'path': f['path'], 'reason': 'manual'})})
        n += 1
    return {'deleted': n}


# ================================================================== songs / browse-only external libraries
@route('GET', '/music/identify')
def music_identify_status(h, q, b):
    from . import recognition
    return {'available': all(recognition.tools()), 'capture_seconds': recognition.CAPTURE_SECONDS}


@route('GET', '/music/identify/history')
def music_identify_history(h, q, b):
    from . import recognition

    before = q.get('before')
    if before is None:
        return recognition.history()
    if not re.fullmatch(r'[0-9]{1,19},[0-9]{1,19}', before):
        raise ApiError(400, 'Invalid song history cursor.')
    cursor = tuple(map(int, before.split(',')))
    if any(value >= 2**63 for value in cursor):
        raise ApiError(400, 'Invalid song history cursor.')
    return recognition.history(cursor)


@route('GET', '/music/identify/history/{match_id}')
def music_identify_history_match(h, q, b, match_id):
    from . import recognition

    match_id = _int(match_id, 0)
    track = recognition.saved_match(match_id) if 0 < match_id < 2**63 else None
    if not track:
        raise ApiError(404, 'Song history entry not found.')
    return {'track': track, 'matches': recognition.library_matches(track)}


@route('GET', '/discover')
def discover_feed(h, q, b):
    return discover.feed()


@route('GET', '/discover/mixtapes')
def mixtape_options(h,q,b):
    from . import mixtapes
    return mixtapes.options()


@route('POST', '/discover/mixtapes/generate')
def mixtape_generate(h,q,b):
    from . import mixtapes
    return mixtapes.generate(b)


@route('GET', '/discover/mixtapes/genres')
def mixtape_genres_status(h,q,b):
    from . import mixtape_genres
    return mixtape_genres.status()


@route('POST', '/discover/mixtapes/genres/scan')
def mixtape_genres_scan(h,q,b):
    from . import mixtape_genres
    return mixtape_genres.start()


@route('GET', '/discover/mixtapes/tracks')
def mixtape_tracks(h,q,b):
    from . import mixtapes
    return mixtapes.browse(q)


@route('POST', '/discover/mixtapes/selection')
def mixtape_selection(h,q,b):
    from . import mixtapes
    return mixtapes.selection(b)


@route('POST', '/discover/mixtapes/swap')
def mixtape_swap(h,q,b):
    from . import mixtapes
    return mixtapes.swap(b)


@route('POST', '/discover/mixtapes/export')
def mixtape_export(h,q,b):
    from . import mixtapes
    return mixtapes.export(b)


@route('POST', '/discover/mixtapes')
def mixtape_save(h,q,b):
    from . import mixtapes
    return mixtapes.save(b)


@route('GET', '/discover/mixtapes/{mid}')
def mixtape_get(h,q,b,mid):
    from . import mixtapes
    return mixtapes.load(mid)


@route('DELETE', '/discover/mixtapes/{mid}')
def mixtape_remove(h,q,b,mid):
    from . import mixtapes
    return mixtapes.remove(mid,b.get('revision'))


@route('POST', '/playback/mixtape')
def mixtape_playback(h,q,b):
    from . import mixtapes
    tracks,missing=mixtapes.resolve(b.get('track_ids'))
    if not tracks:raise ValueError('This mixtape has no available library files. Check your music folders or build another mix.')
    return {'id':None,'title':str(b.get('name') or 'Your mixtape')[:80],'artist':'Mixtape','tracks':tracks,'missing_count':missing}


@route('POST', '/discover/refresh')
def discover_refresh(h, q, b):
    return discover.feed(refresh=True)


@route('POST', '/discover/dismiss')
def discover_dismiss(h, q, b):
    try:
        return discover.dismiss(b.get('key'), b.get('name'), b.get('hidden', True))
    except ValueError as e:
        raise ApiError(400, str(e))


@route('POST', '/discover/seed')
def discover_seed(h, q, b):
    try:
        return discover.seed(b.get('mbid'), b.get('name'), b.get('remove', False))
    except ValueError as e:
        raise ApiError(400, str(e))


@route('GET', '/discover/artist/{mbid}')
def discover_detail(h, q, b, mbid):
    try:
        return discover.detail(mbid)
    except ValueError as e:
        raise ApiError(400, str(e))


@route('GET', '/artist/{aid}/songs')
def artist_songs(h, q, b, aid):
    if not db.q1('SELECT id FROM artists WHERE id=?', (_int(aid),)):
        raise ApiError(404, 'artist not found')
    return db.q('''SELECT t.*,al.title album,al.release_date FROM tracks t
                   JOIN albums al ON al.id=t.album_id WHERE al.artist_id=?
                   ORDER BY al.release_date,al.title,t.medium,t.number''', (_int(aid),))


@route('GET', '/music/youtube')
def youtube_status(h, q, b):
    return dict(music_sources.status(), collections=music_sources.collections())


@route('GET', '/downloadplugins')
def download_plugin_status(h, q, b):
    from . import download_plugins
    return [download_plugins.status()]


@route('GET', '/plugins')
def plugin_catalog(h,q,b):
    from . import download_plugins, extensions
    data=download_plugins.catalog()
    data['plugins']+=extensions.catalog()
    return data


@route('POST', '/extensions/refresh')
def extension_refresh(h,q,b):
    from . import extensions
    return extensions.catalog(refresh=True)


@route('POST', '/extensions/{pid}/install')
def extension_install(h,q,b,pid):
    from . import extensions
    return extensions.install(pid)


@route('PUT', '/extensions/{pid}')
def extension_enable(h,q,b,pid):
    from . import extensions
    return extensions.enable(pid,b.get('enabled'))


@route('POST', '/extensions/{pid}/uninstall')
def extension_remove(h,q,b,pid):
    from . import extensions
    return extensions.uninstall(pid)


@route('GET', '/extension-hooks/lyrics/{tid}')
def extension_lyrics(h,q,b,tid):
    from . import extension_hooks
    return extension_hooks.lyrics(_int(tid),q.get('refresh')=='true')


@route('POST', '/extension-hooks/lyrics/{tid}/save')
def extension_save_lyrics(h,q,b,tid):
    from . import extension_hooks
    return extension_hooks.save_lyrics(_int(tid),b.get('receipt'))


@route('POST', '/extension-hooks/identify')
def extension_identify(h,q,b):
    from . import extension_hooks
    if b.get('download_id'):
        d=_review_download(str(b['download_id']))
        return extension_hooks.identify(d['album_id'],d['output_path'],b.get('file'),db.jload(d.get('selected_tracks')))
    need(b,'album_id','path')
    return extension_hooks.identify(_int(b['album_id']),b['path'],b.get('file'))


@route('POST', '/downloadplugins/youtube/uninstall')
def plugin_uninstall(h,q,b):
    from . import download_plugins
    return download_plugins.uninstall()


@route('POST', '/downloadplugins/youtube/inspect')
def download_plugin_inspect(h, q, b):
    from . import download_plugins
    return download_plugins.inspect(b.get('url'))


@route('POST', '/downloadplugins/youtube/install')
def download_plugin_install(h,q,b):
    from . import download_plugins
    return download_plugins.install()


@route('POST', '/downloadplugins/youtube/download')
def download_plugin_queue(h, q, b):
    from . import download_plugins
    return download_plugins.queue(b.get('url'), b.get('track_id'))


@route('POST', '/downloadplugins/youtube/batch')
def download_plugin_batch(h, q, b):
    from . import download_plugins
    return download_plugins.queue_batch(b.get('items'))


@route('POST', '/downloadplugins/youtube/search')
def download_plugin_search(h, q, b):
    from . import download_plugins
    if type(b.get('track_id')) is not int:raise ValueError('Choose a destination song')
    return download_plugins.find_sources(b['track_id'])


@route('GET', '/soulseek')
def soulseek_status(h,q,b):
    from . import soulseek
    return soulseek.status(live=q.get('test')=='true')


@route('PUT', '/soulseek')
def soulseek_configure(h,q,b):
    from . import soulseek
    return soulseek.configure(b)


@route('POST', '/soulseek/search')
def soulseek_search(h,q,b):
    from . import soulseek
    if type(b.get('track_id')) is not int:raise ValueError('Choose a destination song')
    return soulseek.find_sources(b['track_id'])


@route('POST', '/soulseek/batch')
def soulseek_batch(h,q,b):
    from . import soulseek
    return soulseek.queue_batch(b.get('items'))


@route('POST', '/music/youtube/connect')
def youtube_connect(h, q, b):
    try:
        return music_sources.connect(b.get('headers'))
    except ValueError as e:
        raise ApiError(400, str(e))


@route('POST', '/music/youtube/oauth/configure')
def youtube_oauth_configure(h, q, b):
    with music_sources._sync_lock:
        if b.get('use_shared') is True:
            return youtube_oauth.use_shared()
        return youtube_oauth.configure(b.get('client_id'), b.get('client_secret'))


@route('POST', '/music/youtube/oauth/start')
def youtube_oauth_start(h, q, b):
    return youtube_oauth.start()


@route('POST', '/music/youtube/oauth/poll')
def youtube_oauth_poll(h, q, b):
    with music_sources._sync_lock:
        return youtube_oauth.poll(b.get('flow_id'))


@route('POST', '/music/youtube/oauth/cancel')
def youtube_oauth_cancel(h, q, b):
    return youtube_oauth.cancel(b.get('flow_id'))


@route('POST', '/music/youtube/disconnect')
def youtube_disconnect(h, q, b):
    return music_sources.disconnect()


@route('POST', '/music/youtube/refresh')
def youtube_refresh(h, q, b):
    try:
        return music_sources.refresh()
    except ValueError as e:
        raise ApiError(400, str(e))


@route('POST', '/music/youtube/import')
def youtube_import(h, q, b):
    try:
        return music_sources.import_collections(b.get('collections'))
    except ValueError as e:
        raise ApiError(400, str(e))


@route('GET', '/music/collections/{cid}')
def music_collection(h, q, b, cid):
    item = music_sources.collection(_int(cid))
    if not item:
        raise ApiError(404, 'playlist not found')
    return item


@route('DELETE', '/music/collections/{cid}')
def music_collection_delete(h, q, b, cid):
    db.x('DELETE FROM music_collections WHERE id=?', (_int(cid),))
    return {'ok': True}


# ================================================================== search / releases
@route('GET', '/library/health')
def library_health_report(h, q, b):
    from . import library_health
    return library_health.report(q.get('category', ''), q.get('term', ''), max(0, _int(q.get('offset'), 0)))


@route('POST', '/library/health/scan')
def library_health_scan(h, q, b):
    from . import library_health
    return library_health.enqueue()


@route('PUT', '/album/{alid}/edition-preference')
def album_edition_preference(h, q, b, alid):
    from . import editions
    alid = _int(alid)
    if not db.q1('SELECT id FROM albums WHERE id=?', (alid,)): raise ApiError(404, 'Album not found')
    value = editions.policy(b)
    db.update('albums', alid, {'edition_policy': db.json_dumps(value)})
    return value


@route('GET', '/album/{alid}/edition-preview')
def album_edition_preview(h, q, b, alid):
    from . import editions
    return editions.preview(_int(alid), q.get('release_mbid', ''))


@route('GET', '/album/{alid}/search-explanation')
def album_search_explanation(h, q, b, alid):
    saved = db.q1('SELECT value FROM meta WHERE key=?', ('search_explanation_' + str(_int(alid)),))
    return db.jload(saved['value'], {}) if saved else {}


@route('GET', '/search/usenet')
def search_usenet(h,q,b):
    if config.library_only():raise ApiError(409,'Usenet searches are off in Library Only mode.')
    from . import usenet_search
    return usenet_search.search(q.get('term',''))


@route('GET', '/release')
def releases(h, q, b):
    if config.library_only():
        raise ApiError(409, 'Release searches are off in Library Only mode (Settings > General).')
    need(q, 'albumId')
    return search.search_album(_int(q['albumId']), interactive=True)


@route('POST', '/release')
def release_grab(h, q, b):
    need(b, 'album_id', 'release')
    rel = b['release']
    if not rel.get('download_url'):
        raise ApiError(400, 'release has no download URL')
    try:
        did = search.grab(_int(b['album_id']), rel, rel.get('quality'), track_ids=b.get('track_ids'))
    except ValueError as e:
        raise ApiError(400, str(e))
    return {'ok': True, 'download_id': did}


# ================================================================== activity
@route('GET', '/queue')
def queue(h, q, b):
    return search.queue()


@route('DELETE', '/queue/{did}')
def queue_remove(h, q, b, did):
    if did.startswith('buddy-'):
        return buddies.cancel_transfer(did[6:])
    search.remove_from_queue(_int(did), blocklist=q.get('blocklist') in ('1', 'true'),
                             remove_from_client=q.get('removeFromClient', '1') in ('1', 'true'))
    return {'ok': True}


@route('POST', '/queue/{did}/import')
def queue_import(h, q, b, did):
    if did.startswith('buddy-'):
        return buddies.retry_transfer(did[6:])
    return search.retry_import(_int(did), force=bool(b.get('force')))


def _review_download(did):
    d = db.q1('SELECT * FROM downloads WHERE id=?', (_int(did),))
    if not d or d['status'] != 'blocked' or not d.get('output_path'):
        raise ApiError(409, 'this download is not ready for track matching; refresh Activity')
    return d


@route('GET', '/queue/{did}/tracks')
def queue_track_review(h, q, b, did):
    d = _review_download(did)
    al = db.q1('SELECT * FROM albums WHERE id=?', (d['album_id'],))
    return dict(importer.track_review(d['album_id'], d['output_path'], db.jload(d.get('selected_tracks'))),
                album=al, path=d['output_path'])


@route('POST', '/queue/{did}/tracks')
def queue_track_import(h, q, b, did):
    d = _review_download(did)
    mappings = b.get('file_matches')
    importer.validate_file_matches(d['album_id'], d['output_path'], mappings, db.jload(d.get('selected_tracks')))
    if str(d.get('download_id')).startswith('soulseek:'):
        # Automatic matches use the same structure. Stamp only a validated user submission.
        mappings = [dict(row, confirmed_for=d['download_id']) for row in mappings]
    with db.tx() as c:
        updated = c.execute("UPDATE downloads SET status='importing',status_message='Selected tracks queued for import',file_matches=?,updated=? WHERE id=? AND status='blocked'",
                            (db.json_dumps(mappings),db.now(), d['id'])).rowcount
        if not updated:
            raise ApiError(409, 'this download is already being imported')
        cid = c.execute("INSERT INTO commands(name,body,status,queued,trigger) VALUES(?,?,'queued',?,'manual')",
                        ('MatchedImport', db.json_dumps({'download_id':d['id'], 'file_matches':mappings}), db.now())).lastrowid
    jobs._wake.set()
    return {'id':cid}


# ================================================================== private buddy library (owner session/API only)
@route('GET', '/buddies')
def buddy_state(h, q, b):
    return buddies.state()


@route('POST', '/buddies/invite')
def buddy_invite(h, q, b):
    return buddies.invite(b)


@route('GET', '/buddies/profile')
def buddy_profile(h, q, b):
    from . import buddy_avatar
    return buddy_avatar.profile()


@route('POST', '/buddies/profile/avatar/preview')
def buddy_avatar_preview(h, q, b):
    from . import buddy_avatar
    return buddy_avatar.preview(b)


@route('POST', '/buddies/profile/avatar')
def buddy_avatar_save(h, q, b):
    from . import buddy_avatar
    return buddy_avatar.save(b)


@route('DELETE', '/buddies/profile/avatar')
def buddy_avatar_remove(h, q, b):
    from . import buddy_avatar
    return buddy_avatar.remove()


@route('GET', '/buddies/profile/avatar')
def buddy_avatar_self(h, q, b):
    return _buddy_avatar_image(0)


@route('GET', '/buddies/{bid}/avatar')
def buddy_avatar_peer(h, q, b, bid):
    buddies.enabled(); buddies.get(bid)
    return _buddy_avatar_image(int(bid))


def _buddy_avatar_image(bid):
    from . import buddy_avatar
    raw = buddy_avatar.image(bid)
    if not raw: raise ApiError(404, 'No buddy avatar')
    return raw, 'image/jpeg', {'Cache-Control': 'private, no-cache'}


@route('POST', '/buddies/copy-artists')
def buddy_copy_artists(h,q,b):
    from . import buddy_batch
    return buddy_batch.enqueue(b)


@route('GET', '/buddies/copy-report/{report_id}')
def buddy_copy_report(h,q,b,report_id):
    from . import buddy_batch
    try:
        report=buddy_batch._report(report_id)
        command=db.q1("SELECT status,message FROM commands WHERE name='BuddyArtistCopy' AND body LIKE ? ORDER BY id DESC LIMIT 1",('%'+report_id+'%',))
        if command and report['state']!='completed':
            if command['status']=='failed':report.update(state='failed',message=command['message'])
            elif command['status']=='started':report['state']='preparing'
        return report
    except FileNotFoundError:raise ApiError(404,'Copy report not found')


@route('POST', '/buddies/join')
def buddy_join(h, q, b):
    return buddies.join(b)


@route('GET', '/buddies/{bid}/sync')
def buddy_sync_get(h,q,b,bid):
    from . import buddy_sync
    return buddy_sync.get(bid)


@route('GET', '/sync/client/windows')
def sync_windows_download(h,q,b):
    path=os.path.join(WEB,'AudarrSyncSetup.exe')
    if not os.path.isfile(path):raise ApiError(503,'The AudarrSync Windows installer is not included in this build yet.')
    with open(path,'rb') as stream:raw=stream.read()
    return raw,'application/vnd.microsoft.portable-executable',{'Content-Disposition':'attachment; filename="AudarrSyncSetup-0.1.0.exe"','Cache-Control':'no-store'}


@route('GET', '/sync/client/python')
def sync_python_download(h,q,b):
    path=os.path.join(WEB,'audarrsync-0.1.0-py3-none-any.whl')
    if not os.path.isfile(path):raise ApiError(503,'The AudarrSync server package is not included in this build yet.')
    with open(path,'rb') as stream:raw=stream.read()
    return raw,'application/octet-stream',{'Content-Disposition':'attachment; filename="audarrsync-0.1.0-py3-none-any.whl"','Cache-Control':'no-store'}


@route('PUT', '/buddies/{bid}/sync')
def buddy_sync_save(h,q,b,bid):
    from . import buddy_sync
    return buddy_sync.save(bid,b)


@route('POST', '/buddies/{bid}/sync/check')
def buddy_sync_check(h,q,b,bid):
    from . import buddy_sync
    policy=buddy_sync.get(bid)
    if not policy['enabled']:raise ApiError(409,'Enable BuddySync for this buddy first')
    return {'id':jobs.enqueue('BuddySync',{'buddy_id':int(bid)})}


@route('POST', '/buddies/{bid}/approve')
def buddy_approve(h, q, b, bid):
    return buddies.approve(bid)


@route('PUT', '/buddies/{bid}/name')
def buddy_rename(h, q, b, bid):
    return buddies.rename(bid, b)


@route('PUT', '/buddies/{bid}')
def buddy_policy(h, q, b, bid):
    return buddies.update_policy(bid, b)


@route('DELETE', '/buddies/{bid}')
def buddy_revoke(h, q, b, bid):
    return buddies.revoke(bid)


@route('GET', '/buddies/{bid}/catalog')
def buddy_catalog(h, q, b, bid):
    return buddies.request(bid, 'catalog', {'search': q.get('search', ''), 'page': _int(q.get('page'), 1)})


@route('GET', '/buddies/{bid}/artist/{aid}')
def buddy_artist(h, q, b, bid, aid):
    return buddies.request(bid, 'artist', {'id': int(aid)})


@route('GET', '/buddies/{bid}/album/{aid}')
def buddy_album(h, q, b, bid, aid):
    return buddies.annotate_album(buddies.request(bid, 'album', {'id': int(aid)}))


@route('GET', '/buddies/{bid}/cover/{kind}/{ident}')
def buddy_cover(h, q, b, bid, kind, ident):
    result = buddies.request(bid, 'cover', {'kind': kind, 'id': int(ident)})
    if not result.get('data'):
        raise ApiError(404, 'No shared cover')
    import base64
    raw = base64.b64decode(result['data'], validate=True)
    if len(raw) > 900000 or not raw.startswith(b'\xff\xd8'):
        raise ApiError(404, 'No shared cover')
    return raw, 'image/jpeg', {'Cache-Control': 'no-store'}


@route('POST', '/buddies/{bid}/transfer')
def buddy_transfer(h, q, b, bid):
    return buddies.queue_transfer(bid, b)


@route('POST', '/buddies/transfers/{tid}/retry')
def buddy_transfer_retry(h, q, b, tid):
    return buddies.retry_transfer(tid)


@route('DELETE', '/buddies/transfers/{tid}')
def buddy_transfer_cancel(h, q, b, tid):
    return buddies.cancel_transfer(tid)


@route('GET', '/history')
def history(h, q, b):
    page, size = _int(q.get('page'), 1), min(_int(q.get('pageSize'), 50), 500)
    where, args = [], []
    if q.get('event'):
        where.append('h.event=?'); args.append(q['event'])
    if q.get('albumId'):
        where.append('h.album_id=?'); args.append(_int(q['albumId']))
    if q.get('artistId'):
        where.append('h.artist_id=?'); args.append(_int(q['artistId']))
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    columns = {'date':'h.date', 'artist':'ar.name COLLATE NOCASE', 'album':'al.title COLLATE NOCASE',
               'event':'h.event COLLATE NOCASE', 'source':'h.source_title COLLATE NOCASE', 'quality':'h.quality'}
    key = q.get('sort', 'date')
    column = columns.get(key, 'h.date')
    direction = 'ASC' if q.get('direction') == 'asc' else 'DESC'
    order_args = []
    if key == 'quality':
        column = 'CASE h.quality ' + ' '.join('WHEN ? THEN ?' for _ in quality.QUALITIES) + ' ELSE -1 END'
        order_args = [v for ident, _, _, rank in quality.QUALITIES for v in (ident, rank)]
    order = column + ' ' + direction + ', h.date DESC, h.id DESC'
    rows = db.q('''SELECT h.*, ar.name artist_name, al.title album_title FROM history h
                   LEFT JOIN artists ar ON ar.id=h.artist_id LEFT JOIN albums al ON al.id=h.album_id %s
                   ORDER BY %s LIMIT ? OFFSET ?''' % (w, order), args + order_args + [size, (page - 1) * size])
    for r in rows:
        r['data'] = db.jload(r['data'], {})
        r['quality_title'] = quality.title(r['quality']) if r.get('quality') else None
    total = db.q1('SELECT COUNT(*) n FROM history h %s' % w, args)['n']
    return {'records': rows, 'total': total, 'page': page, 'pageSize': size}


@route('GET', '/blocklist')
def blocklist(h, q, b):
    return db.q('''SELECT bl.*, ar.name artist_name, al.title album_title FROM blocklist bl
                   LEFT JOIN artists ar ON ar.id=bl.artist_id LEFT JOIN albums al ON al.id=bl.album_id
                   ORDER BY bl.date DESC LIMIT 1000''')


@route('DELETE', '/blocklist/{bid}')
def blocklist_delete(h, q, b, bid):
    if bid == 'all':
        db.x('DELETE FROM blocklist')
    else:
        db.x('DELETE FROM blocklist WHERE id=?', (_int(bid),))
    return {'ok': True}


@route('GET', '/wanted/missing')
def wanted_missing(h, q, b):
    page, size = _int(q.get('page'), 1), min(_int(q.get('pageSize'), 50), 500)
    rows, total = library.wanted_missing(size, (page - 1) * size, q.get('includeUnmonitored') == '1')
    return {'records': rows, 'total': total, 'page': page, 'pageSize': size}


@route('GET', '/wanted/cutoff')
def wanted_cutoff(h, q, b):
    page, size = _int(q.get('page'), 1), min(_int(q.get('pageSize'), 50), 500)
    rows, total = library.wanted_cutoff(size, (page - 1) * size)
    return {'records': rows, 'total': total, 'page': page, 'pageSize': size}


@route('GET', '/wanted/mismatch')
def wanted_mismatch(h, q, b):
    page, size = _int(q.get('page'), 1), min(_int(q.get('pageSize'), 50), 500)
    rows, total = library.wanted_mismatch(size, (page - 1) * size)
    return {'records': rows, 'total': total, 'page': page, 'pageSize': size}


@route('GET', '/rip')
def rip_state(h, q, b):
    from . import ripping
    return ripping.state()


@route('POST', '/rip/agent')
def rip_agent_add(h, q, b):
    from . import ripping
    return ripping.new_agent(b.get('name'))


@route('POST', '/rip/agent/{aid}/code')
def rip_agent_code(h, q, b, aid):
    from . import ripping
    if not db.q1('SELECT id FROM rip_agents WHERE id=?', (_int(aid),)):
        raise ApiError(404, 'not found')
    return ripping.pair_code(_int(aid))


@route('GET', '/rip/server')
def rip_server(h, q, b):
    """The address a ripper should use: the configured LAN address, else this request's host."""
    host = h.headers.get('Host') or ''
    return {'server': config.get('rip').get('agent_url') or 'http://%s%s' % (host, config.get('host')['url_base'])}


@route('DELETE', '/rip/agent/{aid}')
def rip_agent_delete(h, q, b, aid):
    db.x('DELETE FROM rip_agents WHERE id=?', (_int(aid),))
    return {'ok': True}


@route('POST', '/rip/job/{jid}/start')
def rip_start(h, q, b, jid):
    from . import ripping
    need(b, 'release_mbid')
    m = re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', b['release_mbid'])
    if not m:
        raise ApiError(400, 'not a MusicBrainz release id or link')
    return ripping.start(_int(jid), m.group(0))


@route('POST', '/rip/job/{jid}/cancel')
def rip_cancel(h, q, b, jid):
    from . import ripping
    ripping.cancel(_int(jid))
    return {'ok': True}


@route('POST', '/rip/job/{jid}/eject')
def rip_eject(h, q, b, jid):
    db.update('rip_jobs', _int(jid), {'eject': 1})
    return {'ok': True}


@route('GET', '/reconcile/{alid}')
def reconcile_get(h, q, b, alid):
    return library.reconcile_album(_int(alid))


@route('POST', '/reconcile/{alid}')
def reconcile_post(h, q, b, alid):
    # always re-analyse: an earlier fix (two folders holding the same album) can change the right answer
    r = library.reconcile_album(_int(alid))
    action = b.get('action') or r.get('action')
    if action not in ('keep', 'delete', 'purge', 'edition', 'move', 'replace', 'duplicate'):
        raise ApiError(400, 'choose what to do with these files')
    if action in ('edition', 'move', 'replace', 'duplicate') and action != r.get('action'):
        raise ApiError(409, 'the situation changed — it now looks like: ' + r.get('summary', ''))
    res = library.apply_reconcile(r, action)
    res['summary'] = r.get('summary')
    return res


@route('GET', '/calendar')
def calendar(h, q, b):
    start = q.get('start') or (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    end = q.get('end') or (datetime.date.today() + datetime.timedelta(days=90)).isoformat()
    rows = db.q(library.ALBUM_SQL + ' WHERE al.release_date>=? AND al.release_date<=? ORDER BY al.release_date',
                (start, end))
    return [library.decorate_album(r) for r in rows]


# ================================================================== commands
@route('POST', '/command')
def command(h, q, b):
    need(b, 'name')
    name = b.pop('name')
    if name not in jobs.HANDLERS:
        raise ApiError(400, 'unknown command %s' % name)
    if config.library_only() and name in jobs.DOWNLOAD_COMMANDS:
        raise ApiError(409, 'Downloads are off in Library Only mode (Settings > General).')
    cid = jobs.enqueue(name, b, trigger='manual')
    return {'id': cid, 'name': name, 'status': 'queued'}


@route('GET', '/command')
def commands(h, q, b):
    return jobs.recent(_int(q.get('limit'), 30))


@route('GET', '/command/{cid}')
def command_get(h, q, b, cid):
    c = db.q1('SELECT * FROM commands WHERE id=?', (_int(cid),))
    if not c:
        raise ApiError(404, 'command not found')
    return c


# ================================================================== settings
@route('GET', '/config')
def config_all(h, q, b):
    return config.public()


@route('PUT', '/config/{section}')
def config_put(h, q, b, section):
    if section not in config.DEFAULTS:
        raise ApiError(404, 'unknown section')
    if section == 'buddies':
        if 'relay_url' in b:
            b['relay_url'] = buddies.validate_relay(b['relay_url'])
        if b.get('enabled'):
            try:
                buddies.wire()
                import websocket
            except ImportError:
                raise ApiError(400, 'Install the Audarr requirements or update your container to use Buddies')
    if section == 'host':
        if two_factor.enabled():
            hs = config.get('host')
            if b.get('password') or ('username' in b and b['username'] != hs['username']):
                raise ApiError(409, 'Turn off two-factor authentication before changing the username or password, then set it up again.')
            if ('auth_method' in b and b['auth_method'] != 'forms') or ('auth_required' in b and b['auth_required'] != 'enabled'):
                raise ApiError(409, 'Two-factor authentication requires the login page and authentication on all networks.')
        if b.get('password'):
            if len(b['password']) < 6:
                raise ApiError(400, 'password must be at least 6 characters')
            config.get('host')['password_hash'] = config.hash_password(b['password'])
        if b.get('auth_method') not in (None, 'none', 'forms', 'basic'):
            raise ApiError(400, 'bad auth_method')
        if b.get('regenerate_api_key'):
            import secrets
            config.get('host')['api_key'] = secrets.token_hex(16)
    if section == 'media':
        for k in ('standard_track_format', 'multi_disc_track_format', 'artist_folder_format', 'album_folder_format'):
            if k in b and not str(b[k]).strip():
                raise ApiError(400, '%s cannot be empty' % k)
        if b.get('standard_track_format') and not re.search(r'(?i)\{track', b['standard_track_format']) \
                and not re.search(r'(?i)\{track title', b['standard_track_format']):
            raise ApiError(400, 'track format needs {track:00} or {Track Title}')
    config.update(section, b)
    if section == 'host' and (b.get('password') or 'username' in b) and (not two_factor.enabled() or valid_session(h._cookies().get('audarr_session', ''))):
        # Keep the authorized browser signed in, including first-run security setup.
        hs = config.get('host')
        ck = 'audarr_session=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d' % (urllib.parse.quote(make_session(hs['username'])), 30 * 86400)
        return (json.dumps(config.public(section)).encode(), 'application/json', {'Set-Cookie': ck})
    return config.public(section)


@route('POST', '/config/naming/examples')
def naming_examples(h, q, b):
    media = dict(config.get('media'))
    media.update({k: v for k, v in (b or {}).items() if k in media})
    return naming.examples(media)


@route('GET', '/qualitydefinition')
def quality_defs(h, q, b):
    return [{'id': i, 'title': t, 'lossless': ll, 'rank': r} for i, t, ll, r in quality.QUALITIES]


def _crud(table, list_fields=(), json_fields=('settings',), validate=None, after=None):
    def lst(h, q, b):
        rows = db.q('SELECT * FROM %s ORDER BY id' % table)
        for r in rows:
            for f in json_fields + tuple(list_fields):
                if f in r:
                    r[f] = db.jload(r[f], {} if f == 'settings' else [])
        return rows

    def _clean(b):
        cols = {r['name'] for r in db.q("PRAGMA table_info(%s)" % table)} - {'id'}
        row = {}
        for k, v in b.items():
            if k in cols:
                row[k] = db.json_dumps(v) if (k in json_fields or k in list_fields) else (
                    (1 if v else 0) if isinstance(v, bool) else v)
        if validate:
            validate(row, b)
        return row

    def required():
        return [r['name'] for r in db.q("PRAGMA table_info(%s)" % table)
                if r['notnull'] and r['dflt_value'] is None and r['name'] != 'id']

    def add(h, q, b):
        row = _clean(b)
        missing = [k for k in required() if row.get(k) in (None, '')]
        if missing:
            raise ApiError(400, '%s is required' % ', '.join(missing))
        rid = db.insert(table, row)
        if after:
            after()
        r = lst(h, q, b)
        out = next(x for x in r if x['id'] == rid)
        out['_created'] = True
        return out

    def put(h, q, b, rid):
        if not db.q1('SELECT id FROM %s WHERE id=?' % table, (_int(rid),)):
            raise ApiError(404, 'not found')
        row = _clean(b)
        if row:
            db.update(table, _int(rid), row)
        if after:
            after()
        return next((x for x in lst(h, q, b) if x['id'] == _int(rid)), {})

    def delete(h, q, b, rid):
        db.x('DELETE FROM %s WHERE id=?' % table, (_int(rid),))
        if after:
            after()
        return {'ok': True}
    return lst, add, put, delete


def _network_path(p):
    if p.startswith('\\\\') or p.startswith('//'):
        return True
    if config.WINDOWS and len(p) >= 2 and p[1] == ':':
        try:
            import ctypes
            return ctypes.windll.kernel32.GetDriveTypeW(p[:2] + '\\') == 4      # DRIVE_REMOTE (mapped drive)
        except Exception:
            return False
    return False


def _validate_root(row, b):
    p = row.get('path')
    if p is not None:
        p = os.path.normpath(p)
        if config.WINDOWS_SERVICE and _network_path(p):
            raise ApiError(409, 'WINDOWS_SERVICE_SHARE: Audarr is running as a Windows service, which cannot see network '
                                'shares or mapped drives. Switch Audarr to "Start when I sign in" to use %s.' % p)
        if not os.path.isdir(p):
            raise ApiError(400, 'folder does not exist inside the container: %s' % p)
        if not os.access(p, os.W_OK):
            raise ApiError(400, 'Audarr cannot write to %s (check the container user / mount)' % p)
        row['path'] = p


def _validate_qp(row, b):
    items = b.get('items')
    if items is not None:
        if not items:
            raise ApiError(400, 'pick at least one quality')
        if b.get('cutoff') not in items:
            raise ApiError(400, 'the cutoff must be one of the allowed qualities')


for _path, _table, _lf, _jf, _v in [
        ('rootfolder', 'root_folders', (), (), _validate_root),
        ('qualityprofile', 'quality_profiles', ('items',), (), _validate_qp),
        ('metadataprofile', 'metadata_profiles', ('primary_types', 'secondary_types', 'release_statuses'), (), None),
        ('indexer', 'indexers', (), ('settings',), None),
        ('downloadclient', 'download_clients', (), ('settings',), None),
        ('remotepathmapping', 'remote_path_mappings', (), (), None),
        ('notification', 'notifications', (), ('settings',), None)]:
    _l, _a, _p, _d = _crud(_table, _lf, _jf, _v)
    route('GET', '/' + _path)(_l)
    route('POST', '/' + _path)(_a)
    route('PUT', '/' + _path + '/{rid}')(_p)
    route('DELETE', '/' + _path + '/{rid}')(_d)


@route('GET', '/rootfolder/stats')
def rootfolder_stats(h, q, b):
    out = []
    for rf in db.q('SELECT * FROM root_folders'):
        free = total = None
        try:
            du = shutil.disk_usage(rf['path'])
            free, total = du.free, du.total
        except OSError:
            pass
        rf['free_space'], rf['total_space'] = free, total
        rf['unmapped'] = db.q1("SELECT COUNT(*) n FROM unmapped_folders WHERE root_folder_id=? AND kind='artist'",
                               (rf['id'],))['n']
        rf['accessible'] = os.path.isdir(rf['path'])
        out.append(rf)
    return out


@route('POST', '/indexer/test')
def indexer_test(h, q, b):
    if not ((b.get('settings') or {}).get('url') or '').strip():
        raise ApiError(400, 'URL is required')
    return indexers.test({'name': b.get('name') or 'test', 'settings': b.get('settings') or {}})


@route('POST', '/downloadclient/test')
def client_test(h, q, b):
    if b.get('kind') not in clients.KINDS:
        raise ApiError(400, 'kind must be one of: %s' % ', '.join(clients.KINDS))
    return clients.make({'kind': b.get('kind'), 'settings': b.get('settings') or {}}).test()


@route('POST', '/notification/test')
def notification_test(h, q, b):
    return notify.test({'kind': b.get('kind'), 'settings': db.json_dumps(b.get('settings') or {}), 'name': 'test'})


@route('POST', '/metadata/check')
def metadata_check(h, q, b):
    """Check a MusicBrainz mirror address; with use=true also switch Audarr to it (lookups unlimited; artist search stays
    on the public server unless the mirror has a search index)."""
    try:
        r = metadata.check_mirror(b.get('url'))
    except ValueError as e:
        raise ApiError(400, str(e))
    if b.get('use'):
        upd = {'musicbrainz_url': r['url'], 'musicbrainz_rate_limit': 0 if not r['public'] else 1}
        if r['search'] and not r['public']:
            upd.update(musicbrainz_search_url=r['url'], search_rate_limit=0)
        config.update('metadata', upd)
        metadata._cache.clear()
        r['saved'] = True
    return r


@route('POST', '/metadata/public')
def metadata_public(h, q, b):
    """Back to the public MusicBrainz server (polite 1 request/second)."""
    config.update('metadata', {'musicbrainz_url': 'https://musicbrainz.org/ws/2', 'musicbrainz_rate_limit': 1,
                               'musicbrainz_search_url': 'https://musicbrainz.org/ws/2', 'search_rate_limit': 1})
    metadata._cache.clear()
    return config.public('metadata')


@route('POST', '/metadata/test')
def metadata_test(h, q, b):
    return metadata.test()


@route('POST', '/prowlarr/import')
def prowlarr_import(h, q, b):
    """Convenience: add enabled Usenet and torrent indexers from Prowlarr as Newznab/Torznab proxies."""
    need(b, 'url', 'api_key')
    base = b['url'].rstrip('/')
    ixs = http('%s/api/v1/indexer' % base, headers={'X-Api-Key': b['api_key']}, timeout=20) or []
    added = []
    for ix in ixs:
        if ix.get('protocol') not in ('usenet','torrent') or not ix.get('enable'):
            continue
        name = '%s (Prowlarr)' % ix['name']
        if db.q1('SELECT id FROM indexers WHERE name=?', (name,)):
            continue
        db.insert('indexers', {'name': name, 'kind': 'torznab' if ix.get('protocol')=='torrent' else 'newznab', 'enabled': 1, 'rss': 1, 'search': 1, 'priority': 25,
                               'settings': db.json_dumps({'url': '%s/%d' % (base, ix['id']), 'api_path': '/api',
                                                          'api_key': b['api_key'], 'categories': indexers.DEFAULT_CATS,
                                                          'music_search': True})})
        added.append(name)
    return {'added': added}


@route('POST', '/lidarr/preview')
def lidarr_preview(h, q, b):
    """Read a Lidarr server (URL + API key) and show what an import would bring over. Lidarr is only read."""
    from . import lidarr
    try:
        if b.get('_raw') is not None:                      # a Lidarr backup zip was uploaded
            tok = lidarr.stash(b['_raw'])
            return dict(lidarr.preview(None, None, tok), backup=tok)
        return lidarr.preview(b.get('url'), b.get('api_key'), b.get('backup'))
    except ValueError as e:
        raise ApiError(400, str(e))


@route('POST', '/lidarr/import')
def lidarr_import(h, q, b):
    """Import settings now; artists (with Lidarr's album monitoring) are added by the ImportLidarr job."""
    from . import lidarr
    try:
        report, plan = lidarr.run_import(b.get('url'), b.get('api_key'), b, b.get('backup'))
    except ValueError as e:
        raise ApiError(400, str(e))
    lidarr.forget(b.get('backup'))
    report['command_id'] = jobs.enqueue('ImportLidarr', {'plan': plan, 'search': bool(b.get('search'))},
                                        trigger='lidarr') if plan else None
    return report


# ================================================================== library import / manual import
@route('GET', '/unmapped')
def unmapped(h, q, b):
    jobs.find_unmapped()
    return db.q("SELECT * FROM unmapped_folders WHERE kind='artist' ORDER BY path")


@route('GET', '/libraryimport/match')
def library_import_match(h, q, b):
    need(q, 'path')
    from . import library_import
    return library_import.match(q['path'], q.get('term'), q.get('kind'))


@route('GET', '/libraryimport/album')
def library_import_album_review(h, q, b):
    need(q, 'path', 'release_mbid')
    from . import library_import
    return library_import.review(q['path'], q['release_mbid'])


@route('POST', '/libraryimport/album')
def library_import_album(h, q, b):
    from . import library_import
    plan = library_import.plan_album(b)
    return {'command_id': jobs.enqueue('ImportLibraryAlbum', {'plan': plan})}


@route('POST', '/libraryimport')
def library_import(h, q, b):
    """Add an artist using an EXISTING folder (keeps the folder, scans its files)."""
    need(b, 'mbid', 'path', 'quality_profile_id', 'metadata_profile_id')
    path = os.path.normpath(b['path'])
    from . import library_import
    if library_import.facts(path)['kind'] != 'artist':
        raise ApiError(400, 'This contains album-level audio. Use Album / compilation matching and review its edition instead.')
    rf = next((r for r in db.q('SELECT * FROM root_folders') if inside(path, r['path']) and not inside(r['path'], path)), None)
    if not rf:
        raise ApiError(400, 'folder is not inside a root folder')
    a = library.add_artist(b['mbid'], rf['id'], _int(b['quality_profile_id']), _int(b['metadata_profile_id']),
                           *_artist_add_settings(b, default_search=False))
    db.update('artists', a['id'], {'path': path})
    db.x('DELETE FROM unmapped_folders WHERE path=?', (path,))
    result = library.get_artist(a['id'])
    if a.get('refresh_command_id') is not None:
        result['refresh_command_id'] = a['refresh_command_id']
    return result


@route('GET', '/manualimport')
def manual_import_list(h, q, b):
    need(q, 'path')
    if q.get('albumId'):
        return importer.track_review(_int(q['albumId']), q['path'])
    return importer.manual_import_candidates(q['path'])


@route('POST', '/manualimport')
def manual_import(h, q, b):
    need(b, 'album_id', 'path')
    if not db.q1('SELECT id FROM albums WHERE id=?', (_int(b['album_id']),)):
        raise ApiError(404, 'album not found')
    if not os.path.exists(b['path']):
        raise ApiError(400, 'path does not exist: %s' % b['path'])
    body = {'album_id': _int(b['album_id']), 'path': b['path'], 'force': bool(b.get('force', True))}
    if 'cue_stamp' in b:
        importer.verify_cue(b['path'],b['cue_stamp'])
        body.update(cue_stamp=b['cue_stamp'],force=False)
    elif 'file_matches' in b:
        importer.validate_file_matches(body['album_id'], b['path'], b['file_matches'])
        body.update(file_matches=b['file_matches'], force=False)
    cid = jobs.enqueue('ManualImport', body)
    return {'id': cid}


@route('GET', '/filesystem')
def filesystem(h, q, b):
    raw = q.get('path') or ''
    if config.WINDOWS and raw in ('', '/', '\\', 'Computer'):
        import string
        drives = [{'name': '%s:\\' % d, 'path': '%s:\\' % d} for d in string.ascii_uppercase if os.path.isdir('%s:\\' % d)]
        return {'path': 'Computer', 'parent': None, 'directories': drives,
                'hint': 'Network share? Type its path above, e.g. \\\\NAS\\Music, and press Enter.'}
    if config.WINDOWS and re.fullmatch(r'[A-Za-z]:', raw):
        raw += '\\'
    if config.WINDOWS and re.match(r'^[A-Za-z]:[^\\/]',raw):
        raise ApiError(400, 'Use a full Windows path such as C:/Music, including the slash after the drive letter.')
    p = os.path.normpath(raw or '/')
    if not os.path.isdir(p) and q.get('strict') == 'true':
        raise ApiError(400, 'Folder not found or not accessible: '+p)
    if not os.path.isdir(p):
        p = os.path.dirname(p) if os.path.isdir(os.path.dirname(p)) else ('Computer' if config.WINDOWS else '/')
        if p == 'Computer':
            return filesystem(h, {'path': 'Computer'}, b)
    dirs = []
    try:
        for e in sorted(os.listdir(p), key=str.lower):
            fp = os.path.join(p, e)
            if os.path.isdir(fp) and not e.startswith('.'):
                dirs.append({'name': e, 'path': fp})
    except OSError as e:
        raise ApiError(400, str(e))
    parent = os.path.dirname(p) if p != '/' else None
    if config.WINDOWS and parent == p:                     # C:\ -> drive list
        parent = 'Computer'
    return {'path': p, 'parent': parent, 'directories': dirs[:2000]}


# ================================================================== media covers (cached on disk)
def _cover_cache(kind, ident, urls, miss_suffix=".miss", miss_days=7, timeout=20):
    d = config.path('MediaCover', kind)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, '%s.jpg' % re.sub(r'[^0-9A-Za-z_-]', '', str(ident)))
    miss = p + miss_suffix
    if os.path.exists(p):
        return p
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < miss_days * 86400:
        return None
    for u in urls:
        if not u:
            continue
        try:
            data, ctype = http(u, timeout=timeout, raw=True, headers={'Accept': 'image/*'})
            if data and len(data) > 500 and ('image' in ctype or data[:3] == b'\xff\xd8\xff' or data[:4] == b'\x89PNG'):
                with NamedTemporaryFile(dir=d, prefix='.cover-', delete=False) as f:
                    temporary = f.name
                    try:
                        f.write(data)
                        f.close()
                        os.replace(temporary, p)
                    finally:
                        if os.path.exists(temporary):
                            os.unlink(temporary)
                return p
        except HttpError:
            continue
    open(miss, 'w').close()
    return None


@route('GET', '/mediacover/artist/{aid}')
def cover_artist(h, q, b, aid):
    a = db.q1('SELECT * FROM artists WHERE id=?', (_int(aid),))
    if not a:
        raise ApiError(404, 'artist not found')
    from . import artwork
    custom=artwork.artist_path(a)
    if os.path.isfile(custom):
        data,mime,_=_img(custom)
        return data,mime,{'Cache-Control':'no-cache'}
    urls = [a.get('image_url')]
    if not a.get('image_url'):
        u = metadata.deezer_artist_image(a['name'])
        if u:
            db.update('artists', a['id'], {'image_url': u}); urls = [u]
    p = _cover_cache('artist', a['mbid'], urls)
    data,mime,_=_img(p)
    return data,mime,{'Cache-Control':'no-cache'}


@route('POST', '/artist/{aid}/artwork/preview')
def artist_artwork_preview(h,q,b,aid):
    from . import artwork
    return artwork.prepare(_int(aid),b,kind='artist')


@route('POST', '/artist/{aid}/artwork')
def artist_artwork_save(h,q,b,aid):
    from . import artwork
    return artwork.save_artist(_int(aid),b.get('preview'))


@route('POST', '/album/{alid}/artwork/embed')
def album_artwork_embed(h,q,b,alid):
    from . import artwork,artwork_embedding
    identity=_int(alid)
    if not os.path.isfile(artwork.path(artwork.album(identity))):
        raw,_,_=cover_album(h,q,b,alid)
        import base64
        preview=artwork.prepare(identity,{'image':base64.b64encode(raw).decode()})
        artwork.save(identity,preview['preview'])
    return artwork_embedding.request(identity)


@route('GET', '/album/{alid}/artwork/embed/{token}')
def album_artwork_embedding_status(h,q,b,alid,token):
    from . import artwork_embedding
    return artwork_embedding.report(_int(alid),token)


@route('POST', '/album/{alid}/artwork/preview')
def album_artwork_preview(h,q,b,alid):
    from . import artwork
    return artwork.prepare(_int(alid),b)


@route('POST', '/album/{alid}/artwork')
def album_artwork_save(h,q,b,alid):
    from . import artwork
    return artwork.save(_int(alid),b.get('preview'))


@route('GET', '/mediacover/album/{alid}')
def cover_album(h, q, b, alid):
    al = db.q1('SELECT * FROM albums WHERE id=?', (_int(alid),))
    if not al:
        raise ApiError(404, 'album not found')
    from . import artwork
    if q.get('mbid') and q['mbid'] != al['mbid']:
        raise ApiError(404, 'album has changed')
    custom = artwork.path(al)
    if os.path.isfile(custom):
        return _img(custom)
    artist = library.get_artist(al['artist_id'])
    folder = library.album_folder_on_disk(al['id'])
    if folder and artist and inside(os.path.realpath(folder), os.path.realpath(artist['path'])):
        for filename in ('cover.jpg', 'folder.jpg', 'cover.png', 'folder.png'):
            local = os.path.join(folder, filename)
            if not inside(os.path.realpath(local), os.path.realpath(folder)):
                continue
            try:
                if os.path.isfile(local) and os.path.getsize(local) <= 12 * 1024 * 1024:
                    with open(local, 'rb') as f:
                        if f.read(8).startswith((b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n')):
                            return _img(local)
            except OSError:
                continue

    def urls():
        yield metadata.cover_url(al['mbid'])
        if al['release_mbid']:
            yield metadata.cover_url(al['release_mbid'], release=True)
        credit = al.get('artist_credit')
        names = library.artist_names(artist, credit) if artist else []
        if credit and norm(credit) not in library.VA_NAMES:
            names = [credit] + [name for name in names if norm(name) != norm(credit)]
        if names:
            yield metadata.deezer_album_cover(names, al['title'])

    return _img(_cover_cache('album', al['mbid'], urls(), miss_suffix='.cover-v2.miss', miss_days=1, timeout=6))


@route('GET', '/mediacover/lookup')
def cover_lookup(h, q, b):
    """Artist photo for add-artist search results (by name, not yet in the library)."""
    name = q.get('name') or ''
    p = _cover_cache('lookup', hashlib.md5(name.lower().encode()).hexdigest(), [metadata.deezer_artist_image(name)])
    return _img(p)


def _img(p):
    if not p:
        raise ApiError(404, 'no image')
    with open(p, 'rb') as f:
        data = f.read()
        mime = 'image/png' if data.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg'
        return (data, mime, {'Cache-Control': 'private, no-cache'})


# ================================================================== server
def bind():
    """Bind first: if the port is taken (another Audarr is running) we exit before starting any background work."""
    h = config.get('host')
    srv = ThreadingHTTPServer((h['bind'], h['port']), Handler)
    srv.daemon_threads = True
    return srv


def serve(srv):
    h = config.get('host')
    L.info('Audarr %s listening on http://%s:%d%s', config.VERSION, h['bind'], h['port'], h['url_base'])
    srv.serve_forever()

@route('POST','/music-assistant/key')
def music_assistant_key(h,q,b):
    from . import music_assistant
    return {'key':music_assistant.create_key()}

@route('DELETE','/music-assistant/key')
def music_assistant_revoke(h,q,b):
    from . import music_assistant
    music_assistant.revoke_key()
    return {'ok':True}


@route('GET', '/soulseek/pacing')
def pacing_status(h,q,b):
    from . import soulseek
    return {'message':soulseek._pacer.message()}


@route('POST', '/upgrade/plan')
def upgrade_plan(h,q,b):
    from . import upgrades
    return upgrades.plan(b)


@route('POST', '/upgrade/find')
def upgrade_find(h,q,b):
    from . import upgrades
    return upgrades.find(b)


@route('POST', '/upgrade/approve')
def upgrade_approve(h,q,b):
    from . import upgrades
    return upgrades.approve(b)
