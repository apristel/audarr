import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from audarr import config, music_sources, youtube_oauth as oauth


class GoogleSignIn(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-google-')
        self.addCleanup(self.temp.cleanup)
        self.previous_dir = config.CONFIG_DIR
        config.CONFIG_DIR = self.temp.name
        self.addCleanup(setattr, config, 'CONFIG_DIR', self.previous_dir)
        self.env = mock.patch.dict(os.environ, {'AUDARR_YOUTUBE_CLIENT_ID': '', 'AUDARR_YOUTUBE_CLIENT_SECRET': ''})
        self.env.start(); self.addCleanup(self.env.stop)
        self.clock = mock.patch('audarr.youtube_oauth.time.time', return_value=1000)
        self.now = self.clock.start(); self.addCleanup(self.clock.stop)
        self.credentials = {'client_id': 'test.apps.googleusercontent.com', 'client_secret': 'private-client-secret'}
        oauth.configure(**self.credentials)
        self.real_credentials = oauth._credentials
        self.provider_patch = mock.patch('audarr.youtube_oauth._credentials')
        self.provider = self.provider_patch.start().return_value
        self.addCleanup(self.provider_patch.stop)
        self.provider.get_code.return_value = {
            'device_code': 'private-device-code', 'user_code': 'ABCD-EFGH',
            'verification_url': 'https://www.google.com/device', 'interval': 5, 'expires_in': 120,
        }
        self.token = {'access_token': 'private-access-token', 'refresh_token': 'private-refresh-token',
                      'token_type': 'Bearer', 'scope': oauth.SCOPE, 'expires_in': 3600}
        self.provider.token_from_code.return_value = self.token

    def start(self):
        flow = oauth.start()
        self.now.return_value = 1006
        return flow

    def test_code_response_never_exposes_device_code_or_client_secret(self):
        flow = oauth.start()
        public = json.dumps(flow)
        self.assertEqual(flow['user_code'], 'ABCD-EFGH')
        self.assertNotIn('private-', public)
        self.assertNotIn('private-', json.dumps(music_sources.status()))
        self.assertFalse(os.path.exists(oauth.token_path()))

    def test_actual_google_request_only_asks_for_read_only_scope(self):
        session = mock.Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = self.provider.get_code.return_value
        with mock.patch('audarr.youtube_oauth._session', return_value=session):
            credentials = self.real_credentials()
            credentials.get_code()
        args, kwargs = session.post.call_args
        self.assertEqual(args[0], 'https://oauth2.googleapis.com/device/code')
        self.assertEqual(args[1]['scope'], 'https://www.googleapis.com/auth/youtube.readonly')

    def test_old_or_combined_management_scopes_are_never_used(self):
        for scope in ('https://www.googleapis.com/auth/youtube',
                      oauth.SCOPE + ' https://www.googleapis.com/auth/youtube',
                      oauth.SCOPE + ' https://www.googleapis.com/auth/youtube.force-ssl'):
            with self.subTest(scope=scope):
                broad = dict(self.token, scope=scope)
                oauth._save_private(oauth.token_path(), broad)
                self.assertFalse(oauth.status()['oauth_connected'])
                self.assertTrue(oauth.status()['oauth_reconnect_required'])
                with self.assertRaises(ValueError):
                    oauth.make_client()
                self.now.return_value = 1000
                flow = self.start()
                self.provider.token_from_code.return_value = broad
                with mock.patch('audarr.youtube_oauth.make_client') as client:
                    self.assertEqual(oauth.poll(flow['flow_id'])['state'], 'failed')
                    client.assert_not_called()

    def test_token_refresh_rejects_broader_scope(self):
        session = mock.Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = dict(self.token, scope='https://www.googleapis.com/auth/youtube')
        with mock.patch('audarr.youtube_oauth._session', return_value=session):
            credentials = self.real_credentials()
            with self.assertRaises(ValueError):
                credentials.refresh_token('private-refresh-token')

    def test_success_saves_token_without_scheduling_or_downloading(self):
        flow = self.start()
        Path(music_sources.auth_path()).write_text('{"cookie":"old-cookie"}')
        with mock.patch('audarr.youtube_oauth.make_client') as client, \
             mock.patch('audarr.jobs.enqueue') as enqueue, mock.patch('audarr.search.grab') as grab:
            result = oauth.poll(flow['flow_id'])
            client.return_value.get_library_playlists.assert_called_once_with(limit=1)
            enqueue.assert_not_called(); grab.assert_not_called()
        self.assertEqual(result, {'state': 'connected'})
        saved = json.loads(Path(oauth.token_path()).read_text())
        self.assertEqual(saved['refresh_token'], 'private-refresh-token')
        self.assertEqual(saved['expires_at'], 4606)
        self.assertFalse(Path(music_sources.auth_path()).exists())
        self.assertNotIn('private-', json.dumps(result))
        self.assertTrue(music_sources.status()['connected'])

    def test_pending_and_server_enforced_poll_interval(self):
        flow = oauth.start()
        self.assertEqual(oauth.poll(flow['flow_id'])['state'], 'pending')
        self.provider.token_from_code.assert_not_called()
        self.now.return_value = 1006
        self.provider.token_from_code.return_value = {'error': 'authorization_pending'}
        self.assertEqual(oauth.poll(flow['flow_id'])['state'], 'pending')
        oauth.poll(flow['flow_id'])
        self.provider.token_from_code.assert_called_once()

    def test_lost_connected_response_can_be_retried_without_reauthorizing(self):
        flow = self.start()
        with mock.patch('audarr.youtube_oauth.make_client') as client:
            self.assertEqual(oauth.poll(flow['flow_id']), {'state':'connected'})
            self.assertEqual(oauth.poll(flow['flow_id']), {'state':'connected'})
            client.return_value.get_library_playlists.assert_called_once()
        oauth.disconnect()
        with self.assertRaises(ValueError):
            oauth.poll(flow['flow_id'])

    def test_slow_down_increases_poll_interval(self):
        flow = self.start()
        self.provider.token_from_code.return_value = {'error': 'slow_down'}
        result = oauth.poll(flow['flow_id'])
        self.assertEqual(result['interval'], 10)
        self.now.return_value = 1011
        oauth.poll(flow['flow_id'])
        self.provider.token_from_code.assert_called_once()

    def test_denial_and_expiry_keep_existing_connection(self):
        for error in ('access_denied', 'expired_token', 'invalid_grant'):
            with self.subTest(error=error):
                self.now.return_value = 1000
                flow = self.start()
                oauth._save_private(oauth.token_path(), {'old': 'working-token'})
                self.provider.token_from_code.return_value = {'error': error}
                self.assertEqual(oauth.poll(flow['flow_id'])['state'], 'failed')
                self.assertEqual(json.loads(Path(oauth.token_path()).read_text()), {'old': 'working-token'})
        self.now.return_value = 1000
        flow = oauth.start()
        self.now.return_value = 1121
        self.assertEqual(oauth.poll(flow['flow_id'])['state'], 'expired')

    def test_cancel_and_disconnect_prevent_late_authorization(self):
        flow = self.start()
        oauth.cancel(flow['flow_id'])
        with self.assertRaises(ValueError):
            oauth.poll(flow['flow_id'])
        self.now.return_value = 1000
        flow = self.start()
        oauth._save_private(oauth.token_path(), self.token)
        music_sources.disconnect()
        with self.assertRaises(ValueError):
            oauth.poll(flow['flow_id'])
        self.assertFalse(Path(oauth.token_path()).exists())
        self.assertTrue(oauth.status()['oauth_configured'])

    def test_unknown_flow_cannot_poll_or_cancel_another_flow(self):
        flow = self.start()
        oauth.cancel('wrong-id')
        with self.assertRaises(ValueError):
            oauth.poll('wrong-id')
        self.provider.token_from_code.return_value = {'error': 'authorization_pending'}
        self.assertEqual(oauth.poll(flow['flow_id'])['state'], 'pending')

    def test_failed_verification_does_not_replace_working_auth(self):
        flow = self.start()
        oauth._save_private(oauth.token_path(), {'old': 'working-token'})
        with mock.patch('audarr.youtube_oauth.make_client', side_effect=RuntimeError('private-access-token')):
            result = oauth.poll(flow['flow_id'])
        self.assertEqual(result['state'], 'failed')
        self.assertNotIn('private-', json.dumps(result))
        self.assertEqual(json.loads(Path(oauth.token_path()).read_text()), {'old': 'working-token'})

    def test_sign_in_only_opens_google_and_requires_correct_client_setup(self):
        self.provider.get_code.return_value['verification_url'] = 'https://evil.invalid/device'
        with self.assertRaises(ValueError):
            oauth.start()
        self.provider.get_code.side_effect = RuntimeError('private-client-secret')
        with self.assertRaises(ValueError) as error:
            oauth.start()
        self.assertNotIn('private-', str(error.exception))
        with self.assertRaises(ValueError):
            oauth.configure('not-a-client', '')

    def test_read_only_client_refreshes_and_persists_oauth_without_cookies(self):
        token = dict(self.token, expires_at=0)
        oauth._save_private(oauth.token_path(), token)
        self.provider.refresh_token.return_value = {'access_token': 'refreshed-token', 'expires_in': 3600}
        session = mock.Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {'items': []}
        with mock.patch('audarr.youtube_oauth._session', return_value=session):
            client = oauth.make_client()
        client.get_library_playlists(limit=1)
        self.assertEqual(session.get.call_args.kwargs['headers']['Authorization'], 'Bearer refreshed-token')
        self.assertEqual(json.loads(Path(oauth.token_path()).read_text())['access_token'], 'refreshed-token')
        self.assertFalse(Path(music_sources.auth_path()).exists())

    def test_network_error_retries_without_exposing_tokens(self):
        from requests.exceptions import Timeout
        flow = self.start()
        self.provider.token_from_code.side_effect = Timeout('private-device-code')
        result = oauth.poll(flow['flow_id'])
        self.assertEqual(result['state'], 'pending')
        self.assertNotIn('private-', json.dumps(result))

    def test_invalid_client_secret_stops_instead_of_retrying_forever(self):
        from ytmusicapi.auth.oauth.exceptions import BadOAuthClient
        flow = self.start()
        self.provider.token_from_code.side_effect = BadOAuthClient('private-client-secret')
        result = oauth.poll(flow['flow_id'])
        self.assertEqual(result['state'], 'failed')
        self.assertNotIn('private-', json.dumps(result))

    def test_refresh_selects_oauth_instead_of_browser_auth(self):
        oauth._save_private(oauth.token_path(), dict(self.token, expires_at=5000))
        with mock.patch('audarr.youtube_oauth.make_client') as client:
            self.assertIs(music_sources.client(), client.return_value)
        music_sources.disconnect()

    def test_changing_setup_invalidates_old_tokens_and_pending_codes(self):
        flow = self.start()
        oauth._save_private(oauth.token_path(), self.token)
        oauth.configure('new.apps.googleusercontent.com', 'new-secret')
        self.assertFalse(Path(oauth.token_path()).exists())
        with self.assertRaises(ValueError):
            oauth.poll(flow['flow_id'])
