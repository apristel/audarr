import json,unittest
from unittest import mock
import test_buddies as fixtures
from audarr import buddies,buddy_search,buddy_batch,config,db,jobs,usenet_search


class SearchAndBatch(unittest.TestCase):
    setUp=fixtures.BuddyTests.setUp
    tearDown=fixtures.BuddyTests.tearDown

    def test_shared_search_only_returns_shared_files_and_literal_terms(self):
        self.assertEqual(buddy_search.shared(self.buddy,'Dawn')['songs'][0]['id'],self.tracks[0])
        self.assertEqual(buddy_search.shared(self.buddy,'First')['albums'][0]['id'],self.album)
        self.assertEqual(buddy_search.shared(self.buddy,'Testers')['artists'][0]['id'],self.artist)
        self.assertFalse(any(buddy_search.shared(self.buddy,'%_').values()))
        hidden={**self.buddy,'share_all':0,'artist_ids':'[]'}
        for term in ('Dawn','First','Testers'):self.assertFalse(any(buddy_search.shared(hidden,term).values()))
        db.x('UPDATE tracks SET track_file_id=NULL WHERE id=?',(self.tracks[0],))
        self.assertEqual(buddy_search.shared(self.buddy,'Dawn')['songs'],[])

    def test_remote_search_response_is_bounded_and_strips_unknown_fields(self):
        data={'artists':[{'id':1,'name':'Safe'}],'albums':[],'songs':[],'private_key':'never-forward'}
        self.assertNotIn('private_key',buddies.clean_remote('search',data))
        with self.assertRaises(ValueError):buddies.clean_remote('search',{**data,'artists':data['artists']*9})
        with self.assertRaises(ValueError):buddies.clean_remote('search',{**data,'songs':[{'id':1,'title':'Song','album_id':'bad','artist_id':1,'artist':'Artist','album':'Album'}]})

    def test_short_search_timeout_keeps_a_transfer_connection_alive(self):
        connection=buddies.Connection(self.bid);connection.online=True;connection.send=mock.Mock();connection.close=mock.Mock()
        self.addCleanup(connection.pool.shutdown,wait=False)
        with self.assertRaises(buddies.BuddyDisconnected):connection.request('search',{'term':'Dawn'},timeout=.001,disconnect_on_timeout=False)
        connection.close.assert_not_called();self.assertEqual(connection.pending,{})

    def test_old_buddy_falls_back_to_artist_catalog_without_claiming_song_support(self):
        def remote(bid,method,args,**kw):
            if method=='search':raise buddies.BuddyUnavailable('Unknown buddy request')
            return {'records':[{'id':1,'name':'Legacy artist'}],'total':1}
        with mock.patch.object(buddies,'public',return_value={'name':'Friend','online':True}),mock.patch.object(buddies,'request',side_effect=remote):
            result=buddy_search.connected('Legacy')['buddies'][0]
        self.assertEqual(result['artists'][0]['name'],'Legacy artist');self.assertEqual(result['songs'],[]);self.assertIn('update',result['limited'])

    def test_library_mode_keeps_buddy_search_until_user_turns_it_off(self):
        config.get('host')['library_only']=True
        self.assertTrue(config.feature_enabled('buddies'));self.assertFalse(config.feature_enabled('discover'))
        config.get('library_mode')['buddies']=False
        with mock.patch.object(buddies,'request') as remote:
            self.assertTrue(buddy_search.connected('Artist')['disabled']);remote.assert_not_called()
        with self.assertRaises(ValueError):buddies.enabled()

    def test_legacy_wire_masks_unknown_search_errors_but_catalog_still_works(self):
        unavailable='This item is unavailable, changed, or no longer shared. Refresh the library and try again.'
        with mock.patch.object(buddies,'public',return_value={'name':'X1','online':True}),mock.patch.object(buddies,'request',side_effect=[buddies.BuddyUnavailable(unavailable),{'records':[{'id':1,'name':'Legacy artist'}]}]):
            result=buddy_search.connected('Legacy')['buddies'][0]
        self.assertEqual(result['artists'][0]['name'],'Legacy artist');self.assertEqual(result['error'],'')
        self.assertIn('update',result['limited'])

    def test_0911_operation_response_falls_back_but_other_errors_do_not(self):
        legacy=mock.Mock(side_effect=[buddies.BuddyUnavailable('This operation is not available to buddies'),
                                     {'records':[{'id':1,'name':'Legacy artist'}],'total':1}])
        with mock.patch.object(buddies,'public',return_value={'name':'X1','online':True}),mock.patch.object(buddies,'request',legacy):
            result=buddy_search.connected('Legacy')['buddies'][0]
        self.assertEqual(result['error'],'')
        self.assertEqual(result['artists'][0]['name'],'Legacy artist')
        self.assertIn('update',result['limited'])
        self.assertEqual([call.args[1] for call in legacy.call_args_list],['search','catalog'])
        with mock.patch.object(buddies,'public',return_value={'name':'X1','online':True}),mock.patch.object(buddies,'request',side_effect=buddies.BuddyUnavailable('Both people must approve this connection first')) as denied:
            result=buddy_search.connected('Legacy')['buddies'][0]
        self.assertTrue(result['error'])
        denied.assert_called_once()

    def test_batch_is_an_explicit_durable_job_and_does_not_start_transfers_on_enqueue(self):
        body={**self.settings,'artists':[{'buddy_id':self.bid,'artist_id':self.artist}]*2}
        result=buddy_batch.enqueue(body)
        command=db.q1('SELECT * FROM commands WHERE id=?',(result['id'],))
        self.assertEqual(command['status'],'queued');self.assertEqual(command['name'],'BuddyArtistCopy')
        self.assertEqual(len(db.jload(command['body'])['artists']),1)
        self.assertEqual(db.q('SELECT * FROM buddy_transfers'),[])
        with mock.patch.object(buddies,'request',side_effect=lambda bid,method,args:buddies.serve_request(self.buddy,method,args)):
            jobs.run_queued()
        report=buddy_batch._report(result['report_id'])
        self.assertEqual(report['state'],'completed');self.assertEqual(report['owned'],1);self.assertEqual(report['queued'],0)

    def test_batch_queues_missing_music_and_retry_skips_existing_transfer(self):
        def annotate(record):
            for track in record['tracks']:track.update(owned=False,edition_mismatch=False)
            return record
        with mock.patch.object(buddies,'request',side_effect=lambda bid,method,args:buddies.serve_request(self.buddy,method,args)),mock.patch.object(buddies,'annotate_album',side_effect=annotate):
            message=buddy_batch.run([{'buddy_id':self.bid,'artist_id':self.artist}],self.settings)
            self.assertIn('1 album copies queued',message)
            message=buddy_batch.run([{'buddy_id':self.bid,'artist_id':self.artist}],self.settings)
            self.assertIn('1 already queued',message)
        self.assertEqual(len(db.q('SELECT * FROM buddy_transfers')),1)

    def test_one_offline_artist_does_not_abort_remaining_selections_and_reports_failures(self):
        def remote(bid,method,args):
            if method=='artist' and args['id']==999:raise buddies.BuddyDisconnected('Offline')
            return buddies.serve_request(self.buddy,method,args)
        result=buddy_batch.enqueue({**self.settings,'artists':[{'buddy_id':self.bid,'artist_id':999},{'buddy_id':self.bid,'artist_id':self.artist}]})
        with mock.patch.object(buddies,'request',side_effect=remote):jobs.run_queued()
        report=buddy_batch._report(result['report_id'])
        self.assertEqual(report['failed'],1);self.assertEqual(report['owned'],1);self.assertEqual(len(report['artists']),2)

    def test_selecting_the_same_album_from_two_buddies_queues_one_copy(self):
        other={key:value for key,value in self.buddy.items() if key!='id'};other['room']='b'*64
        second=db.insert('buddies',other)
        def annotate(record):
            for track in record['tracks']:track.update(owned=False,edition_mismatch=False)
            return record
        with mock.patch.object(buddies,'request',side_effect=lambda bid,method,args:buddies.serve_request(buddies.get(bid),method,args)),mock.patch.object(buddies,'annotate_album',side_effect=annotate):
            message=buddy_batch.run([{'buddy_id':self.bid,'artist_id':self.artist},{'buddy_id':second,'artist_id':self.artist}],self.settings)
        self.assertEqual(len(db.q('SELECT * FROM buddy_transfers')),1);self.assertIn('1 already queued',message)
        with self.assertRaises(ValueError):buddy_batch._report('../config')

    def test_usenet_fallback_is_blocked_in_library_mode_and_never_leaks_download_urls(self):
        config.get('host')['library_only']=True
        with mock.patch.object(usenet_search,'http') as http:
            with self.assertRaises(ValueError):usenet_search.search('Unknown artist')
            http.assert_not_called()
        config.get('host')['library_only']=False
        db.insert('indexers',{'name':'Test indexer','kind':'newznab','settings':'{"url":"https://indexer.example"}','enabled':1,'search':1})
        release={'title':'Artist Album','indexer':'Test indexer','size':42,'age_days':1,'download_url':'secret','guid':'private'}
        with mock.patch.object(usenet_search,'http',return_value='feed'),mock.patch.object(usenet_search.indexers,'_parse',return_value=[release]):
            result=usenet_search.search('Unknown artist')
        self.assertEqual(result['indexers'],1);self.assertEqual(result['releases'][0]['title'],'Artist Album')
        self.assertNotIn('secret',json.dumps(result));self.assertNotIn('download_url',json.dumps(result))
