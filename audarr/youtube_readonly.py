"""GET-only YouTube Data API reader for the youtube.readonly OAuth scope.

YouTube Music's private library endpoint rejects that scope. The supported API
exposes owned playlists and rated videos, with less music metadata than exports.
"""
import time


class YouTubeReadError(ValueError):
    """A safe, user-facing error without raw Google responses or credentials."""


class YouTubeReadOnly:
    def __init__(self, token, credentials, session, save=None):
        self.token = dict(token)
        self.credentials = credentials
        self.session = session
        self.save = save

    def _get(self, resource, **params):
        from .youtube_oauth import _read_only_token
        if resource not in ('playlists', 'playlistItems', 'videos'):
            raise ValueError('unsupported YouTube read operation')
        if self.token.get('expires_at', 0) - time.time() < 60:
            fresh = self.credentials.refresh_token(self.token['refresh_token'])
            if (not isinstance(fresh, dict) or not isinstance(fresh.get('access_token'), str)
                    or not fresh['access_token'] or not isinstance(fresh.get('expires_in'), (int, float))
                    or fresh['expires_in'] <= 0):
                raise YouTubeReadError('Google could not renew read-only access. Connect with Google again.')
            token = dict(self.token, **fresh)
            if not _read_only_token(token) or not token.get('access_token') or int(token.get('expires_in', 0)) <= 0:
                raise YouTubeReadError('Google could not renew read-only access. Connect with Google again.')
            token['expires_at'] = int(time.time()) + int(token['expires_in'])
            self.token = token
            if self.save:
                self.save(token)
        response = self.session.get('https://www.googleapis.com/youtube/v3/' + resource,
                                    params=params, headers={'Authorization': 'Bearer ' + self.token['access_token']})
        if response.status_code != 200:
            try:
                reasons = {e.get('reason') for e in response.json().get('error', {}).get('errors', [])}
            except (ValueError, TypeError, AttributeError):
                reasons = set()
            if reasons & {'quotaExceeded', 'dailyLimitExceeded'}:
                message = 'Google’s daily YouTube quota is used up. Try again after it resets.'
            elif reasons & {'accessNotConfigured', 'serviceDisabled'}:
                message = 'Enable YouTube Data API v3 in the Google project, then try again.'
            elif response.status_code == 401:
                message = 'Google rejected this sign-in. Connect with Google again.'
            elif reasons & {'insufficientPermissions', 'insufficientAuthenticationScopes'}:
                message = 'Google did not grant read-only YouTube access. Connect with Google again.'
            else:
                message = 'Google could not read your YouTube library. Try again shortly.'
            raise YouTubeReadError(message)
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get('items'), list):
            raise YouTubeReadError('Google returned an unexpected library response. Try again shortly.')
        return data

    def _items(self, resource, limit=None, **params):
        count = 0
        seen = set()
        while True:
            data = self._get(resource, maxResults=min(50, limit - count) if limit else 50, **params)
            for item in data['items']:
                yield item
                count += 1
                if limit and count >= limit:
                    return
            page = data.get('nextPageToken')
            if not page:
                return
            if page in seen or count >= 100_000:
                raise YouTubeReadError('The library is too large or Google repeated a page. Saved imports are unchanged.')
            seen.add(page)
            params['pageToken'] = page

    @staticmethod
    def _track(item, playlist=False):
        snippet = item['snippet']
        title = snippet['title']
        artist = snippet.get('videoOwnerChannelTitle' if playlist else 'channelTitle', '')
        # Auto-generated music channels identify the performer reliably. Other
        # uploaders remain unknown rather than becoming an incorrect artist match.
        artists = [artist[:-8]] if artist.endswith(' - Topic') else []
        if not artists and ' - ' in title:
            performer, song = title.split(' - ', 1)
            if performer and song:
                artists, title = [performer], song
        video_id = snippet.get('resourceId', {}).get('videoId') if playlist else item['id']
        return {'title': title, 'artists': artists, 'videoId': video_id,
                'isAvailable': bool(video_id) and title not in ('Deleted video', 'Private video')}

    def get_library_playlists(self, limit=None):
        return [{'playlistId': item['id'], 'title': item['snippet']['title']}
                for item in self._items('playlists', limit=limit, part='snippet', mine='true')]

    def get_liked_songs(self, limit=100_000):
        # Google has no separate Music likes endpoint: include liked videos which
        # YouTube classifies as Music (category 10), including music videos.
        return {'tracks': [self._track(item) for item in self._items('videos', limit=limit,
                          part='snippet', myRating='like') if item['snippet'].get('categoryId') == '10']}

    def get_playlist(self, playlist_id, limit=None):
        return {'tracks': [self._track(item, playlist=True) for item in self._items('playlistItems',
                          limit=limit, part='snippet', playlistId=playlist_id)]}
