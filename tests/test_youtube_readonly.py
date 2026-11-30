import unittest
from unittest import mock

from audarr.youtube_oauth import SCOPE
from audarr.youtube_readonly import YouTubeReadOnly, YouTubeReadError


class ReadOnlyLibrary(unittest.TestCase):
    def setUp(self):
        self.session = mock.Mock()
        self.credentials = mock.Mock()
        self.saved = mock.Mock()
        self.client = YouTubeReadOnly({'scope': SCOPE, 'access_token': 'private-access',
            'refresh_token': 'private-refresh', 'expires_at': 10**12},
            self.credentials, self.session, self.saved)

    def responses(self, *pages):
        self.session.get.side_effect = [mock.Mock(status_code=200, json=mock.Mock(return_value=p)) for p in pages]

    def test_owned_playlists_page_through_official_api_with_header_only_auth(self):
        self.responses({'items': [{'id': 'one', 'snippet': {'title': 'First'}}], 'nextPageToken': 'next'},
                       {'items': [{'id': 'two', 'snippet': {'title': 'Second'}}]})
        self.assertEqual([p['playlistId'] for p in self.client.get_library_playlists()], ['one', 'two'])
        calls = self.session.get.call_args_list
        self.assertEqual(calls[0].args[0], 'https://www.googleapis.com/youtube/v3/playlists')
        self.assertEqual(calls[1].kwargs['params']['pageToken'], 'next')
        self.assertEqual(calls[0].kwargs['params']['mine'], 'true')
        self.assertNotIn('private-', str(calls[0].kwargs['params']))
        self.session.post.assert_not_called()

    def test_likes_include_music_only_and_paginate_past_other_videos(self):
        self.responses({'items': [{'id': 'talk', 'snippet': {'categoryId': '22'}}], 'nextPageToken': 'next'},
                       {'items': [{'id': 'song', 'snippet': {'categoryId': '10',
                           'title': 'Dawn', 'channelTitle': 'Test Artist - Topic'}}]})
        tracks = self.client.get_liked_songs()['tracks']
        self.assertEqual(tracks, [{'title': 'Dawn', 'artists': ['Test Artist'], 'videoId': 'song', 'isAvailable': True}])
        self.assertEqual(self.session.get.call_args.kwargs['params']['myRating'], 'like')

    def test_playlist_artist_is_not_the_playlist_owner_and_unavailable_is_preserved(self):
        self.responses({'items': [
            {'snippet': {'title': 'Dawn', 'channelTitle': 'Playlist Owner',
                         'videoOwnerChannelTitle': 'Test Artist - Topic', 'resourceId': {'videoId': 'song'}}},
            {'snippet': {'title': 'Private video', 'resourceId': {'videoId': 'private'}}}]})
        tracks = self.client.get_playlist('playlist')['tracks']
        self.assertEqual(tracks[0]['artists'], ['Test Artist'])
        self.assertFalse(tracks[1]['isAvailable'])
        self.assertEqual(self.session.get.call_args.kwargs['params']['playlistId'], 'playlist')

    def test_expired_tokens_refresh_with_same_scope_and_save_before_read(self):
        self.client.token['expires_at'] = 0
        self.credentials.refresh_token.return_value = {'access_token': 'new-access', 'expires_in': 3600}
        self.responses({'items': []})
        self.client.get_library_playlists()
        self.credentials.refresh_token.assert_called_once_with('private-refresh')
        self.saved.assert_called_once()
        self.assertEqual(self.saved.call_args.args[0]['scope'], SCOPE)
        self.assertEqual(self.session.get.call_args.kwargs['headers']['Authorization'], 'Bearer new-access')

    def test_broad_refresh_is_rejected_without_reading_or_saving(self):
        self.client.token['expires_at'] = 0
        self.credentials.refresh_token.return_value = {'scope': 'https://www.googleapis.com/auth/youtube',
            'access_token': 'new-access', 'expires_in': 3600}
        with self.assertRaises(YouTubeReadError):
            self.client.get_library_playlists()
        self.session.get.assert_not_called()
        self.saved.assert_not_called()

    def test_revoked_refresh_does_not_reuse_expired_token_or_replace_saved_auth(self):
        self.client.token['expires_at'] = 0
        self.credentials.refresh_token.return_value = {'error': 'invalid_grant'}
        with self.assertRaises(YouTubeReadError):
            self.client.get_library_playlists()
        self.session.get.assert_not_called()
        self.saved.assert_not_called()

    def test_api_errors_are_actionable_and_never_expose_google_response(self):
        for reason, expected in [('quotaExceeded', 'quota'), ('accessNotConfigured', 'Enable'),
                                 ('insufficientPermissions', 'read-only'), ('unknown', 'Try again')]:
            self.session.get.return_value = mock.Mock(status_code=403, json=mock.Mock(return_value={
                'error': {'message': 'private-access', 'errors': [{'reason': reason}]}}))
            with self.assertRaises(YouTubeReadError) as caught:
                self.client.get_library_playlists()
            self.assertIn(expected, str(caught.exception))
            self.assertNotIn('private-', str(caught.exception))

    def test_repeated_page_fails_instead_of_saving_incomplete_library(self):
        self.responses({'items': [], 'nextPageToken': 'same'}, {'items': [], 'nextPageToken': 'same'})
        with self.assertRaises(YouTubeReadError):
            self.client.get_library_playlists()

    def test_verification_limits_request_to_one_playlist(self):
        self.responses({'items': [{'id': 'one', 'snippet': {'title': 'First'}}], 'nextPageToken': 'more'})
        self.assertEqual(len(self.client.get_library_playlists(limit=1)), 1)
        self.session.get.assert_called_once()
        self.assertEqual(self.session.get.call_args.kwargs['params']['maxResults'], 1)
