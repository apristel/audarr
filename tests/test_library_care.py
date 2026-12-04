import copy
import os
from pathlib import Path
import unittest
from unittest import mock
import test_buddies as fixtures
from audarr import buddies, config, db, decision, editions, library_health, search, sync_source


class LibraryCareTests(unittest.TestCase):
    setUp = fixtures.BuddyTests.setUp
    tearDown = fixtures.BuddyTests.tearDown

    def test_health_detects_missing_empty_and_duplicates_without_modifying_music(self):
        Path(self.paths[self.tracks[0]]).unlink()
        Path(self.paths[self.tracks[1]]).write_bytes(b'')
        al=db.q1('SELECT * FROM albums WHERE id=?',(self.album,))
        before=db.q('SELECT * FROM tracks')
        result=library_health.scan();report=library_health.report()
        self.assertEqual(result['albums'],1)
        self.assertEqual(report['counts']['files'],2)
        self.assertEqual(report['counts']['missing'],1)
        self.assertEqual(db.q('SELECT * FROM tracks'),before)
        self.assertEqual(len(library_health.report(category='files')['records']),2)
        self.assertFalse(library_health.report(term='not in library')['records'])

    def test_unavailable_root_does_not_report_every_file_as_missing(self):
        db.update('root_folders',self.root,{'path':config.path('offline')})
        library_health.scan();r=library_health.report()
        self.assertEqual(r['counts']['storage'],1)
        self.assertNotIn('files',r['counts']);self.assertNotIn('missing',r['counts'])

    def test_duplicate_findings_are_review_only_and_custom_art_is_respected(self):
        from audarr import artwork
        original=db.q1('SELECT * FROM track_files LIMIT 1')
        db.update('track_files',original['id'],{'tag_title':'Dawn','tag_track':1})
        original.pop('id');original.update(path=config.path('duplicate.flac'),tag_title='Dawn',tag_track=1)
        Path(original['path']).write_bytes(b'a');db.insert('track_files',original)
        art=Path(artwork.path(db.q1('SELECT * FROM albums WHERE id=?',(self.album,))))
        art.parent.mkdir(parents=True);art.write_bytes(b'cover')
        library_health.scan();r=library_health.report()
        self.assertEqual(r['counts']['duplicates'],1);self.assertNotIn('artwork',r['counts'])
        self.assertTrue(Path(original['path']).exists())

    def evaluate(self,title,prefer='any',strict=False):
        return decision.evaluate({'title':title,'size':500_000_000}, {'name':'The Testers'},
             {'title':'First Album','edition_policy':{'prefer':prefer,'strict':strict}},
             {'items':['flac','mp3-320'],'cutoff':'flac'})

    def test_edition_preference_is_opt_in_and_strict_is_explicit(self):
        standard=self.evaluate('The Testers-First Album-WEB-FLAC-2020')
        deluxe=self.evaluate('The Testers-First Album-Deluxe-WEB-FLAC-2020','deluxe')
        self.assertTrue(standard.approved);self.assertTrue(deluxe.approved)
        self.assertGreater(deluxe.score,standard.score)
        strict=self.evaluate('The Testers-First Album-WEB-FLAC-2020','deluxe',True)
        self.assertFalse(strict.approved);self.assertIn('Edition does not match',strict.rejections[-1])
        self.assertEqual(editions.labels('Artist-Live-FLAC','Live'),[])
        self.assertTrue(self.evaluate('The Testers-First Album-Remaster-FLAC','any').approved)
        with self.assertRaises(ValueError):editions.policy({'prefer':'invented'})

    def test_search_explanation_contains_no_download_credentials(self):
        d=self.evaluate('The Testers-First Album-FLAC');d.release['download_url']='secret';d.release['guid']='secret'
        result=search.search_explanation({'title':'First Album'},{'name':'The Testers'},[d],[],
            [{'indexer':'Test','artist':'Artist','album':'Album','offset':100,'returned':10,'url':'secret'}],True)
        self.assertNotIn('secret',db.json_dumps(result));self.assertEqual(result['approved'],1)
        self.assertEqual(result['attempts'][0]['offset'],100)
        self.assertTrue(d.to_dict()['explanation']['reasons'])

    def test_buddy_upgrade_requires_known_better_quality_allowed_by_profile(self):
        album=buddies.serve_request(self.buddy,'album',{'id':self.album})
        for t in album['tracks']:t['quality']='flac-24'
        r=buddies.annotate_album(album)
        self.assertEqual(r['copy_summary']['upgrade'],3)
        r['tracks'][0]['quality']='mp3-128';r['tracks'][1]['quality']='unknown'
        r=buddies.annotate_album(r)
        self.assertFalse(r['tracks'][0]['upgrade_available']);self.assertFalse(r['tracks'][1]['upgrade_available'])

    def test_new_heartbeat_does_not_require_matching_app_version(self):
        old={'ok':True};self.assertEqual(buddies.clean_remote('ping',old),old)
        info=buddies.serve_request(self.buddy,'ping',{})
        self.assertEqual(info['buddy_protocol'],1)
        self.assertIn('sync-inventory-v1',info['capabilities'])
        connection=buddies.Connection(self.bid);self.addCleanup(connection.pool.shutdown,wait=False)
        connection.receive(buddies.wire().seal(self.peer,{'kind':'response','id':'f'*32,
            'data':{**info,'version':'99.0.0'}}))
        self.assertEqual(connection.peer_info['version'],'99.0.0')
        self.assertEqual(buddies.serve_request(self.buddy,'catalog',{})['total'],1)

    def test_sync_computers_are_explicit_and_cannot_be_used_as_buddysync_sources(self):
        from audarr import buddy_sync,buddy_search
        with self.assertRaises(ValueError):buddies.invite({'kind':'sync','share_all':False})
        with mock.patch.object(buddies,'relay_call',return_value={'ok':True}):
            invite=buddies.invite({'name':'Offsite mirror','kind':'sync','share_all':True})
        self.assertEqual(invite['buddy']['kind'],'sync')
        db.update('buddies',self.bid,{'kind':'sync'})
        with self.assertRaisesRegex(ValueError,'do not share'):buddy_sync.save(self.bid,{'enabled':True,'scope':'all','settings':self.settings})
        self.assertEqual(buddy_search.connected('Testers')['buddies'],[])

    def test_sync_source_inventory_fails_closed_for_missing_files_and_limited_sharing(self):
        sync_source._build(self.buddy)
        r=sync_source.request(self.buddy,'sync_inventory',{})
        self.assertEqual(r['state'],'ready');self.assertEqual(r['total'],3)
        self.assertNotIn('_source',db.json_dumps(r))
        f=r['files'][0]
        manifest=sync_source.request(self.buddy,'sync_manifest',{'snapshot':r['snapshot'],'key':f['key']})
        self.assertEqual(len(manifest['sha256']),64)
        db.update('buddies',self.bid,{'share_all':0})
        with self.assertRaises(ValueError):sync_source.request(self.buddy,'sync_inventory',{'snapshot':r['snapshot']})
        db.update('buddies',self.bid,{'share_all':1})
        Path(self.paths[self.tracks[0]]).unlink();sync_source._build(self.buddy)
        r=sync_source.request(self.buddy,'sync_inventory',{})
        self.assertEqual(r['state'],'ready');self.assertFalse(r['healthy']);self.assertEqual(r['source_warnings'],1)
