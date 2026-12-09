import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audarr import config, db, download_plugins, importer, song_import
from audarr.__main__ import seed


class AutoImport(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));self.addCleanup(self.close);seed()
        config.get('media').update(import_mode='copy',skip_free_space_check=True,set_permissions=False)
        config.get('download')['remove_completed']=False
        self.a=db.insert('artists',{'mbid':'a','name':'The Artist','path':config.path('music','The Artist')})
        self.al=db.insert('albums',{'artist_id':self.a,'mbid':'album','title':'Album','track_count':1})
        self.t=db.insert('tracks',{'album_id':self.al,'mbid':'recording','number':1,'title':'The Song','duration':180})
        selection=db.q1('SELECT * FROM tracks WHERE id=?',(self.t,))
        self.folder=Path(config.path('download'));self.folder.mkdir();self.file=self.folder/'audio.m4a';self.file.write_bytes(b'fixture')
        self.did=db.insert('downloads',{'artist_id':self.a,'album_id':self.al,'download_id':'plugin:youtube:'+'a'*32,'title':'Source','status':'downloading','selected_tracks':db.json_dumps([selection])})
        self.evidence={'title':'The Artist - The Song (Official Audio)','artist':'The Artist - Topic'}

    def close(self):db.conn().close();db._local.c=None
    def d(self):return db.q1('SELECT * FROM downloads WHERE id=?',(self.did,))
    def finish(self,evidence=None,length=180):
        with patch.object(song_import,'duration',return_value=length),patch('audarr.search.notify.send'):
            return song_import.finish(self.d(),str(self.folder),str(self.file),evidence or self.evidence)

    def test_strong_source_evidence_imports_without_manual_confirmation(self):
        result=self.finish();self.assertTrue(result['ok']);self.assertEqual(self.d()['status'],'imported')
        self.assertEqual(db.q1('SELECT tag_title FROM track_files')['tag_title'],'The Song')

    def test_wrong_artist_or_version_or_duration_only_requests_review(self):
        for evidence,length in [({'title':'The Song','artist':'Someone Else'},180),
                                ({'title':'The Song (Live)','artist':'The Artist'},180),
                                (self.evidence,230),(self.evidence,None)]:
            self.finish(evidence,length)
            self.assertEqual(self.d()['status'],'blocked');self.assertFalse(db.q('SELECT * FROM track_files'))
            db.update('downloads',self.did,{'status':'downloading'})

    def test_manual_review_preference_and_cancellation_are_respected(self):
        config.get('download_plugins')['auto_import_confident']=False;self.finish()
        self.assertEqual(self.d()['status'],'blocked')
        config.get('download_plugins')['auto_import_confident']=True;db.update('downloads',self.did,{'status':'removed'})
        self.finish();self.assertEqual(self.d()['status'],'removed');self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_changed_recording_identity_is_not_imported(self):
        db.update('tracks',self.t,{'mbid':'different-recording'});self.finish()
        self.assertEqual(self.d()['status'],'blocked');self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_confidence_rejects_clean_remix_and_cover_versions(self):
        track=db.q1('SELECT * FROM tracks WHERE id=?',(self.t,));artist=db.q1('SELECT * FROM artists WHERE id=?',(self.a,));album=db.q1('SELECT * FROM albums WHERE id=?',(self.al,))
        for suffix in ('Clean','Remix','Cover','Instrumental'):
            ok,_=song_import.confidence(track,artist,album,{'title':'The Song ('+suffix+')','artist':'The Artist'},180)
            self.assertFalse(ok)

    def test_actual_duration_reader_ignores_broken_audio(self):
        self.assertIsNone(song_import.duration(str(self.file)))

    def test_conflicting_embedded_artist_is_not_overridden_by_source_metadata(self):
        with patch.object(song_import.tags,'read',return_value={'title':'The Song','artist':'Different Artist'}):
            self.finish()
        self.assertEqual(self.d()['status'],'blocked');self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_restart_during_automatic_import_uses_the_saved_file_mapping(self):
        preview=importer.track_review(self.al,str(self.folder));f=preview['files'][0]
        t=db.q1('SELECT * FROM tracks WHERE id=?',(self.t,))
        mapping=dict(path=f['path'],size=f['size'],mtime_ns=f['mtime_ns'],track_id=t['id'],track={k:t[k] for k in ('mbid','medium','number','title')})
        db.update('downloads',self.did,{'status':'importing','output_path':str(self.folder),'file_matches':db.json_dumps([mapping])})
        with patch.object(download_plugins,'call') as download,patch('audarr.search.notify.send'):
            result=download_plugins.download(self.did);download.assert_not_called()
        self.assertTrue(result['ok']);self.assertEqual(self.d()['status'],'imported')


if __name__=='__main__':unittest.main()
