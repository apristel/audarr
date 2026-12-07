import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audarr import db, recognition


class RecognitionHistory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = str(Path(self.temp.name) / 'audarr.db')
        db.init(self.database)
        self.addCleanup(self.close_db)

    @staticmethod
    def close_db():
        db.conn().close()
        db._local.c = None

    def test_repeat_match_moves_to_top_and_preserves_known_album_after_restart(self):
        with patch.object(recognition.time, 'time_ns', side_effect=[1_000_000, 2_000_000, 3_000_000]):
            recognition.save_match({'title': 'First Song', 'artist': 'Artist', 'album': 'First Album'})
            first_id = recognition.history()['entries'][0]['id']
            recognition.save_match({'title': 'Second Song', 'artist': 'Artist', 'album': 'Other Album'})
            recognition.save_match({'title': 'first song', 'artist': 'ARTIST', 'album': ''})
        self.close_db()
        db.init(self.database)
        entries = recognition.history()['entries']
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]['id'], first_id)
        self.assertEqual(entries[0]['identified_at'], 3)
        self.assertEqual(recognition.saved_match(first_id)['album'], 'First Album')

    def test_history_cursor_keeps_entries_with_the_same_timestamp_in_order(self):
        count = recognition.HISTORY_PAGE_SIZE + 1
        with patch.object(recognition.time, 'time_ns', return_value=1_000_000):
            for index in range(count):
                recognition.save_match({'title': f'Song {index}', 'artist': 'Artist', 'album': 'Album'})
        page = recognition.history()
        cursor = tuple(map(int, page['next'].split(',')))
        last = recognition.history(cursor)
        ids = [entry['id'] for entry in page['entries'] + last['entries']]
        self.assertEqual(ids, sorted(set(ids), reverse=True))
        self.assertEqual(len(ids), count)
        self.assertIsNone(last['next'])
