import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from audarr import config, db, jobs, search, soulseek
from audarr.__main__ import seed


class Soulseek(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));self.addCleanup(self.close);seed()
        self.enterContext(patch.object(soulseek,'_slot_cache',None))
        self.http=self.enterContext(patch.object(soulseek,'http',side_effect=soulseek.HttpError('denied',403)))
        self.spool=Path(config.path('soulseek-downloads'));self.spool.mkdir()
        soulseek.configure({'enabled':True,'url':'http://slskd.test:5030','api_key':'private-key','download_path':str(self.spool)})
        self.a=db.insert('artists',{'mbid':'artist','name':'Artist','path':config.path('library','Artist')})
        self.al=db.insert('albums',{'artist_id':self.a,'mbid':'album','title':'Album'})
        self.t=db.insert('tracks',{'album_id':self.al,'mbid':'recording','number':1,'title':'Song','duration':180})

    def close(self):db.conn().close();db._local.c=None
    def token(self,**changes):
        value={'track_id':self.t,'username':'peer','filename':r'Music\Artist\Album\01 Song.flac','size':7,'expires':time.time()+3600}
        value.update(changes);return soulseek._sign(value)
    def queue(self):return soulseek.queue_batch([{'track_id':self.t,'token':self.token()}])['queued'][0]['id']

    def test_status_never_exposes_api_key_and_spool_cannot_be_a_library(self):
        self.assertNotIn('api_key',soulseek.status());self.assertTrue(soulseek.status()['api_key_set'])
        db.insert('root_folders',{'path':str(self.spool)})
        with self.assertRaises(ValueError):soulseek.configure({'download_path':str(self.spool/'inside')})

    def test_offers_must_be_signed_unexpired_and_for_the_correct_track(self):
        for token in ('forged',self.token(expires=0),self.token(track_id=999)):
            with self.assertRaises(ValueError):soulseek.queue_batch([{'track_id':self.t,'token':token}])
        self.assertFalse(db.q('SELECT * FROM downloads'))

    def test_queue_is_durable_deduplicated_and_uses_a_separate_worker(self):
        did=self.queue();again=soulseek.queue_batch([{'track_id':self.t,'token':self.token()}])
        self.assertEqual(len(again['skipped']),1);self.assertEqual(len(db.q('SELECT * FROM downloads')),1)
        self.assertIsNone(jobs._claim(False));self.assertIsNone(jobs._claim('plugin'))
        self.assertEqual(jobs._claim('soulseek')['name'],'SoulseekDownload')
        with patch('audarr.search.clients.get') as client,patch.object(soulseek,'check_downloads'):
            search.check_downloads();search.queue();client.assert_not_called()

    def test_start_reuses_a_remote_batch_after_a_restart(self):
        did=self.queue()
        with patch.object(soulseek,'_api',return_value={'transfers':[{'id':'remote'}]}) as api:
            soulseek.start(did)
        self.assertEqual(len(api.call_args_list),1)
        self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'downloading')

    def test_completed_transfer_is_checked_before_import_and_removal_wins(self):
        did=self.queue();d=db.q1('SELECT * FROM downloads');identifier=d['download_id'].split(':',1)[1]
        folder=self.spool/'audarr'/identifier;folder.mkdir(parents=True);(folder/'Song.flac').write_bytes(b'fixture')
        db.update('downloads',did,{'status':'downloading'})
        transfer={'id':'remote','batchId':identifier,'filename':'Song.flac','state':'Completed, Succeeded','percentComplete':100}
        with patch.object(soulseek,'_api',return_value=[{'directories':[{'files':[transfer]}]}]),patch.object(soulseek.song_import,'finish',return_value={}) as finish:
            soulseek.check_downloads();finish.assert_called_once()
        db.update('downloads',did,{'status':'removed'})
        with patch.object(soulseek,'_api',return_value=[transfer]),patch.object(soulseek.song_import,'finish') as finish:
            soulseek.check_downloads();finish.assert_not_called()

    def test_wrong_completed_file_size_is_never_imported(self):
        did=self.queue();d=db.q1('SELECT * FROM downloads');identifier=d['download_id'].split(':',1)[1]
        folder=self.spool/'audarr'/identifier;folder.mkdir(parents=True);(folder/'Song.flac').write_bytes(b'partial')
        # Different advertised size must block even if the peer calls it completed.
        offer=db.jload(d['guid']);offer['size']=100;db.update('downloads',did,{'status':'downloading','guid':db.json_dumps(offer)})
        transfer={'id':'remote','batchId':identifier,'filename':'Song.flac','state':'Completed, Succeeded'}
        with patch.object(soulseek,'_api',return_value=[transfer]),patch.object(soulseek.song_import,'finish') as finish:
            soulseek.check_downloads();finish.assert_not_called()
        self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'blocked')

    def test_title_only_retry_keeps_artist_check_and_unknown_duration_manual(self):
        db.update('artists',self.a,{'name':'Blu Cantrell'})
        db.update('tracks',self.t,{'title':'Apologize'})
        response={'username':'peer','hasFreeUploadSlot':True,'files':[
            {'filename':r'Music\Blu Cantrell\0408 - Blu Cantrell - Apologize [FLAC].flac','size':12345,'length':0},
            {'filename':r'Music\Other\Apologize.flac','size':777}]}
        with patch.object(soulseek,'_peer_results',side_effect=[[],[('second',response)]]) as search:
            rows=soulseek.find_sources(self.t)['candidates']
        self.assertEqual(search.call_args.args,('Apologize',))
        self.assertEqual(len(rows),1)
        self.assertFalse(rows[0]['suggested'])

    def test_search_excludes_locked_or_wrong_artist_files_and_returns_signed_choices(self):
        def api(path,body=None,method=None):
            if method=='DELETE':return None
            if path.endswith('/responses'):return [{'username':'peer','hasFreeUploadSlot':True,'files':[
                {'filename':r'Music\Artist\Album\Song.flac','size':100,'attributes':[{'type':'Length','value':180}]},
                {'filename':r'Music\Other\Song.flac','size':100,'attributes':[]}],
                'lockedFiles':[{'filename':r'Music\Artist\Song.mp3','size':50}]}]
            return {'state':'Completed'}
        with patch.object(soulseek,'_api',side_effect=api),patch.object(soulseek.time,'sleep'):
            result=soulseek.find_sources(self.t)
        self.assertEqual(len(result['candidates']),1)
        self.assertEqual(soulseek._offer(result['candidates'][0]['token'],self.t)['username'],'peer')

    def test_library_only_blocks_search_and_queue_before_contacting_peers(self):
        config.get('host')['library_only']=True
        with patch.object(soulseek,'_api') as api:
            with self.assertRaises(ValueError):soulseek.find_sources(self.t)
            with self.assertRaises(ValueError):self.queue()
            api.assert_not_called()


    def test_wait_for_persisted_responses_before_removing_search(self):
        db.update('artists',self.a,{'name':'Craig David'})
        db.update('albums',self.al,{'title':'The Story Goes...'})
        db.update('tracks',self.t,{'title':'Never Should Have Walked Away'})
        polls=[]
        def delayed(path,body=None,method=None):
            if method=='DELETE':
                self.assertEqual(len(polls),18)
                return
            if body:return {}
            if path.endswith('/responses'):
                return [{'username':'peer','files':[{'filename':r'Craig David - The Story Goes... - 13 - Never Should Have Walked Away.flac','length':0,'size':123}]}] if len(polls)>=18 else []
            polls.append(path)
            return {'isComplete':len(polls)>=18,'responseCount':36}
        with patch.object(soulseek,'_api',side_effect=delayed),patch.object(soulseek.time,'sleep'):
            result=soulseek.find_sources(self.t)
        self.assertEqual(len(result['candidates']),1)
        self.assertFalse(result['candidates'][0]['suggested'])

    def test_short_search_terms_retried_without_weakening_checks(self):
        db.update('artists',self.a,{'name':'2 Unlimited'})
        db.update('albums',self.al,{'title':'No Limits!'})
        db.update('tracks',self.t,{'title':'Shelter on a Rainy Day'})
        response={'username':'peer','files':[
            {'filename':r'library\2 Unlimited\No Limits! (1993)\2 Unlimited - No Limits! - 14 - Shelter on a Rainy Day.flac','size':123,'length':0},
            {'filename':r'library\Unlimited\14 - Shelter on a Rainy Day.flac','size':123},
            {'filename':r'library\2 Unlimited\14 - Shelter for a Rainy Day.flac','size':123}]}
        with patch.object(soulseek,'_peer_results',side_effect=[[],[],[('third',response)]]) as lookup:
            choices=soulseek.find_sources(self.t)['candidates']
        self.assertEqual(lookup.call_args.args,('Unlimited Shelter Rainy Day',))
        self.assertEqual(len(choices),1)
        self.assertFalse(choices[0]['suggested'])

    def test_replace_rejected_only_after_new_peer_confirmed(self):
        did=self.queue()
        db.update('downloads',did,{'status':'blocked','status_message':'Completed, Rejected'})
        self.assertEqual(search.queue()[0]['replace_track_id'],self.t)
        self.assertFalse(search.queue()[0]['can_match'])
        item={'track_id':self.t,'token':self.token(),'replace_id':did}
        with self.assertRaises(ValueError):soulseek.queue_batch([item])
        self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'blocked')
        item['token']=self.token(username='another')
        self.assertEqual(len(soulseek.queue_batch([item])['queued']),1)
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?',(did,))['status'],'removed')
        with self.assertRaises(ValueError):soulseek.queue_batch([item])
        self.assertEqual(len(search.queue()),1)

    def test_only_clear_unique_zero_byte_rejections_after_replacement(self):
        import datetime
        did=self.queue()
        config.get('download')['remove_completed']=True
        db.update('downloads',did,{'status':'blocked','status_message':'Completed, Rejected'})
        t=dict(id='old',state='Completed, Rejected',bytesTransferred=0,username='peer',
               filename=r'Music\Artist\Album\01 Song.flac',size=7,
               requestedAt=datetime.datetime.now(datetime.timezone.utc).isoformat())
        with patch.object(soulseek,'_forget') as forget:
            soulseek._clear_replaced_rejections([t],{})
            soulseek.queue_batch([{'track_id':self.t,'token':self.token(username='new'),'replace_id':did}])
            for changes in [dict(bytesTransferred=1),dict(nextAttemptAt='later'),dict(username='other'),
                            dict(size=8),dict(state='Completed, Succeeded'),dict(requestedAt='2001-01-01')]:
                soulseek._clear_replaced_rejections([dict(t,**changes)],{})
            soulseek._clear_replaced_rejections([t,dict(t,id='other')],{})
            forget.assert_not_called()
            soulseek._clear_replaced_rejections([t],{})
            forget.assert_called_once_with(t)

    def test_restart_recovery_requires_unique_identity_and_nearby_restart(self):
        did=self.queue()
        d=db.q1('SELECT * FROM downloads')
        key=d['download_id'][9:]
        offer=db.jload(d['guid'])
        old=dict(offer,batchId=key,exception='Application shut down',endedAt='2026-12-20T22:36:22Z')
        batch={'options':{'destination':'audarr/'+key},'transfers':[old]}
        loose=dict(offer,id='restart',state='Completed, Succeeded',requestedAt='2026-12-20T22:36:24')
        self.assertIsNone(soulseek._resumed(batch,offer,[loose,loose],key))
        self.assertIsNone(soulseek._resumed(batch,offer,[dict(loose,username='other')],key))
        self.assertIsNone(soulseek._resumed(batch,offer,[dict(loose,requestedAt='2026-12-20T22:55:00')],key))
        db.update('downloads',did,{'status':'downloading'})
        shared=self.spool/'unknown_batch_id'
        shared.mkdir()
        (shared/'01 Song.flac').write_bytes(b'fixture')
        (shared/'unrelated.flac').write_bytes(b'ignored')
        with patch.object(soulseek,'_api',side_effect=[[loose],batch]),patch.object(soulseek.song_import,'finish') as finish:
            soulseek.check_downloads()
            finish.assert_called_once()
        self.assertTrue((self.spool/'audarr'/key/'01 Song.flac').is_file())
        self.assertTrue((shared/'unrelated.flac').is_file())
        self.assertEqual(db.jload(db.q1('select guid from downloads')['guid'])['resumed_id'],'restart')

    def test_youtube_replacement_commits_only_when_queued(self):
        from audarr import download_plugins
        did=self.queue()
        db.update('downloads',did,{'status':'blocked','status_message':'Completed, Rejected'})
        item={'track_id':self.t,'url':'https://youtu.be/abcdefghijk','replace_id':did}
        with patch.object(download_plugins,'_command'):
            with self.assertRaises(ValueError):download_plugins.queue_batch([dict(item,url='invalid')])
            self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'blocked')
            self.assertEqual(len(download_plugins.queue_batch([item])['queued']),1)
            self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?',(did,))['status'],'removed')
            self.assertEqual(len(download_plugins.queue_batch([item])['queued']),0)

    def test_peer_rejection_reason(self):
        t={'state':'Completed, Rejected','exception':'Transfer rejected: Banned'}
        self.assertIn('banned',soulseek._transfer_message(t))
        t['exception']='Transfer rejected: File not shared.'
        self.assertIn('no longer shares',soulseek._transfer_message(t))

    def test_slots_auto_cache_override_and_fallback(self):
        self.assertEqual(soulseek.status()['slot_mode'],'auto')
        self.assertEqual(soulseek.slot_limit(),4)
        self.assertEqual(self.http.call_count,1)
        with patch.object(soulseek,'_api',return_value={'transfers':{'download':{'slots':12}}}) as api:
            self.assertEqual(soulseek.status(live=True)['effective_slots'],12)
            self.assertEqual(soulseek.slot_limit(),12)
            self.assertEqual(api.call_count,2)
            self.assertEqual(soulseek.configure({'slot_mode':'manual','slots':17})['detected_slots'],12)
            self.assertEqual(soulseek.slot_limit(),17)
            self.assertEqual(soulseek.configure({'slot_mode':'auto'})['effective_slots'],12)
            api.return_value={'transfers':{'download':{'slots':True}}}
            self.assertEqual(soulseek.status(live=True)['effective_slots'],4)
        with self.assertRaises(ValueError):soulseek.configure({'slots':2.5})
        self.assertEqual(soulseek._mode({'slots':10}),'manual')

    def test_slot_limit_holds_extra_songs_until_a_transfer_finishes(self):
        with self.assertRaises(ValueError):soulseek.configure({'slots':0})
        self.assertEqual(soulseek.configure({'slots':1})['slots'],1)
        first=self.queue()
        jobs._claim('soulseek')
        db.update('downloads',first,{'status':'downloading'})
        self.t=db.insert('tracks',{'album_id':self.al,'mbid':'other','number':2,'title':'Next'})
        second=self.queue()
        self.assertIsNone(jobs._claim('soulseek'))
        db.update('downloads',first,{'status':'imported'})
        self.assertEqual(db.jload(jobs._claim('soulseek')['body'])['download_id'],second)

    def test_album_prefix_is_not_the_song(self):
        for title,wrong in [('Fearless (Taylor’s Version)','10 - The Way I Loved You'),('Just to Satisfy You','01x06 - Alone')]:
            db.update('tracks',self.t,{'title':title})
            db.update('albums',self.al,{'title':title})
            files=[{'filename':f'Artist - {title} - {x}.flac','size':123} for x in (wrong,'01 - '+title)]
            with patch.object(soulseek,'_peer_results',return_value=[('id',{'username':'peer','files':files})]):
                rows=soulseek.find_sources(self.t)['candidates']
                self.assertEqual([r['title'] for r in rows],['Artist - '+title+' - 01 - '+title])

    def test_cleanup_scoped_to_owned_terminal_records(self):
        did=self.queue()
        d=db.q1('SELECT * FROM downloads')
        key=d['download_id'].split(':')[1]
        t=dict(db.jload(d['guid']),id='remote',batchId=key,state='Completed, Cancelled')
        config.get('download')['remove_completed']=True
        db.update('downloads',did,{'status':'blocked','status_message':t['state']})
        with patch.object(soulseek,'_api') as api:
            soulseek._reconcile({'unrelated':t,key:dict(t,username='other')})
            api.assert_not_called()
            soulseek._reconcile({key:t})
            self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'removed')
            api.assert_called_once_with('/transfers/downloads/peer/remote?remove=true',method='DELETE')
            db.update('downloads',did,{'status':'imported'})
            t['state']='Completed, Succeeded'
            config.get('download')['remove_completed']=False
            soulseek._reconcile({key:t})
            self.assertEqual(api.call_count,1)
            config.get('download')['remove_completed']=True
            soulseek._reconcile({key:t})
            self.assertEqual(api.call_count,2)

    def test_transient_retry_once(self):
        did=self.queue()
        config.get('download')['redownload_failed']=True
        db.update('downloads',did,{'status':'downloading'})
        d=db.q1('SELECT * FROM downloads')
        self.assertTrue(soulseek._retry_transient(d,db.jload(d['guid'])))
        again=db.q1('SELECT * FROM downloads')
        self.assertNotEqual(d['download_id'],again['download_id'])
        db.update('downloads',did,{'status':'downloading'})
        self.assertFalse(soulseek._retry_transient(again,db.jload(again['guid'])))

    def test_review_cannot_import_a_different_song(self):
        target=db.q1('SELECT * FROM tracks')
        imp=soulseek.importer
        with patch.object(imp,'match_files',return_value=([],[])),patch.object(imp,'validate_file_matches',
                return_value=([('wrong.flac',{'title':'Different'},target)],[target])):
            with self.assertRaisesRegex(imp.ImportBlocked,'Choose tracks'):
                imp._import_tracks({'id':self.al},{},[],[],self.tmp,'',False,None,'soulseek:1',[],[])


if __name__=='__main__':unittest.main()
