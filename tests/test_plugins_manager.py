import tempfile
from pathlib import Path
import unittest
from audarr import config,db,download_plugins as plugins
from audarr.__main__ import seed


class PluginManager(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));seed();self.addCleanup(self.close)
        self.package=Path(config.path('plugins','youtube','0.9.19','audarr-youtube.exe'))
        self.package.parent.mkdir(parents=True);self.package.write_bytes(b'managed fixture')
        config.get('download_plugins').update(youtube_enabled=True,youtube_command=str(self.package))
    def close(self):db.conn().close();db._local.c=None
    def test_catalog_is_local_and_download_links_are_direct_release_assets(self):
        catalog=plugins.catalog();youtube,soulseek=catalog['plugins']
        self.assertTrue(youtube['managed']);self.assertEqual(youtube['package_release'],'0.9.19')
        self.assertTrue(all('/releases/download/v'+config.VERSION+'/' in d['url'] for d in youtube['downloads']))
        self.assertEqual(soulseek['kind'],'connector');self.assertTrue(soulseek['installed'])
        self.assertNotIn('api_key',soulseek)
    def test_uninstall_preserves_music_spool_and_other_files(self):
        other=self.package.parent/'notes.txt';other.write_text('keep')
        spool=Path(config.path('plugin-downloads','test'));spool.mkdir(parents=True);(spool/'song.mp3').write_bytes(b'music')
        plugins.uninstall();self.assertFalse(self.package.exists());self.assertTrue(other.exists());self.assertTrue((spool/'song.mp3').exists())
        self.assertFalse(config.get('download_plugins')['youtube_enabled'])
    def test_active_download_blocks_uninstall(self):
        db.insert('downloads',{'download_id':'plugin:youtube:active','title':'Pending','status':'queued'})
        with self.assertRaisesRegex(ValueError,'active YouTube'):plugins.uninstall()
        self.assertTrue(self.package.exists())
    def test_external_provider_and_link_targets_are_never_deleted(self):
        external=Path(config.path('custom-provider.exe'));external.write_bytes(b'custom')
        config.get('download_plugins')['youtube_command']=str(external)
        with self.assertRaisesRegex(ValueError,'custom provider'):plugins.uninstall()
        self.assertTrue(external.exists())
    def test_legacy_sidebar_layouts_remain_valid(self):
        import json
        old=['library','discover','buddies','calendar','rip','youtube','activity','wanted','settings','system']
        config.validate_sidebar(json.dumps([{'name':'My menu','items':[{'id':x,'visible':True} for x in old]}]))


if __name__=='__main__':unittest.main()
