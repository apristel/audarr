import json
import tempfile
import time
import unittest
from unittest import mock

from audarr import config, db, discover, music_sources
from audarr.__main__ import seed

ART = '3d2b98e5-556f-4451-a3ff-c50ea18d57cb'
OTHER = '66c662b6-6e2f-4930-8610-912e24c63ed1'


class Discovery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-discover-')
        self.addCleanup(self.temp.cleanup)
        config.CONFIG_DIR = self.temp.name
        config.load(); db.init(config.path('audarr.db')); seed()
        self.addCleanup(self.close_db)
        self.status = mock.patch.object(music_sources, 'status', return_value={'connected': False})
        self.status.start(); self.addCleanup(self.status.stop)
        self.thread = mock.patch.object(discover.threading, 'Thread')
        self.thread.start(); self.addCleanup(self.thread.stop)
        discover._states.clear(); discover._running.clear()

    def close_db(self):
        db.conn().close(); db._local.c = None

    def add_artist(self):
        return db.insert('artists', {'mbid': ART, 'name': 'Aerosmith', 'path': '/music/Aerosmith',
                                     'aliases': '["Aero Alias"]', 'extra_names': '[]'})

    def playlist(self):
        music_sources.import_collections([{'id': 'p', 'title': 'Favorites', 'tracks': [
            {'title': 'One', 'artists': ['New Artist']}, {'title': 'Two', 'artists': ['new artist']},
            {'title': 'Three', 'artists': ['Aero Alias']}, {'title': 'Four', 'artists': []}]}])

    def card(self, name='AC/DC', mbid=OTHER):
        return dict(key=discover._key(name), name=name, mbid=mbid, reason='Because you like Aerosmith',
                    source='similar', seeds=['Aerosmith'], score=1)

    def test_saved_playlists_work_while_disconnected_and_exclude_library_aliases(self):
        self.add_artist(); self.playlist(); data = discover.feed()
        self.assertFalse(data['connected']); self.assertEqual(data['playlist_count'], 1)
        self.assertEqual(len(data['playlist']), 1); self.assertEqual(data['playlist'][0]['mentions'], 2)

    def test_empty_installation_needs_no_google_connection_or_external_calls(self):
        with mock.patch.object(discover, 'similar_artists') as provider:
            data = discover.feed()
        self.assertEqual(data['similar'], []); self.assertFalse(data['refreshing']); provider.assert_not_called()

    def test_known_artists_hidden_artists_and_cross_section_duplicates_are_filtered(self):
        self.add_artist(); self.playlist(); _, state = discover._state()
        state.update(similar=[self.card(), self.card('Aero Alias', ART), self.card('new artist')],
                     adventurous=[self.card(), self.card('Another Artist')])
        data = discover.feed(); self.assertEqual([a['name'] for a in data['similar']], ['AC/DC'])
        self.assertEqual([a['name'] for a in data['adventurous']], ['Another Artist'])
        discover.dismiss(discover._key('AC/DC'), 'AC/DC')
        self.assertEqual(discover.feed()['similar'], [])
        self.assertEqual(discover._preferences()['hidden'][discover._key('AC/DC')]['name'], 'AC/DC')
        discover.dismiss(discover._key('AC/DC'), 'AC/DC', False)
        self.assertEqual(discover.feed()['similar'][0]['name'], 'AC/DC')

    def test_provider_uses_canonical_artist_id_and_does_not_forward_credentials(self):
        with mock.patch.object(discover, 'http', return_value={OTHER: [{'similar_artist_name': 'AC/DC'}], ART: [{'similar_artist_name': 'Aerosmith'}], 'bad': []}) as http:
            rows = discover.similar_artists({'mbid': ART, 'name': 'Aerosmith'}, 'easy')
        self.assertEqual(len(rows), 1); self.assertEqual(rows[0]['mbid'], OTHER)
        self.assertIn('/1/lb-radio/artist/' + ART, http.call_args.args[0])
        self.assertNotIn('headers', http.call_args.kwargs)

    def test_provider_failure_preserves_cached_suggestions_and_releases_single_flight(self):
        path, state = discover._state(); state['similar'] = [self.card()]; discover._running.add(path)
        with mock.patch.object(discover, 'similar_artists', side_effect=RuntimeError('Offline')):
            discover._build(path, [{'mbid': ART, 'name': 'Aerosmith'}], 'signature')
        self.assertEqual(state['similar'][0]['name'], 'AC/DC'); self.assertEqual(state['errors'], 2)
        self.assertNotIn(path, discover._running)
        discover._states.clear(); self.assertEqual(discover._state()[1]['similar'][0]['name'], 'AC/DC')

    def test_preferences_and_discovery_do_not_add_monitor_or_queue_music(self):
        self.add_artist(); self.playlist(); before = db.q('SELECT * FROM artists')
        discover.seed(OTHER, 'AC/DC'); discover.feed(); discover.seed(OTHER, 'AC/DC', remove=True)
        self.assertEqual(db.q('SELECT * FROM artists'), before)
        self.assertEqual(db.q('SELECT * FROM commands'), []); self.assertEqual(db.q('SELECT * FROM downloads'), [])
        self.assertEqual(discover._preferences()['seeds'], [])

    def test_invalid_inputs_and_provider_identity_are_rejected(self):
        with self.assertRaises(ValueError): discover.seed('../secret', 'bad')
        with self.assertRaises(ValueError): discover.dismiss('incorrect-key', 'Artist')
        with self.assertRaises(ValueError): discover.detail('not-an-id')

    def test_repeated_reads_only_launch_one_background_refresh(self):
        self.add_artist()
        with mock.patch.object(discover.threading, 'Thread') as thread:
            self.assertTrue(discover.feed()['refreshing']); self.assertTrue(discover.feed()['refreshing'])
            self.assertEqual(thread.call_count, 1)

    def test_newly_added_artist_is_filtered_from_cached_results_immediately(self):
        _, state = discover._state(); state['similar'] = [self.card('Aerosmith', ART)]
        self.add_artist(); self.assertEqual(discover.feed()['similar'], [])

    def test_removing_custom_inspiration_stops_its_cached_recommendations(self):
        discover.seed(ART, 'Aerosmith'); _, state = discover._state(); state['similar'] = [self.card()]
        self.assertEqual(len(discover.feed()['similar']), 1)
        discover.seed(ART, 'Aerosmith', remove=True)
        self.assertEqual(discover.feed()['similar'], [])


if __name__ == '__main__':
    unittest.main()
