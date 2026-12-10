import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from audarr import config, db, extension_hooks as hooks, extensions, playback
from audarr.__main__ import seed


class ExtensionHooks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));seed();self.addCleanup(self.close)
        self.root=Path(self.tmp.name)/'music';self.artist=self.root/'Artist';self.artist.mkdir(parents=True)
        rid=db.insert('root_folders',{'path':str(self.root)})
        aid=db.insert('artists',{'name':'Artist','mbid':'artist','path':str(self.artist),'root_folder_id':rid,'quality_profile_id':1,'metadata_profile_id':1})
        self.album=db.insert('albums',{'artist_id':aid,'mbid':'album','title':'Album'})
        self.audio=self.artist/'song.flac';self.audio.write_bytes(b'audio')
        self.file=db.insert('track_files',{'artist_id':aid,'album_id':self.album,'path':str(self.audio),'size':5,'quality':'flac'})
        self.tid=db.insert('tracks',{'album_id':self.album,'title':'Song','medium':1,'number':1,'duration':120,'track_file_id':self.file})
    def close(self):db.conn().close();db._local.c=None
    def provider(self):return mock.patch.object(extensions,'available',return_value={'id':'lyrics','title':'Lyrics'})
    def result(self):return {'protocol':1,'found':True,'text':'[00:01.20]first\n[00:03.00]second','synced':True,'source':'Test','provider_id':'lyrics'}
    def test_lrc_multiple_timestamps_fraction_offset_and_metadata(self):
        lines=hooks.lrc_lines('[ar:Artist]\n[offset:-100]\n[00:01.20][01:02.003]Words\n[00:03]Next')
        self.assertEqual([round(x['time'],3) for x in lines],[1.1,2.9,61.903]);self.assertEqual([x['text'] for x in lines],['Words','Next','Words'])
    def test_local_sidecar_needs_no_plugin_and_never_calls_network(self):
        self.audio.with_suffix('.lrc').write_text('[00:01]Local words')
        with mock.patch.object(extensions,'call') as call:
            result=hooks.lyrics(self.tid);self.assertTrue(result['local']);self.assertEqual(result['lines'][0]['time'],1);call.assert_not_called()
    def test_lookup_is_cached_and_explicit_save_is_exclusive(self):
        with self.provider(),mock.patch.object(extensions,'call',return_value=self.result()) as call:
            result=hooks.lyrics(self.tid);self.assertEqual(len(result['lines']),2)
            self.assertFalse(self.audio.with_suffix('.lrc').exists())
            self.assertEqual(hooks.lyrics(self.tid)['receipt'],result['receipt']);self.assertEqual(call.call_count,1)
            hooks.save_lyrics(self.tid,result['receipt'])
            self.assertEqual(self.audio.with_suffix('.lrc').read_text(),self.result()['text'])
            with self.assertRaisesRegex(ValueError,'already exists'):hooks.save_lyrics(self.tid,result['receipt'])
    def test_changed_file_invalidates_save_and_inflight_lookup(self):
        with self.provider(),mock.patch.object(extensions,'call',return_value=self.result()):result=hooks.lyrics(self.tid)
        self.audio.write_bytes(b'new song')
        with self.assertRaisesRegex(ValueError,'changed'):hooks.save_lyrics(self.tid,result['receipt'])
        def change(*args):self.audio.write_bytes(b'another new song');return self.result()
        with self.provider(),mock.patch.object(extensions,'call',side_effect=change):
            with self.assertRaisesRegex(ValueError,'changed'):hooks.lyrics(self.tid,True)
    def test_disabled_provider_does_not_trigger_external_lookup(self):
        with mock.patch.object(extensions,'available',return_value=None),mock.patch.object(extensions,'call') as call:
            self.assertTrue(hooks.lyrics(self.tid)['needs_plugin']);call.assert_not_called()
    def test_no_match_is_cached_and_manual_refresh_retries(self):
        with self.provider(),mock.patch.object(extensions,'call',return_value={'found':False,'text':'','provider_id':'lyrics'}) as call:
            hooks.lyrics(self.tid);hooks.lyrics(self.tid);self.assertEqual(call.call_count,1)
            hooks.lyrics(self.tid,True);self.assertEqual(call.call_count,2)
    def test_adopted_album_plays_only_inside_explicit_managed_source(self):
        folder=self.root/'Existing collection';folder.mkdir();audio=folder/'song.flac';audio.write_bytes(b'music')
        db.update('track_files',self.file,{'path':str(audio)})
        with self.assertRaises(FileNotFoundError):playback.track_file(self.tid)
        db.update('albums',self.album,{'source_path':str(folder)});self.assertEqual(playback.track_file(self.tid)[1],str(audio.resolve()))
        db.update('albums',self.album,{'source_path':str(self.root)})
        with self.assertRaises(FileNotFoundError):playback.track_file(self.tid)
        outside=Path(self.tmp.name)/'outside';outside.mkdir();audio=outside/'song.flac';audio.write_bytes(b'music')
        db.update('track_files',self.file,{'path':str(audio)});db.update('albums',self.album,{'source_path':str(outside)})
        with self.assertRaises(FileNotFoundError):playback.track_file(self.tid)
    def preview(self):
        stat=self.audio.stat()
        return {'files':[{'path':str(self.audio),'size':stat.st_size,'mtime_ns':str(stat.st_mtime_ns),'duration':120}],
                'tracks':[{'id':self.tid,'title':'Song'}],'executables':[]}
    def test_fingerprint_suggests_only_an_eligible_track_and_never_imports(self):
        preview=self.preview();identity={'found':True,'artist':'Artist','title':'Song','provider_id':'fingerprint'}
        with mock.patch.object(hooks.importer,'track_review',return_value=preview) as review,mock.patch.object(hooks.recognition,'tools',return_value=('/ffmpeg','/songrec')),mock.patch.object(extensions,'call',return_value=identity) as call:
            result=hooks.identify(self.album,str(self.artist),preview['files'][0],selection=[{'id':5}])
            self.assertEqual(result['suggested_track_id'],self.tid);self.assertEqual(self.audio.read_bytes(),b'audio')
            self.assertEqual(review.call_args.args[2],[{'id':5}]);self.assertEqual(call.call_args.args[1]['path'],str(self.audio.resolve()))
            preview['tracks']=[];self.assertIsNone(hooks.identify(self.album,str(self.artist),preview['files'][0])['suggested_track_id'])
    def test_stale_fingerprint_input_never_reaches_provider(self):
        preview=self.preview();stale=preview['files'][0]|{'size':999}
        with mock.patch.object(hooks.importer,'track_review',return_value=preview),mock.patch.object(extensions,'call') as call:
            with self.assertRaisesRegex(ValueError,'changed'):hooks.identify(self.album,str(self.artist),stale)
            call.assert_not_called()
    def test_sidecar_symlink_is_not_read_or_overwritten(self):
        target=Path(self.tmp.name)/'private';target.write_text('private')
        try:self.audio.with_suffix('.lrc').symlink_to(target)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.provider(),mock.patch.object(extensions,'call',return_value=self.result()):result=hooks.lyrics(self.tid)
        self.assertNotEqual(result['text'],'private')
        with self.assertRaisesRegex(ValueError,'already exists'):hooks.save_lyrics(self.tid,result['receipt'])
        self.assertEqual(target.read_text(),'private')


if __name__=='__main__':unittest.main()
