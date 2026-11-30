"""Google device sign-in for headless Audarr servers, using ytmusicapi's OAuth client.

Google passwords are entered only at Google. Device codes live in memory until authorization
finishes; client credentials and refresh tokens stay in separate private config files.
"""
import functools
import json
import os
import secrets
import threading
import time
from urllib.parse import urlsplit

from . import config

_lock = threading.RLock()
_pending = {}
_completed = {}
SCOPE = 'https://www.googleapis.com/auth/youtube.readonly'


def _read_only_token(token):
    return isinstance(token, dict) and isinstance(token.get('scope'), str) and set(token['scope'].split()) == {SCOPE}


def token_path():
    return config.path('youtube-oauth.json')


def client_path():
    return config.path('youtube-oauth-client.json')


def _read_client():
    cid = os.environ.get('AUDARR_YOUTUBE_CLIENT_ID', '').strip()
    secret = os.environ.get('AUDARR_YOUTUBE_CLIENT_SECRET', '').strip()
    if cid and secret:
        return {'client_id': cid, 'client_secret': secret}
    try:
        with open(client_path(), encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, dict) and data.get('client_id') and data.get('client_secret'):
                return {k: data[k] for k in ('client_id', 'client_secret')}
    except (OSError, ValueError, KeyError):
        pass
    return {'provider': 'shared'}


def _provider(credentials):
    return 'shared' if credentials.get('provider') == 'shared' else 'custom'


def _compatible(token, credentials):
    return (_read_only_token(token) and token.get('provider', 'custom') == _provider(credentials)
            and (_provider(credentials) == 'shared' or not token.get('client_id')
                 or token['client_id'] == credentials.get('client_id')))


def status():
    credentials = _read_client()
    connected = False
    reconnect = False
    if os.path.isfile(token_path()):
        try:
            with open(token_path(), encoding='utf-8') as f:
                connected = _compatible(json.load(f), credentials)
            reconnect = not connected
        except (OSError, ValueError):
            reconnect = True
    return {'oauth_configured': _provider(credentials) == 'shared' or bool(credentials.get('client_id') and credentials.get('client_secret')),
            'oauth_provider': _provider(credentials),
            'oauth_environment_managed': bool(os.environ.get('AUDARR_YOUTUBE_CLIENT_ID') and os.environ.get('AUDARR_YOUTUBE_CLIENT_SECRET')),
            'oauth_connected': connected, 'oauth_reconnect_required': reconnect}


def _save_private(path, data):
    temp = path + '.tmp'
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(temp, path)
        os.chmod(path, 0o600)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def configure(client_id, client_secret):
    if os.environ.get('AUDARR_YOUTUBE_CLIENT_ID') and os.environ.get('AUDARR_YOUTUBE_CLIENT_SECRET'):
        raise ValueError('Google sign-in is configured by the server environment. Change it there.')
    if (not isinstance(client_id, str) or not isinstance(client_secret, str)
            or not client_id.strip().endswith('.apps.googleusercontent.com')
            or not 1 <= len(client_secret.strip()) <= 4096 or len(client_id) > 4096
            or any(c.isspace() for c in client_id.strip() + client_secret.strip())):
        raise ValueError('enter the Google OAuth client ID and secret for TVs and Limited Input devices')
    with _lock:
        _save_private(client_path(), {'client_id': client_id.strip(), 'client_secret': client_secret.strip()})
        disconnect()
    return status()


def use_shared():
    if os.environ.get('AUDARR_YOUTUBE_CLIENT_ID') and os.environ.get('AUDARR_YOUTUBE_CLIENT_SECRET'):
        raise ValueError('Remove the custom Google credentials from the server environment to use Audarr sign-in.')
    with _lock:
        disconnect()
        if os.path.isfile(client_path()):
            os.remove(client_path())
    return status()


def _session():
    import requests
    session = requests.Session()
    session.request = functools.partial(session.request, timeout=20)
    return session


def _credentials(credentials=None):
    settings = credentials if credentials is not None else _read_client()
    if _provider(settings) == 'shared':
        from .youtube_shared import SharedCredentials
        return SharedCredentials(_session())
    try:
        from ytmusicapi import OAuthCredentials
    except ImportError:
        raise ValueError('Google sign-in needs ytmusicapi installed on the Audarr server')
    if not settings.get('client_id') or not settings.get('client_secret'):
        raise ValueError('set up Google sign-in once on this Audarr server first')
    class ReadOnlyCredentials(OAuthCredentials):
        def get_code(self):
            # ytmusicapi's default requests account-management access. Override only this
            # request; token exchange/refresh keep using its normal credential handling.
            response = self._send_request('https://oauth2.googleapis.com/device/code', data={'scope': SCOPE})
            return response.json()

        def refresh_token(self, refresh_token):
            fresh = super().refresh_token(refresh_token)
            if 'scope' in fresh and not _read_only_token(fresh):
                raise ValueError('Google returned broader permissions during token refresh; reconnect with read-only access')
            return fresh

    return ReadOnlyCredentials(**settings, session=_session())


def start():
    with _lock:
        credentials = _read_client()
        oauth = _credentials(credentials)
        try:
            response = oauth.get_code()
        except Exception as error:
            from .youtube_shared import SharedSignInUnavailable
            if isinstance(error, SharedSignInUnavailable):
                raise ValueError(str(error)) from None
            if _provider(credentials) == 'shared':
                raise ValueError('Audarr’s Google sign-in service could not be reached. Try again shortly; library file imports still work.') from None
            raise ValueError('Google sign-in could not start. Check the OAuth client type, enabled YouTube Data API, and connection.') from None
        if isinstance(response, dict) and response.get('error') == 'slow_down':
            raise ValueError('Too many sign-in attempts. Wait a minute, then try again.')
        try:
            if not isinstance(response, dict):
                raise ValueError()
            url = response.get('verification_url') or response.get('verification_uri')
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or parsed.hostname not in ('google.com', 'www.google.com', 'accounts.google.com'):
                raise ValueError()
            device_code = response['device_code']
            user_code = response['user_code']
            if not isinstance(device_code, str) or not isinstance(user_code, str) or not device_code or not user_code:
                raise ValueError()
            expires_in = max(1, min(1800, int(response['expires_in'])))
            interval = max(5, int(response.get('interval') or 5))
        except (KeyError, TypeError, ValueError):
            if _provider(credentials) == 'shared':
                raise ValueError('Audarr’s shared Google sign-in is temporarily unavailable. Try again shortly.') from None
            raise ValueError('Google could not issue a sign-in code. Check the OAuth client type and YouTube Data API setup.')
        flow_id = secrets.token_urlsafe(32)
        _completed.pop(os.path.abspath(config.CONFIG_DIR), None)
        _pending[os.path.abspath(config.CONFIG_DIR)] = {
            'id': flow_id, 'device_code': device_code, 'credentials': credentials,
            'expires': time.time() + expires_in, 'interval': interval, 'next_poll': time.time() + interval,
        }
        return {'flow_id': flow_id, 'user_code': user_code, 'verification_url': url,
                'expires_in': expires_in, 'interval': interval}


def poll(flow_id):
    with _lock:
        key = os.path.abspath(config.CONFIG_DIR)
        completed = _completed.get(key)
        if (isinstance(flow_id, str) and completed and time.time() < completed['expires']
                and secrets.compare_digest(completed['id'], flow_id) and status()['oauth_connected']):
            return {'state': 'connected'}
        flow = _pending.get(key)
        if not isinstance(flow_id, str) or not flow or not secrets.compare_digest(flow['id'], flow_id):
            raise ValueError('sign-in session ended; start Google sign-in again')
        now = time.time()
        if now >= flow['expires']:
            _pending.pop(key, None)
            return {'state': 'expired', 'message': 'The code expired. Start sign-in again.'}
        if now < flow['next_poll']:
            return {'state': 'pending', 'interval': max(1, int(flow['next_poll'] - now) + 1)}
        flow['next_poll'] = now + flow['interval']
        try:
            result = _credentials(flow['credentials']).token_from_code(flow['device_code'])
        except Exception as error:
            # No raw Google response or credentials may be exposed in API errors/logs.
            from requests.exceptions import RequestException
            from .youtube_shared import SharedSignInUnavailable
            if isinstance(error, (RequestException, SharedSignInUnavailable)):
                return {'state': 'pending', 'interval': flow['interval'], 'message': 'Cannot reach Google yet. Retrying…'}
            _pending.pop(key, None)
            if _provider(flow['credentials']) == 'shared':
                return {'state': 'failed', 'message': 'Google could not complete sign-in. Start sign-in again.'}
            return {'state': 'failed', 'message': 'Google could not complete sign-in. Check the OAuth client ID, secret, and app setup.'}
        if not isinstance(result, dict):
            _pending.pop(key, None)
            return {'state': 'failed', 'message': 'Google returned an unexpected response. Start sign-in again.'}
        error = result.get('error')
        if error == 'authorization_pending':
            return {'state': 'pending', 'interval': flow['interval']}
        if error == 'slow_down':
            flow['interval'] += 5
            flow['next_poll'] = time.time() + flow['interval']
            return {'state': 'pending', 'interval': flow['interval']}
        if error:
            _pending.pop(key, None)
            messages = {'access_denied': 'Google sign-in was declined. No new account was connected.',
                        'expired_token': 'The code expired. Start sign-in again.',
                        'invalid_grant': 'The code is no longer valid. Start sign-in again.'}
            return {'state': 'failed', 'message': messages.get(error, 'Google sign-in failed. Check the OAuth setup and try again.')}
        try:
            token = {k: result[k] for k in ('access_token', 'refresh_token', 'scope', 'token_type', 'expires_in')}
            if not all(isinstance(token[k], str) and token[k] for k in ('access_token', 'refresh_token', 'scope', 'token_type')):
                raise ValueError()
            if not _read_only_token(token):
                _pending.pop(key, None)
                return {'state': 'failed', 'message': 'Google returned permissions other than read-only YouTube access. '
                        'Remove Audarr from your Google account connections, then sign in again.'}
            if token['token_type'].lower() != 'bearer':
                raise ValueError()
            token['expires_in'] = int(token['expires_in'])
            if token['expires_in'] <= 0:
                raise ValueError()
            token['expires_at'] = int(time.time()) + token['expires_in']
            token['provider'] = _provider(flow['credentials'])
            if token['provider'] == 'custom':
                token['client_id'] = flow['credentials']['client_id']
            # Check access before replacing any working sign-in.
            make_client(token, flow['credentials']).get_library_playlists(limit=1)
        except Exception as error:
            _pending.pop(key, None)
            from .youtube_readonly import YouTubeReadError
            message = str(error) if isinstance(error, YouTubeReadError) else (
                'Google approved sign-in, but the YouTube connection check failed. Start sign-in again.')
            return {'state': 'failed', 'message': message}
        _save_private(token_path(), token)
        _pending.pop(key, None)
        _completed[key] = {'id': flow_id, 'expires': time.time() + 300}
        # Prefer the Google connection and remove obsolete browser session credentials.
        browser_auth = config.path('youtube-auth.json')
        if os.path.isfile(browser_auth):
            os.remove(browser_auth)
        return {'state': 'connected'}


def cancel(flow_id):
    with _lock:
        key = os.path.abspath(config.CONFIG_DIR)
        flow = _pending.get(key)
        if isinstance(flow_id, str) and flow and secrets.compare_digest(flow['id'], flow_id):
            _pending.pop(key, None)
    return {'ok': True}


def disconnect():
    with _lock:
        _pending.pop(os.path.abspath(config.CONFIG_DIR), None)
        _completed.pop(os.path.abspath(config.CONFIG_DIR), None)
        if os.path.isfile(token_path()):
            os.remove(token_path())


def make_client(token=None, credentials=None):
    from .youtube_readonly import YouTubeReadOnly
    if token is None:
        with open(token_path(), encoding='utf-8') as f:
            saved = json.load(f)
    else:
        saved = token
    settings = credentials if credentials is not None else _read_client()
    if not _compatible(saved, settings):
        raise ValueError('Reconnect YouTube Music to grant read-only access. Older account-management tokens are not used.')
    save = (lambda fresh: _save_private(token_path(), fresh)) if token is None else None
    return YouTubeReadOnly(saved, _credentials(settings), _session(), save=save)
