"""HTTP-level tests: a real Audarr server on 127.0.0.1 with a temporary config. Covers who counts as "home network",
cross-site request refusal, sign-in lockout, sessions, and input validation."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from audarr import config, db  # noqa: E402


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config.CONFIG_DIR = tempfile.mkdtemp(prefix='audarr-http-')
        cfg = config.load()
        cfg['host'].update(bind='127.0.0.1', port=0)
        db.init(config.path('audarr.db'))
        from audarr import __main__ as main, api
        main.seed()
        cls.api = api
        cls.srv = api.bind()
        cls.base = 'http://127.0.0.1:%d' % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        h = config.get('host')
        h.update(password_hash='', username='', auth_method='forms', auth_required='disabled_for_local')
        self.api._FAILS.clear()

    def call(self, method, path, body=None, headers=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        hd = {'Content-Type': 'application/json'} if data is not None and raw is None else {}
        hd.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=hd)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    # ---------------------------------------------------------------- who is "home"
    def test_home_network_without_password(self):
        self.assertEqual(self.call('GET', '/api/v1/system/status')[0], 200)

    def test_forged_or_proxied_internet_address_is_not_home(self):
        for hdr in ({'X-Forwarded-For': '8.8.8.8'}, {'X-Forwarded-For': '8.8.8.8, 192.168.1.2'},
                    {'X-Forwarded-For': '192.168.1.2, 8.8.8.8'}, {'CF-Connecting-IP': '1.1.1.1'},
                    {'X-Real-IP': '9.9.9.9'}):
            self.assertEqual(self.call('GET', '/api/v1/system/status', headers=hdr)[0], 403, hdr)

    def test_lan_visitor_through_lan_proxy_is_home(self):
        self.assertEqual(self.call('GET', '/api/v1/system/status', headers={'X-Forwarded-For': '192.168.1.20'})[0], 200)

    # ---------------------------------------------------------------- cross-site requests
    def test_cross_site_writes_refused(self):
        self.assertEqual(self.call('POST', '/api/v1/system/backup', raw=b'x', headers={'Content-Type': 'text/plain'})[0], 403)
        self.assertEqual(self.call('POST', '/api/v1/system/backup', raw=b'a=1',
                                   headers={'Content-Type': 'application/x-www-form-urlencoded'})[0], 403)
        self.assertEqual(self.call('POST', '/api/v1/system/backup', {}, headers={'Sec-Fetch-Site': 'cross-site'})[0], 403)
        self.assertEqual(self.call('POST', '/api/v1/system/backup', {}, headers={'Sec-Fetch-Site': 'same-origin'})[0], 200)

    def test_api_key_works_for_scripts(self):
        key = config.get('host')['api_key']
        self.assertEqual(self.call('POST', '/api/v1/system/backup', raw=b'',
                                   headers={'Content-Type': 'text/plain', 'X-Api-Key': key})[0], 200)

    def test_lookup_when_musicbrainz_is_down(self):
        from audarr import metadata
        from audarr.util import HttpError
        dz = [{'name': 'Royal Blood', 'deezer_id': 1, 'fans': 5, 'albums': 4, 'picture': 'https://e-cdns-images.dzcdn.net/x.jpg'}]
        with mock.patch.object(metadata, 'search_artist', side_effect=HttpError('MusicBrainz is not answering', None)), \
                mock.patch.object(metadata, 'deezer_artists', return_value=dz):
            st, body, _ = self.call('GET', '/api/v1/artist/lookup?term=royal')
            self.assertEqual(st, 503)                            # Home Assistant / apps: a clear error, never ID-less results
            st, body, _ = self.call('GET', '/api/v1/artist/lookup?term=royal&fallback=1')
            r = json.loads(body)
            self.assertEqual((st, r[0]['source'], r[0]['mbid']), (200, 'deezer', None))
            st, body, _ = self.call('GET', '/api/v1/artist/suggest?term=royal')
            self.assertEqual(json.loads(body)[0]['name'], 'Royal Blood')

    # ---------------------------------------------------------------- sign-in
    def _set_password(self, pw='correct horse'):
        h = config.get('host')
        h.update(username='admin', password_hash=config.hash_password(pw), auth_required='enabled')

    def test_login_lockout(self):
        self._set_password()
        with mock.patch('audarr.api.time.sleep'):
            for _ in range(10):
                self.assertEqual(self.call('POST', '/login', {'username': 'admin', 'password': 'nope'})[0], 401)
            self.assertEqual(self.call('POST', '/login', {'username': 'admin', 'password': 'correct horse'})[0], 429)

    def test_login_and_password_change_ends_sessions(self):
        self._set_password()
        st, _, hd = self.call('POST', '/login', {'username': 'admin', 'password': 'correct horse'})
        self.assertEqual(st, 200)
        cookie = hd['Set-Cookie'].split(';')[0]
        self.assertEqual(self.call('GET', '/api/v1/system/status', headers={'Cookie': cookie})[0], 200)
        self.assertEqual(self.call('GET', '/api/v1/system/status')[0], 401)           # no cookie, auth always required
        config.get('host')['password_hash'] = config.hash_password('a new one')
        self.assertEqual(self.call('GET', '/api/v1/system/status', headers={'Cookie': cookie})[0], 401)

    # ---------------------------------------------------------------- input validation
    def test_body_must_be_an_object(self):
        self.assertEqual(self.call('PUT', '/api/v1/config/media', raw=b'"x"', headers={'Content-Type': 'application/json'})[0], 400)
        self.assertEqual(self.call('POST', '/api/v1/command', raw=b'[1]', headers={'Content-Type': 'application/json'})[0], 400)

    def test_crud_reports_missing_fields_and_unknown_ids(self):
        for path in ('rootfolder', 'qualityprofile', 'metadataprofile', 'indexer', 'downloadclient', 'remotepathmapping',
                     'notification'):
            st, body, _ = self.call('POST', '/api/v1/' + path, {})
            self.assertEqual(st, 400, path)
            self.assertIn('required', json.loads(body)['error'])
            self.assertEqual(self.call('PUT', '/api/v1/%s/999999' % path, {'name': 'x'})[0], 404, path)
        self.assertEqual(self.call('GET', '/api/v1/command/999999')[0], 404)
        self.assertEqual(self.call('POST', '/api/v1/manualimport', {'album_id': 999999, 'path': '/'})[0], 404)

    def test_learns_public_https_address_for_install(self):
        config.get('host')['public_url'] = ''
        st, body, _ = self.call('GET', '/api/v1/system/status', headers={'X-Forwarded-Proto': 'https', 'Host': '192.168.1.9:8690'})
        self.assertEqual(json.loads(body)['publicUrl'], '')                       # a LAN address is not "public"
        st, body, _ = self.call('GET', '/api/v1/system/status', headers={'X-Forwarded-Proto': 'https', 'Host': 'bad host!'})
        self.assertEqual(json.loads(body)['publicUrl'], '')
        st, body, _ = self.call('GET', '/api/v1/system/status', headers={'X-Forwarded-Proto': 'https', 'Host': 'music.example.com'})
        self.assertEqual(json.loads(body)['publicUrl'], 'https://music.example.com')

    def test_static_files_cannot_escape_web_folder(self):
        st, body, _ = self.call('GET', '/../audarr/config.py')
        self.assertEqual(st, 200)
        self.assertNotIn(b'def hash_password', body)                                    # SPA fallback, not the file


if __name__ == '__main__':
    unittest.main()
