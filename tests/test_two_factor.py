"""Real HTTP and RFC-vector tests for optional owner two-factor authentication."""
import base64
import concurrent.futures
import copy
import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from audarr import api, config, two_factor


class TwoFactor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = api.ThreadingHTTPServer(('127.0.0.1', 0), api.Handler)
        cls.base = 'http://127.0.0.1:%d' % cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def setUp(self):
        self.old_dir, self.old_cfg = config.CONFIG_DIR, config._cfg
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-2fa-test-')
        config.CONFIG_DIR = self.temp.name
        config.load()
        config.get('host').update(username='owner', password_hash=config.hash_password('correct password'))
        config.save()
        api._FAILS.clear()
        api._CHALLENGES.clear()
        self.sleep = mock.patch('audarr.api.time.sleep')
        self.sleep.start()
        self.clock = mock.patch('audarr.two_factor.time.time', return_value=1700000000)
        self.clock_mock = self.clock.start()

    def tearDown(self):
        self.clock.stop()
        self.sleep.stop()
        config.CONFIG_DIR, config._cfg = self.old_dir, self.old_cfg
        api._FAILS.clear()
        api._CHALLENGES.clear()
        self.temp.cleanup()

    def call(self, path, body=None, cookie=None, headers=None, method=None):
        hd = {'Content-Type': 'application/json', **(headers or {})}
        if cookie:
            hd['Cookie'] = cookie
        req = urllib.request.Request(self.base+path, data=json.dumps(body).encode() if body is not None else None,
                                     headers=hd, method=method or ('POST' if body is not None else 'GET'))
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            raw = response.read()
            return response.status, json.loads(raw), dict(response.headers)

    def setup(self):
        status, data, _ = self.call('/api/v1/security/two-factor/start', {'password': 'correct password'})
        self.assertEqual(status, 200, data)
        return data

    def enable(self):
        setup = self.setup()
        code = two_factor.totp(setup['secret'], int(two_factor.time.time())//30)
        status, data, headers = self.call('/api/v1/security/two-factor/confirm', {'setup_token': setup['setup_token'], 'code': code})
        self.assertEqual(status, 200, data)
        self.clock_mock.return_value += 30
        return setup, data['recovery_codes'], headers['Set-Cookie'].split(';')[0]

    def login(self, remember=True):
        return self.call('/login', {'username': 'owner', 'password': 'correct password', 'remember': remember})

    def test_rfc6238_sha1_reference_vectors(self):
        secret = base64.b32encode(b'12345678901234567890').decode()
        for timestamp, expected in [(59,'94287082'),(1111111109,'07081804'),(1111111111,'14050471'),
                                     (1234567890,'89005924'),(2000000000,'69279037'),(20000000000,'65353130')]:
            self.assertEqual(two_factor.totp(secret, timestamp//30, digits=8), expected)

    def test_optional_until_confirmed_and_sensitive_data_never_leaks_from_config(self):
        setup = self.setup()
        self.assertFalse(two_factor.enabled())
        self.assertTrue(setup['qr_image'].startswith('data:image/png;base64,iVBOR'))
        self.assertEqual(self.login()[1], {'ok': True})
        raw = json.dumps(config.public())
        self.assertNotIn(setup['secret'], raw)
        self.assertNotIn('pending', raw)
        self.assertNotIn('secret', raw)
        with open(config.path('config.json')) as stream:
            self.assertNotIn(setup['secret'], stream.read())

    def test_setup_needs_password_forms_and_a_confirmed_fresh_code(self):
        self.assertEqual(self.call('/api/v1/security/two-factor/start', {'password': 'wrong'})[0], 400)
        config.get('host')['auth_method'] = 'basic'
        with self.assertRaisesRegex(ValueError, 'Login page'):
            two_factor.start('correct password')
        config.get('host')['auth_method'] = 'forms'
        setup = self.setup()
        for _ in range(5):
            self.assertEqual(self.call('/api/v1/security/two-factor/confirm', {'setup_token': setup['setup_token'], 'code': 'bad'})[0], 400)
        with self.assertRaisesRegex(ValueError, 'expired'):
            two_factor.confirm(setup['setup_token'], two_factor.totp(setup['secret'], int(two_factor.time.time())//30))
        self.assertFalse(two_factor.enabled())

    def test_expired_cancelled_replaced_and_password_changed_setups_cannot_enable(self):
        a = self.setup(); b = self.setup()
        with self.assertRaises(ValueError):two_factor.confirm(a['setup_token'], '123456')
        two_factor.cancel(b['setup_token'])
        with self.assertRaises(ValueError):two_factor.confirm(b['setup_token'], '123456')
        c = self.setup();self.clock_mock.return_value += 601
        with self.assertRaises(ValueError):two_factor.confirm(c['setup_token'], '123456')
        d = self.setup();config.get('host')['password_hash'] = config.hash_password('changed password')
        with self.assertRaises(ValueError):two_factor.confirm(d['setup_token'], '123456')
        self.assertFalse(two_factor.enabled())

    def test_password_only_never_authorizes_and_lan_and_basic_cannot_bypass(self):
        old_cookie = self.login()[2]['Set-Cookie'].split(';')[0]
        setup, codes, cookie = self.enable()
        status, data, headers = self.login(remember=False)
        self.assertEqual(status, 200)
        self.assertTrue(data['two_factor_required'])
        self.assertNotIn('Set-Cookie', headers)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.call('/api/v1/config', cookie=old_cookie)[0], 401)
        for method in ('forms','basic','none'):
            config.get('host').update(auth_method=method, auth_required='disabled_for_local')
            basic = base64.b64encode(b'owner:correct password').decode()
            self.assertEqual(self.call('/api/v1/config', headers={'Authorization': 'Basic '+basic})[0], 401)
        code = two_factor.totp(setup['secret'], int(two_factor.time.time())//30)
        status, data, headers = self.call('/login', {'challenge': data['challenge'], 'code': code}, headers={'X-Forwarded-Proto':'https'})
        self.assertEqual((status, data), (200, {'ok': True}))
        self.assertIn('Secure', headers['Set-Cookie'])
        self.assertNotIn('Max-Age', headers['Set-Cookie'])
        self.assertEqual(self.call('/api/v1/config', cookie=headers['Set-Cookie'].split(';')[0])[0], 200)
        self.assertEqual(self.call('/api/v1/config', headers={'X-Api-Key':config.get('host')['api_key']})[0], 200)

    def test_challenge_is_expiring_single_use_ip_bound_and_invalidated_by_security_changes(self):
        setup, codes, cookie = self.enable()
        challenge = self.login()[1]['challenge']
        code = two_factor.totp(setup['secret'], int(two_factor.time.time())//30)
        self.assertEqual(self.call('/login', {'challenge':challenge,'code':code}, headers={'X-Forwarded-For':'8.8.8.8'})[0],401)
        self.assertEqual(self.call('/login', {'challenge':challenge,'code':code})[0],200)
        self.assertEqual(self.call('/login', {'challenge':challenge,'code':codes[0]})[0],401)
        challenge = self.login()[1]['challenge'];self.clock_mock.return_value += 301
        self.assertEqual(self.call('/login', {'challenge':challenge,'code':codes[0]})[0],401)
        challenge = self.login()[1]['challenge'];config.get('host')['password_hash'] = config.hash_password('new password')
        self.assertEqual(self.call('/login', {'challenge':challenge,'code':codes[0]})[0],401)
        self.assertEqual(two_factor.status()['recovery_codes_remaining'],10)

    def test_recovery_and_totp_are_single_use_even_across_threads_and_restart(self):
        setup, codes, cookie = self.enable()
        code = two_factor.totp(setup['secret'], int(two_factor.time.time())//30)
        for value in (code, codes[0]):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(two_factor.verify, [value,value])), [False,True])
            config.load()
            self.assertFalse(two_factor.verify(value))
        self.assertEqual(two_factor.status()['recovery_codes_remaining'],9)
        with open(config.path('config.json')) as stream:raw=stream.read()
        self.assertNotIn(codes[0],raw);self.assertNotIn(codes[0].replace('-',''),raw)

    def test_bad_codes_are_rate_limited_and_challenges_stop_after_five_failures(self):
        self.enable()
        for _ in range(2):
            challenge=self.login()[1]['challenge']
            for _ in range(5):
                self.assertEqual(self.call('/login', {'challenge':challenge,'code':'invalid'})[0],401)
            self.assertNotIn(challenge,api._CHALLENGES)
        self.assertEqual(self.login()[0],429)

    def test_replace_recovery_and_disable_need_both_factors_and_end_old_sessions(self):
        setup,codes,cookie=self.enable()
        path='/api/v1/security/two-factor/'
        for body in ({'password':'wrong','code':codes[0]},{'password':'correct password','code':'bad'}):
            self.assertEqual(self.call(path+'disable',body,cookie=cookie)[0],400)
        status,data,headers=self.call(path+'recovery',{'password':'correct password','code':codes[0]},cookie=cookie)
        self.assertEqual(status,200);self.assertEqual(len(data['recovery_codes']),10)
        self.assertFalse(two_factor.verify(codes[1]))
        self.assertEqual(self.call('/api/v1/config',cookie=cookie)[0],401)
        cookie=headers['Set-Cookie'].split(';')[0]
        self.assertEqual(self.call('/api/v1/config',cookie=cookie)[0],200)
        status,data,headers=self.call(path+'disable',{'password':'correct password','code':data['recovery_codes'][0]},cookie=cookie)
        self.assertEqual(status,200);self.assertFalse(data['enabled'])
        self.assertEqual(self.call('/api/v1/config',cookie=cookie)[0],401)
        self.assertEqual(self.login()[1],{'ok':True})
        self.assertEqual(config.get('host')['auth_required'],'enabled')

    def test_config_writes_cannot_disable_2fa_or_create_a_session_from_password(self):
        setup,codes,cookie=self.enable()
        original=copy.deepcopy(config.get('host'))
        for body in ({'password':'new password'}, {'username':'other'}, {'auth_method':'none'}, {'auth_required':'disabled_for_local'}):
            self.assertEqual(self.call('/api/v1/config/host',body,cookie=cookie,method='PUT')[0],409)
        self.assertEqual(config.get('host'),original)
        status,data,headers=self.call('/api/v1/config/host',{'username':'owner','_two_factor':{}},headers={'X-Api-Key':config.get('host')['api_key']},method='PUT')
        self.assertEqual(status,200);self.assertNotIn('Set-Cookie',headers);self.assertTrue(two_factor.enabled())
        self.assertNotIn('_two_factor',data)

    def test_cross_site_setup_and_login_are_refused_without_consuming_codes(self):
        self.assertEqual(self.call('/login',{'username':'owner','password':'correct password'},headers={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.call('/api/v1/security/two-factor/start',{'password':'correct password'},headers={'Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertFalse(two_factor.enabled())

    def login_page_token(self):
        with urllib.request.urlopen(self.base+'/login',timeout=10) as response:
            html=response.read().decode()
            cookie=response.headers['Set-Cookie'].split(';')[0]
        token=re.search(r'name="login_csrf" value="([^"]+)"',html)[1]
        self.assertNotIn('__LOGIN_CSRF__',html)
        return token,cookie

    def test_login_page_token_handles_rewritten_browser_headers_without_bypassing_2fa(self):
        setup,codes,cookie=self.enable()
        token,csrf_cookie=self.login_page_token()
        headers={'Origin':'https://browser-proxy.example','Sec-Fetch-Site':'cross-site'}
        status,data,response=self.call('/api/v1/login',{'username':'owner','password':'correct password','login_csrf':token},cookie=csrf_cookie,headers=headers)
        self.assertEqual(status,200);self.assertTrue(data['two_factor_required']);self.assertNotIn('Set-Cookie',response)
        status,data,response=self.call('/api/v1/login',{'challenge':data['challenge'],'code':codes[0],'login_csrf':token},cookie=csrf_cookie,headers=headers)
        self.assertEqual(status,200);self.assertTrue(data['ok']);self.assertIn('audarr_session=',response['Set-Cookie'])

    def test_signed_login_token_requires_the_matching_cookie_and_expires(self):
        token,cookie=self.login_page_token()
        body={'username':'owner','password':'correct password','login_csrf':token}
        headers={'Origin':'https://browser-proxy.example','Sec-Fetch-Site':'cross-site'}
        self.assertEqual(self.call('/api/v1/login',body,headers=headers)[0],403)
        self.assertEqual(self.call('/api/v1/login',body,cookie='audarr_login_csrf='+api._login_csrf_token(),headers=headers)[0],403)
        bad=token[:-1]+('a' if token[-1]!='a' else 'b')
        self.assertEqual(self.call('/api/v1/login',{**body,'login_csrf':bad},cookie='audarr_login_csrf='+bad,headers=headers)[0],403)
        self.assertEqual(self.call('/api/v1/login',body,cookie=cookie,headers=headers)[0],200)
        self.clock_mock.return_value+=1801
        self.assertEqual(self.call('/api/v1/login',body,cookie=cookie,headers=headers)[0],403)

    def test_same_origin_login_works_behind_a_proxy_with_an_internal_host_header(self):
        headers={'Origin':'https://music.example.com','X-Forwarded-Host':'music.example.com','Sec-Fetch-Site':'same-origin'}
        status,data,_=self.call('/login',{'username':'owner','password':'correct password'},headers=headers)
        self.assertEqual((status,data),(200,{'ok':True}))
        with mock.patch.object(api,'is_local',return_value=False):
            self.assertEqual(self.call('/login',{'username':'owner','password':'correct password'},headers=headers)[0],403)

    def test_login_and_api_routes_work_under_a_url_base_and_logout_clears_the_cookie(self):
        setup,codes,cookie=self.enable()
        config.get('host')['url_base']='/music'
        status,data,_=self.call('/music/login',{'username':'owner','password':'correct password'})
        self.assertEqual(status,200)
        status,data,headers=self.call('/music/login',{'challenge':data['challenge'],'code':codes[0]})
        self.assertEqual(status,200)
        cookie=headers['Set-Cookie'].split(';')[0]
        self.assertEqual(self.call('/music/api/v1/config',cookie=cookie)[0],200)
        request=urllib.request.Request(self.base+'/music/logout',headers={'Cookie':cookie})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        with self.assertRaises(urllib.error.HTTPError) as outcome:
            urllib.request.build_opener(NoRedirect).open(request,timeout=10)
        with outcome.exception as response:
            self.assertEqual(response.code,302)
            self.assertIn('audarr_session=; Path=/; Max-Age=0',response.headers['Set-Cookie'])
            self.assertEqual(response.headers['Location'],'/music/login')

    def test_failed_save_does_not_consume_a_recovery_code(self):
        setup,codes,cookie=self.enable()
        with mock.patch.object(config,'save',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):two_factor.verify(codes[0])
        self.assertTrue(two_factor.verify(codes[0]))
