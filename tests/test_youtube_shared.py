import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audarr import config, youtube_oauth as oauth
from audarr.youtube_shared import AUTH_URL, SharedCredentials, SharedSignInUnavailable


class SharedSignIn(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.old_dir = config.CONFIG_DIR
        config.CONFIG_DIR = self.temp.name
        self.addCleanup(setattr,config,'CONFIG_DIR',self.old_dir)
        env = mock.patch.dict('os.environ', {'AUDARR_YOUTUBE_CLIENT_ID':'','AUDARR_YOUTUBE_CLIENT_SECRET':''})
        env.start(); self.addCleanup(env.stop)
        self.session = mock.Mock()
        self.session.post.return_value.status_code = 200
        self.provider = SharedCredentials(self.session)

    def test_fresh_install_uses_shared_registration_without_client_secret(self):
        self.assertEqual(oauth._read_client(), {'provider':'shared'})
        self.assertTrue(oauth.status()['oauth_configured'])
        self.assertEqual(oauth.status()['oauth_provider'], 'shared')
        self.assertIsInstance(oauth._credentials(), SharedCredentials)
        self.assertFalse(Path(oauth.client_path()).exists())

    def test_shared_calls_only_fixed_https_service_without_google_app_credentials(self):
        self.session.post.return_value.json.return_value = {'error':'authorization_pending'}
        self.provider.get_code()
        self.provider.token_from_code('sealed-device')
        calls = self.session.post.call_args_list
        self.assertEqual(calls[0].args, (AUTH_URL + '/v1/device/code',))
        self.assertEqual(calls[1].kwargs['json'], {'device_code':'sealed-device'})
        self.assertFalse(calls[1].kwargs['allow_redirects'])
        self.assertNotIn('client_secret', str(calls))

    def test_redirect_and_provider_response_secrets_never_surface(self):
        for status in (302,401,503):
            self.session.post.return_value.status_code = status
            self.session.post.return_value.json.return_value = {'message':'private-secret'}
            with self.assertRaises(SharedSignInUnavailable) as caught:
                self.provider.get_code()
            self.assertNotIn('private-secret', str(caught.exception))

    def test_refresh_requires_read_only_scope(self):
        for scope in ('', 'https://www.googleapis.com/auth/youtube'):
            self.session.post.return_value.json.return_value = {'scope':scope,'access_token':'private-token'}
            with self.assertRaises(SharedSignInUnavailable):
                self.provider.refresh_token('sealed-refresh')

    def test_custom_credentials_override_and_switching_back_disconnects(self):
        oauth.configure('test.apps.googleusercontent.com','private-secret')
        self.assertEqual(oauth.status()['oauth_provider'], 'custom')
        oauth._save_private(oauth.token_path(), {'scope':oauth.SCOPE})
        self.assertTrue(oauth.status()['oauth_connected'])
        result = oauth.use_shared()
        self.assertEqual(result['oauth_provider'], 'shared')
        self.assertFalse(result['oauth_connected'])
        self.assertFalse(Path(oauth.client_path()).exists())

    def test_tokens_cannot_silently_switch_between_shared_and_custom_clients(self):
        token = {'scope':oauth.SCOPE,'provider':'shared'}
        oauth._save_private(oauth.token_path(),token)
        self.assertTrue(oauth.status()['oauth_connected'])
        Path(oauth.client_path()).write_text(json.dumps({'client_id':'custom.apps.googleusercontent.com','client_secret':'secret'}))
        self.assertFalse(oauth.status()['oauth_connected'])
        with self.assertRaises(ValueError):
            oauth.make_client()

    def test_complete_fresh_install_flow_saves_shared_connection_without_app_setup(self):
        provider = mock.Mock()
        provider.get_code.return_value = {'device_code':'sealed-device','user_code':'ABCD-EFGH',
            'verification_url':'https://www.google.com/device','expires_in':120,'interval':5}
        provider.token_from_code.return_value = {'access_token':'private-access','refresh_token':'sealed-refresh',
            'scope':oauth.SCOPE,'token_type':'Bearer','expires_in':3600}
        with mock.patch.object(oauth,'_credentials',return_value=provider), \
             mock.patch.object(oauth,'time') as clock, mock.patch.object(oauth,'make_client') as client:
            clock.time.return_value=1000
            flow=oauth.start()
            clock.time.return_value=1006
            self.assertEqual(oauth.poll(flow['flow_id']),{'state':'connected'})
            client.return_value.get_library_playlists.assert_called_once_with(limit=1)
        self.assertTrue(oauth.status()['oauth_connected'])
        self.assertEqual(json.loads(Path(oauth.token_path()).read_text())['provider'],'shared')
        self.assertFalse(Path(oauth.client_path()).exists())
