import base64
import hashlib
import io
import json
import unittest
from unittest import mock
from PIL import Image
import test_buddies as fixtures
from audarr import api, buddies, buddy_avatar, buddy_wire, db, jobs


def png(size=(400,200)):
    out=io.BytesIO();Image.new('RGB',size,(25,170,110)).save(out,'PNG');return base64.b64encode(out.getvalue()).decode()


class BuddyAvatars(unittest.TestCase):
    setUp=fixtures.BuddyTests.setUp
    tearDown=fixtures.BuddyTests.tearDown

    def test_uploaded_image_is_normalized_and_square_profile_survives_db_backup(self):
        preview=buddy_avatar.preview({'image':png()})
        self.assertEqual((preview['width'],preview['height']),(400,200))
        result=buddy_avatar.save({'image':png()})
        raw=buddy_avatar.image()
        self.assertEqual(Image.open(io.BytesIO(raw)).size,(256,256))
        self.assertEqual(result['avatar_hash'],hashlib.sha256(raw).hexdigest())
        self.assertNotIn('image',json.dumps(buddy_avatar.profile()))
        import sqlite3,tempfile,os
        with tempfile.TemporaryDirectory() as folder:
            backup=sqlite3.connect(os.path.join(folder,'copy.db'));db.conn().backup(backup)
            self.assertEqual(backup.execute('SELECT image FROM buddy_avatars WHERE buddy_id=0').fetchone()[0],raw);backup.close()

    def test_encrypted_profile_propagates_changes_and_removal_only_after_approval(self):
        buddy_avatar.save({'image':png()});packet=buddy_avatar.packet()
        connection=buddies.Connection(self.bid);self.addCleanup(connection.pool.shutdown,wait=False)
        sealed=buddy_wire.seal(self.peer,packet);self.assertNotIn(b'avatar_hash',sealed)
        db.update('buddies',self.bid,{'status':'pending'})
        connection.receive(sealed);self.assertIsNone(buddy_avatar.image(self.bid))
        db.update('buddies',self.bid,{'status':'active'})
        connection.receive(buddy_wire.seal(self.peer,packet))
        self.assertEqual(buddy_avatar.image(self.bid),buddy_avatar.image())
        self.assertEqual(buddies.public(buddies.get(self.bid))['avatar_hash'],packet['avatar_hash'])
        buddy_avatar.remove();connection.receive(buddy_wire.seal(self.peer,buddy_avatar.packet()))
        self.assertIsNone(buddy_avatar.image(self.bid))

    def test_remote_rejects_wrong_hash_non_jpeg_oversize_or_wrong_dimensions(self):
        raw=base64.b64decode(png((256,256)));data=base64.b64encode(raw).decode()
        for body in ({'avatar_hash':'a'*64,'avatar':data},
                     {'avatar_hash':hashlib.sha256(raw).hexdigest(),'avatar':data},
                     {'avatar_hash':'a'*64,'avatar':'x'*100000},
                     {'avatar_hash':'../etc','avatar':data}):
            with self.subTest(body=body['avatar_hash']):
                with self.assertRaises(ValueError):buddy_avatar.receive(self.bid,body)
        self.assertIsNone(buddy_avatar.image(self.bid))

    def test_peer_reconnect_requests_profile_even_when_our_socket_did_not_reconnect(self):
        buddy_avatar.save({'image':png()})
        connection=buddies.Connection(self.bid);self.addCleanup(connection.pool.shutdown,wait=False)
        with mock.patch.object(connection,'send') as send:
            connection.receive(buddy_wire.seal(self.peer,{'kind':'profile_request'}))
            send.assert_called_once_with(buddy_avatar.packet())
            send.reset_mock();db.update('buddies',self.bid,{'status':'pending'})
            connection.receive(buddy_wire.seal(self.peer,{'kind':'profile_request'}))
            send.assert_not_called()

    def test_revoke_denies_avatar_api_even_if_the_image_was_cached(self):
        buddy_avatar.save({'image':png()});buddy_avatar.receive(self.bid,buddy_avatar.packet())
        self.assertEqual(api.buddy_avatar_peer(None,{},None,str(self.bid))[1],'image/jpeg')
        buddies.revoke(self.bid)
        self.assertIsNone(buddy_avatar.image(self.bid))
        with self.assertRaises(ValueError):api.buddy_avatar_peer(None,{},None,str(self.bid))

    def test_url_preview_uses_existing_public_address_validation_and_bad_inputs_fail(self):
        with mock.patch.object(buddy_avatar.artwork,'fetch_image',return_value=base64.b64decode(png())) as fetch:
            self.assertTrue(buddy_avatar.preview({'url':'https://images.example/avatar.png'})['image'].startswith('data:image/jpeg'))
            fetch.assert_called_once()
        for body in ({},{'image':'invalid!!'},{'image':'x','url':'https://example.com/x'},{'image':'x'*12000000}):
            with self.assertRaises(ValueError):buddy_avatar.preview(body)

    def test_protocol_packet_has_no_profile_secrets(self):
        buddy_avatar.save({'image':png()})
        self.assertEqual(set(buddy_avatar.packet()),{'kind','avatar_hash','avatar'})
        with self.assertRaises(ValueError):buddies.serve_request(self.buddy,'profile',{'image':png()})
