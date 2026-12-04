import base64
import hashlib
from pathlib import Path
import tempfile
import unittest
from audarr_sync.client import Mirror, pair


class Source:
    def __init__(self):
        self.files={'a'*64:{'key':'a'*64,'path':'1/Artist/Album/Song.flac','size':700000,'mtime_ns':123}}
        self.raw=b'x'*700000;self.scope='scope';self.fail=False;self.break_once=False;self.offsets=[]
    def request(self,method,args):
        if self.fail:raise ConnectionError('offline')
        if method=='ping':return {'ok':True,'capabilities':['sync-inventory-v1']}
        if method=='sync_inventory':
            if args.get('start'):return {'state':'building'}
            offset=args.get('offset',0);rows=list(self.files.values())[offset:offset+250]
            return {'state':'ready','scope':self.scope,'revision':'rev','snapshot':'token','total':len(self.files),
                    'files':rows,'offset':offset,'complete':offset+len(rows)==len(self.files)}
        if method=='sync_manifest':return {**self.files[args['key']],'sha256':hashlib.sha256(self.raw).hexdigest()}
        if method=='sync_chunk':
            self.offsets.append(args['offset'])
            if self.break_once and args['offset']:
                self.break_once=False;raise ConnectionError('interrupted')
            return {'offset':args['offset'],'data':base64.b64encode(self.raw[args['offset']:args['offset']+512*1024]).decode()}


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'mirror';self.source=Source()
        self.m=Mirror({'folder':str(self.root)},Path(self.tmp.name)/'state.json',self.source)
    def test_copy_is_verified_and_second_pass_is_unchanged(self):
        self.assertEqual(self.m.cycle()['copied'],1)
        p=self.root/'1/Artist/Album/Song.flac';self.assertEqual(p.read_bytes(),self.source.raw)
        self.source.offsets.clear();self.assertEqual(self.m.cycle()['unchanged'],1);self.assertFalse(self.source.offsets)
    def test_interrupted_copy_resumes_and_never_imports_partial_file(self):
        self.source.break_once=True
        with self.assertRaises(ConnectionError):self.m.cycle()
        self.assertFalse((self.root/'1/Artist/Album/Song.flac').exists())
        self.source.offsets.clear();self.m.cycle();self.assertEqual(self.source.offsets[0],512*1024)
    def test_removals_go_to_recovery_and_unmanaged_files_are_preserved(self):
        self.m.cycle();extra=self.root/'mine.txt';extra.write_text('mine')
        self.source.files={};r=self.m.cycle()
        self.assertEqual(r['removed_to_recovery'],1);self.assertTrue(extra.exists())
        self.assertEqual(next((self.root/'.audarrsync/recovery').rglob('Song.flac')).read_bytes(),self.source.raw)
    def test_offline_or_changed_scope_never_removes_files(self):
        self.m.cycle();self.source.files={};self.source.fail=True
        with self.assertRaises(ConnectionError):self.m.cycle()
        self.source.fail=False;self.source.scope='changed'
        with self.assertRaises(ValueError):self.m.cycle()
        self.assertTrue((self.root/'1/Artist/Album/Song.flac').exists())
    def test_local_edits_and_existing_files_are_not_overwritten(self):
        self.m.cycle();p=self.root/'1/Artist/Album/Song.flac';p.write_bytes(b'edited locally');self.source.files={}
        with self.assertRaisesRegex(ValueError,'edited locally'):self.m.cycle()
        self.assertEqual(p.read_bytes(),b'edited locally')
    def test_paths_cannot_escape_destination(self):
        for path in ('../outside','1/../../outside','C:/outside','1\\outside','1//file','1/.audarrsync/file'):
            with self.assertRaises(ValueError):self.m.target(path)
    def test_unmanaged_destination_conflict_is_safe(self):
        p=self.root/'1/Artist/Album/Song.flac';p.parent.mkdir(parents=True);p.write_bytes(b'mine')
        with self.assertRaisesRegex(ValueError,'unmanaged'):self.m.cycle()
        self.assertEqual(p.read_bytes(),b'mine')
    def test_incomplete_inventory_cannot_cause_removals(self):
        self.m.cycle();original=self.source.request
        def bad(method,args):
            r=original(method,args)
            if method=='sync_inventory' and not args.get('start'):r['total']=3
            return r
        self.source.request=bad
        with self.assertRaises(ValueError):self.m.cycle()
        self.assertTrue((self.root/'1/Artist/Album/Song.flac').exists())

    def test_limited_live_test_respects_count_and_space_and_never_removes(self):
        self.m.config.update(test_max_files=2,test_max_bytes=150_000_000)
        for i in range(1,5):
            key=('%064x'%i);self.source.files[key]={'key':key,'path':'1/Artist/Album/Song%d.flac'%i,'size':700000,'mtime_ns':123}
        self.m.cycle();self.assertEqual(len(self.m.state['files']),2)
        for key in list(self.m.state['files']):self.source.files.pop(key)
        self.m.cycle();self.assertEqual(len(self.m.state['files']),2)
        self.assertFalse((self.root/'.audarrsync/recovery').exists())

    def test_old_source_has_clear_feature_message_and_does_not_break_a_mirror(self):
        original=self.source.request
        self.source.request=lambda method,args:{'ok':True} if method=='ping' else original(method,args)
        with self.assertRaisesRegex(ValueError,'needs an update for AudarrSync'):self.m.cycle()

    def test_bad_source_file_does_not_block_healthy_copies_or_allow_removals(self):
        self.m.cycle();owned=next(iter(self.m.state['files']))
        self.source.files={'b'*64:{'key':'b'*64,'path':'1/Broken/Empty.flac','size':0,'mtime_ns':1,'unavailable':True},
                           'c'*64:{'key':'c'*64,'path':'1/Healthy/New.flac','size':700000,'mtime_ns':2}}
        r=self.m.cycle();self.assertEqual(r['source_warnings'],1);self.assertEqual(r['copied'],1)
        self.assertIn(owned,self.m.state['files']);self.assertFalse((self.root/'.audarrsync/recovery').exists())

    def test_large_removals_require_approval_of_the_exact_plan(self):
        self.m.cycle();record=next(iter(self.m.state['files'].values()))
        for i in range(12):self.m.state['files'][str(i)]={**record,'path':'old/song%d.flac'%i}
        with self.assertRaisesRegex(ValueError,'removals need review'):self.m.cycle()
        self.m.allow_large_removal='different-plan'
        with self.assertRaisesRegex(ValueError,'removals need review'):self.m.cycle()
        self.m.allow_large_removal=self.m.progress['removal_plan'];self.m.cycle()
        self.assertEqual(len(self.m.state['files']),1)

    def test_case_only_source_names_are_preserved_and_stay_stable(self):
        self.m.case_sensitive=False
        self.source.files['b'*64]={'key':'b'*64,'path':'1/Artist/Album/song.flac','size':700000,'mtime_ns':123}
        self.m.cycle();paths={key:value['path'] for key,value in self.m.state['files'].items()}
        self.assertEqual(len({p.casefold() for p in paths.values()}),2)
        self.assertEqual(self.m.cycle()['unchanged'],2)
        del self.source.files['a'*64];self.m.cycle()
        self.assertEqual(self.m.state['files']['b'*64]['path'],paths['b'*64])

    def test_background_runner_retries_an_interrupted_pass_without_waiting_fifteen_minutes(self):
        import threading,types
        from audarr_sync.__main__ import Runner
        app=Runner.__new__(Runner);app.home=Path(self.tmp.name);app.config={'interval':900};app.stop=threading.Event();app.paused=False
        online=threading.Event();online.set();app.transport=types.SimpleNamespace(online=online)
        calls=[];delays=[]
        def cycle():
            calls.append(1)
            if len(calls)==1:raise ConnectionError('Interrupted')
        app.mirror=types.SimpleNamespace(cycle=cycle,state={},progress={},message='Up to date')
        def wait(delay):
            delays.append(delay)
            if len(delays)==2:app.stop.set()
        app.wake=types.SimpleNamespace(wait=wait,clear=lambda:None)
        app.run();self.assertEqual(delays,[15,900]);self.assertEqual(len(calls),2)
