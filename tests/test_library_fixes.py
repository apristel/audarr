import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audarr import api, clients, config, cue, db, importer, library, library_import, metadata
from audarr.__main__ import seed


class Cleanup(unittest.TestCase):
    def test_history_after_empty_queue(self):
        with patch.object(clients,'http',side_effect=[{'status':False,'nzo_ids':[]},{'status':True}]) as mock:
            clients.SABnzbd({}).remove('finished',False)
            self.assertIn('mode=history',mock.call_args.args[0])
            self.assertIn('del_files=0',mock.call_args.args[0])

    def test_real_errors_propagate(self):
        with patch.object(clients,'http',return_value={'status':False,'error':'denied','nzo_ids':[]}):
            with self.assertRaisesRegex(clients.HttpError,'denied'):
                clients.SABnzbd({}).remove('x')


class LibraryFixes(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config.CONFIG_DIR=tmp.name
        config.load()
        config.get('media').update(import_mode='copy',set_permissions=False,skip_free_space_check=True)
        db.init(config.path('audarr.db'))
        self.addCleanup(self.close)
        seed()
        self.root=db.insert('root_folders',{'path':config.path('music')})
        self.src=Path(tmp.name)/'input'
        self.src.mkdir()

    def close(self):
        db.conn().close()
        db._local.c=None

    def add(self):
        group='aa212233-4455-6677-8899-aabbccddeeff'
        rid='bb212233-4455-6677-8899-aabbccddeeff'
        release={'rg_mbid':group,'release_mbid':rid,'title':'Album','artist_credit':'Various Artists',
                 'album_type':'Album','secondary_types':['Compilation'],'date':'2024'}
        tracks=[dict(number=i,medium=1,mbid=str(i),duration=1,title='Song '+str(i)) for i in range(1,4)]
        body=dict(collection='My mixes',reference='https://musicbrainz.org/release-group/'+group,
                  root_folder_id=self.root,quality_profile_id=1,metadata_profile_id=1)
        with patch.object(metadata,'releases',return_value=[dict(mbid=rid,status='Official',tracks=3,format='CD',disambiguation='',country='US',date='2024')]), \
             patch.object(library_import,'_release',return_value=release),patch.object(metadata,'tracklist',return_value=tracks):
            result=library_import.collection_album(body)
            body['reference']='release:'+rid
            with self.assertRaisesRegex(ValueError,'already'):
                library_import.collection_album(body)
        return result

    def test_collection_stays_local(self):
        r=self.add()
        with patch.object(metadata,'artist',side_effect=AssertionError):
            library.refresh_artist(r['artist_id'])
        self.assertEqual(len(library.get_album(r['album_id'])['tracks']),3)
        self.assertEqual(library.get_artist(r['artist_id'])['monitor_new'],'none')

    def test_old_album_url_not_reused(self):
        with self.assertRaises(api.ApiError):
            api.cover_album(None,{'mbid':'wrong'},None,self.add()['album_id'])

    def test_reject_outside_file(self):
        sheet=self.src/'album.cue'
        sheet.write_text('FILE "../album.flac" WAVE')
        with self.assertRaises(ValueError):
            cue.tracks(sheet,self.src/'album.flac')

    @unittest.skipUnless(shutil.which('ffmpeg'),'requires FFmpeg')
    def test_real_cue_import(self):
        r=self.add()
        image=self.src/'album.flac'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:duration=3',str(image)],check=True)
        (self.src/'album.cue').write_text('FILE "album.flac" WAVE\n'+''.join(
            ' TRACK %02d AUDIO\n TITLE "Song %d"\n INDEX 01 00:%02d:00\n'%(i,i,i-1) for i in range(1,4)))
        from audarr import jobs
        preview=importer.track_review(r['album_id'],str(self.src))['cue']
        self.assertEqual(preview['titles'],['Song 1','Song 2','Song 3'])
        with self.assertRaises(importer.ImportBlocked):
            jobs._manual_import(r['album_id'],str(self.src),cue_stamp=[['stale']])
        body={'album_id':r['album_id'],'path':str(self.src),'cue_stamp':preview['stamp']}
        cmd=api.manual_import(None,{},body)
        job=db.jload(db.q1('SELECT body FROM commands WHERE id=?',(cmd['id'],))['body'])
        self.assertFalse(job['force'])
        result=jobs._manual_import(**job)
        result['files']=db.q('SELECT path FROM track_files WHERE album_id=?',(r['album_id'],))
        self.assertEqual(result['imported'],3)
        self.assertTrue(image.exists())
        for row in result['files']:
            self.assertEqual(cue.FLAC(row['path']).info.total_samples,44100)

    def vinyl(self):
        for name, hz, seconds in [('Z side',440,2), ('A side',880,1)]:
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',
                            f'sine=frequency={hz}:duration={seconds}',str(self.src/(name+'.flac'))],check=True)
        (self.src/'set.cue').write_text("""FILE "Z side.flac" WAVE
 TRACK 01 AUDIO
 TITLE "Song 1"
 INDEX 01 00:00:00
 TRACK 02 AUDIO
 TITLE "Song 2"
 INDEX 01 00:01:00
FILE "A side.flac" WAVE
 TRACK 03 AUDIO
 TITLE "Song 3"
 INDEX 01 00:00:00
""")
        return self.add()['album_id']

    @unittest.skipUnless(shutil.which('ffmpeg'),'requires FFmpeg')
    def test_vinyl_review_and_import(self):
        from audarr import jobs
        import os
        album=self.vinyl()
        preview=importer.track_review(album,str(self.src))['cue']
        self.assertEqual(preview['titles'],['Song 1','Song 2','Song 3'])
        self.assertEqual(preview['image'],'Z side.flac, A side.flac')
        side=self.src/'A side.flac'
        st=side.stat()
        os.utime(side,ns=(st.st_atime_ns,st.st_mtime_ns+2000000000))
        with self.assertRaises(importer.ImportBlocked):
            jobs._manual_import(album,str(self.src),cue_stamp=preview['stamp'])
        fresh=importer.track_review(album,str(self.src))['cue']
        self.assertEqual(jobs._manual_import(album,str(self.src),cue_stamp=fresh['stamp'])['imported'],3)
        self.assertEqual(len(list(self.src.glob('*.flac'))),2)
        rows=db.q('SELECT f.path FROM tracks t JOIN track_files f ON t.track_file_id=f.id WHERE t.album_id=? ORDER BY t.number',(album,))
        self.assertEqual([cue.FLAC(r['path']).info.total_samples for r in rows],[44100]*3)
        def pcm(path):
            return subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-f','s16le','-'])
        self.assertEqual(b''.join(pcm(r['path']) for r in rows),pcm(self.src/'Z side.flac')+pcm(side))

    @unittest.skipUnless(shutil.which('ffmpeg'),'requires FFmpeg')
    def test_vinyl_auto_import(self):
        album=self.vinyl()
        self.assertEqual(importer.import_album(album,str(self.src))['imported'],3)

    def test_cue_rejects_missing_repeated_and_outside_sides(self):
        images=[self.src/'a.flac',self.src/'b.flac']
        for image in images:image.touch()
        sheet=self.src/'set.cue'
        for name in ['a.flac','../b.flac','missing.flac']:
            sheet.write_text('FILE "a.flac" WAVE\n TRACK 01 AUDIO\n INDEX 01 00:00:00\n'
                             f'FILE "{name}" WAVE\n TRACK 02 AUDIO\n INDEX 01 00:00:00\n')
            with self.assertRaises(ValueError):
                cue.tracks(sheet,images)
