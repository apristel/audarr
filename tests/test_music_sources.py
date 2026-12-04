import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from audarr import api, config, db, importer, metadata, music_sources, search, youtube_oauth
from audarr.__main__ import seed


class MusicFeatures(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-songs-')
        self.addCleanup(self.temp.cleanup)
        config.CONFIG_DIR = self.temp.name
        config.load()
        config.get('media').update(import_mode='copy', set_permissions=False, skip_free_space_check=True)
        db.init(config.path('audarr.db'))
        self.addCleanup(self.close_db)
        seed()
        self.artist = db.insert('artists', {'mbid': 'test-artist', 'name': 'Test Artist',
                                           'path': config.path('library', 'Test Artist'),
                                           'quality_profile_id': 1, 'metadata_profile_id': 1})
        self.album = db.insert('albums', {'artist_id': self.artist, 'mbid': 'test-album', 'title': 'First Album',
                                         'album_type': 'Album', 'track_count': 3, 'release_date': '2020',
                                         'release_mbid': 'edition'})
        self.track_ids = [db.insert('tracks', {'album_id': self.album, 'mbid': 'recording-' + title,
                                              'number': i, 'title': title})
                          for i, title in enumerate(('Dawn', 'Noon', 'Dusk'), 1)]
        self.source = Path(config.path('download'))
        self.source.mkdir()
        for title in ('Dawn', 'Noon', 'Dusk'):
            (self.source / (title + '.flac')).write_bytes(b'test-audio')

    def close_db(self):
        db.conn().close()
        db._local.c = None

    def selected(self, *positions):
        return [db.q1('SELECT id,mbid,medium,number,title FROM tracks WHERE id=?', (self.track_ids[i],))
                for i in positions]

    def test_partial_import_keeps_only_selected_song(self):
        result = importer.import_album(self.album, str(self.source), selected_tracks=self.selected(1))
        self.assertEqual(result['imported'], 1)
        self.assertEqual([r['tag_title'] for r in db.q('SELECT * FROM track_files')], ['Noon'])
        self.assertEqual(len(list(self.source.glob('*.flac'))), 3)

    def test_multiple_selected_songs(self):
        result = importer.import_album(self.album, str(self.source), selected_tracks=self.selected(0, 2))
        self.assertEqual(result['imported'], 2)
        self.assertEqual({r['tag_title'] for r in db.q('SELECT * FROM track_files')}, {'Dawn', 'Dusk'})

    def test_completed_download_uses_its_saved_selection(self):
        config.get('download')['remove_completed'] = False
        did = db.insert('downloads', {'album_id': self.album, 'artist_id': self.artist, 'client_id': 1,
                                     'download_id': '123', 'title': 'Release', 'status': 'queued',
                                     'selected_tracks': json.dumps(self.selected(1))})
        cli = mock.Mock()
        cli.status.return_value = {'123': {'state': 'completed', 'path': str(self.source)}}
        with mock.patch('audarr.search.clients.get', return_value=({'settings': '{}', 'name': 'NZBGet'}, cli)), \
             mock.patch('audarr.search.notify.send'):
            search.check_downloads()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?', (did,))['status'], 'imported')
        self.assertEqual([f['tag_title'] for f in db.q('SELECT tag_title FROM track_files')], ['Noon'])

    def test_missing_selected_song_blocks_everything_even_with_force(self):
        (self.source / 'Dusk.flac').unlink()
        for force in (False, True):
            with self.assertRaises(importer.ImportBlocked):
                importer.import_album(self.album, str(self.source), selected_tracks=self.selected(0, 2), force=force)
        self.assertFalse(db.q('SELECT * FROM track_files'))

    def test_tracklist_changes_do_not_select_different_song(self):
        selection = self.selected(0)
        db.update('tracks', self.track_ids[0], {'title': 'Different song'})
        with self.assertRaises(importer.ImportBlocked):
            importer.import_album(self.album, str(self.source), selected_tracks=selection)

    def test_ordinary_album_import_still_imports_whole_album(self):
        self.assertEqual(importer.import_album(self.album, str(self.source))['imported'], 3)

    def test_partial_download_remembers_selection_and_does_not_monitor(self):
        db.update('albums', self.album, {'monitored': 0})
        row = {'id': 1, 'name': 'NZBGet', 'kind': 'nzbget', 'settings': '{}'}
        cli = mock.Mock()
        cli.add.return_value = '123'
        with mock.patch('audarr.search.clients.first_enabled', return_value=(row, cli)), \
             mock.patch('audarr.search.indexers.download_nzb', return_value=b'nzb'), \
             mock.patch('audarr.search.notify.send'):
            search.grab(self.album, {'title': 'Test release'}, track_ids=[self.track_ids[0]])
        download = db.q1('SELECT * FROM downloads')
        self.assertEqual(db.jload(download['selected_tracks'])[0]['title'], 'Dawn')
        self.assertFalse(db.q1('SELECT monitored FROM albums')['monitored'])

    def test_invalid_selection_never_contacts_client(self):
        with mock.patch('audarr.search.clients.first_enabled') as client:
            for selection in ([], [999], ['1']):
                with self.assertRaises(ValueError):
                    search.grab(self.album, {'title': 'Release'}, track_ids=selection)
            client.assert_not_called()

    def test_failed_song_download_never_searches_for_whole_album(self):
        did = db.insert('downloads', {'album_id': self.album, 'artist_id': self.artist, 'status': 'queued',
                                     'selected_tracks': json.dumps(self.selected(0)), 'title': 'Release'})
        with mock.patch('audarr.search.search_album') as retry, mock.patch('audarr.search.notify.send'):
            search._fail(db.q1('SELECT * FROM downloads WHERE id=?', (did,)), 'failed')
            retry.assert_not_called()
        self.assertFalse(db.q("SELECT * FROM commands WHERE name='AlbumSearch'"))

    def test_playlist_import_deduplicates_without_downloads_or_monitoring(self):
        payload = [{'id': 'LM', 'title': 'Liked songs', 'tracks': [
            {'title': 'Dawn', 'artists': [{'name': 'Test Artist'}], 'album': {'name': 'First Album'},
             'videoId': 'abc', 'feedbackTokens': {'secret': 'must-not-be-saved'}},
            {'title': 'Dawn', 'artists': [{'name': 'Wrong Artist'}]},
        ]}]
        with mock.patch('audarr.jobs.enqueue') as enqueue, mock.patch('audarr.search.grab') as grab:
            music_sources.import_collections(payload)
            music_sources.import_collections(payload)
            enqueue.assert_not_called()
            grab.assert_not_called()
        items = music_sources.collections()
        self.assertEqual(len(items), 1)
        tracks = music_sources.collection(items[0]['id'])['tracks']
        self.assertEqual(tracks[0]['matches'][0]['id'], self.track_ids[0])
        self.assertFalse(tracks[1]['matches'])
        self.assertNotIn('secret', db.q1('SELECT tracks FROM music_collections')['tracks'])

    def test_aliases_album_credits_and_version_labels_match_without_auto_selecting_proposals(self):
        db.update('artists', self.artist, {'aliases':json.dumps(['Former Name']), 'extra_names':json.dumps(['Stage Name'])})
        db.update('albums', self.album, {'artist_credit':'Artist & Friends'})
        music_sources.import_collections([{'id':'LM','tracks':[
            {'title':'Dawn','artists':['Former Name']},
            {'title':'Noon','artists':['Artist & Friends']},
            {'title':'Dusk (Official Music Video)','artists':['Stage Name']},
            {'title':'Dusk (Live)','artists':['Stage Name']},
        ]}])
        item = music_sources.collection(music_sources.collections()[0]['id'])
        self.assertEqual(item['tracks'][0]['matches'][0]['id'], self.track_ids[0])
        self.assertEqual(item['tracks'][1]['matches'][0]['id'], self.track_ids[1])
        self.assertFalse(item['tracks'][2]['matches'])
        self.assertEqual(item['tracks'][2]['suggested_matches'][0]['id'], self.track_ids[2])
        self.assertNotIn('suggested_matches', item['tracks'][3])
        self.assertIn({'credit':'Former Name','id':self.artist,'name':'Test Artist'}, item['artist_matches'])

    def test_known_artist_alias_lookup_works_without_remote_musicbrainz(self):
        db.update('artists', self.artist, {'aliases':json.dumps(['Former Name'])})
        with mock.patch.object(metadata, 'search_artist', side_effect=AssertionError('must stay local')):
            rows = api.artist_lookup(None, {'term':'Former Name', 'preferLocal':'true'}, None)
        self.assertEqual(rows[0]['in_library'], self.artist)
        self.assertEqual(rows[0]['name'], 'Test Artist')

    def test_album_art_prefers_local_png_and_does_not_query_external_sources(self):
        import base64
        folder = Path(config.path('library', 'Test Artist', 'First Album'));folder.mkdir(parents=True)
        image = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nWQAAAAASUVORK5CYII=')
        (folder/'cover.png').write_bytes(image)
        with mock.patch('audarr.api.library.album_folder_on_disk', return_value=str(folder)), \
             mock.patch('audarr.api.http') as http:
            result = api.cover_album(None, {}, None, self.album)
        self.assertEqual(result[:2], (image, 'image/png'));http.assert_not_called()

    def test_release_art_fallback_does_not_fetch_unneeded_deezer_art(self):
        from audarr.util import HttpError
        image = b'\xff\xd8\xff' + b'x'*600
        with mock.patch('audarr.api.http', side_effect=[HttpError('not found',404), (image,'image/jpeg')]) as http, \
             mock.patch.object(metadata, 'deezer_album_cover') as deezer:
            result = api.cover_album(None, {}, None, self.album)
        self.assertEqual(result[0], image)
        self.assertIn('/release-group/test-album/', http.call_args_list[0].args[0])
        self.assertIn('/release/edition/', http.call_args_list[1].args[0])
        deezer.assert_not_called()

    def test_deezer_art_requires_matching_artist_and_album(self):
        response = {'data':[
            {'artist':{'name':'Wrong Artist'},'title':'First Album','cover_xl':'wrong-artist'},
            {'artist':{'name':'Former Name'},'title':'First Album Live','cover_xl':'wrong-album'},
            {'artist':{'name':'Former Name'},'title':'First Album','cover_xl':'right-cover'},
        ]}
        with mock.patch.object(metadata,'http',return_value=response):
            self.assertEqual(metadata.deezer_album_cover(['Test Artist','Former Name'],'First Album'),'right-cover')

    def test_refresh_failure_preserves_snapshot(self):
        music_sources.import_collections([{'id': 'LM', 'title': 'Old likes', 'tracks': []}])
        Path(youtube_oauth.token_path()).write_text(json.dumps({'scope': youtube_oauth.SCOPE, 'provider': 'shared'}))
        fake = mock.Mock()
        fake.get_liked_songs.side_effect = RuntimeError('private cookie')
        with mock.patch('audarr.music_sources.client', return_value=fake):
            with self.assertRaises(ValueError) as error:
                music_sources.refresh()
        self.assertNotIn('private cookie', str(error.exception))
        self.assertEqual(music_sources.collections()[0]['title'], 'Old likes')

    def test_refresh_is_browse_only_and_disconnect_keeps_playlists(self):
        Path(youtube_oauth.token_path()).write_text(json.dumps({'scope': youtube_oauth.SCOPE, 'provider': 'shared'}))
        fake = mock.Mock()
        fake.get_liked_songs.return_value = {'tracks': []}
        fake.get_library_playlists.return_value = []
        with mock.patch('audarr.music_sources.client', return_value=fake), \
             mock.patch('audarr.jobs.enqueue') as enqueue:
            music_sources.refresh()
            enqueue.assert_not_called()
        music_sources.disconnect()
        self.assertFalse(os.path.exists(music_sources.auth_path()))
        self.assertEqual(len(music_sources.collections()), 1)

    def test_google_refresh_preserves_richer_imported_metadata_for_same_video(self):
        music_sources.import_collections([{'id': 'LM', 'title': 'Liked songs', 'tracks': [
            {'title': 'Dawn', 'artists': ['Test Artist'], 'album': 'First Album', 'videoId': 'song'}]}])
        Path(youtube_oauth.token_path()).write_text(json.dumps({'scope': youtube_oauth.SCOPE, 'provider': 'shared'}))
        fake = mock.Mock()
        fake.get_liked_songs.return_value = {'tracks': [
            {'title': 'Dawn (Official Video)', 'artists': [], 'videoId': 'song', 'isAvailable': False}]}
        fake.get_library_playlists.return_value = []
        with mock.patch('audarr.music_sources.client', return_value=fake):
            music_sources.refresh()
        track = music_sources.collection(music_sources.collections()[0]['id'])['tracks'][0]
        self.assertEqual((track['title'], track['artists'], track['album']), ('Dawn', ['Test Artist'], 'First Album'))
        self.assertFalse(track['available'])

    def test_cookie_auth_is_refused_instead_of_bypassing_read_only_permissions(self):
        with self.assertRaises(ValueError) as error:
            music_sources.connect({'Cookie': 'private-value', 'X-Goog-AuthUser': '0'})
        self.assertNotIn('private-value', str(error.exception))
        self.assertFalse(Path(music_sources.auth_path()).exists())
        Path(music_sources.auth_path()).write_text('{"cookie":"private-value"}')
        self.assertFalse(music_sources.status()['connected'])
        with self.assertRaises(ValueError):
            music_sources.client()
