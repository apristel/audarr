import json,tempfile,unittest,time
from unittest import mock
from audarr import api,config,db,jobs,search,library
from audarr.__main__ import seed

class LibraryMode(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='audarr-mode-test-')
        config.CONFIG_DIR=self.temp.name;config.load();db.init(config.path('audarr.db'));seed()
    def tearDown(self):
        db.conn().close();db._local.c=None;self.temp.cleanup()
    def test_health_links_and_library_mode_removes_only_download_warnings(self):
        with mock.patch('audarr.updates.health_notice',return_value=None):
            normal=api.health(None,{},{});config.update('host',{'library_only':True});organizer=api.health(None,{},{})
        self.assertIn('Indexers',{x['source'] for x in normal})
        self.assertIn('Download clients',{x['source'] for x in normal})
        self.assertNotIn('Indexers',{x['source'] for x in organizer})
        self.assertNotIn('Download clients',{x['source'] for x in organizer})
        self.assertIn('Security',{x['source'] for x in organizer})
        self.assertIn('Root folders',{x['source'] for x in organizer})
        for item in normal:self.assertTrue(item['wikiUrl'].startswith('#/'))
        links={x['source']:x['wikiUrl'] for x in normal}
        self.assertEqual(links['Indexers'],'#/settings/indexers');self.assertEqual(links['Security'],'#/settings/general')
    def test_mode_blocks_manual_search_grab_and_queued_work_without_network_calls(self):
        cid=jobs.enqueue('AlbumSearch',{'album_id':123})
        config.update('host',{'library_only':True})
        with mock.patch.object(search.indexers,'all_enabled',create=True,side_effect=AssertionError('network')):
            with self.assertRaisesRegex(ValueError,'Library Only'):search.search_album(123)
            with self.assertRaisesRegex(ValueError,'Library Only'):search.grab(123,{})
        with self.assertRaisesRegex(ValueError,'Library Only'):jobs.enqueue('RssSync')
        with mock.patch.dict(jobs.HANDLERS,{'AlbumSearch':mock.Mock(side_effect=AssertionError('must skip'))}):
            jobs.run_queued()
        row=db.q1('SELECT * FROM commands WHERE id=?',(cid,));self.assertEqual(row['status'],'completed');self.assertIn('Library Only',row['message'])
        self.assertEqual(search.rss_sync(),{'skipped':'Library Only mode'})
        self.assertEqual(search.check_downloads(),{'skipped':'Library Only mode'})
        self.assertEqual(search.search_missing(),{'skipped':'Library Only mode'})
    def test_mode_pauses_acquisition_keeps_organizing_and_preserves_settings(self):
        before=json.loads(json.dumps(config.get('search')))
        config.update('host',{'library_only':True})
        for name in ['CheckDownloads','RssSync','MissingAlbumSearch']:self.assertEqual(jobs.interval(name),0)
        self.assertGreater(jobs.interval('RefreshAllArtists'),0);self.assertGreater(jobs.interval('RescanLibrary'),0)
        self.assertNotIn('RssSync',{t['name'] for t in jobs.status()})
        self.assertEqual(api._artist_add_settings({'search':True,'monitor':'all'}),('none',False,'none'))
        self.assertIsInstance(jobs.enqueue('OrganizeAll'),int)
        config.update('host',{'library_only':False});self.assertEqual(config.get('search'),before)
        self.assertGreater(jobs.interval('RssSync'),0)
    def test_sidebar_layout_validates_and_keeps_other_ui_preferences(self):
        ids=['library','rip','buddies','youtube','discover','calendar','activity','wanted','settings','system']
        groups=[{'name':'My music','items':[{'id':i,'visible':i!='calendar'} for i in ids]}]
        config.update('ui',{'sidebar_layout':json.dumps(groups)});config.load()
        self.assertEqual(json.loads(config.get('ui')['sidebar_layout']),groups)
        self.assertEqual(config.get('ui')['theme'],'dark')
        for invalid in ['{}','[]',json.dumps(groups*2),json.dumps([{'name':'','items':[]}])]:
            with self.assertRaises(ValueError):config.update('ui',{'sidebar_layout':invalid})
        config.update('ui',{'sidebar_layout':''});self.assertEqual(config.get('ui')['sidebar_layout'],'')
