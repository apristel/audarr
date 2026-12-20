"""Reviewed imports must move only explicitly mapped, unchanged source files."""
import json
import gc
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from audarr import api, config, db, importer, jobs, library, search
from audarr.__main__ import seed


class TrackMatchImport(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='audarr-track-review-')
        self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name
        config.load()
        config.get('media').update(import_mode='copy',set_permissions=False,skip_free_space_check=True)
        db.init(config.path('audarr.db')); self.addCleanup(self.close_db); seed()
        self.artist=db.insert('artists',{'mbid':'artist','name':'Artist','path':config.path('library','Artist')})
        self.album=db.insert('albums',{'artist_id':self.artist,'mbid':'album','title':'Album','track_count':3})
        self.tracks=[db.insert('tracks',{'album_id':self.album,'mbid':str(n),'number':n,'title':title})
                     for n,title in enumerate(('Dawn','Noon','Dusk'),1)]
        self.source=Path(config.path('pack'));self.source.mkdir()
        for title in ('Dawn','Noon','Dusk'):
            (self.source/(title+'.flac')).write_bytes(b'fixture')

    def close_db(self):
        db.conn().close();db._local.c=None
        gc.collect()  # collect SQLite connections owned by completed HTTP threads on Windows

    def mapping(self, title='Noon', track=1):
        preview=importer.track_review(self.album,str(self.source))
        f=next(f for f in preview['files'] if f['path'].endswith(title+'.flac'))
        t=db.q1('SELECT * FROM tracks WHERE id=?',(self.tracks[track],))
        return dict(path=f['path'],size=f['size'],mtime_ns=f['mtime_ns'],track_id=t['id'],
                    track={k:t[k] for k in ('mbid','medium','number','title')})

    def test_preview_is_read_only_and_timestamp_survives_json(self):
        before=db.q('SELECT * FROM track_files')
        preview=importer.track_review(self.album,str(self.source))
        row=json.loads(json.dumps(self.mapping()))
        importer.validate_file_matches(self.album,str(self.source),[row])
        self.assertIsInstance(preview['files'][0]['mtime_ns'],str)
        self.assertEqual(db.q('SELECT * FROM track_files'),before)
        self.assertEqual(len(list(self.source.iterdir())),3)

    def test_import_one_song_from_pack_and_preserve_others(self):
        config.get('media')['import_mode']='move'
        result=importer.import_album(self.album,str(self.source),file_matches=[self.mapping()])
        self.assertEqual(result['imported'],1)
        self.assertEqual(sorted(p.name for p in self.source.iterdir()),['Dawn.flac','Dusk.flac'])
        self.assertEqual(db.q1('SELECT tag_title FROM track_files')['tag_title'],'Noon')

    def test_explicit_mapping_can_correct_bad_source_title_and_position(self):
        # A compilation/pack may call the recording something entirely different.
        mapping=self.mapping('Dawn',2)
        importer.import_album(self.album,str(self.source),file_matches=[mapping])
        library.scan_artist(self.artist,adopt=False)
        self.assertEqual(db.q1('SELECT tag_title FROM track_files')['tag_title'],'Dusk')
        self.assertIsNotNone(db.q1('SELECT track_file_id FROM tracks WHERE id=?',(self.tracks[2],))['track_file_id'])

    def test_invalid_second_mapping_prevents_all_file_mutations(self):
        a=self.mapping('Dawn',0);b=self.mapping('Dusk',2);b['mtime_ns']='0'
        with self.assertRaises(importer.ImportBlocked):
            importer.import_album(self.album,str(self.source),file_matches=[a,b],force=True)
        self.assertFalse(db.q('SELECT * FROM track_files'))
        self.assertFalse(Path(config.path('library')).exists())

    def test_duplicate_files_or_destinations_are_rejected(self):
        for maps in ([self.mapping(),self.mapping()], [self.mapping('Dawn',1),self.mapping('Dusk',1)]):
            with self.assertRaises(importer.ImportBlocked):
                importer.validate_file_matches(self.album,str(self.source),maps)

    def test_other_album_or_outside_file_is_rejected(self):
        row=self.mapping();row['track_id']=999
        with self.assertRaises(importer.ImportBlocked):
            importer.validate_file_matches(self.album,str(self.source),[row])
        row=self.mapping();outside=Path(config.path('other.flac'));outside.write_bytes(b'fixture');row['path']=str(outside)
        with self.assertRaises(importer.ImportBlocked):
            importer.validate_file_matches(self.album,str(self.source),[row])

    def test_tracklist_changes_and_new_executables_block_import(self):
        row=self.mapping();db.update('tracks',self.tracks[1],{'title':'Changed'})
        with self.assertRaises(importer.ImportBlocked):
            importer.validate_file_matches(self.album,str(self.source),[row])
        row=self.mapping();(self.source/'bad.exe').write_bytes(b'fixture')
        with self.assertRaises(importer.ImportBlocked):
            importer.validate_file_matches(self.album,str(self.source),[row])

    def test_saved_song_request_cannot_be_widened_in_review(self):
        selection=[db.q1('SELECT * FROM tracks WHERE id=?',(self.tracks[1],))]
        preview=importer.track_review(self.album,str(self.source),selection)
        self.assertEqual([t['id'] for t in preview['tracks']],[self.tracks[1]])
        with self.assertRaises(importer.ImportBlocked):
            importer.validate_file_matches(self.album,str(self.source),[self.mapping('Dawn',0)],selection)

    def test_manual_import_command_keeps_mapping_after_serialization(self):
        result=api.manual_import(None,{},dict(album_id=self.album,path=str(self.source),file_matches=[self.mapping()]))
        cmd=db.q1('SELECT * FROM commands WHERE id=?',(result['id'],))
        jobs._execute(cmd)
        self.assertEqual(db.q1('SELECT status FROM commands WHERE id=?',(cmd['id'],))['status'],'completed')
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files')['n'],1)

    def test_queue_mapping_blocks_second_submission_and_imports_only_chosen_file(self):
        did=db.insert('downloads',dict(album_id=self.album,artist_id=self.artist,status='blocked',
                      output_path=str(self.source),title='Pack',download_id='123'))
        api.queue_track_import(None,{},dict(file_matches=[self.mapping()]),str(did))
        with self.assertRaises(api.ApiError):
            api.queue_track_import(None,{},dict(file_matches=[self.mapping()]),str(did))
        with patch('audarr.search.notify.send'):
            jobs.run_queued()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?',(did,))['status'],'imported')
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files')['n'],1)

    def test_soulseek_title_override_requires_confirmation_for_this_batch(self):
        tid = self.tracks[1]
        selection = [db.q1('SELECT * FROM tracks WHERE id=?',(tid,))]
        did = db.insert('downloads',dict(album_id=self.album,artist_id=self.artist,status='blocked',
                        output_path=str(self.source),title='Noon',download_id='soulseek:one',
                        selected_tracks=json.dumps(selection)))
        mapping = self.mapping()
        with patch('audarr.importer.tags.read',return_value={'title':'Noon (Remastered 2020)'}), \
             patch('audarr.search.notify.send'), patch('audarr.soulseek.cleanup'), \
             patch('audarr.soulseek.continue_automatic_batch'):
            for row in (mapping, dict(mapping, confirmed_for='soulseek:other')):
                with self.assertRaisesRegex(importer.ImportBlocked,'Choose tracks'):
                    importer.import_album(self.album,str(self.source),download_id='soulseek:one',
                                          selected_tracks=selection,file_matches=[row])
            api.queue_track_import(None,{},dict(file_matches=[mapping]),str(did))
            jobs.run_queued()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?',(did,))['status'],'imported')
        self.assertIsNotNone(db.q1('SELECT track_file_id FROM tracks WHERE id=?',(tid,))['track_file_id'])

    def test_changed_file_after_queue_returns_download_to_blocked(self):
        did=db.insert('downloads',dict(album_id=self.album,artist_id=self.artist,status='blocked',
                      output_path=str(self.source),title='Pack',download_id='123'))
        api.queue_track_import(None,{},dict(file_matches=[self.mapping()]),str(did))
        (self.source/'Noon.flac').write_bytes(b'changed')
        with patch('audarr.search.notify.send'):
            jobs.run_queued()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?',(did,))['status'],'blocked')
        self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_normal_poll_does_not_race_a_queued_review_and_retry_retains_mapping(self):
        did=db.insert('downloads',dict(album_id=self.album,artist_id=self.artist,status='blocked',
                      output_path=str(self.source),title='Pack',download_id='123'))
        api.queue_track_import(None,{},dict(file_matches=[self.mapping()]),str(did))
        with patch('audarr.search.clients.get') as client:
            search.check_downloads();client.assert_not_called()
        # Simulate a previous blocked attempt followed by Retry, not the queue worker.
        db.update('downloads',did,{'status':'blocked'})
        with patch('audarr.search.notify.send'):
            search.retry_import(did,force=True)
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files')['n'],1)

    def test_review_http_errors_are_json_and_provider_is_disabled_by_default(self):
        config.get('host').update(bind='127.0.0.1',port=0)
        server=api.bind();thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)+'/api/v1'
        try:
            with urllib.request.urlopen(base+'/downloadplugins') as response:
                self.assertFalse(json.load(response)[0]['enabled'])
            request=urllib.request.Request(base+'/manualimport',data=json.dumps(dict(album_id=self.album,path=str(self.source),file_matches=[])).encode(),headers={'Content-Type':'application/json'})
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(request)
            self.assertEqual(error.exception.code,400)
            self.assertIn('choose between',json.load(error.exception)['error'])
            config.get('host').update(username='owner',password_hash=config.hash_password('password'),auth_required='enabled')
            request=urllib.request.Request(base+'/downloadplugins/youtube/download',data=b'{}',headers={'Content-Type':'application/json'})
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(request)
            self.assertEqual(error.exception.code,401)
        finally:
            server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
