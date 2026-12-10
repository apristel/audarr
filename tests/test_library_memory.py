import base64
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile
from PIL import Image

from audarr import artwork,config,db,importer,sleeve_notes as sleeve,time_machine as machine
from audarr.__main__ import seed


class MemoryFixture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();config.CONFIG_DIR=self.tmp.name;config.load();config.save();db.init(config.path('audarr.db'));seed()
        self.root=Path(self.tmp.name)/'music';self.folder=self.root/'Artist'/'Original';self.folder.mkdir(parents=True)
        rid=db.insert('root_folders',{'path':str(self.root)})
        self.aid=db.insert('artists',{'mbid':'artist','name':'Artist','path':str(self.folder.parent),'root_folder_id':rid})
        self.alid=db.insert('albums',{'artist_id':self.aid,'mbid':'album','title':'Album'})
        self.audio=self.folder/'original.flac';self.audio.write_bytes(b'original audio bytes')
        self.fid=db.insert('track_files',{'artist_id':self.aid,'album_id':self.alid,'path':str(self.audio),'size':self.audio.stat().st_size})
    def tearDown(self):
        db.conn().close();db._local.c=None;self.tmp.cleanup()
    def history(self):return machine.listing()['entries'][0]
    def undo(self,entry=None):
        token=(entry or self.history())['id'];plan=machine.preview(token);self.assertTrue(plan['can_undo'],plan['conflicts']);return machine.undo(token,plan['receipt'])
    def rename(self):
        destination=self.root/'Artist'/'New folder'/'renamed.flac'
        self.assertEqual(importer.rename_files([{'track_file_id':self.fid,'new':str(destination)}]),1)
        return destination
    def rewrite(self):
        replacement=self.audio.parent/'temporary.flac';replacement.write_bytes(b'changed tags plus original audio')
        with machine.Operation('Change track tags',album_id=self.alid) as op:
            with op.change('rewrite',str(self.audio),file_id=self.fid,album_id=self.alid,replacement=str(replacement)):
                os.replace(replacement,self.audio);db.update('track_files',self.fid,{'size':self.audio.stat().st_size})

class LibraryMemory(MemoryFixture):
    def test_rename_undo_restores_original_path_and_database_link(self):
        new=self.rename();self.assertFalse(self.audio.exists());self.assertTrue(new.exists())
        self.assertEqual(self.history()['snapshot_bytes'],0);self.undo()
        self.assertEqual(self.audio.read_bytes(),b'original audio bytes');self.assertFalse(new.exists())
        self.assertEqual(db.q1('SELECT path FROM track_files WHERE id=?',(self.fid,))['path'],str(self.audio))
        self.assertEqual(self.history()['state'],'undone')
    def test_rewrite_undo_restores_exact_bytes_and_original_mtime(self):
        original=self.audio.read_bytes();mtime=self.audio.stat().st_mtime_ns;self.rewrite()
        self.assertGreater(self.history()['snapshot_bytes'],0);self.undo()
        self.assertEqual(self.audio.read_bytes(),original);self.assertEqual(self.audio.stat().st_mtime_ns,mtime)
        self.assertEqual(db.q1('SELECT size FROM track_files WHERE id=?',(self.fid,))['size'],len(original))
    def test_changed_file_blocks_the_whole_undo_before_any_changes(self):
        new=self.rename();plan=machine.preview(self.history()['id']);new.write_bytes(b'changed elsewhere')
        with self.assertRaisesRegex(ValueError,'conflicts'):machine.undo(self.history()['id'],plan['receipt'])
        self.assertFalse(self.audio.exists());self.assertEqual(new.read_bytes(),b'changed elsewhere')
    def test_occupied_original_filename_is_never_overwritten(self):
        new=self.rename();self.audio.parent.mkdir(parents=True,exist_ok=True);self.audio.write_bytes(b'new owner')
        plan=machine.preview(self.history()['id']);self.assertFalse(plan['can_undo']);self.assertIn('occupied',plan['conflicts'][0]);self.assertTrue(new.exists())
    def test_snapshot_limit_and_disk_failure_leave_original_untouched(self):
        config.get('time_machine')['max_mb']=0
        with self.assertRaisesRegex(ValueError,'storage is full'):self.rewrite()
        self.assertEqual(self.audio.read_bytes(),b'original audio bytes');self.assertEqual(machine.listing()['entries'],[])
    def test_disabled_recording_and_forgetting_never_delete_music(self):
        config.get('time_machine')['enabled']=False;new=self.rename();self.assertEqual(machine.listing()['entries'],[])
        config.get('time_machine')['enabled']=True;self.audio=new;self.rewrite();machine.forget(self.history()['id'])
        self.assertTrue(new.exists());self.assertEqual(machine.settings()['used_bytes'],0)
    def test_damaged_snapshot_and_reconfigured_root_block_undo(self):
        self.rewrite();entry=self.history();snapshot=next(machine._folder(entry['id']).glob('*.bin'));snapshot.write_bytes(b'damaged')
        self.assertFalse(machine.preview(entry['id'])['can_undo'])
        self.rename();db.x('DELETE FROM root_folders');self.assertFalse(machine.preview(self.history()['id'])['can_undo'])
    def test_cover_override_creation_and_replacement_are_reversible(self):
        def cover(color):
            raw=io.BytesIO();Image.new('RGB',(20,20),color).save(raw,format='PNG')
            p=artwork.prepare(self.alid,{'image':base64.b64encode(raw.getvalue()).decode()});artwork.save(self.alid,p['preview'])
        cover('red');first=self.history();path=Path(artwork.path(artwork.album(self.alid)));original=path.read_bytes()
        cover('blue');self.assertNotEqual(path.read_bytes(),original);self.undo();self.assertEqual(path.read_bytes(),original)
        self.undo(first);self.assertFalse(path.exists())
    def test_organize_records_and_restores_sidecars_with_audio(self):
        extra=self.folder/'booklet.pdf';extra.write_bytes(b'%PDF-sleeve');target=self.folder.parent/'Organized'
        importer.organize_apply({'artist_id':self.aid,'artist':'Artist','albums':[{'album_id':self.alid,'target':str(target),'sources':[str(self.folder)],'files':[{'track_file_id':self.fid,'old':str(self.audio),'new':str(target/'song.flac')}]}]})
        self.assertTrue((target/'booklet.pdf').exists());self.assertFalse(self.folder.exists());self.undo()
        self.assertEqual(extra.read_bytes(),b'%PDF-sleeve');self.assertTrue(self.audio.exists())
    def test_failed_replacement_is_not_presented_as_an_applied_change(self):
        replacement=self.folder/'next.flac';replacement.write_bytes(b'next')
        with self.assertRaises(PermissionError):
            with machine.Operation('Test') as op:
                with op.change('rewrite',str(self.audio),replacement=str(replacement)):raise PermissionError('locked')
        self.assertEqual(self.history()['count'],0);self.assertFalse(machine.preview(self.history()['id'])['can_undo'])
    def test_path_and_symbolic_link_guards(self):
        with self.assertRaises(ValueError):machine.preview('../config.json')
        self.rename();entry=self.history();value=machine._read(entry['id']);value['items'][0]['old']=str(Path(self.tmp.name)/'outside.flac');machine._write(machine._folder(entry['id']),value)
        self.assertFalse(machine.preview(entry['id'])['can_undo'])

    def test_interrupted_undo_repairs_its_file_link_without_replacing_audio_again(self):
        new=self.rename();token=self.history()['id'];value=machine._read(token)
        value['items'][0]['state']='undo_pending';value['state']='undoing';machine._write(machine._folder(token),value)
        self.audio.parent.mkdir(parents=True,exist_ok=True);os.rename(new,self.audio)
        plan=machine.preview(token);self.assertTrue(plan['can_undo']);self.assertEqual(plan['items'][0]['kind'],'finish_undo')
        machine.undo(token,plan['receipt']);self.assertEqual(db.q1('SELECT path FROM track_files WHERE id=?',(self.fid,))['path'],str(self.audio))
    def test_never_applied_intents_are_not_offered_as_real_changes(self):
        new=self.rename();token=self.history()['id'];value=machine._read(token);self.audio.parent.mkdir(parents=True,exist_ok=True);os.rename(new,self.audio)
        value['items'][0]['state']='pending';machine._write(machine._folder(token),value)
        self.assertFalse(machine.preview(token)['can_undo'])
    def test_retained_hardlink_from_interrupted_undo_can_be_finished(self):
        new=self.rename();token=self.history()['id'];self.audio.parent.mkdir(parents=True,exist_ok=True)
        try:os.link(new,self.audio)
        except OSError:self.skipTest('Hard links unavailable')
        value=machine._read(token);value['items'][0]['state']='undo_pending';machine._write(machine._folder(token),value)
        self.undo();self.assertTrue(self.audio.exists());self.assertFalse(new.exists())


class SleeveNotes(MemoryFixture):
    # Reuse only the fixture; do not rerun journal tests in this class.
    def test_notes_detect_concurrent_edits_and_keep_plain_text(self):
        initial=sleeve.get(self.alid);saved=sleeve.save(self.alid,{'revision':initial['revision'],'notes':'<script>not executable</script>\nCredits'})
        self.assertEqual(sleeve.get(self.alid)['notes'],saved['notes'])
        with self.assertRaisesRegex(ValueError,'another window'):sleeve.save(self.alid,{'revision':initial['revision'],'notes':'overwrite'})
    def test_images_are_normalized_and_pdfs_remain_downloadable(self):
        raw=io.BytesIO();Image.new('RGB',(40,60),'green').save(raw,format='PNG');value=sleeve.get(self.alid)
        value=sleeve.upload(self.alid,{'revision':value['revision'],'name':'../../cover.png','data':base64.b64encode(raw.getvalue()).decode()})
        blob,item=sleeve.attachment(self.alid,value['files'][0]['id']);self.assertTrue(blob.startswith(b'\xff\xd8\xff'));self.assertEqual(item['name'],'cover.jpg')
        pdf=b'%PDF-1.4\nTest booklet';value=sleeve.upload(self.alid,{'revision':value['revision'],'name':'Booklet.pdf','data':base64.b64encode(pdf).decode()})
        self.assertEqual(sleeve.attachment(self.alid,value['files'][1]['id'])[0],pdf)
    def test_unsafe_files_stale_uploads_and_path_traversal_are_refused(self):
        value=sleeve.get(self.alid)
        with self.assertRaises(ValueError):sleeve.upload(self.alid,{'revision':value['revision'],'name':'bad.svg','data':base64.b64encode(b'<svg onload="evil"/>').decode()})
        with self.assertRaises(ValueError):sleeve.attachment(self.alid,'../config.json')
        with self.assertRaises(ValueError):sleeve.save(self.alid,{'notes':'x'*20001,'revision':value['revision']})
    def test_backup_restore_validates_manifests_hashes_and_paths(self):
        value=sleeve.get(self.alid);sleeve.save(self.alid,{'revision':value['revision'],'notes':'My pressing'})
        files=sleeve.backup_files();data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as z:
            for name,raw in files.items():z.writestr(name,raw)
        with zipfile.ZipFile(io.BytesIO(data.getvalue())) as z:self.assertEqual(sleeve.restore_files(z,''),files)
        data=io.BytesIO()
        with zipfile.ZipFile(data,'w') as z:z.writestr('SleeveNotes/../../private.py',b'no')
        with zipfile.ZipFile(io.BytesIO(data.getvalue())) as z:
            with self.assertRaises(ValueError):sleeve.restore_files(z,'')
    def test_removing_attachment_keeps_notes_music_and_original_upload(self):
        value=sleeve.get(self.alid);raw=b'%PDF-1.4\nbooklet'
        value=sleeve.upload(self.alid,{'revision':value['revision'],'name':'Booklet.pdf','data':base64.b64encode(raw).decode()})
        value=sleeve.remove(self.alid,value['files'][0]['id'],value['revision']);self.assertEqual(value['files'],[]);self.assertTrue(self.audio.exists())

    def test_normal_configuration_backup_and_restore_preserve_notes_and_attachments(self):
        from audarr import jobs,restore
        value=sleeve.get(self.alid);value=sleeve.save(self.alid,{'revision':value['revision'],'notes':'Original notes'})
        value=sleeve.upload(self.alid,{'revision':value['revision'],'name':'Booklet.pdf','data':base64.b64encode(b'%PDF-1.4\nBooklet').decode()});file_id=value['files'][0]['id']
        result=jobs.backup(manual=True);backup=Path(config.path('Backups','manual',result['file'])).read_bytes()
        sleeve.save(self.alid,{'revision':value['revision'],'notes':'Later notes'})
        with mock.patch.object(restore,'_restart'):restore.stage(backup)
        db.conn().close();db._local.c=None;restore.apply_pending();db.init(config.path('audarr.db'))
        self.assertEqual(sleeve.get(self.alid)['notes'],'Original notes');self.assertEqual(sleeve.attachment(self.alid,file_id)[0],b'%PDF-1.4\nBooklet')


if __name__=='__main__':unittest.main()
