import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request

from mutagen.id3 import ID3, TALB, TIT2, TPE1, TPE2, TRCK, TDRC, TXXX
from audarr import api, config, db, jobs, library, library_import as li, metadata, tags
from audarr.__main__ import seed

RID='11111111-1111-4111-8111-111111111111'
GID='22222222-2222-4222-8222-222222222222'
TITLE="Now That's What I Call Christmas!"


def write_song(path,title,artist,number,album=TITLE,release_id=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    tag=ID3();tag.add(TIT2(encoding=3,text=title));tag.add(TPE1(encoding=3,text=artist))
    tag.add(TPE2(encoding=3,text='Various Artists'));tag.add(TALB(encoding=3,text=album))
    tag.add(TRCK(encoding=3,text=str(number)));tag.add(TDRC(encoding=3,text='2001'))
    if release_id:tag.add(TXXX(encoding=3,desc='MusicBrainz Album Id',text=release_id))
    tag.save(path)


class LibraryImport(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));seed()
        self.addCleanup(self.close)
        self.root=Path(self.tmp.name)/'music';self.root.mkdir()
        self.rf=db.insert('root_folders',{'path':str(self.root)})
        self.qp=db.q1('SELECT id FROM quality_profiles')['id'];self.mp=db.q1('SELECT id FROM metadata_profiles')['id']
        self.folder=self.root/('2001 - '+TITLE);self.folder.mkdir()
        write_song(self.folder/'01 - First Song.mp3','First Song','Singer One',1)
        write_song(self.folder/'02 - Second Song.mp3','Second Song','Singer Two',2)
        self.release={'id':RID,'title':TITLE,'date':'2001-10-23','country':'US',
          'artist-credit':[{'name':'Various Artists','artist':{'id':li.VA,'name':'Various Artists'}}],
          'release-group':{'id':GID,'title':TITLE,'primary-type':'Album','secondary-types':['Compilation']},
          'media':[{'format':'CD','track-count':2}]}
        self.tracklist=[{'mbid':'r'+str(i),'medium':1,'number':i,'title':title,'duration':180} for i,title in enumerate(('First Song','Second Song'),1)]
        self.calls=[]
        self.patcher=patch.object(metadata,'_mb',side_effect=self.mb);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.tp=patch.object(metadata,'tracklist',side_effect=lambda rid:copy.deepcopy(self.tracklist));self.tp.start();self.addCleanup(self.tp.stop)
        self.ap=patch.object(metadata,'artist',return_value={'name':'Various Artists','sort_name':'Various Artists','aliases':[],'urls':[]});self.ap.start();self.addCleanup(self.ap.stop)

    def close(self):db.conn().close();db._local.c=None
    def mb(self,path,params,search=False):
        self.calls.append((path,params,search))
        if path=='release':return {'releases':[copy.deepcopy(self.release)]}
        if path=='release/'+RID:return copy.deepcopy(self.release)
        if path=='release-group/'+GID:return dict(self.release['release-group'],**{'artist-credit':self.release['artist-credit']})
        raise AssertionError(path)
    def plan(self):
        return li.plan_album({'path':str(self.folder),'release_mbid':RID,'fingerprint':li.facts(str(self.folder))['fingerprint'],
                              'quality_profile_id':self.qp,'metadata_profile_id':self.mp})

    def test_flat_compilation_uses_release_search_and_album_evidence(self):
        result=li.match(str(self.folder))
        self.assertEqual(result['match_kind'],'album');self.assertEqual(result['file_count'],2)
        self.assertEqual(result['album_artist'],'Various Artists');self.assertEqual(result['year'],2001)
        c=result['candidates'][0];self.assertEqual(c['artist_mbid'],li.VA)
        self.assertIn('Track count matches',c['reasons']);self.assertIn('Year matches',c['reasons'])
        self.assertNotIn('score',c);self.assertEqual(self.calls[0][0],'release')

    def test_direct_musicbrainz_links_override_the_auto_kind(self):
        result=li.match(str(self.folder),'https://musicbrainz.org/release/'+RID,kind='artist')
        self.assertEqual(result['match_kind'],'album');self.assertEqual(result['candidates'][0]['release_mbid'],RID)
        with patch.object(metadata,'search_artist',return_value=[{'name':'Actual Artist','mbid':GID,'score':100}]) as artist:
            result=li.match(str(self.folder),'https://musicbrainz.org/artist/'+GID,kind='album')
            artist.assert_called_once_with('mbid:'+GID,limit=8)
        self.assertEqual(result['match_kind'],'artist');self.assertFalse(result['candidates'][0]['exact_name'])
        with self.assertRaises(ValueError):li.match(str(self.folder),'https://example.com/release/'+RID)

    def test_tagged_release_id_is_used_before_fuzzy_search(self):
        for p in self.folder.glob('*.mp3'):
            tag=ID3(p);tag.add(TXXX(encoding=3,desc='MusicBrainz Album Id',text=RID));tag.save(p)
        self.assertEqual(tags.read(str(next(self.folder.glob('*.mp3'))))['release_mbid'],RID)
        result=li.match(str(self.folder));self.assertEqual(self.calls[0][0],'release/'+RID)
        self.assertIn('MusicBrainz release ID matches tags',result['candidates'][0]['reasons'])

    def test_album_with_disc_subfolders_and_mixed_root_are_distinguished(self):
        disc=self.folder/'CD1';disc.mkdir()
        for p in self.folder.glob('*.mp3'):p.rename(disc/p.name)
        self.assertEqual(li.facts(str(self.folder))['kind'],'album')
        other=self.folder/'Another album';other.mkdir()
        result=li.match(str(self.folder));self.assertEqual(result['kind'],'mixed')
        self.assertEqual(result['candidates'],[]);self.assertEqual(self.calls,[])

    def test_normal_artist_folder_still_uses_artist_search(self):
        artist=self.root/'Other Band';(artist/'Album One').mkdir(parents=True)
        with patch.object(metadata,'search_artist',return_value=[{'mbid':GID,'name':'Other Band','score':100}]) as search:
            result=li.match(str(artist));search.assert_called_once_with('Other Band',limit=8)
        self.assertEqual(result['match_kind'],'artist');self.assertTrue(result['candidates'][0]['exact_name'])

    def test_review_is_read_only_and_shows_tracklist_mismatches(self):
        preview=li.review(str(self.folder),RID);self.assertEqual(preview['matched_titles'],2);self.assertFalse(preview['warning'])
        self.tracklist[0]['title']='Entirely Different Recording'
        self.assertTrue(li.review(str(self.folder),RID)['warning']);self.assertFalse(db.q('SELECT * FROM albums'))

    def test_adoption_keeps_files_artist_tags_and_only_the_selected_album(self):
        before={str(p):p.read_bytes() for p in self.folder.glob('*.mp3')}
        result=li.adopt_album(self.plan());album=db.q1('SELECT * FROM albums');artist=db.q1('SELECT * FROM artists')
        self.assertEqual(album['source_path'],str(self.folder));self.assertEqual(album['release_mbid'],RID)
        self.assertEqual(album['monitored'],0);self.assertEqual(album['pinned'],1);self.assertEqual(artist['monitor_new'],'none')
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM tracks WHERE track_file_id IS NOT NULL')['n'],2)
        self.assertEqual({str(p):p.read_bytes() for p in self.folder.glob('*.mp3')},before)
        self.assertEqual(tags.read(str(self.folder/'01 - First Song.mp3'))['artist'],'Singer One')
        self.assertFalse(db.q('SELECT * FROM commands'));self.assertFalse(db.q('SELECT * FROM downloads'))
        self.assertFalse(os.path.isdir(artist['path']))
        library.scan_artist(artist['id']);self.assertEqual(len(db.q('SELECT * FROM track_files')),2)
        jobs.find_unmapped();self.assertNotIn(str(self.folder),[x['path'] for x in db.q('SELECT path FROM unmapped_folders')])
        self.assertEqual(library.album_target_folder(artist,album),str(self.folder))
        self.assertTrue(li.adopt_album(self.plan())['already_imported'])

    def test_various_artists_refresh_does_not_browse_the_entire_catalogue(self):
        li.adopt_album(self.plan());aid=db.q1('SELECT id FROM artists')['id']
        with patch.object(metadata,'discography') as browse,patch.object(metadata,'deezer_artist_image',return_value=None),patch.object(metadata,'wikipedia_overview',return_value=None):
            library.refresh_artist(aid);browse.assert_not_called()
        self.assertEqual(len(db.q('SELECT * FROM albums')),1);self.assertEqual(len(db.q('SELECT * FROM track_files')),2)

    def test_changed_files_invalid_profiles_and_outside_paths_are_blocked(self):
        plan=self.plan();(self.folder/'03 - Added.mp3').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'folder changed'):li.adopt_album(plan)
        self.assertFalse(db.q('SELECT * FROM artists'));self.assertFalse(db.q('SELECT * FROM albums'))
        with self.assertRaises(ValueError):li.match(str(Path(self.tmp.name)))
        with self.assertRaises(ValueError):li.plan_album({'path':str(self.folder),'release_mbid':RID,'fingerprint':li.facts(str(self.folder))['fingerprint'],'quality_profile_id':9999,'metadata_profile_id':self.mp})

    def test_command_payload_cannot_replace_the_reviewed_metadata(self):
        plan=self.plan();plan['album']['artist_mbid']=GID
        with self.assertRaisesRegex(ValueError,'plan changed'):li.adopt_album(plan)
        self.assertFalse(db.q('SELECT * FROM artists'))

    def test_existing_artist_can_adopt_an_album_from_another_library_root(self):
        elsewhere=Path(self.tmp.name)/'other-root';elsewhere.mkdir()
        rf=db.insert('root_folders',{'path':str(elsewhere)})
        artist=db.insert('artists',{'mbid':li.VA,'name':'Various Artists','path':str(elsewhere/'Various Artists'),
                         'root_folder_id':rf,'quality_profile_id':self.qp,'metadata_profile_id':self.mp})
        li.adopt_album(self.plan());library.scan_artist(artist)
        self.assertEqual(len(db.q('SELECT * FROM track_files')),2)

    def test_http_review_and_queued_album_import_and_artist_guard(self):
        class Handler(api.Handler):
            def finish(self):
                try: super().finish()
                finally:
                    c=getattr(db._local,'c',None)
                    if c is not None:c.close();db._local.c=None
        server=api.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(lambda:(server.shutdown(),server.server_close(),thread.join()))
        def call(path,body=None):
            req=urllib.request.Request('http://127.0.0.1:'+str(server.server_port)+'/api/v1'+path,
              data=json.dumps(body).encode() if body is not None else None,headers={'X-Api-Key':config.get('host')['api_key'],'Content-Type':'application/json'})
            with urllib.request.urlopen(req) as r:return json.load(r)
        import urllib.parse
        review=call('/libraryimport/album?'+urllib.parse.urlencode({'path':str(self.folder),'release_mbid':RID}))
        out=call('/libraryimport/album',{'path':str(self.folder),'release_mbid':RID,'fingerprint':review['fingerprint'],'quality_profile_id':self.qp,'metadata_profile_id':self.mp})
        self.assertEqual(db.q1('SELECT name FROM commands WHERE id=?',(out['command_id'],))['name'],'ImportLibraryAlbum')
        with self.assertRaises(urllib.error.HTTPError) as caught:
            call('/libraryimport',{'path':str(self.folder),'mbid':li.VA,'quality_profile_id':self.qp,'metadata_profile_id':self.mp})
        self.assertEqual(caught.exception.code,400)
        jobs.run_queued();self.assertEqual(db.q1('SELECT status FROM commands')['status'],'completed')
        self.assertEqual(len(db.q('SELECT * FROM albums')),1)


if __name__=='__main__':unittest.main()
