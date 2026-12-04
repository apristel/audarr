import unittest
from unittest import mock
import test_buddies as fixtures
from audarr import buddies,buddy_sync,config,db,jobs


class BuddySyncTests(unittest.TestCase):
    setUp=fixtures.BuddyTests.setUp
    tearDown=fixtures.BuddyTests.tearDown
    def enable(self,**values):
        return buddy_sync.save(self.bid,{'enabled':True,'scope':'all','settings':self.settings,**values})
    def remote(self,bid,method,args):return buddies.serve_request(self.buddy,method,args)
    def test_off_by_default_and_invalid_scope_cannot_enable_it(self):
        self.assertFalse(buddy_sync.get(self.bid)['enabled']);self.assertEqual(jobs.interval('BuddySync'),0)
        with self.assertRaises(ValueError):self.enable(scope='artists',artist_ids=[])
        self.assertFalse(buddy_sync.get(self.bid)['enabled'])
    def test_enable_is_persistent_and_does_not_queue_a_copy(self):
        self.enable();self.assertEqual(jobs.interval('BuddySync'),15)
        self.assertEqual(db.q('SELECT * FROM buddy_transfers'),[])
        self.assertTrue(buddy_sync.get(self.bid)['enabled'])
    def test_existing_music_is_skipped_and_source_removal_never_deletes_local_files(self):
        self.enable()
        with mock.patch.object(buddies,'public',return_value={'status':'active','online':True}),mock.patch.object(buddies,'request',side_effect=self.remote):
            self.assertEqual(buddy_sync.run(self.bid)['buddies_checked'],1)
        self.assertIn('already owned',buddy_sync.get(self.bid)['status'])
        with mock.patch.object(buddies,'public',return_value={'status':'active','online':True}),mock.patch.object(buddies,'request',return_value={'records':[],'total':0}):buddy_sync.run(self.bid)
        self.assertEqual(len(db.q('SELECT * FROM track_files')),3)
    def test_offline_then_reconnect_keeps_policy_and_respects_schedule(self):
        self.enable()
        with mock.patch.object(buddies,'public',return_value={'status':'active','online':False}):buddy_sync.run(self.bid)
        self.assertIn('Waiting',buddy_sync.get(self.bid)['status']);self.assertTrue(buddy_sync.get(self.bid)['enabled'])
        with mock.patch.object(buddies,'public',return_value={'status':'active','online':True}),mock.patch.object(buddies,'request',side_effect=self.remote):buddy_sync.run(self.bid)
        with mock.patch.object(buddies,'request') as remote:buddy_sync.run();remote.assert_not_called()
    def test_disable_retains_library_and_stops_checks(self):
        self.enable();buddy_sync.save(self.bid,{'enabled':False})
        with mock.patch.object(buddies,'request') as remote:buddy_sync.run(self.bid);remote.assert_not_called()
        self.assertEqual(len(db.q('SELECT * FROM track_files')),3)
    def test_selected_artists_only_and_duplicate_catalog_fails_closed(self):
        self.enable(scope='artists',artist_ids=[999])
        with mock.patch.object(buddies,'public',return_value={'status':'active','online':True}),mock.patch.object(buddies,'request',side_effect=self.remote):buddy_sync.run(self.bid)
        self.assertIn('0 album copies',buddy_sync.get(self.bid)['status'])
        self.enable()
        with mock.patch.object(buddies,'public',return_value={'status':'active','online':True}),mock.patch.object(buddies,'request',return_value={'records':[{'id':1,'name':'A'}],'total':2}):buddy_sync.run(self.bid)
        self.assertIn('repeated',buddy_sync.get(self.bid)['status']);self.assertEqual(db.q('SELECT * FROM buddy_transfers'),[])
