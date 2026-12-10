import hashlib,io,os,shutil,subprocess,tempfile,unittest
from pathlib import Path
from unittest import mock
from PIL import Image
import mutagen
from audarr import artwork,artwork_embedding as embed,config,db,jobs,time_machine
from audarr.__main__ import seed

class Embedding(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.ffmpeg=shutil.which('ffmpeg')
  if not cls.ffmpeg:
   try:
    import imageio_ffmpeg
    cls.ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
   except ImportError:raise unittest.SkipTest('FFmpeg is required for real audio embedding tests')
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='audarr-embed-test-');config.CONFIG_DIR=self.temp.name;config.load();db.init(config.path('audarr.db'));seed()
  self.root=Path(self.temp.name)/'music';self.folder=self.root/'Artist'/'Album';self.folder.mkdir(parents=True)
  rid=db.insert('root_folders',{'path':str(self.root)});self.aid=db.insert('artists',{'mbid':'artist','name':'Artist','path':str(self.folder.parent),'root_folder_id':rid})
  self.alid=db.insert('albums',{'artist_id':self.aid,'mbid':'album','title':'Album'})
  image=io.BytesIO();Image.new('RGB',(80,80),'green').save(image,format='JPEG');self.jpeg=image.getvalue()
 def tearDown(self):
  db.conn().close();db._local.c=None;self.temp.cleanup()
 def file(self,name,codec):
  path=self.folder/name
  subprocess.run([self.ffmpeg,'-v','error','-f','lavfi','-i','sine=frequency=440:duration=0.15','-metadata','title=Keep this title','-metadata','artist=Keep this artist','-c:a',codec,str(path)],check=True,capture_output=True)
  fid=db.insert('track_files',{'album_id':self.alid,'artist_id':self.aid,'path':str(path),'size':path.stat().st_size,'quality':'flac'})
  return {'id':fid,'path':str(path),'artist_path':str(self.folder.parent),'root_path':str(self.root)}
 def pcm(self,path):
  result=subprocess.check_output([self.ffmpeg,'-v','error','-i',path,'-map','0:a:0','-c:a','pcm_s16le','-f','hash','-hash','sha256','-']);return result.strip()
 def title(self,audio):
  if audio.tags is None:return None
  if 'TIT2' in audio.tags:return str(audio.tags['TIT2'])
  from mutagen.mp4 import MP4
  return audio.tags.get('\xa9nam') if isinstance(audio,MP4) else audio.tags.get('title')
 def test_supported_formats_preserve_decoded_audio_and_titles(self):
  for name,codec in [('song.flac','flac'),('song.mp3','libmp3lame'),('song.m4a','aac'),('lossless.m4a','alac'),('song.ogg','libvorbis'),('song.opus','libopus'),('song.wav','pcm_s16le'),('song.aiff','pcm_s16be')]:
   with self.subTest(format=name):
    row=self.file(name,codec);original=Path(row['path']).read_bytes();audio=mutagen.File(row['path']);original_title=self.title(audio);pcm=self.pcm(row['path'])
    self.assertEqual(embed.embed_file(row,self.jpeg,(80,80),'a'*32),'updated')
    self.assertEqual(self.pcm(row['path']),pcm);self.assertEqual(self.title(mutagen.File(row['path'])),original_title)
    self.assertEqual(embed.embed_file(row,self.jpeg,(80,80),'b'*32),'already_set')
    entry=time_machine.listing()['entries'][0];plan=time_machine.preview(entry['id']);self.assertTrue(plan['can_undo'],plan['conflicts'])
    time_machine.undo(entry['id'],plan['receipt']);self.assertEqual(Path(row['path']).read_bytes(),original)
 def test_failed_commit_keeps_original_audio_file_and_cleans_temporary_copy(self):
  row=self.file('safe.flac','flac');original=Path(row['path']).read_bytes()
  with mock.patch.object(embed,'_replace',side_effect=PermissionError('locked')):
   with self.assertRaises(PermissionError):embed.embed_file(row,self.jpeg,(80,80),'c'*32)
  self.assertEqual(Path(row['path']).read_bytes(),original);self.assertEqual(list(self.folder.glob('.audarr-artwork-*')),[])
 def test_album_job_deduplicates_and_reports_updated_unsupported_and_failed_files(self):
  self.file('supported.flac','flac');raw=self.file('unsupported.aac','aac');before=Path(raw['path']).read_bytes()
  bad=self.folder/'missing.flac';db.insert('track_files',{'album_id':self.alid,'artist_id':self.aid,'path':str(bad),'size':1})
  preview=artwork.prepare(self.alid,{'image':__import__('base64').b64encode(self.jpeg).decode()});artwork.save(self.alid,preview['preview'])
  first=embed.request(self.alid);self.assertEqual(embed.request(self.alid),first);jobs.run_queued()
  report=embed.report(self.alid,first['token']);self.assertEqual(report['state'],'complete');self.assertEqual(report['updated'],1);self.assertEqual(report['unsupported'],1);self.assertEqual(report['failed'],1)
  self.assertEqual(Path(raw['path']).read_bytes(),before)
 def test_outside_library_path_is_never_modified(self):
  row=self.file('outside.flac','flac');row['root_path']=str(self.root/'unrelated')
  original=Path(row['path']).read_bytes()
  with self.assertRaises(ValueError):embed.embed_file(row,self.jpeg,(80,80),'d'*32)
  self.assertEqual(Path(row['path']).read_bytes(),original)

