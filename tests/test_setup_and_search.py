import json,tempfile,unittest
from unittest import mock
from audarr import config,db,setup_wizard as wizard,library_search
from audarr.__main__ import seed

class SetupAndSearch(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='audarr-onboarding-test-');config.CONFIG_DIR=self.temp.name;config.load();db.init(config.path('audarr.db'));seed()
 def tearDown(self):
  db.conn().close();db._local.c=None;self.temp.cleanup()
 def test_shared_soulseek_client(self):
  from audarr import soulseek
  with mock.patch.object(soulseek,'settings',return_value={'api_key':'private-test','enabled':True}),mock.patch.object(soulseek,'status',return_value={'connected':True}):
   self.assertFalse(wizard.status()['clients'][0]['tested'])
   wizard.test_connection('client',-1)
   state=wizard.status()
   self.assertTrue(state['clients'][0]['tested'])
   self.assertNotIn('private-test',json.dumps(state))
   self.assertFalse(db.q('SELECT * FROM download_clients'))
 def test_fresh_offer_dismissal_and_manual_restart_preserve_progress(self):
  self.assertEqual(wizard.status()['state'],'offer')
  wizard.save({'state':'dismissed'});self.assertEqual(wizard.status()['state'],'dismissed')
  wizard.save({'restart':True});wizard.save({'from_lidarr':True,'step':'folders','skip':'security'})
  state=wizard.status();self.assertEqual(state['step'],'folders');self.assertTrue(state['from_lidarr']);self.assertIn('security',state['skipped'])
  wizard.save({'state':'completed'});self.assertEqual(wizard.status()['state'],'completed')
 def test_existing_install_is_not_prompted_and_restart_does_not_delete_settings(self):
  db.insert('root_folders',{'path':self.temp.name});config.update('host',{'library_only':True})
  self.assertEqual(wizard.status()['state'],'dismissed');wizard.save({'restart':True})
  self.assertEqual(len(wizard.status()['roots']),1);self.assertTrue(config.library_only())
 def test_connection_tests_are_bound_to_settings_and_failure_invalidates_pass(self):
  identity=db.insert('indexers',{'name':'Example','kind':'newznab','settings':json.dumps({'url':'https://example.test','api_key':'test-secret'}),'enabled':1})
  with mock.patch.object(wizard.indexers,'test',return_value={'ok':True}):wizard.test_connection('indexer',identity)
  self.assertTrue(wizard.status()['indexers'][0]['tested'])
  with mock.patch.object(wizard.indexers,'test',side_effect=ValueError('offline')):
   with self.assertRaises(ValueError):wizard.test_connection('indexer',identity)
  self.assertFalse(wizard.status()['indexers'][0]['tested'])
  with mock.patch.object(wizard.indexers,'test',return_value={'ok':True}):wizard.test_connection('indexer',identity)
  db.update('indexers',identity,{'settings':json.dumps({'url':'https://changed.test'})})
  self.assertFalse(wizard.status()['indexers'][0]['tested'])
  with open(config.path('setup.json')) as f:self.assertNotIn('test-secret',f.read())
 def test_changed_settings_during_connection_test_cannot_get_a_false_pass(self):
  identity=db.insert('download_clients',{'name':'Example','kind':'nzbget','enabled':1,'settings':'{}'})
  def change():db.update('download_clients',identity,{'settings':'{"port":6789}'});return {'version':'1'}
  client=mock.Mock();client.test.side_effect=change
  with mock.patch.object(wizard.clients,'make',return_value=client):
   with self.assertRaisesRegex(ValueError,'changed'):wizard.test_connection('client',identity)
  self.assertFalse(wizard.status()['clients'][0]['tested'])
 def test_search_groups_accented_artists_album_and_song_titles_and_aliases(self):
  aid=db.insert('artists',{'name':'Beyoncé','mbid':'artist','path':self.temp.name,'aliases':'["Queen Bey"]'})
  alid=db.insert('albums',{'artist_id':aid,'mbid':'album','title':'First Light'})
  tid=db.insert('tracks',{'album_id':alid,'number':1,'title':'Morning Light'})
  self.assertEqual(library_search.search('beyonce')['artists'][0]['id'],aid)
  self.assertEqual(library_search.search('queen bey')['artists'][0]['id'],aid)
  result=library_search.search('light');self.assertEqual(result['albums'][0]['id'],alid);self.assertEqual(result['songs'][0]['id'],tid)
  self.assertEqual(result['songs'][0]['album_id'],alid);self.assertEqual(result['songs'][0]['on_disk'],0)
  self.assertEqual(library_search.search("%' OR 1=1 --"),{'artists':[],'albums':[],'songs':[]})
  self.assertEqual(library_search.search('  '),{'artists':[],'albums':[],'songs':[]})
 def test_search_results_are_bounded(self):
  for i in range(20):db.insert('artists',{'name':'Match '+str(i),'mbid':str(i),'path':self.temp.name})
  self.assertEqual(len(library_search.search('match')['artists']),8)
