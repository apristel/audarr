"""A browse-only YouTube Music snapshot. Importing or refreshing never schedules downloads."""
import json
import os
import re
import threading

from . import config, db, library, youtube_oauth
from .util import norm

_sync_lock = threading.Lock()


def _text(value, limit=1000):
    return str(value or '')[:limit]


def normalize_track(track):
    if not isinstance(track, dict) or not track.get('title'):
        raise ValueError('each song must have a title')
    artists = track.get('artists') or []
    if not isinstance(artists, list):
        raise ValueError('song artists must be a list')
    album = track.get('album') or {}
    return {
        'title': _text(track['title']),
        'artists': [_text(a.get('name') if isinstance(a, dict) else a) for a in artists[:30]],
        'album': _text(album.get('name') if isinstance(album, dict) else album),
        'video_id': _text(track.get('videoId'), 100),
        'available': track.get('isAvailable') is not False,
    }


def import_collections(collections):
    if not isinstance(collections, list) or not 1 <= len(collections) <= 200:
        raise ValueError('choose between 1 and 200 playlist exports')
    prepared = []
    for item in collections:
        if not isinstance(item, dict) or not isinstance(item.get('tracks'), list):
            raise ValueError('choose a liked_songs.json or playlist export containing tracks')
        if len(item['tracks']) > 100_000:
            raise ValueError('a playlist may contain at most 100,000 songs')
        sid = _text(item.get('id') or item.get('playlistId'), 200)
        if not sid:
            raise ValueError('playlist is missing its ID')
        prepared.append((sid, _text(item.get('title') or 'YouTube Music playlist'),
                         json.dumps([normalize_track(t) for t in item['tracks']], ensure_ascii=False), db.now()))
    with db.tx() as c:
        c.executemany('''INSERT INTO music_collections(source,source_id,title,tracks,updated)
                         VALUES('youtube',?,?,?,?) ON CONFLICT(source,source_id)
                         DO UPDATE SET title=excluded.title,tracks=excluded.tracks,updated=excluded.updated''', prepared)
    return {'imported': len(prepared)}


def collections():
    return db.q('''SELECT id,source,source_id,title,updated,json_array_length(tracks) track_count
                   FROM music_collections ORDER BY title COLLATE NOCASE''')


def artist_credit_names(artist, album_credit=None):
    names = library.artist_names(artist, album_credit)
    if artist.get('mbid') == '164f0d73-1234-4e2c-8743-d77bf2191051':
        names.extend(['Kanye West', 'Kayne West'])
    return {norm(name) for name in names}


def song_base_title(title):
    """Only strip well-known YouTube qualifiers for proposals a user confirms."""
    title = re.sub(r'\s*[\[(](?:official (?:music )?video|official audio|lyrics?(?: video)?|'
                   r'(?:full[- ]length )?clean(?: version)?|(?:feat\.?|ft\.?|featuring) .+)[\])]\s*$',
                   '', title, flags=re.I)
    return re.sub(r'\s+(?:feat\.?|ft\.?|featuring)\s+\S.+$', '', title, flags=re.I).strip()


def collection(cid):
    item = db.q1('SELECT * FROM music_collections WHERE id=?', (cid,))
    if not item:
        return None
    item['tracks'] = db.jload(item['tracks'], [])
    # Exact normalized title + artist matches only. Ambiguous editions stay a user choice.
    by_title, credentials, album_names = {}, {}, {}
    artists = {row['id']: row for row in db.q('SELECT id, mbid, name, aliases, extra_names FROM artists')}
    for artist in artists.values():
        for name in artist_credit_names(artist):
            credentials.setdefault(name, []).append(artist)
    for row in db.q('''SELECT t.id,t.title,t.album_id,t.track_file_id,al.title album,al.artist_id,
                       al.artist_credit FROM tracks t JOIN albums al ON al.id=t.album_id'''):
        artist = artists[row['artist_id']]
        if row['album_id'] not in album_names:
            album_names[row['album_id']] = artist_credit_names(artist, row['artist_credit'])
        row.pop('artist_credit')
        row.update(artist=artist['name'], _names=album_names[row['album_id']])
        by_title.setdefault(norm(row['title']), []).append(row)

    def candidates(title, track, names):
        found = [row for row in by_title.get(title, []) if names & row['_names']]
        if track['album']:
            same_album = [row for row in found if norm(row['album']) == norm(track['album'])]
            found = same_album or found
        return [{k: v for k, v in row.items() if k != '_names'} for row in found]

    matched_artists = {}
    for track in item['tracks']:
        names = {norm(name) for name in track['artists'] if name}
        for credit in track['artists']:
            matches = credentials.get(norm(credit), [])
            if len(matches) == 1:
                matched_artists[credit] = {'id':matches[0]['id'], 'name':matches[0]['name']}
        title = norm(track['title'])
        track['matches'] = candidates(title, track, names)
        if not track['matches']:
            base = norm(song_base_title(track['title']))
            if base and base != title:
                track['suggested_matches'] = candidates(base, track, names)
    item['artist_matches'] = [{'credit':credit, **artist} for credit,artist in matched_artists.items()]
    return item


def auth_path():
    return config.path('youtube-auth.json')


def status():
    try:
        import ytmusicapi  # noqa: F401
        available = True
    except ImportError:
        available = False
    oauth = youtube_oauth.status()
    oauth['oauth_reconnect_required'] = oauth['oauth_reconnect_required'] or os.path.isfile(auth_path())
    return dict(oauth, connected=oauth['oauth_connected'], sync_available=available)


def client(headers=None):
    if headers is not None or not youtube_oauth.status()['oauth_connected']:
        raise ValueError('Connect with Google to grant read-only YouTube access. Browser cookies and older broad tokens are not used.')
    try:
        return youtube_oauth.make_client()
    except Exception:
        raise ValueError('Could not read YouTube Music sign-in. Connect your account again.')


def connect(headers):
    # Keep a useful error for old clients instead of accepting unrestricted browser sessions.
    raise ValueError('Cookie sign-in cannot enforce read-only access. Use Sign in with Google instead.')


def disconnect():
    with _sync_lock:
        youtube_oauth.disconnect()
        if os.path.isfile(auth_path()):
            os.remove(auth_path())
    return status()


def refresh():
    if not _sync_lock.acquire(blocking=False):
        raise ValueError('YouTube Music is already refreshing; try again shortly')
    try:
        if not status()['connected']:
            raise ValueError('connect YouTube Music first, or import exported JSON files')
        yt = client()
        try:
            likes = yt.get_liked_songs(limit=100_000)
            likes.update(id='LM', title='Liked songs')
            items = [likes]
            for playlist in yt.get_library_playlists(limit=None):
                pid = playlist['playlistId']
                if pid in ('LM', 'VLLM'):
                    continue
                data = yt.get_playlist(pid, limit=None)
                data.update(id=pid, title=playlist['title'])
                items.append(data)
        except Exception as error:
            from .youtube_readonly import YouTubeReadError
            if isinstance(error, YouTubeReadError):
                raise ValueError(str(error) + ' Your saved library is unchanged.') from None
            raise ValueError('YouTube Music refresh failed. Your saved library is unchanged. Check sign-in and try again.')
        # Exported Music metadata can be richer than Google's read-only video
        # metadata. Keep known song/artist/album labels for the same video ID.
        known = {}
        for row in db.q('SELECT tracks FROM music_collections'):
            for track in db.jload(row['tracks'], []):
                if track.get('video_id') and track.get('artists'):
                    known[track['video_id']] = track
        for item in items:
            for track in item['tracks']:
                previous = known.get(track.get('videoId'))
                if previous:
                    track.update(title=previous['title'], artists=previous['artists'], album=previous['album'])
        return import_collections(items)
    finally:
        _sync_lock.release()
