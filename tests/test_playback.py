import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from audarr import api, config, db, metadata, playback
from audarr.__main__ import seed
from audarr.util import HttpError


class Playback(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-playback-')
        config.CONFIG_DIR = self.temp.name; config.load()
        config.get('host').update(bind='127.0.0.1',port=0)
        db.init(config.path('audarr.db'));seed()
        self.root = Path(self.temp.name)/'music';self.artist = self.root/'Artist';self.artist.mkdir(parents=True)
        rid = db.insert('root_folders',{'path':str(self.root)})
        aid = db.insert('artists',{'name':'Artist','mbid':'play-artist','path':str(self.artist),'root_folder_id':rid,'quality_profile_id':1,'metadata_profile_id':1})
        self.alid = db.insert('albums',{'artist_id':aid,'mbid':'play-album','title':'Album'})
        self.tracks=[];self.files=[];self.data=bytes(range(256))*4096
        for number in (2,1):
            p=self.artist/('song%d.flac'%number);p.write_bytes(self.data)
            fid=db.insert('track_files',{'album_id':self.alid,'artist_id':aid,'path':str(p),'size':len(self.data),'quality':'flac'})
            tid=db.insert('tracks',{'album_id':self.alid,'number':number,'medium':1,'title':'Song %d'%number,'track_file_id':fid})
            self.tracks.append(tid);self.files.append(fid)
        class TestHandler(api.Handler):
            def finish(self):
                try:super().finish()
                finally:
                    connection=getattr(db._local,'c',None)
                    if connection:connection.close();db._local.c=None
        from http.server import ThreadingHTTPServer
        self.server=ThreadingHTTPServer(('127.0.0.1',0),TestHandler);self.base='http://127.0.0.1:%d'%self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def tearDown(self):
        self.server.shutdown();self.server.server_close();db.conn().close();db._local.c=None
        self.temp.cleanup()

    def call(self,method='GET',headers=None,path=None):
        req=urllib.request.Request(self.base+(path or '/api/v1/playback/track/%d/stream'%self.tracks[0]),headers=headers or {},method=method)
        try:
            with urllib.request.urlopen(req,timeout=10) as r:return r.status,r.read(),dict(r.headers)
        except urllib.error.HTTPError as e:return e.code,e.read(),dict(e.headers)

    def test_stream_is_exact_and_seekable_without_loading_the_entire_file(self):
        status,body,headers=self.call()
        self.assertEqual((status,body),(200,self.data));self.assertEqual(headers['Content-Type'],'audio/flac')
        self.assertEqual(headers['Accept-Ranges'],'bytes');self.assertEqual(headers['Cache-Control'],'private, no-store')
        for value,expected in [('bytes=10-29',self.data[10:30]),('bytes=-25',self.data[-25:]),('bytes=1048570-',self.data[1048570:]),('bytes=1048570-9999999',self.data[1048570:])]:
            status,body,headers=self.call(headers={'Range':value})
            self.assertEqual(status,206);self.assertEqual(body,expected);self.assertEqual(int(headers['Content-Length']),len(expected))
        status,body,headers=self.call('HEAD',{'Range':'bytes=0-4'})
        self.assertEqual((status,body),(200,b''));self.assertEqual(int(headers['Content-Length']),len(self.data))

    def test_music_assistant_read_only_key_and_stream(self):
        from audarr import music_assistant as ma,mixtapes
        from urllib.parse import urlencode
        key=ma.create_key(); self.assertNotIn(key,json.dumps(config.public()))
        def request(command,**params):
            return self.call(path='/rest/'+command+'.view?'+urlencode({'apiKey':key,'f':'json',**params}))
        self.assertEqual(json.loads(request('ping')[1])['subsonic-response']['status'],'ok')
        data=json.loads(request('search3',query='',songCount=100)[1])['subsonic-response']['searchResult3']
        self.assertEqual(len(data['song']),2)
        saved=mixtapes.save({'name':'Test tape','track_ids':self.tracks,'filters':{}})
        result=json.loads(request('getPlaylist',id=saved['id'])[1])['subsonic-response']['playlist']
        self.assertEqual([r['id'] for r in result['entry']],['t'+str(i) for i in self.tracks])
        status,body,_=request('stream',id='t'+str(self.tracks[0]));self.assertEqual((status,body),(200,self.data))
        config.get('host').update(auth_method='forms',auth_required='enabled',username='owner',password_hash=config.hash_password('secret'))
        self.assertEqual(self.call(path='/api/v1/config?apikey='+key)[0],401)
        self.assertEqual(self.call('POST',path='/rest/ping.view?apiKey='+key)[0],200)
        self.assertEqual(json.loads(self.call('POST',path='/rest/ping.view?apiKey='+key)[1])['subsonic-response']['status'],'failed')
        self.assertEqual(json.loads(request('createPlaylist',name='Bad')[1])['subsonic-response']['status'],'failed')
        ma.revoke_key();self.assertEqual(json.loads(request('ping')[1])['subsonic-response']['status'],'failed')

    def test_bad_ranges_and_if_range_do_not_leak_or_corrupt_audio(self):
        for value in ('bytes=999999999-','bytes=-0','bytes=9-2','bytes=-','bytes=abc-def','bytes='+'9'*101+'-'):
            status,body,headers=self.call(headers={'Range':value});self.assertEqual(status,416,value)
            self.assertEqual(headers['Content-Range'],'bytes */%d'%len(self.data));self.assertEqual(body,b'')
        self.assertEqual(self.call(headers={'Range':'bytes=0-5','If-Range':'"old"'})[:2],(200,self.data))
        self.assertEqual(self.call(headers={'Range':'bytes=0-5,9-12'})[0],200)

    def test_stream_and_queue_require_the_existing_login_and_refuse_cross_site_audio(self):
        config.get('host').update(auth_method='forms',auth_required='enabled',username='user',password_hash=config.hash_password('secret'))
        self.assertEqual(self.call()[0],401)
        self.assertEqual(self.call(path='/api/v1/playback/album/%d'%self.alid)[0],401)
        for method,path in [('GET','/extension-hooks/lyrics/%d'%self.tracks[0]),('POST','/extension-hooks/lyrics/%d/save'%self.tracks[0]),
                            ('POST','/extension-hooks/identify'),('POST','/extensions/lyrics/install'),('PUT','/extensions/lyrics'),('POST','/extensions/refresh'),
                            ('GET','/time-machine'),('PUT','/time-machine/settings'),('POST','/time-machine/abc/undo'),
                            ('GET','/album/%d/sleeve'%self.alid),('POST','/album/%d/sleeve'%self.alid),('DELETE','/album/%d/sleeve/abc'%self.alid),
                            ('GET','/discover/mixtapes'),('POST','/discover/mixtapes/generate'),('POST','/playback/mixtape')]:
            self.assertEqual(self.call(method,path='/api/v1'+path)[0],401)
        config.get('host')['password_hash']=''
        self.assertEqual(self.call(headers={'Sec-Fetch-Site':'cross-site'})[0],403)

    def test_queue_is_ordered_skips_missing_files_and_never_exposes_disk_paths(self):
        status,body,_=self.call(path='/api/v1/playback/album/%d'%self.alid);self.assertEqual(status,200)
        data=json.loads(body);self.assertEqual([t['number'] for t in data['tracks']],[1,2])
        self.assertNotIn(self.temp.name,body.decode());self.assertNotIn('path',body.decode())
        os.remove(db.q1('SELECT path FROM track_files WHERE id=?',(self.files[0],))['path'])
        self.assertEqual(self.call()[0],404)
        self.assertEqual(len(playback.album_queue(self.alid)['tracks']),1)

    def test_non_audio_and_paths_outside_the_artist_or_root_are_refused(self):
        for path in (Path(self.temp.name)/'private.flac',self.artist/'config.json',self.root/'other.flac'):
            path.write_bytes(b'private')
            db.update('track_files',self.files[0],{'path':str(path)})
            self.assertEqual(self.call()[0],404)

    def test_symlink_cannot_escape_the_music_folder(self):
        target=Path(self.temp.name)/'secret.flac';target.write_bytes(b'private')
        link=self.artist/'escape.flac'
        try:link.symlink_to(target)
        except OSError:self.skipTest('Windows host does not allow symlink creation')
        db.update('track_files',self.files[0],{'path':str(link)})
        self.assertEqual(self.call()[0],404)

    def test_search_timeout_budget_and_error_identify_public_search_despite_local_lookups(self):
        metadata._cache.clear()
        config.get('metadata').update(musicbrainz_url='http://mirror/ws/2',musicbrainz_search_url='https://musicbrainz.org/ws/2')
        limiter=mock.Mock()
        with mock.patch.object(metadata,'_limiter',return_value=limiter),mock.patch.object(metadata.time,'sleep'),mock.patch.object(metadata,'http',side_effect=HttpError('upstream HTML',502)) as call:
            with self.assertRaisesRegex(HttpError,'Public MusicBrainz artist search.*local mirror'):metadata.search_artist('unique-test-query')
        self.assertEqual(call.call_count,3)
        self.assertTrue(all(c.kwargs['timeout']==12 for c in call.call_args_list))


if __name__=='__main__':unittest.main()
