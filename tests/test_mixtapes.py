import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest import mock

from audarr import config,db,mixtapes as mix
from audarr.__main__ import seed


class Mixtapes(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));seed();self.addCleanup(self.close)
        self.root=Path(self.tmp.name)/'music';self.root.mkdir();self.rid=db.insert('root_folders',{'path':str(self.root)});self.ids=[];self.artists=[]
        for n in range(3):
            folder=self.root/('Artist '+str(n));folder.mkdir();aid=db.insert('artists',{'name':'Artist '+str(n),'mbid':str(uuid.uuid4()),'path':str(folder),'root_folder_id':self.rid,'monitored':0});self.artists.append(aid)
            alid=db.insert('albums',{'artist_id':aid,'title':'Album '+str(n),'mbid':str(uuid.uuid4()),'release_date':str(1985+n*10),'monitored':0})
            for number in range(1,7):self.ids.append(self.add_track(aid,alid,folder,'Song '+str(number),number))
    def close(self):db.conn().close();db._local.c=None
    def add_track(self,aid,alid,folder,title,number,duration=120):
        path=folder/(str(uuid.uuid4())+'.flac');path.write_bytes(b'audio')
        fid=db.insert('track_files',{'artist_id':aid,'album_id':alid,'path':str(path),'size':5,'quality':'flac'})
        return db.insert('tracks',{'album_id':alid,'title':title,'medium':1,'number':number,'duration':duration,'mbid':str(uuid.uuid4()),'track_file_id':fid})
    def generated(self,**filters):return mix.generate({'filters':{'minutes':15,**filters}})
    def test_manual_browser_filters_and_reports_unavailable_and_unknown_lengths(self):
        db.update('tracks',self.ids[0],{'duration':0})
        file=db.q1('SELECT path FROM track_files WHERE id=(SELECT track_file_id FROM tracks WHERE id=?)',(self.ids[1],))
        Path(file['path']).unlink()
        page=mix.browse({'artist_id':str(self.artists[0]),'query':'Album 0'})
        self.assertEqual(page['total'],6)
        self.assertEqual(page['tracks'][0]['duration'],0)
        self.assertTrue(page['tracks'][0]['available']);self.assertFalse(page['tracks'][1]['available'])
        self.assertNotIn('path',page['tracks'][0])
        self.assertEqual(mix.browse({'album_id':page['tracks'][0]['album_id'],'offset':5})['tracks'][0]['id'],self.ids[5])
        self.assertEqual(mix.browse({'query':'no such song'})['total'],0)
    def test_genre_scan_reads_tags_and_filters_without_modifying_music(self):
        from audarr import mixtape_genres as genres
        genres._cache.clear();genres._state.update(running=False,done=0,total=0,error=None,indexed=False)
        first=db.q1('SELECT f.path FROM track_files f JOIN tracks t ON t.track_file_id=f.id WHERE t.id=?',(self.ids[0],))['path']
        def read_tags(path,easy=False):return {'genre':['Rock;Blues']} if path==first else {'genre':['Jazz']}
        before=Path(first).read_bytes()
        with mock.patch('mutagen.File',side_effect=read_tags):genres._run()
        self.assertEqual(Path(first).read_bytes(),before)
        self.assertIn('Rock',[x['name'] for x in genres.status()['genres']])
        self.assertEqual([x['id'] for x in mix.browse({'genre':'rock'})['tracks']],[self.ids[0]])
        self.assertEqual(len(mix.browse({'genre':'Jazz'})['tracks']),17)
        suggested=self.generated(genre='Jazz');self.assertTrue(suggested['tracks']);self.assertTrue(all(x['id']!=self.ids[0] for x in suggested['tracks']))
        self.assertEqual(suggested['filters']['genre'],'Jazz')
        swapped=mix.swap({'filters':suggested['filters'],'track_ids':[x['id'] for x in suggested['tracks']],'index':0});self.assertTrue(all(x['id']!=self.ids[0] for x in swapped['tracks']))
        genres._state['running']=True
        with self.assertRaisesRegex(ValueError,'scan'):self.generated(genre='Jazz')
        genres._state['running']=False
        genres._cache.clear();genres._state.update(running=False,done=0,total=0,error=None,indexed=False)
    def test_manual_selection_keeps_exact_order_and_can_exceed_length_guide(self):
        ids=list(reversed(self.ids))
        result=mix.selection({'track_ids':ids,'filters':{'minutes':5}})
        self.assertEqual([t['id'] for t in result['tracks']],ids)
        self.assertGreater(result['duration'],result['target_seconds'])
        self.assertFalse(db.q('SELECT * FROM downloads'));self.assertFalse(mix.saved_list())
        with self.assertRaises(ValueError):mix.selection({'track_ids':[ids[0],ids[0]]})
        file=db.q1('SELECT path FROM track_files WHERE id=(SELECT track_file_id FROM tracks WHERE id=?)',(ids[0],))
        Path(file['path']).unlink()
        with self.assertRaisesRegex(ValueError,'no longer available'):mix.selection({'track_ids':ids})
    def saved(self):
        m=self.generated();return mix.save({'name':'Road mix','track_ids':[t['id'] for t in m['tracks']],'filters':m['filters']})
    def test_generation_fits_target_varies_artists_and_never_queues_or_monitors(self):
        m=self.generated();self.assertTrue(m['tracks']);self.assertLessEqual(m['duration'],900);self.assertEqual(m['artist_count'],3)
        self.assertEqual(len({t['id'] for t in m['tracks']}),len(m['tracks']));self.assertNotIn('path',m['tracks'][0])
        self.assertFalse(db.q('SELECT * FROM downloads'));self.assertFalse(db.q('SELECT * FROM commands'));self.assertFalse(db.q('SELECT id FROM artists WHERE monitored=1'))
    def test_filters_use_library_artist_release_decade_and_literal_search(self):
        m=self.generated(artist_id=self.artists[1],decade=1990,query='Album 1')
        self.assertTrue(all(t['artist_id']==self.artists[1] and t['release_date']=='1995' for t in m['tracks']))
        with self.assertRaisesRegex(ValueError,'No available'):self.generated(query='not in the library')
    def test_missing_and_outside_root_files_never_enter_a_mix(self):
        rows=db.q('SELECT path FROM track_files ORDER BY id');Path(rows[0]['path']).unlink()
        outside=Path(self.tmp.name)/'private.flac';outside.write_bytes(b'private');db.x('UPDATE track_files SET path=? WHERE id=2',(str(outside),))
        self.assertTrue(all(t['id'] not in self.ids[:2] for t in self.generated(artist_id=self.artists[0])['tracks']))
    def test_duplicate_titles_are_selected_only_once_and_offline_versions_do_not_hide_available_ones(self):
        t=db.q1('SELECT * FROM tracks WHERE id=?',(self.ids[0],));album=db.q1('SELECT * FROM albums WHERE id=?',(t['album_id'],))
        duplicate=self.add_track(self.artists[0],t['album_id'],self.root/'Artist 0',t['title'],9)
        original=db.q1('SELECT f.path FROM track_files f JOIN tracks t ON t.track_file_id=f.id WHERE t.id=?',(t['id'],));Path(original['path']).unlink()
        m=self.generated(artist_id=self.artists[0]);self.assertIn(duplicate,[x['id'] for x in m['tracks']]);self.assertEqual(len({x['title'] for x in m['tracks']}),len(m['tracks']))
    def test_swap_preserves_order_except_one_song_and_stays_inside_budget(self):
        original=self.generated();ids=[t['id'] for t in original['tracks']];changed=mix.swap({'filters':original['filters'],'track_ids':ids,'index':1})
        self.assertEqual([t['id'] for i,t in enumerate(changed['tracks']) if i!=1],[t for i,t in enumerate(ids) if i!=1]);self.assertNotIn(changed['tracks'][1]['id'],ids);self.assertLessEqual(changed['duration'],900)
    def test_saved_mixes_keep_order_and_detect_stale_edits(self):
        saved=self.saved();loaded=mix.load(saved['id']);self.assertEqual([t['id'] for t in saved['tracks']],[t['id'] for t in loaded['tracks']])
        body={'id':saved['id'],'revision':saved['revision'],'name':'Renamed mix','track_ids':[t['id'] for t in reversed(saved['tracks'])],'filters':saved['filters']}
        newer=mix.save(body)
        with self.assertRaisesRegex(ValueError,'another window'):mix.save(body)
        self.assertEqual(mix.load(saved['id'])['name'],'Renamed mix');mix.remove(saved['id'],newer['revision']);self.assertEqual(mix.saved_list(),[])
    def test_saved_track_ids_cannot_silently_become_another_song(self):
        saved=self.saved();track=saved['tracks'][0];db.update('tracks',track['id'],{'title':'Different song','mbid':str(uuid.uuid4())})
        loaded=mix.load(saved['id']);self.assertEqual(loaded['missing_count'],1);self.assertNotIn(track['id'],[t['id'] for t in loaded['tracks']])
    def test_relative_export_contains_file_paths_without_credentials_or_audio(self):
        saved=self.saved();data=mix.export({'track_ids':[t['id'] for t in saved['tracks']],'name':'Road mix'})
        self.assertTrue(data['content'].startswith('#EXTM3U\n'));self.assertIn('./Artist ',data['content']);self.assertNotIn(self.tmp.name,data['content']);self.assertNotIn('api_key',data['content']);self.assertEqual(data['filename'],'Road mix.m3u8')
    def test_bad_ids_filters_and_missing_saved_files_are_rejected_or_reported(self):
        for f in ({'minutes':0},{'minutes':True},{'decade':1991},{'artist_id':'no'},{'variety':'yes'}):
            with self.assertRaises(ValueError):self.generated(**f)
        with self.assertRaises(ValueError):mix.resolve([self.ids[0],self.ids[0]])
        saved=self.saved();track=saved['tracks'][0];file=db.q1('SELECT f.path FROM track_files f JOIN tracks t ON t.track_file_id=f.id WHERE t.id=?',(track['id'],));Path(file['path']).unlink()
        self.assertEqual(mix.load(saved['id'])['missing_count'],1)

    def test_saved_recordings_survive_track_row_recreation_when_identity_is_unique(self):
        saved=self.saved();old=db.q1('SELECT * FROM tracks WHERE id=?',(saved['tracks'][0]['id'],));new_id=old['id']+500
        db.x('DELETE FROM tracks WHERE id=?',(old['id'],));db.insert('tracks',old|{'id':new_id})
        loaded=mix.load(saved['id']);self.assertEqual(loaded['missing_count'],0);self.assertEqual(loaded['tracks'][0]['id'],new_id)

    def test_a_mix_with_multiple_roots_requires_server_paths_for_export(self):
        root2=Path(self.tmp.name)/'other music';root2.mkdir();artist=root2/'Artist 2';artist.mkdir();rid=db.insert('root_folders',{'path':str(root2)})
        db.update('artists',self.artists[2],{'root_folder_id':rid,'path':str(artist)})
        alid=db.q1('SELECT id FROM albums WHERE artist_id=?',(self.artists[2],))['id'];tid=self.add_track(self.artists[2],alid,artist,'Other root song',9)
        body={'track_ids':[self.ids[0],tid]}
        with self.assertRaisesRegex(ValueError,'multiple music roots'):mix.export(body)
        self.assertIn(str(root2),mix.export(body|{'mode':'server'})['content'])


if __name__=='__main__':unittest.main()
