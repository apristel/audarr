"""HTTP-level tests: a real Audarr server on 127.0.0.1 with a temporary config. Covers who counts as "home network",
cross-site request refusal, sign-in lockout, sessions, and input validation."""
import json
import http.client
import os
import socket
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
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=3)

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
    def test_library_only_optional_pages_are_enforced_and_can_be_enabled_individually(self):
        from audarr import discover,usenet_search
        with mock.patch.dict(config.get('host'),{'library_only':True}),mock.patch.dict(config.get('library_mode'),{'calendar':False,'discover':False,'rip':False,'youtube':False}):
            with mock.patch.object(discover,'feed') as recommendations,mock.patch.object(usenet_search,'search') as external:
                for path in ('/discover','/calendar','/music/youtube','/rip','/search/usenet?term=unknown'):
                    code,_,_=self.call('GET','/api/v1'+path)
                    self.assertEqual(code,409,path)
                recommendations.assert_not_called();external.assert_not_called()
            config.get('library_mode')['discover']=True
            with mock.patch.object(discover,'feed',return_value={'artists':[]}) as recommendations:
                self.assertEqual(self.call('GET','/api/v1/discover')[0],200);recommendations.assert_called_once()
            self.assertEqual(self.call('GET','/api/v1/library/search?term=unknown')[0],200)

    def test_copy_report_surfaces_a_failed_background_command(self):
        from audarr import buddy_batch
        report_id='a'*32
        buddy_batch._report(report_id,{'state':'queued','artists':[]})
        cid=db.insert('commands',{'name':'BuddyArtistCopy','body':json.dumps({'report_id':report_id}),'status':'failed','queued':db.now(),'message':'Root folder is unavailable'})
        try:
            code,body,_=self.call('GET','/api/v1/buddies/copy-report/'+report_id)
            self.assertEqual(code,200);self.assertEqual(json.loads(body)['state'],'failed');self.assertIn('Root folder',json.loads(body)['message'])
        finally:db.x('DELETE FROM commands WHERE id=?',(cid,))

    def test_artist_add_choices_wait_for_selection_but_default_searches_all(self):
        from audarr import metadata
        root = db.insert('root_folders', {'path': tempfile.mkdtemp(prefix='audarr-picks-')})
        try:
            for mode in (None, 'albums', 'songs'):
                with self.subTest(mode=mode), mock.patch.object(metadata, 'artist', return_value={'name': 'Choice test'}):
                    payload = {'mbid': 'choice-test-' + str(mode), 'root_folder_id': root,
                               'quality_profile_id': 1, 'metadata_profile_id': 1,
                               'monitor': 'all', 'monitor_new': 'all', 'search': True}
                    if mode is not None:
                        payload['add_mode'] = mode
                    status, raw, _ = self.call('POST', '/api/v1/artist', payload)
                    self.assertEqual(status, 201)
                    artist = json.loads(raw)
                    command = db.q1('SELECT * FROM commands WHERE id=?', (artist['refresh_command_id'],))
                    body = db.jload(command['body'], {})
                    self.assertEqual(command['name'], 'RefreshArtist')
                    self.assertEqual(body['artist_id'], artist['id'])
                    self.assertEqual(body['initial_monitor'], 'all' if mode is None else 'none')
                    self.assertEqual(body['search'], mode is None)
                    self.assertEqual(artist['monitored'], 1 if mode is None else 0)
                    self.assertEqual(artist['monitor_new'], 'all' if mode is None else 'none')
                    db.x('DELETE FROM commands WHERE id=?', (command['id'],))
                    db.x('DELETE FROM artists WHERE id=?', (artist['id'],))
            payload['add_mode'] = 'unknown'
            with mock.patch('audarr.library.add_artist') as add:
                self.assertEqual(self.call('POST', '/api/v1/artist', payload)[0], 400)
                add.assert_not_called()
        finally:
            db.x('DELETE FROM root_folders WHERE id=?', (root,))

    def test_youtube_import_and_browse_never_enqueue(self):
        payload = {'collections': [{'id': 'http-playlist', 'title': 'HTTP playlist', 'tracks': [
            {'title': 'Example song', 'artists': [{'name': 'Example artist'}], 'videoId': 'abc'}]}]}
        with mock.patch('audarr.jobs.enqueue') as enqueue, mock.patch('audarr.search.grab') as grab:
            self.assertEqual(self.call('POST', '/api/v1/music/youtube/import', payload)[0], 200)
            status, raw, _ = self.call('GET', '/api/v1/music/youtube')
            self.assertEqual(status, 200)
            item = next(c for c in json.loads(raw)['collections'] if c['source_id'] == 'http-playlist')
            status, raw, _ = self.call('GET', '/api/v1/music/collections/' + str(item['id']))
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)['tracks'][0]['title'], 'Example song')
            enqueue.assert_not_called()
            grab.assert_not_called()

    def test_youtube_invalid_import_and_auth_return_useful_errors(self):
        for path, body in [('/music/youtube/import', {'collections': []}),
                           ('/music/youtube/connect', {'headers': {}})]:
            status, raw, _ = self.call('POST', '/api/v1' + path, body)
            self.assertEqual(status, 400)
            self.assertIn('error', json.loads(raw))

    def test_google_device_sign_in_routes_keep_secrets_on_server(self):
        with mock.patch.dict(os.environ, {'AUDARR_YOUTUBE_CLIENT_ID': '', 'AUDARR_YOUTUBE_CLIENT_SECRET': ''}), \
             mock.patch('audarr.youtube_oauth._credentials') as provider, \
             mock.patch('audarr.jobs.enqueue') as enqueue:
            provider.return_value.get_code.return_value = {
                'device_code': 'private-device-code', 'user_code': 'ABCD-EFGH',
                'verification_url': 'https://www.google.com/device', 'expires_in': 120, 'interval': 5,
            }
            status, raw, _ = self.call('POST', '/api/v1/music/youtube/oauth/configure', {
                'client_id': 'http-test.apps.googleusercontent.com', 'client_secret': 'private-client-secret'})
            self.assertEqual(status, 200)
            self.assertNotIn(b'private-', raw)
            status, raw, _ = self.call('POST', '/api/v1/music/youtube/oauth/start', {})
            self.assertEqual(status, 200)
            self.assertNotIn(b'private-', raw)
            flow = json.loads(raw)
            status, raw, _ = self.call('POST', '/api/v1/music/youtube/oauth/poll', {'flow_id': flow['flow_id']})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)['state'], 'pending')
            self.call('POST', '/api/v1/music/youtube/oauth/cancel', {'flow_id': flow['flow_id']})
            self.assertEqual(self.call('POST', '/api/v1/music/youtube/oauth/poll', {'flow_id': flow['flow_id']})[0], 400)
            enqueue.assert_not_called()

    def test_song_selection_reaches_grab_without_becoming_album_request(self):
        with mock.patch('audarr.search.grab', return_value='123') as grab:
            status, _, _ = self.call('POST', '/api/v1/release', {
                'album_id': 1, 'release': {'download_url': 'http://indexer/nzb', 'title': 'Release'},
                'track_ids': [4, 8]})
            self.assertEqual(status, 200)
            self.assertEqual(grab.call_args.kwargs['track_ids'], [4, 8])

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

    def test_early_rejections_deliver_response_with_unread_body(self):
        for _ in range(100):
            status, _, headers = self.call('POST', '/api/v1/system/backup', {}, headers={'Sec-Fetch-Site': 'cross-site'})
            self.assertEqual(status, 403)
            self.assertEqual(headers.get('Connection'), 'close')

    def test_early_rejection_does_not_wait_for_an_unfinished_upload(self):
        port = self.srv.server_address[1]
        with socket.create_connection(('127.0.0.1', port), timeout=2) as client:
            client.sendall(b'POST /api/v1/system/backup HTTP/1.1\r\nHost: localhost\r\n'
                           b'Content-Type: text/plain\r\nContent-Length: 10000000\r\n\r\nx')
            response = client.recv(4096)
            self.assertIn(b' 403 ', response)
            self.assertIn(b'Connection: close', response)

    def test_consumed_invalid_body_can_reuse_the_connection(self):
        connection = http.client.HTTPConnection('127.0.0.1', self.srv.server_address[1], timeout=3)
        try:
            connection.request('POST', '/api/v1/system/backup', body=b'{', headers={'Content-Type': 'application/json'})
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            self.assertNotEqual(response.getheader('Connection'), 'close')
            response.read()
            connection.request('GET', '/api/v1/system/status')
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            response.read()
        finally:
            connection.close()

    def test_api_key_works_for_scripts(self):
        key = config.get('host')['api_key']
        self.assertEqual(self.call('POST', '/api/v1/system/backup', raw=b'',
                                   headers={'Content-Type': 'text/plain', 'X-Api-Key': key})[0], 200)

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
