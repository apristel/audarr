"""MusicBrainz down: fail fast (circuit), serve saved answers, Deezer only as a clearly marked helper that never adds
anything by itself. No network: http is replaced."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from audarr import config, db  # noqa: E402

config.CONFIG_DIR = tempfile.mkdtemp(prefix='audarr-fb-')
config.load()
db.init(config.path('audarr.db'))
from audarr import library, metadata  # noqa: E402
from audarr.util import HttpError  # noqa: E402

DOWN = HttpError('cannot reach musicbrainz.org (timed out)', None)


def reset():
    metadata._breaker.clear()
    metadata._cache.clear()
    metadata._dz_cache.clear()


class Breaker(unittest.TestCase):
    def setUp(self):
        reset()

    def test_opens_then_fails_fast(self):
        with mock.patch.object(metadata, 'http', side_effect=DOWN) as h, mock.patch.object(metadata.time, 'sleep'):
            for _ in range(metadata.TRIP_AFTER):
                with self.assertRaises(HttpError):
                    metadata.search_artist('nobody at all')
            calls = h.call_count
            t = time.time()
            with self.assertRaises(HttpError) as cm:
                metadata.search_artist('anyone else')
            self.assertLess(time.time() - t, 0.5)
            self.assertEqual(h.call_count, calls)               # circuit open: MusicBrainz isn't even asked
            self.assertIn('trying again', str(cm.exception))
        self.assertFalse(metadata.mb_status()['ok'])

    def test_search_gives_up_quickly(self):
        with mock.patch.object(metadata, 'http', side_effect=DOWN) as h, mock.patch.object(metadata.time, 'sleep'):
            with self.assertRaises(HttpError):
                metadata.search_artist('x y z')
            self.assertEqual(h.call_count, 3)                   # 3 quick tries for a search (a person is waiting), not 4 slow ones
            self.assertEqual(h.call_args.kwargs.get('timeout'), 8)

    def test_saved_answer_used_while_down(self):
        ok = {'artists': [{'id': 'a' * 8 + '-0000-0000-0000-' + '0' * 12, 'name': 'Saved', 'score': 100}]}
        with mock.patch.object(metadata, 'http', return_value=ok):
            self.assertEqual(metadata.search_artist('saved')[0]['name'], 'Saved')
        for k in list(metadata._cache):                         # make the saved answer an hour old (not fresh)
            metadata._cache[k] = (time.time() - 3600, metadata._cache[k][1])
        with mock.patch.object(metadata, 'http', side_effect=DOWN), mock.patch.object(metadata.time, 'sleep'):
            self.assertEqual(metadata.search_artist('saved')[0]['name'], 'Saved')

    def test_recovers(self):
        with mock.patch.object(metadata, 'http', side_effect=DOWN), mock.patch.object(metadata.time, 'sleep'):
            for _ in range(metadata.TRIP_AFTER):
                with self.assertRaises(HttpError):
                    metadata.search_artist('q%d' % _)
        for b in metadata._breaker.values():
            b['until'] = 0                                     # the pause is over
        with mock.patch.object(metadata, 'http', return_value={'artists': []}):
            metadata.search_artist('back')
        self.assertTrue(metadata.mb_status()['ok'])

    def test_not_found_is_not_an_outage(self):
        with mock.patch.object(metadata, 'http', side_effect=HttpError('HTTP 404', 404)):
            for _ in range(5):
                with self.assertRaises(HttpError):
                    metadata._mb('artist/x', {})
        self.assertTrue(metadata.mb_status()['ok'])


class Deezer(unittest.TestCase):
    def setUp(self):
        reset()

    def fake(self, artists, albums):
        def h(url, **kw):
            if 'search/artist' in url:
                return {'data': artists}
            return {'data': albums}
        return h

    def test_new_albums_need_proof_of_identity(self):
        artists = [{'id': 1, 'name': 'Ryan Bingham', 'nb_fan': 10}]
        albums = [{'title': 'Junky Star', 'release_date': '2010-08-31', 'record_type': 'album'},
                  {'title': 'Mescalito', 'release_date': '2007-10-02', 'record_type': 'album'},
                  {'title': 'New One (Deluxe)', 'release_date': '2030-01-01', 'record_type': 'album'},
                  {'title': 'New One', 'release_date': '2030-01-01', 'record_type': 'album'},
                  {'title': 'A Single', 'release_date': '2030-02-01', 'record_type': 'single'}]
        with mock.patch.object(metadata, 'http', side_effect=self.fake(artists, albums)):
            new = metadata.deezer_new_albums('Ryan Bingham', ['Junky Star', 'Mescalito', 'Fear and Saturday Night'], '2026-05-15')
        self.assertEqual([n['title'] for n in new], ['New One'])        # editions folded, singles ignored
        reset()
        with mock.patch.object(metadata, 'http', side_effect=self.fake(artists, albums)):   # only ONE known title matches
            self.assertEqual(metadata.deezer_new_albums('Ryan Bingham', ['Junky Star', 'Something Else'], '2026-05-15'), [])
        reset()
        with mock.patch.object(metadata, 'http', side_effect=self.fake([{'id': 2, 'name': 'Ye Olde Band'}], albums)):
            self.assertEqual(metadata.deezer_new_albums('Ye', ['Junky Star', 'Mescalito'], '2000'), [])   # name must match exactly

    def test_deezer_errors_never_raise(self):
        with mock.patch.object(metadata, 'http', side_effect=HttpError('boom', None)):
            self.assertEqual(metadata.deezer_artists('anything'), [])
            self.assertEqual(metadata.deezer_new_albums('X', ['a', 'b'], '2000'), [])
        with mock.patch.object(metadata, 'http', return_value={'error': {'message': 'quota'}}):
            self.assertEqual(metadata.deezer_artists('anything'), [])

    def test_switch_off(self):
        config.get('metadata')['use_deezer_fallback'] = False
        try:
            with mock.patch.object(metadata, 'http', side_effect=AssertionError('must not call Deezer')):
                self.assertEqual(metadata.deezer_artists('anything'), [])
        finally:
            config.get('metadata')['use_deezer_fallback'] = True

    def test_release_seen_recorded_once(self):
        aid = db.insert('artists', {'mbid': 'm-1', 'name': 'Ryan Bingham', 'path': '/x', 'root_folder_id': 1, 'quality_profile_id': 1,
                                    'metadata_profile_id': 1, 'monitored': 1, 'added': time.time()})
        for t, d in (('Junky Star', '2010-08-31'), ('Mescalito', '2007-10-02')):
            db.insert('albums', {'artist_id': aid, 'mbid': 'rg-' + t, 'title': t, 'release_date': d, 'monitored': 1, 'added': time.time()})
        a = db.q1('SELECT * FROM artists WHERE id=?', (aid,))
        new = [{'title': 'New One', 'release_date': '2030-01-01', 'type': 'album'}]
        with mock.patch.object(metadata, 'deezer_new_albums', return_value=new):
            self.assertEqual(len(library.watch_new_releases(a)), 1)
            self.assertEqual(len(library.watch_new_releases(a)), 0)
        self.assertEqual(db.q1("SELECT COUNT(*) n FROM history WHERE event='releaseSeen' AND artist_id=?", (aid,))['n'], 1)


if __name__ == '__main__':
    unittest.main()
