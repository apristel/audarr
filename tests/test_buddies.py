import base64
import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from audarr import buddies, buddy_wire as wire, config, db, importer, jobs
from audarr.__main__ import seed


class BuddyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-buddies-')
        config.CONFIG_DIR = self.temp.name; config.load(); db.init(config.path('audarr.db')); seed()
        config.get('buddies')['enabled'] = True
        config.get('media').update(skip_free_space_check=True, set_permissions=False)
        self.start = mock.patch.object(buddies, 'start').start(); self.addCleanup(mock.patch.stopall)
        self.root = db.insert('root_folders', {'path': config.path('music')})
        self.artist = db.insert('artists', {'name': 'The Testers', 'mbid': 'artist-1', 'path': config.path('music','The Testers'),
                                          'root_folder_id': self.root, 'quality_profile_id': 1, 'metadata_profile_id': 1})
        self.album = db.insert('albums', {'artist_id': self.artist, 'mbid': 'album-1', 'title': 'First Album', 'track_count': 3,
                                         'album_type': 'Album', 'release_date': '2020', 'secondary_types': '[]'})
        self.tracks = []; self.paths = {}
        for index, title in enumerate(('Dawn', 'Noon', 'Dusk'), 1):
            path = Path(config.path('music','The Testers','First Album',title+'.flac')); path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes((title.encode()*300000)[:1100000])
            fid = db.insert('track_files', {'album_id': self.album, 'artist_id': self.artist, 'path': str(path), 'size': path.stat().st_size, 'quality': 'flac'})
            tid = db.insert('tracks', {'album_id': self.album,'title': title,'mbid': 'song-'+str(index),'medium':1,'number':index,'track_file_id':fid})
            self.tracks.append(tid); self.paths[tid] = str(path)
        private, pub = wire.keypair(); peer_private, peer_pub = wire.keypair()
        row = {'room': 'a'*64, 'role':0, 'relay_url':'https://relay.example', 'relay_token':'o'*43,'guest_token':'g'*43,
               'invite_secret':wire.encode(os.urandom(32)), 'private_key':private,'peer_public':peer_pub,
               'name':'My buddy','status':'active','share_all':1,'artist_ids':'[]','created':db.now(),'expires':db.now()+86400}
        self.bid = db.insert('buddies',row); self.buddy=buddies.get(self.bid)
        self.peer = {**self.buddy,'role':1,'private_key':peer_private,'peer_public':pub}
        self.settings={'root_folder_id':self.root,'quality_profile_id':1,'metadata_profile_id':1}

    def tearDown(self):
        db.conn().close(); db._local.c=None; self.temp.cleanup()

    def test_crypto_only_the_pinned_peer_can_read_and_tampering_wrong_room_or_reflection_fails(self):
        packet=wire.seal(self.buddy,{'music':'private'})
        self.assertEqual(wire.unseal(self.peer,packet)[0]['music'],'private')
        for other in (self.buddy,{**self.peer,'room':'b'*64},{**self.peer,'private_key':wire.keypair()[0]}):
            with self.assertRaises(Exception): wire.unseal(other,packet)
        with self.assertRaises(Exception): wire.unseal(self.peer,packet[:-1]+bytes([packet[-1]^1]))
        self.assertNotIn(b'private',packet)
        self.assertEqual(wire.fingerprint(self.buddy['private_key'],self.buddy['peer_public']),wire.fingerprint(self.peer['private_key'],self.peer['peer_public']))

    def test_disabled_blocks_every_remote_operation_and_does_not_return_secrets(self):
        public=json.dumps(buddies.public(self.buddy))
        for secret in ('private_key','relay_token','invite_secret','guest_token'): self.assertNotIn(secret,public)
        config.get('buddies')['enabled']=False
        for method in ('ping','catalog','album','chunk','cover','manifest','filesystem'):
            with self.assertRaises(ValueError): buddies.serve_request(self.buddy,method,{})

    def test_local_name_survives_handshake_without_changing_connection_or_sharing(self):
        db.update('buddies', self.bid, {'role':1})
        before = buddies.get(self.bid)
        renamed = buddies.rename(self.bid, {'name': '  Office laptop  '})
        self.assertEqual(renamed['name'], 'Office laptop')
        connection = buddies.Connection(self.bid)
        connection.receive(wire.seal({**self.peer, 'role':0}, {'kind':'approved', 'name':'Same remote instance'}))
        after = buddies.get(self.bid)
        for key in ('room', 'private_key', 'peer_public', 'relay_token', 'status', 'share_all', 'artist_ids'):
            self.assertEqual(before[key], after[key], key)
        self.assertEqual(buddies.public(after)['name'], 'Office laptop')
        self.assertEqual(buddies.public(after)['nickname'], 'Office laptop')
        self.assertEqual(buddies.public(after)['peer_name'], 'Same remote instance')

    def test_names_are_local_to_each_connection_and_invalid_names_never_save(self):
        other = {k:v for k,v in self.buddy.items() if k != 'id'}
        other['room'] = 'b' * 64
        other_id = db.insert('buddies', other)
        buddies.rename(self.bid, {'name': '<Sam & office>'})
        self.assertEqual(buddies.public(buddies.get(other_id))['name'], 'My buddy')
        for value in ('', '   ', 'a'*101, 'bad\nname', '\x00', None, 23):
            with self.assertRaises(ValueError): buddies.rename(self.bid, {'name':value})
        self.assertEqual(buddies.public(buddies.get(self.bid))['name'], '<Sam & office>')

    def test_invite_and_join_save_own_names_without_putting_them_in_invitation(self):
        with mock.patch.object(buddies, 'relay_call', return_value={'ok':True}):
            result = buddies.invite({'name':'My friend', 'share_all':False})
        self.assertEqual(result['buddy']['name'], 'My friend')
        data = json.loads(wire.decode(result['code'].split('.',1)[1]))
        self.assertEqual(data['name'], config.get('host')['instance_name'])
        self.assertNotIn('nickname', data)
        db.x('DELETE FROM buddies WHERE id=?', (result['buddy']['id'],))
        joined = buddies.join({'code':result['code'], 'name':'Friend’s NAS'})
        self.assertEqual(joined['name'], 'Friend’s NAS')

    def test_upgrade_keeps_existing_connections_and_defaults_to_the_old_name(self):
        import sqlite3
        path = config.path('old-buddies.db')
        connection = sqlite3.connect(path)
        for schema in db.SCHEMA[:13]: connection.executescript(schema)
        connection.execute("INSERT INTO meta(key,value) VALUES('schema','13')")
        row = {k:v for k,v in self.buddy.items() if k not in ('nickname','kind')}
        connection.execute('INSERT INTO buddies ('+','.join(row)+') VALUES ('+','.join('?' for _ in row)+')', list(row.values()))
        connection.commit(); connection.close()
        db.init(path)
        migrated = buddies.get(self.bid)
        self.assertEqual(migrated['nickname'], '')
        self.assertEqual(migrated['kind'], 'buddy')
        self.assertEqual(buddies.public(migrated)['name'], 'My buddy')
        self.assertEqual(migrated['private_key'], self.buddy['private_key'])

    def test_buddy_jobs_have_their_own_lane_so_long_copies_cannot_block_download_imports(self):
        copy_id=jobs.enqueue('BuddyTransfer',{'transfer_id':1})
        check_id=jobs.enqueue('CheckDownloads')
        self.assertEqual(jobs._claim(False)['id'],check_id)
        self.assertIsNone(jobs._claim(False))
        self.assertEqual(jobs._claim(True)['id'],copy_id)
        self.assertIsNone(jobs._claim(True))

    def test_sharing_nothing_selected_artists_and_entire_library_are_enforced_server_side(self):
        db.update('buddies',self.bid,{'share_all':0})
        self.assertEqual(buddies.serve_request(self.buddy,'catalog',{})['total'],0)
        with self.assertRaises(ValueError): buddies.serve_request(self.buddy,'album',{'id':self.album})
        db.update('buddies',self.bid,{'artist_ids':json.dumps([self.artist])})
        self.assertEqual(buddies.serve_request(self.buddy,'catalog',{})['total'],1)
        album=buddies.serve_request(self.buddy,'album',{'id':self.album})
        self.assertEqual(len(album['tracks']),3)
        self.assertNotIn(self.temp.name,json.dumps(album))
        for forbidden in ('filesystem','config','delete','shell','fetch'):
            with self.assertRaises(ValueError): buddies.serve_request(self.buddy,forbidden,{'path':self.temp.name})
        db.update('buddies',self.bid,{'share_all':1,'artist_ids':'[]'})
        self.assertEqual(buddies.serve_request(self.buddy,'catalog',{})['total'],1)

    def test_permissions_are_rechecked_for_each_file_chunk(self):
        m=buddies.serve_request(self.buddy,'manifest',{'id':self.album,'tracks':[self.tracks[0]]})
        args={'id':self.tracks[0],'offset':0,'sha256':m['files'][0]['sha256']}
        self.assertTrue(buddies.serve_request(self.buddy,'chunk',args)['data'])
        db.update('buddies',self.bid,{'share_all':0})
        with self.assertRaises(ValueError): buddies.serve_request(self.buddy,'chunk',args)

    def test_symlinks_cannot_escape_the_library(self):
        outside=Path(config.path('private.flac'));outside.write_bytes(b'not shared')
        path=Path(self.paths[self.tracks[0]]);path.unlink()
        try:path.symlink_to(outside)
        except OSError:self.skipTest('symlink creation requires permission on this Windows host')
        with self.assertRaises(ValueError):buddies._file(self.buddy,self.tracks[0])

    def test_absolute_file_paths_outside_the_library_and_metadata_injection_are_refused(self):
        outside=Path(config.path('private.flac'));outside.write_bytes(b'private')
        tid=self.tracks[0]
        db.x('UPDATE track_files SET path=? WHERE id=(SELECT track_file_id FROM tracks WHERE id=?)',(str(outside),tid))
        with self.assertRaises(ValueError):buddies._file(self.buddy,tid)
        for field,value in [('id','1" onload="alert(1)'),('mbid','../../config'),('number',-1)]:
            album=buddies.serve_request(self.buddy,'album',{'id':self.album});album['tracks'][0][field]=value
            with self.assertRaises(ValueError):buddies.clean_remote('album',album)

    def test_invitation_is_expiring_and_uses_a_separate_relay_capability(self):
        with mock.patch.object(buddies,'relay_call',return_value={'ok':True}):result=buddies.invite({'share_all':False,'artist_ids':[self.artist]})
        invitation=json.loads(wire.decode(result['code'].split('.',1)[1]))
        owner=db.q1('SELECT * FROM buddies WHERE id=?',(result['buddy']['id'],))
        self.assertNotEqual(invitation['token'],owner['relay_token'])
        self.assertNotIn(owner['private_key'],result['code']);self.assertLess(invitation['expires'],time.time()+86401)
        self.assertEqual(result['buddy']['artist_ids'],[self.artist])
        with self.assertRaises(ValueError):buddies.join({'code':result['code']})
        invitation['expires']=time.time()-1
        with self.assertRaises(ValueError):buddies.join({'code':'audarr-buddy-v1.'+wire.encode(json.dumps(invitation).encode())})

    def test_unreviewed_relay_cannot_be_selected_by_an_invitation(self):
        private,pub=wire.keypair()
        data={'v':1,'room':'c'*64,'token':'g'*43,'secret':wire.encode(os.urandom(32)),'public':pub,
              'expires':time.time()+3600,'relay':'https://unexpected.example'}
        with self.assertRaisesRegex(ValueError,'different relay'):buddies.join({'code':'audarr-buddy-v1.'+wire.encode(json.dumps(data).encode())})
        for url in ('http://relay.example','https://user:password@relay.example','https://relay.example/path','https://relay.example?token=secret','https://relay.example:444'):
            with self.assertRaises(ValueError):buddies.validate_relay(url)

    def test_relay_registration_identifies_audarr_and_keeps_credentials_out_of_urls(self):
        response=mock.MagicMock();response.__enter__.return_value.read.return_value=b'{"ok":true}'
        opener=mock.Mock();opener.open.return_value=response
        with mock.patch.object(buddies.urllib.request,'build_opener',return_value=opener):buddies.relay_call(self.buddy,'register')
        request=opener.open.call_args.args[0]
        self.assertEqual(request.get_header('User-agent'),buddies.USER_AGENT)
        self.assertNotIn(self.buddy['relay_token'],request.full_url)
        self.assertNotIn(self.buddy['guest_token'],request.full_url)

    def test_outbound_websockets_identify_audarr_and_keep_tls_verification(self):
        import websocket
        connection=buddies.Connection(self.bid);socket=mock.Mock()
        def end():connection.stop.set();return b''
        socket.recv.side_effect=end
        with mock.patch.object(websocket,'create_connection',return_value=socket) as connect:connection.run()
        options=connect.call_args.kwargs
        self.assertEqual(options['header']['User-Agent'],buddies.USER_AGENT)
        self.assertNotIn('sslopt',options)
        self.assertEqual(options['redirect_limit'],0)

    def test_pairing_waits_for_owner_approval_and_pins_first_request(self):
        db.update('buddies',self.bid,{'status':'inviting','peer_public':None})
        connection=buddies.Connection(self.bid)
        self.addCleanup(connection.pool.shutdown,wait=True)
        hello=wire.seal(self.peer,{'kind':'hello','public':wire.public(self.peer['private_key']),'name':'Friend'},pairing=True)
        connection.receive(hello)
        self.assertEqual(buddies.get(self.bid)['status'],'pending')
        with self.assertRaises(ValueError):buddies.serve_request(self.buddy,'catalog',{})
        evil_private,evil_pub=wire.keypair()
        connection.receive(wire.seal({**self.peer,'private_key':evil_private},{'kind':'hello','public':evil_pub,'name':'Other'},pairing=True))
        self.assertEqual(buddies.get(self.bid)['peer_public'],self.buddy['peer_public'])
        buddies.approve(self.bid);self.assertEqual(buddies.get(self.bid)['status'],'active')

    def _receiver(self, selected):
        manifest=buddies.serve_request(self.buddy,'manifest',{'id':self.album,'tracks':selected})
        db.x('DELETE FROM artists')
        def remote(_bid,method,args):
            if method=='manifest':return copy.deepcopy(manifest)
            if method=='chunk':
                with open(self.paths[args['id']],'rb') as stream:
                    stream.seek(args['offset']);return {'offset':args['offset'],'data':base64.b64encode(stream.read(buddies.CHUNK)).decode()}
            raise AssertionError(method)
        return manifest,remote

    def test_manual_selected_song_copy_adds_unmonitored_metadata_and_imports_only_that_song(self):
        manifest,remote=self._receiver([self.tracks[1]])
        with mock.patch.object(buddies,'request',side_effect=remote):
            result=buddies.queue_transfer(self.bid,{**self.settings,'album_id':self.album,'track_ids':[self.tracks[1]]})
            self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files')['n'],0)
            buddies.run_transfer(result['id'])
        row=db.q1('SELECT * FROM buddy_transfers WHERE id=?',(result['id'],))
        self.assertEqual(row['status'],'completed',row['message'])
        self.assertEqual([f['tag_title'] for f in db.q('SELECT * FROM track_files')],['Noon'])
        self.assertEqual(db.q1('SELECT monitored,monitor_new FROM artists'),{'monitored':0,'monitor_new':'none'})
        self.assertEqual(db.q1('SELECT monitored FROM albums')['monitored'],0)
        self.assertFalse(db.q("SELECT * FROM commands WHERE name IN ('AlbumSearch','ArtistSearch')"))
        self.assertTrue(all(Path(p).exists() for p in self.paths.values()))

    def test_interrupted_copy_resumes_at_verified_partial_file_offset(self):
        manifest,remote=self._receiver([self.tracks[1]]);offsets=[];failed=[False]
        def interrupted(bid,method,args):
            if method=='chunk':
                offsets.append(args['offset'])
                if args['offset']>0 and not failed[0]:failed[0]=True;raise buddies.BuddyDisconnected('Connection interrupted')
            return remote(bid,method,args)
        with mock.patch.object(buddies,'request',side_effect=interrupted):
            tid=buddies.queue_transfer(self.bid,{**self.settings,'album_id':self.album,'track_ids':[self.tracks[1]]})['id']
            buddies.run_transfer(tid);self.assertEqual(db.q1('SELECT status FROM buddy_transfers WHERE id=?',(tid,))['status'],'waiting')
            # No Resume click: a fresh encrypted peer heartbeat schedules recovery.
            db.update('buddy_transfers',tid,{'updated':db.now()-15})
            db.update('buddies',self.bid,{'last_seen':db.now()})
            with mock.patch.dict(buddies._connections,{self.bid:mock.Mock(online=True)}):
                buddies._resume_waiting();buddies._resume_waiting()
            self.assertEqual(len(db.q("SELECT id FROM commands WHERE name='BuddyTransfer' AND status='queued'")),1)
            jobs.run_queued()
        self.assertEqual(offsets.count(0),1)
        self.assertEqual(db.q1('SELECT status FROM buddy_transfers WHERE id=?',(tid,))['status'],'completed')

    def test_auto_resume_recovers_legacy_disconnect_but_keeps_import_and_permission_blocks(self):
        manifest,remote=self._receiver([self.tracks[0]])
        with mock.patch.object(buddies,'request',side_effect=remote):
            tid=buddies.queue_transfer(self.bid,{**self.settings,'album_id':self.album,'track_ids':[self.tracks[0]]})['id']
        db.x("UPDATE commands SET status='completed' WHERE name='BuddyTransfer'")
        db.update('buddies',self.bid,{'last_seen':db.now()})
        with mock.patch.dict(buddies._connections,{self.bid:mock.Mock(online=True)}):
            for message in ('Not enough free disk space for this transfer','This item is unavailable, changed, or no longer shared.'):
                db.update('buddy_transfers',tid,{'status':'blocked','message':message,'updated':db.now()-15})
                buddies._resume_waiting()
                self.assertFalse(db.q("SELECT id FROM commands WHERE status='queued' AND name='BuddyTransfer'"))
            db.update('buddy_transfers',tid,{'message':'Buddy disconnected. Resume when they are back online.'})
            db.update('buddies',self.bid,{'last_seen':db.now()-100})
            buddies._resume_waiting()
            self.assertEqual(db.q1('SELECT status FROM buddy_transfers WHERE id=?',(tid,))['status'],'waiting')
            self.assertFalse(db.q("SELECT id FROM commands WHERE status='queued' AND name='BuddyTransfer'"))
            db.update('buddies',self.bid,{'last_seen':db.now()});buddies._resume_waiting()
            self.assertEqual(len(db.q("SELECT id FROM commands WHERE status='queued' AND name='BuddyTransfer'")),1)

    def test_request_distinguishes_transport_failures_from_remote_denial(self):
        connection=buddies.Connection(self.bid);self.addCleanup(connection.pool.shutdown,wait=True)
        with self.assertRaises(buddies.BuddyDisconnected):connection.request('ping',{})
        connection.online=True
        with mock.patch.object(connection,'send'),mock.patch.object(connection,'close') as close:
            with self.assertRaises(buddies.BuddyDisconnected):connection.request('ping',{},timeout=0)
            close.assert_called_once()
        self.assertEqual(connection.pending,{})
        def reply(body):
            event,result=connection.pending[body['id']];result.update(error='No longer shared');event.set()
        with mock.patch.object(connection,'send',side_effect=reply):
            with self.assertRaises(buddies.BuddyUnavailable):connection.request('ping',{})

    def test_silent_half_open_socket_is_closed_and_retried(self):
        import websocket
        connection=buddies.Connection(self.bid);clock=[100.0];socket=mock.Mock()
        def timeout():clock[0]+=80;raise websocket.WebSocketTimeoutException()
        socket.recv.side_effect=timeout
        with mock.patch.object(websocket,'create_connection',return_value=socket), \
                mock.patch.object(buddies.time,'monotonic',side_effect=lambda:clock[0]), \
                mock.patch.object(connection.stop,'wait',return_value=True):
            connection.run()
        self.assertFalse(connection.online);socket.close.assert_called()
        self.assertEqual(socket.recv.call_count,1)

    def test_duplicate_requests_do_not_queue_the_same_album_twice(self):
        manifest,remote=self._receiver([self.tracks[0]])
        with mock.patch.object(buddies,'request',side_effect=remote):
            body={**self.settings,'album_id':self.album,'track_ids':[self.tracks[0]]}
            buddies.queue_transfer(self.bid,body)
            with self.assertRaisesRegex(ValueError,'already has'):buddies.queue_transfer(self.bid,body)

    def test_cancellation_cleans_only_staging_and_keeps_original_music(self):
        manifest,remote=self._receiver([self.tracks[0]])
        with mock.patch.object(buddies,'request',side_effect=remote):tid=buddies.queue_transfer(self.bid,{**self.settings,'album_id':self.album,'track_ids':[self.tracks[0]]})['id']
        stage=Path(buddies._staging(tid));stage.mkdir(parents=True);(stage/'part.flac').write_bytes(b'partial')
        buddies.cancel_transfer(tid);buddies.run_transfer(tid)
        self.assertFalse(stage.exists());self.assertTrue(all(Path(p).exists() for p in self.paths.values()))

    def test_bad_checksum_is_blocked_and_never_imported(self):
        manifest,remote=self._receiver([self.tracks[0]])
        def corrupt(bid,method,args):
            r=remote(bid,method,args)
            if method=='chunk':
                data=base64.b64decode(r['data']);r['data']=base64.b64encode(b'x'*len(data)).decode()
            return r
        with mock.patch.object(buddies,'request',side_effect=corrupt):
            tid=buddies.queue_transfer(self.bid,{**self.settings,'album_id':self.album,'track_ids':[self.tracks[0]]})['id'];buddies.run_transfer(tid)
        self.assertEqual(db.q1('SELECT status FROM buddy_transfers WHERE id=?',(tid,))['status'],'blocked')
        self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_manifest_rejects_unselected_files_paths_and_huge_files(self):
        original=buddies.serve_request(self.buddy,'manifest',{'id':self.album,'tracks':[self.tracks[0]]})
        for field,value in [('track_id',99999),('ext','../../exe'),('size',buddies.MAX_FILE+1),('sha256','bad')]:
            invalid=copy.deepcopy(original);invalid['files'][0][field]=value
            with self.assertRaises(ValueError):buddies._validate_manifest(invalid,self.album,[self.tracks[0]])

    def test_revocation_blocks_both_browsing_and_new_transfers(self):
        with mock.patch.object(buddies,'relay_call',side_effect=ValueError('offline')):buddies.revoke(self.bid)
        with self.assertRaises(ValueError):buddies.serve_request(self.buddy,'catalog',{})
        with self.assertRaises(ValueError):buddies.queue_transfer(self.bid,{})

    def test_revocation_schedules_cleanup_of_an_offline_partial_copy(self):
        manifest,remote=self._receiver([self.tracks[0]])
        with mock.patch.object(buddies,'request',side_effect=remote):tid=buddies.queue_transfer(self.bid,{**self.settings,'album_id':self.album,'track_ids':[self.tracks[0]]})['id']
        stage=Path(buddies._staging(tid));stage.mkdir(parents=True);(stage/'part.flac').write_bytes(b'partial')
        db.update('buddy_transfers',tid,{'status':'waiting'})
        with mock.patch.object(buddies,'relay_call',side_effect=ValueError('offline')):buddies.revoke(self.bid)
        jobs.run_queued()
        self.assertFalse(stage.exists())


if __name__=='__main__':unittest.main()
