import base64,io,json,os,tempfile,time,unittest,zipfile
from pathlib import Path
from unittest import mock
from PIL import Image
from audarr import artwork,api,config,db,jobs,restore
from audarr.__main__ import seed

class Artwork(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='audarr-artwork-test-');config.CONFIG_DIR=self.temp.name;config.load();db.init(config.path('audarr.db'));seed()
  self.aid=db.insert('artists',{'mbid':'artist','name':'Test','path':self.temp.name})
  self.alid=db.insert('albums',{'artist_id':self.aid,'mbid':'album','title':'Test album'})
 def tearDown(self):
  db.conn().close();db._local.c=None;self.temp.cleanup()
 def image(self,color='green',size=(300,300)):
  output=io.BytesIO();Image.new('RGB',size,color).save(output,format='PNG');return output.getvalue()
 def prepare(self,color='green'):
  return artwork.prepare(self.alid,{'image':base64.b64encode(self.image(color)).decode()})
 def test_preview_is_validated_and_saved_atomically_with_cache_revision(self):
  preview=self.prepare();self.assertEqual((preview['width'],preview['height']),(300,300))
  result=artwork.save(self.alid,preview['preview']);self.assertTrue(result['ok']);self.assertGreater(result['artwork_version'],0)
  row=artwork.album(self.alid);self.assertTrue(os.path.isfile(artwork.path(row)))
  with mock.patch.object(api.metadata,'cover_url',side_effect=AssertionError('custom artwork must win')):
   data,mime,headers=api.cover_album(None,{}, {},str(self.alid))
  self.assertEqual(mime,'image/jpeg');self.assertTrue(data.startswith(b'\xff\xd8\xff'))
  self.assertEqual(artwork.revision(),result['artwork_version'])
 def test_preview_is_bound_to_album_and_expires_without_changing_cover(self):
  preview=self.prepare();other=db.insert('albums',{'artist_id':self.aid,'mbid':'other','title':'Other'})
  with self.assertRaisesRegex(ValueError,'belongs'):artwork.save(other,preview['preview'])
  record=Path(config.path('Artwork','Pending',preview['preview']+'.json'));info=json.loads(record.read_text());info['created']=time.time()-3601;record.write_text(json.dumps(info))
  with self.assertRaisesRegex(ValueError,'expired'):artwork.save(self.alid,preview['preview'])
  self.assertFalse(os.path.isfile(artwork.path(artwork.album(self.alid))))
 def test_rejects_oversized_images_html_and_nonimages(self):
  for raw in [b'<html>not an image</html>',b'<svg></svg>',b'x'*(artwork.MAX_BYTES+1),self.image(size=(13001,1))]:
   with self.assertRaises(ValueError):artwork.normalize(raw)
  with self.assertRaises(ValueError):artwork.prepare(self.alid,{'image':'not base64'})
 def test_private_image_urls_are_rejected_before_connecting(self):
  with mock.patch.object(artwork.socket,'getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',80))]),mock.patch.object(artwork.socket,'create_connection') as connect:
   with self.assertRaisesRegex(ValueError,'private'):artwork.fetch_image('http://example.test/picture.jpg')
   connect.assert_not_called()
  for url in ['file:///etc/passwd','http://user:password@example.test/image.jpg','https://example.test:8690/image.jpg']:
   with self.assertRaises(ValueError):artwork.fetch_image(url)
 def test_cover_path_cannot_leak_to_a_reused_album_id(self):
  self.assertNotEqual(artwork.path({'id':1,'mbid':'first'}),artwork.path({'id':1,'mbid':'second'}))
 def test_backup_restore_preserves_chosen_artwork_and_makes_an_undo_backup(self):
  preview=self.prepare('green');artwork.save(self.alid,preview['preview']);target=Path(artwork.path(artwork.album(self.alid)));original=target.read_bytes()
  backup=jobs.backup(manual=True);data=Path(config.path('Backups','manual',backup['file'])).read_bytes()
  with zipfile.ZipFile(io.BytesIO(data)) as archive:self.assertTrue(any(name.startswith('Artwork/Albums/') for name in archive.namelist()))
  preview=self.prepare('red');artwork.save(self.alid,preview['preview']);self.assertNotEqual(target.read_bytes(),original)
  with mock.patch.object(restore,'_restart'):result=restore.stage(data)
  self.assertTrue(result['safety_backup'])
  db.conn().close();db._local.c=None;self.assertTrue(restore.apply_pending());db.init(config.path('audarr.db'))
  self.assertEqual(target.read_bytes(),original)
 def test_artist_image_is_independent_of_album_and_survives_backup(self):
  image=base64.b64encode(self.image()).decode()
  preview=artwork.prepare(self.aid,{'image':image},kind='artist')
  with self.assertRaises(ValueError):artwork.save(self.alid,preview['preview'])
  other=db.insert('artists',{'mbid':'other-artist','name':'Other','path':self.temp.name})
  with self.assertRaises(ValueError):artwork.save_artist(other,preview['preview'])
  artwork.save_artist(self.aid,preview['preview'])
  target=Path(artwork.artist_path(artwork.artist(self.aid)));original=target.read_bytes()
  with mock.patch.object(api.metadata,'deezer_artist_image',side_effect=AssertionError('custom artwork must win')):
   data,mime,_=api.cover_artist(None,{}, {},str(self.aid))
  self.assertEqual(data,original);self.assertEqual(mime,'image/jpeg')
  backup=jobs.backup(manual=True);data=Path(config.path('Backups','manual',backup['file'])).read_bytes()
  preview=artwork.prepare(self.aid,{'image':base64.b64encode(self.image('red')).decode()},kind='artist');artwork.save_artist(self.aid,preview['preview'])
  with mock.patch.object(restore,'_restart'):restore.stage(data)
  db.conn().close();db._local.c=None;restore.apply_pending();db.init(config.path('audarr.db'))
  self.assertEqual(target.read_bytes(),original)
  self.assertNotEqual(artwork.artist_path({'id':1,'mbid':'first'}),artwork.artist_path({'id':1,'mbid':'second'}))
 def test_strict_folder_selection_does_not_silently_choose_a_parent(self):
  with self.assertRaisesRegex(api.ApiError,'not found'):api.filesystem(None,{'path':config.path('missing-folder'),'strict':'true'}, {})
  with mock.patch.object(config,'WINDOWS',True):
   with self.assertRaisesRegex(api.ApiError,'full Windows path'):api.filesystem(None,{'path':'C:relative'}, {})
