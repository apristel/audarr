import os,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from audarr import config,db,importer,library,library_import
from audarr.__main__ import seed

class ScanConflicts(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));seed()
  self.root=Path(self.tmp.name)/'music';self.root.mkdir();self.rf=db.insert('root_folders',{'path':str(self.root)})
  self.artist_dir=self.root/'Artist';self.album_dir=self.artist_dir/'Album';self.disc=self.album_dir/'Disc 1';self.disc.mkdir(parents=True)
  self.file=self.disc/'01 - Song.mp3';self.file.write_bytes(b'test audio')
  self.artist=db.insert('artists',{'mbid':'artist','name':'Artist','path':str(self.artist_dir),'root_folder_id':self.rf})
  self.album=db.insert('albums',{'artist_id':self.artist,'mbid':'album','title':'Album','source_path':str(self.album_dir)})
  self.track=db.insert('tracks',{'album_id':self.album,'number':1,'title':'Song'})
 def tearDown(self):
  db.conn().close();db._local.c=None;self.tmp.cleanup()
 def test_nested_explicit_folders_do_not_insert_a_file_twice(self):
  other=db.insert('albums',{'artist_id':self.artist,'mbid':'other','title':'Disc 1','source_path':str(self.disc)})
  result=library.scan_artist(self.artist,adopt=False)
  rows=db.q('SELECT * FROM track_files');self.assertEqual(len(rows),1);self.assertEqual(rows[0]['album_id'],self.album)
  self.assertEqual(result['files'],1);self.assertEqual(db.q1('SELECT track_file_id FROM tracks WHERE id=?',(self.track,))['track_file_id'],rows[0]['id'])
  library.scan_artist(self.artist,adopt=False);self.assertEqual(len(db.q('SELECT * FROM track_files')),1)
 def test_scan_does_not_take_a_file_already_owned_by_another_artist(self):
  other=db.insert('artists',{'mbid':'other','name':'Other','path':str(self.root/'Other'),'root_folder_id':self.rf})
  other_album=db.insert('albums',{'artist_id':other,'mbid':'other-album','title':'Other'})
  file_id=db.insert('track_files',{'artist_id':other,'album_id':other_album,'path':str(self.file),'size':10})
  library.scan_artist(self.artist,adopt=False)
  self.assertEqual(db.q1('SELECT artist_id FROM track_files WHERE id=?',(file_id,))['artist_id'],other)
  self.assertIsNone(db.q1('SELECT track_file_id FROM tracks WHERE id=?',(self.track,))['track_file_id'])
 def test_import_registering_path_after_snapshot_is_reused(self):
  original=library.file_quality
  def concurrent_import(path):
   db.insert('track_files',{'artist_id':self.artist,'album_id':self.album,'path':path,'size':1})
   return original(path)
  with patch.object(library,'file_quality',side_effect=concurrent_import):
   library.scan_artist(self.artist,adopt=False)
  files=db.q('SELECT id,artist_id FROM track_files WHERE path=?',(str(self.file),))
  self.assertEqual(len(files),1);self.assertEqual(files[0]['artist_id'],self.artist)
  self.assertEqual(db.q1('SELECT track_file_id FROM tracks WHERE id=?',(self.track,))['track_file_id'],files[0]['id'])
 def test_scans_and_completed_imports_share_a_lock(self):
  entered=threading.Event();release=threading.Event();imported=threading.Event();original=library.file_quality
  def slow(path):entered.set();release.wait(5);return original(path)
  def scan():
   try:library.scan_artist(self.artist,adopt=False)
   finally:
    c=getattr(db._local,'c',None)
    if c:c.close();db._local.c=None
  with patch.object(library,'file_quality',side_effect=slow),patch.object(importer,'_import_album',side_effect=lambda *args:imported.set()):
   first=threading.Thread(target=scan);second=threading.Thread(target=lambda:importer.import_album(self.album,str(self.disc)))
   first.start();self.assertTrue(entered.wait(5));second.start();self.assertFalse(imported.wait(.15));release.set();first.join(10);second.join(10)
  self.assertFalse(first.is_alive() or second.is_alive());self.assertTrue(imported.is_set())
 def test_library_adoption_waits_for_scan(self):
  called=threading.Event()
  with patch.object(library_import,'_adopt_album',side_effect=lambda plan:called.set()):
   with library._scan_lock:
    worker=threading.Thread(target=lambda:library_import.adopt_album({}));worker.start();self.assertFalse(called.wait(.15))
   worker.join(5);self.assertTrue(called.is_set())
 def test_two_concurrent_scans_leave_one_file_record(self):
  entered=threading.Event();release=threading.Event();errors=[];original=library.file_quality
  def slow(path):
   entered.set();release.wait(5);return original(path)
  def run():
   try:library.scan_artist(self.artist,adopt=False)
   except Exception as e:errors.append(e)
   finally:
    c=getattr(db._local,'c',None)
    if c:c.close();db._local.c=None
  with patch.object(library,'file_quality',side_effect=slow):
   one=threading.Thread(target=run);two=threading.Thread(target=run);one.start();self.assertTrue(entered.wait(5));two.start();release.set();one.join(10);two.join(10)
  self.assertFalse(one.is_alive() or two.is_alive());self.assertEqual(errors,[]);self.assertEqual(len(db.q('SELECT * FROM track_files')),1)

 def test_refresh_preserves_imported_ep_with_similarly_named_album(self):
  ep=db.insert('albums',dict(artist_id=self.artist,mbid='ep',title='Infinite EP',album_type='EP',release_date='2026',track_count=6,release_mbid='release'))
  other=db.insert('albums',dict(artist_id=self.artist,mbid='lp',title='Infinite',album_type='Album',release_date='1996'))
  folder=self.artist_dir/'Infinite EP (2026)'
  folder.mkdir()
  expected=[]
  for i in range(1,7):
   title='Song %d'%i
   path=folder/('%02d %s.flac'%(i,title))
   path.write_bytes(b'audio')
   path.with_suffix('.lrc').write_text('lyrics')
   fid=db.insert('track_files',dict(artist_id=self.artist,album_id=ep,path=str(path),size=5,tag_track=i,tag_title=title))
   db.insert('tracks',dict(album_id=ep,number=i,title=title,track_file_id=fid))
   expected.append(fid)
  albums=db.q('SELECT * FROM albums WHERE artist_id=?',(self.artist,))
  self.assertEqual(library.match_album_folder(folder.name,albums,'Artist')['id'],ep)
  for name in ('Infinite EP (2026)','Custom edition'):
   if folder.name!=name:
    new=folder.with_name(name)
    folder.rename(new)
    for p in new.glob('*.flac'):
     db.x('UPDATE track_files SET path=? WHERE path=?',(str(p),str(folder/p.name)))
    folder=new
   library.scan_artist(self.artist,adopt=False)
   self.assertEqual([r['track_file_id'] for r in db.q('SELECT track_file_id FROM tracks WHERE album_id=? ORDER BY number',(ep,))],expected)
   self.assertFalse(db.q('SELECT id FROM track_files WHERE album_id=?',(other,)))
  next(folder.glob('*.flac')).unlink()
  library.scan_artist(self.artist,adopt=False)
  self.assertEqual(len(db.q('SELECT id FROM track_files WHERE album_id=?',(ep,))),5)

 def test_artist_file_covering_index(self):
  cols=db.q('PRAGMA index_info(ix_files_artist)')
  self.assertEqual([r['name'] for r in cols],['artist_id','album_id','size'])

if __name__=='__main__':unittest.main()
