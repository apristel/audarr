import importlib.util
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from audarr import config, db, download_plugins as providers, jobs, search
from audarr.__main__ import seed

spec=importlib.util.spec_from_file_location('youtube_plugin',Path(__file__).parents[1]/'plugins/youtube/audarr_youtube.py')
plugin=importlib.util.module_from_spec(spec);spec.loader.exec_module(plugin)


class DownloadPlugins(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='audarr-provider-');self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));self.addCleanup(self.close_db);seed()
        config.get('media').update(skip_free_space_check=True,set_permissions=False)
        self.artist=db.insert('artists',dict(mbid='artist',name='Artist',path=config.path('music','Artist')))
        self.album=db.insert('albums',dict(mbid='album',artist_id=self.artist,title='Album'))
        self.track=db.insert('tracks',dict(album_id=self.album,title='Song',number=1))
        self.url='https://www.youtube.com/watch?v=abcdefghijk'

    def close_db(self):db.conn().close();db._local.c=None

    def queue(self):
        with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'inspect',return_value=dict(url=self.url,title='Video title')):
            return providers.queue(self.url,self.track)

    def test_disabled_and_library_only_never_start_process(self):
        with patch.object(providers.subprocess,'Popen') as proc:
            for enabled,library in ((False,False),(True,True)):
                config.get('download_plugins')['youtube_enabled']=enabled
                config.get('host')['library_only']=library
                with self.assertRaises(ValueError):providers.inspect(self.url)
            proc.assert_not_called()

    def test_canonical_urls_and_host_restrictions(self):
        self.assertEqual(plugin.video_url('https://youtu.be/abcdefghijk?list=ignored'),self.url)
        self.assertEqual(plugin.video_url('https://music.youtube.com/watch?v=abcdefghijk'),self.url)
        for bad in ('http://youtube.com/watch?v=abcdefghijk','https://youtube.com.evil.test/watch?v=abcdefghijk',
                    'https://localhost/video','https://www.youtube.com/playlist?list=foo','file:///tmp/audio',
                    'https://user:pass@youtube.com/watch?v=abcdefghijk','https://youtube.com:444/watch?v=abcdefghijk'):
            with self.assertRaises(ValueError,msg=bad):plugin.video_url(bad)

    def test_queue_is_durable_and_duplicate_video_is_rejected(self):
        result=self.queue();d=db.q1('SELECT * FROM downloads WHERE id=?',(result['id'],))
        self.assertTrue(providers.owns(d));self.assertEqual(d['status'],'queued')
        self.assertEqual(db.jload(d['selected_tracks'])[0]['id'],self.track)
        self.assertEqual(db.q1('SELECT name FROM commands')['name'],'PluginDownload')
        with self.assertRaises(ValueError):self.queue()

    def test_download_stops_for_matching_and_normal_client_poll_ignores_it(self):
        did=self.queue()['id']
        def fake(payload,**kwargs):
            Path(payload['output_dir'],'audio.m4a').write_bytes(b'audio')
            return {'protocol':1,'files':['audio.m4a']}
        with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'call',side_effect=fake):
            providers.download(did)
        d=db.q1('SELECT * FROM downloads WHERE id=?',(did,))
        self.assertEqual(d['status'],'blocked');self.assertIn('review',d['status_message'])
        self.assertFalse(db.q('SELECT * FROM track_files'))
        with patch('audarr.search.clients.get') as client:
            search.check_downloads();search.queue();client.assert_not_called()
        with self.assertRaises(ValueError):search.retry_import(did,force=True)

    def test_output_path_escape_and_extra_files_are_rejected(self):
        for files in (['../outside.m4a'],['audio.m4a','extra.m4a']):
            db.x('DELETE FROM downloads');db.x('DELETE FROM commands');did=self.queue()['id']
            with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'call',return_value={'files':files}):
                with self.assertRaises(ValueError):providers.download(did)
            self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'blocked')
            self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_cancel_wins_over_late_completion(self):
        did=self.queue()['id']
        def fake(payload,**kwargs):
            Path(payload['output_dir'],'audio.m4a').write_bytes(b'audio')
            search.remove_from_queue(did,remove_from_client=False)
            return {'files':['audio.m4a']}
        with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'call',side_effect=fake):
            providers.download(did)
        self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'removed')

    def test_plugin_has_a_separate_worker_lane(self):
        queued=self.queue()
        self.assertIsNone(jobs._claim(False));self.assertIsNone(jobs._claim(True))
        self.assertEqual(jobs._claim('plugin')['id'],queued['command_id'])

    def test_library_only_switch_does_not_strand_an_already_queued_download(self):
        queued=self.queue();config.get('host')['library_only']=True
        with patch.object(providers.subprocess,'Popen') as process:
            jobs.run_queued();process.assert_not_called()
        self.assertEqual(db.q1('SELECT status FROM downloads')['status'],'blocked')
        self.assertIn('Library Only',db.q1('SELECT status_message FROM downloads')['status_message'])

    def test_live_and_oversized_content_are_rejected(self):
        for info in ({'is_live':True},{'live_status':'is_upcoming'},{'duration':7201},{'_type':'playlist'}):
            with self.assertRaises(ValueError):plugin._check(info)
        with self.assertRaises(ValueError):plugin._limit({'downloaded_bytes':513*1024*1024})

    def test_batch_queues_several_tracks_without_synchronous_video_checks(self):
        second=db.insert('tracks',dict(album_id=self.album,title='Two',number=2))
        with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'call') as subprocess_call:
            result=providers.queue_batch([{'track_id':self.track,'url':self.url},
                                          {'track_id':second,'url':'https://youtu.be/abcdefghijl'}])
            subprocess_call.assert_not_called()
        self.assertEqual(len(result['queued']),2);self.assertEqual(result['skipped'],[])
        self.assertEqual(len(db.q('SELECT * FROM commands')),2)
        self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_batch_duplicate_clicks_and_existing_library_audio_are_skipped(self):
        item={'track_id':self.track,'url':self.url}
        with patch.object(providers,'_command',return_value='provider'):
            first=providers.queue_batch([item,item]);second=providers.queue_batch([item])
        self.assertEqual(len(first['queued']),1);self.assertEqual(len(first['skipped']),1)
        self.assertEqual(len(second['queued']),0);self.assertEqual(len(second['skipped']),1)
        path=Path(self.tmp.name)/'owned.m4a';path.write_bytes(b'owned')
        fid=db.insert('track_files',dict(path=str(path),album_id=self.album,artist_id=self.artist))
        track=db.insert('tracks',dict(album_id=self.album,title='Owned',number=2,track_file_id=fid))
        with patch.object(providers,'_command',return_value='provider'):
            result=providers.queue_batch([{'track_id':track,'url':'https://youtu.be/abcdefghijm'}])
        self.assertEqual(result['skipped'][0]['reason'],'Already in library')

    def test_invalid_batch_member_does_not_enqueue_the_other_valid_members(self):
        with patch.object(providers,'_command',return_value='provider'):
            for invalid in ({'track_id':999,'url':self.url},{'track_id':self.track,'url':'https://evil.test/video'}):
                with self.assertRaises(ValueError):providers.queue_batch([{'track_id':self.track,'url':self.url},invalid])
        self.assertFalse(db.q('SELECT * FROM downloads'));self.assertFalse(db.q('SELECT * FROM commands'))

    def test_full_batch_rolls_back_if_queue_capacity_is_exceeded(self):
        second=db.insert('tracks',dict(album_id=self.album,title='Two',number=2))
        with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'MAX_PENDING',2):
            self.queue()
            third=db.insert('tracks',dict(album_id=self.album,title='Three',number=3))
            with self.assertRaises(ValueError):providers.queue_batch([
                {'track_id':second,'url':'https://youtu.be/abcdefghijl'},
                {'track_id':third,'url':'https://youtu.be/abcdefghijm'}])
        self.assertEqual(len(db.q('SELECT * FROM downloads')),1)
        self.assertEqual(len(db.q('SELECT * FROM commands')),1)

    def test_artist_source_search_suggests_close_recordings_but_not_live_or_wrong_duration(self):
        db.update('tracks',self.track,dict(duration=180))
        candidates=[dict(url=self.url,title='Artist - Song (Official Audio)',artist='Artist',duration=181),
                    dict(url='https://youtu.be/abcdefghijl',title='Artist - Song Live',artist='Artist',duration=400)]
        with patch.object(providers,'_command',return_value='provider'),patch.object(providers,'call',return_value={'candidates':candidates}) as call:
            result=providers.find_sources(self.track)
        self.assertTrue(result['candidates'][0]['suggested']);self.assertFalse(result['candidates'][1]['suggested'])
        self.assertEqual(call.call_args.args[0]['action'],'search')
        self.assertIn('Artist Song',call.call_args.args[0]['query'])

    def test_installer_verifies_release_checksum_and_keeps_manual_import_preference(self):
        payload=b'portable-package';checksum=hashlib.sha256(payload).hexdigest()
        config.get('download_plugins')['auto_import_confident']=False
        with patch.object(config,'WINDOWS',False),patch.object(providers.urllib.request,'urlopen',side_effect=[io.BytesIO((checksum+'  audarr-youtube.pyz\n').encode()),io.BytesIO(payload)]):
            result=providers.install()
        self.assertTrue(result['enabled']);self.assertFalse(result['auto_import_confident'])
        self.assertEqual(Path(result['command']).read_bytes(),payload)

    def test_installer_rejects_corrupt_package_without_enabling_it(self):
        checksum=hashlib.sha256(b'expected').hexdigest()
        with patch.object(config,'WINDOWS',False),patch.object(providers.urllib.request,'urlopen',side_effect=[io.BytesIO((checksum+'  audarr-youtube.pyz\n').encode()),io.BytesIO(b'wrong')]):
            with self.assertRaisesRegex(ValueError,'checksum'):providers.install()
        self.assertFalse(config.get('download_plugins')['youtube_enabled'])
        self.assertFalse(list(Path(self.tmp.name).rglob('*.part')))


if __name__=='__main__':unittest.main()
