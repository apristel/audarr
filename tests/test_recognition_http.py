"""Recognition upload boundaries, authentication and persistent history over real HTTP."""
import http.client
import json
import tempfile
import threading
import unittest
from unittest import mock

from audarr import api, config, db, recognition


class RecognitionHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class ClosingHandler(api.Handler):
            def finish(self):
                try: super().finish()
                finally:
                    connection = getattr(db._local, 'c', None)
                    if connection is not None: connection.close(); db._local.c = None
                    self.server.request_finished.set()
        cls.server = api.ThreadingHTTPServer(('127.0.0.1', 0), ClosingHandler)
        cls.server.request_finished = threading.Event()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join(timeout=3)

    def setUp(self):
        self.old_dir, self.old_cfg = config.CONFIG_DIR, config._cfg
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-recognition-http-')
        config.CONFIG_DIR = self.temp.name; config.load()
        config.get('host').update(username='owner', password_hash=config.hash_password('test-password'), auth_required='enabled')
        db.init(config.path('audarr.db'))
        self.key = config.get('host')['api_key']
        self.track = {'artist':'Test artist', 'title':'Test song', 'album':'Test album'}

    def tearDown(self):
        db.conn().close(); db._local.c=None
        config.CONFIG_DIR, config._cfg = self.old_dir, self.old_cfg
        self.temp.cleanup()

    def call(self, method, path, body=None, headers=None, auth=True):
        self.server.request_finished.clear()
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_address[1], timeout=10)
        hd = {'X-Api-Key':self.key} if auth else {}
        hd.update(headers or {})
        try:
            connection.request(method, '/api/v1'+path, body=body, headers=hd)
            response = connection.getresponse(); raw=response.read()
            return response.status, json.loads(raw), dict(response.headers)
        finally:
            connection.close()
            self.server.request_finished.wait(3)

    def upload(self, **kwargs):
        return self.call('POST','/music/identify',body=b'compressed browser audio',headers={'Content-Type':'audio/webm'},**kwargs)

    def test_identification_and_history_require_existing_authentication(self):
        self.assertEqual(self.upload(auth=False)[0],401)
        self.assertEqual(self.call('GET','/music/identify/history',auth=False)[0],401)
        with mock.patch.object(recognition,'tools',return_value=('ffmpeg','songrec')):
            self.assertTrue(self.call('GET','/music/identify')[1]['available'])

    def test_upload_saves_only_successful_matches_and_history_rechecks_current_library(self):
        with mock.patch.object(recognition,'tools',return_value=('ffmpeg','songrec')), \
             mock.patch.object(recognition,'identify',return_value=self.track) as identify, \
             mock.patch.object(recognition,'library_matches',return_value=[]) as matches:
            status,data,headers=self.upload()
            self.assertEqual(status,200);self.assertEqual(data['track'],self.track)
            self.assertEqual(identify.call_args.args[:2],(b'compressed browser audio','matroska'))
            self.assertEqual(headers['Cache-Control'],'no-store')
            status,history,headers=self.call('GET','/music/identify/history')
            self.assertEqual(len(history['entries']),1);self.assertEqual(headers['Cache-Control'],'no-store')
            identity=history['entries'][0]['id']
            self.assertEqual(self.call('GET','/music/identify/history/'+str(identity))[0],200)
            self.assertEqual(matches.call_count,2)
            identify.return_value=None
            self.assertIsNone(self.upload()[1]['track'])
            self.assertEqual(len(self.call('GET','/music/identify/history')[1]['entries']),1)

    def test_invalid_formats_sizes_and_chunked_uploads_are_rejected_before_processing(self):
        with mock.patch.object(recognition,'identify') as identify:
            cases=[({'Content-Type':'text/plain','Content-Length':'1'},415),
                   ({'Content-Type':'audio/webm','Content-Length':str(recognition.MAX_BYTES+1)},413),
                   ({'Content-Type':'audio/webm','Content-Length':'0'},400),
                   ({'Content-Type':'audio/webm','Transfer-Encoding':'chunked','Content-Length':'1'},400)]
            for headers,expected in cases:
                self.assertEqual(self.call('POST','/music/identify',headers=headers)[0],expected)
            identify.assert_not_called()

    def test_missing_tools_and_capacity_limits_are_clear_and_do_not_consume_the_upload(self):
        with mock.patch.object(recognition,'tools',return_value=(None,None)):
            self.assertEqual(self.upload()[0],503)
        with mock.patch.object(recognition,'tools',return_value=('ffmpeg','songrec')), \
             mock.patch.object(recognition,'SLOTS') as slots:
            slots.acquire.return_value=False
            self.assertEqual(self.upload()[0],429);slots.release.assert_not_called()

    def test_repeated_busy_uploads_return_a_response_without_processing_audio(self):
        with mock.patch.object(recognition,'tools',return_value=('ffmpeg','songrec')), \
             mock.patch.object(recognition,'SLOTS') as slots, \
             mock.patch.object(recognition,'identify') as identify:
            slots.acquire.return_value=False
            for _ in range(100):
                status, _, headers = self.upload()
                self.assertEqual(status,429)
                self.assertEqual(headers.get('Connection'),'close')
            identify.assert_not_called();slots.release.assert_not_called()

    def test_provider_errors_release_capacity_and_do_not_save_history(self):
        with mock.patch.object(recognition,'tools',return_value=('ffmpeg','songrec')), \
             mock.patch.object(recognition,'identify',side_effect=recognition.RecognitionError(504,'Recognition timed out')), \
             mock.patch.object(recognition,'SLOTS') as slots:
            slots.acquire.return_value=True
            self.assertEqual(self.upload()[0],504);slots.release.assert_called_once()
        self.assertEqual(self.call('GET','/music/identify/history')[1]['entries'],[])

    def test_history_rejects_bad_cursors_and_unknown_ids(self):
        for cursor in ('broken','-1,2','9223372036854775808,1'):
            self.assertEqual(self.call('GET','/music/identify/history?before='+cursor)[0],400)
        self.assertEqual(self.call('GET','/music/identify/history/999999')[0],404)
        self.assertEqual(self.call('GET','/music/identify/history/not-an-id')[0],404)
