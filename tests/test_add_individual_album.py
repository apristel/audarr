import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audarr import config, db, library, metadata
from audarr.__main__ import seed


class IndividualAlbumTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config.CONFIG_DIR = self.tmp.name
        config.load()
        db.init(config.path('audarr.db'))
        seed()
        root = db.insert('root_folders', {'path': self.tmp.name})
        self.artist = db.insert('artists', {'mbid': 'artist', 'name': 'Artist', 'path': str(Path(self.tmp.name) / 'Artist'), 'root_folder_id': root, 'metadata_profile_id': 1})
        self.live = {'mbid': 'live', 'title': 'Stop Making Sense', 'disambiguation': '', 'album_type': 'Album',
                     'secondary_types': ['Live', 'Soundtrack'], 'release_date': '1984', 'artist_credit': 'Artist'}

    def tearDown(self):
        db.conn().close()
        db._local.c = None
        self.tmp.cleanup()

    def test_selected_album_survives_profile_refresh_without_downloading(self):
        with patch.object(metadata, 'discography', return_value=[self.live]), patch.object(metadata, 'cover_url', return_value=''), patch.object(library, 'load_tracks'):
            album_id = library.add_artist_album(self.artist, 'live')
            self.assertEqual(library.add_artist_album(self.artist, 'live'), album_id)
        album = db.q1('SELECT * FROM albums WHERE id=?', (album_id,))
        self.assertEqual((album['pinned'], album['monitored']), (1, 0))
        self.assertEqual(db.q1('SELECT metadata_profile_id FROM artists WHERE id=?', (self.artist,))['metadata_profile_id'], 1)
        with patch.object(metadata, 'artist', return_value={'name': 'Artist'}), patch.object(metadata, 'discography', return_value=[]), patch.object(metadata, 'wikipedia_overview', return_value=''), patch.object(metadata, 'deezer_artist_image', return_value=''), patch.object(library, 'load_tracks'), patch.object(library, 'scan_artist'):
            library.refresh_artist(self.artist)
        self.assertIsNotNone(db.q1('SELECT id FROM albums WHERE id=?', (album_id,)))

    def test_rejects_album_not_in_artist_discography(self):
        with patch.object(metadata, 'discography', return_value=[self.live]):
            with self.assertRaises(ValueError):
                library.add_artist_album(self.artist, 'other')
        self.assertEqual(db.q('SELECT * FROM albums'), [])
