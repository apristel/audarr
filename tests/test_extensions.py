import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

from audarr import config, extensions as ext


class Extensions(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(config,'VERSION','0.9.21').start()
        self.manifest={'id':'lyrics','version':'0.1.0','protocol':1,'min_core':'0.9.21','capability':'lyrics.lookup','title':'Lyrics'}
        self.script=b'import sys,json,os\nr=json.load(sys.stdin)\nprint(json.dumps({"protocol":1,"found":True,"text":r["track"]["track_name"],"secret":os.getenv("AUDARR_TEST_SECRET")}))\n'
        self.package()
    def package(self,files=None):
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as z:
            for name,value in (files or {'manifest.json':json.dumps(self.manifest),'plugin.py':self.script}).items():z.writestr(name,value)
        self.raw=data.getvalue()
        self.item=self.manifest|{'filename':'audarr-lyrics-'+self.manifest['version']+'.zip','sha256':hashlib.sha256(self.raw).hexdigest()}
        ext._write(ext.root()/'catalog.json',{'schema':1,'plugins':[self.item]})
    def install(self):
        with mock.patch.object(ext.urllib.request,'urlopen',return_value=io.BytesIO(self.raw)) as network:
            result=ext.install('lyrics')
        self.assertIn('/lyrics-v'+self.manifest['version']+'/',network.call_args.args[0]);return result
    def test_install_runs_protocol_without_inheriting_application_secrets(self):
        p=self.install();self.assertTrue(p['enabled']);self.assertEqual(p['installed_version'],'0.1.0')
        with mock.patch.dict(os.environ,{'AUDARR_TEST_SECRET':'private'}):result=ext.call('lyrics.lookup',{'track':{'track_name':'test song'}})
        self.assertEqual(result['text'],'test song');self.assertIsNone(result['secret'])
        ext.enable('lyrics',False)
        with self.assertRaisesRegex(ValueError,'Install and enable'):ext.call('lyrics.lookup',{})
        ext.enable('lyrics',True);self.assertIsNotNone(ext.available('lyrics.lookup'))
    def test_checksum_or_unsafe_archive_cannot_replace_working_plugin(self):
        self.install();script=ext._directory('lyrics','0.1.0')/'plugin.py';original=script.read_bytes()
        ext._package_path(self.item['filename']).unlink()
        with mock.patch.object(ext.urllib.request,'urlopen',return_value=io.BytesIO(b'corrupt')):
            with self.assertRaisesRegex(ValueError,'checksum'):ext.install('lyrics')
        self.package({'../escape.py':'no','manifest.json':json.dumps(self.manifest)})
        with self.assertRaisesRegex(ValueError,'Invalid plugin archive'):self.install()
        self.assertEqual(script.read_bytes(),original)
    def test_updates_have_their_own_versions_and_uninstall_keeps_user_files(self):
        self.install();self.manifest['version']='0.2.0';self.package()
        self.assertTrue(ext.catalog()[0]['update_available']);self.install()
        self.assertEqual(ext.catalog()[0]['installed_version'],'0.2.0');self.assertEqual(config.VERSION,'0.9.21')
        keep=ext._directory('lyrics','0.2.0')/'my-notes.txt';keep.write_text('keep')
        ext.uninstall('lyrics');self.assertTrue(keep.exists());self.assertFalse(ext.catalog()[0]['installed'])
    def test_minimum_core_and_busy_plugin_are_enforced(self):
        with mock.patch.object(config,'VERSION','0.9.20'):
            self.assertFalse(ext.catalog()[0]['compatible'])
            with self.assertRaisesRegex(ValueError,'Update Audarr'):self.install()
        self.install()
        with mock.patch.dict(ext._active,{'lyrics':1}):
            with self.assertRaisesRegex(ValueError,'busy'):ext.uninstall('lyrics')
            with self.assertRaisesRegex(ValueError,'busy'):ext.install('lyrics')
    def test_registry_refresh_is_fixed_to_official_origin_and_bounded(self):
        with mock.patch.object(ext.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps({'schema':1,'plugins':[self.item]}).encode())) as get:
            ext.registry(True);self.assertEqual(get.call_args.args[0].full_url,ext.REGISTRY)
        with mock.patch.object(ext.urllib.request,'urlopen',return_value=io.BytesIO(b'x'*200001)):
            with self.assertRaisesRegex(ValueError,'refresh'):ext.registry(True)
    def test_invalid_protocol_never_becomes_a_result(self):
        self.script=b'print("<html>not JSON</html>")';self.package();self.install()
        with self.assertRaisesRegex(ValueError,'invalid response'):ext.call('lyrics.lookup',{})

    def test_offline_reinstall_uses_checksum_verified_cached_package(self):
        self.install();ext.uninstall('lyrics')
        with mock.patch.object(ext.urllib.request,'urlopen',side_effect=OSError('offline')) as network:
            self.assertTrue(ext.install('lyrics')['enabled']);network.assert_not_called()

    def test_disabling_during_request_discards_late_result_and_releases_capacity(self):
        self.install()
        def popen(*args,**kwargs):
            def communicate(*args,**kw):
                kwargs['stdout'].write(b'{"protocol":1,"found":true}');ext.enable('lyrics',False)
            return mock.Mock(communicate=communicate,returncode=0)
        with mock.patch.object(ext.subprocess,'Popen',side_effect=popen):
            with self.assertRaisesRegex(ValueError,'disabled or changed'):ext.call('lyrics.lookup',{})
        self.assertEqual(ext._active['lyrics'],0)
        ext.enable('lyrics',True);self.assertTrue(ext.call('lyrics.lookup',{'track':{'track_name':'after'}})['found'])

    def test_timeout_kills_provider_and_releases_capacity(self):
        self.install()
        process=mock.Mock();process.communicate.side_effect=ext.subprocess.TimeoutExpired('plugin',70)
        with mock.patch.object(ext.subprocess,'Popen',return_value=process),mock.patch('audarr.download_plugins._kill') as kill:
            with self.assertRaisesRegex(ValueError,'timed out'):ext.call('lyrics.lookup',{})
            kill.assert_called_once_with(process)
        self.assertEqual(ext._active['lyrics'],0)


if __name__=='__main__':unittest.main()
