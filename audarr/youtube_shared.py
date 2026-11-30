"""Client for Audarr's shared sign-in service. No Google app secret is distributed.

Only device authorization and token renewal pass through the service. Library
requests go directly from this server to Google's read-only YouTube API.
"""
AUTH_URL = 'https://audarr-auth.asecomputerrepair.com'


class SharedSignInUnavailable(ValueError):
    pass


class SharedCredentials:
    def __init__(self, session):
        self.session = session

    def _request(self, path, data):
        import requests
        try:
            response = self.session.post(AUTH_URL + path, json=data, allow_redirects=False)
            if response.status_code >= 500:
                raise SharedSignInUnavailable('Audarr’s shared Google sign-in is temporarily unavailable. Try again shortly; library file imports still work.')
            if response.status_code == 429:
                return {'error': 'slow_down'}
            if response.status_code not in (200, 400):
                raise ValueError()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except requests.RequestException:
            raise
        except SharedSignInUnavailable:
            raise
        except Exception:
            raise SharedSignInUnavailable('Audarr’s shared Google sign-in returned an unexpected response. Try again shortly.') from None

    def get_code(self):
        return self._request('/v1/device/code', {})

    def token_from_code(self, device_code):
        return self._request('/v1/device/token', {'device_code': device_code})

    def refresh_token(self, refresh_token):
        from .youtube_oauth import _read_only_token
        result = self._request('/v1/token/refresh', {'refresh_token': refresh_token})
        if result.get('error') or not _read_only_token(result):
            raise SharedSignInUnavailable('Your Google connection needs attention. Connect with Google again.')
        return result
