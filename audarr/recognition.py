"""Identify short microphone samples through the SongRec command-line client."""
import json
import os
import shutil
import subprocess
import threading
import time
import unicodedata
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from . import db, music_sources, playback
from .util import norm

MAX_BYTES = 2 * 1024 * 1024
FORMATS = {'audio/webm': 'matroska', 'audio/mp4': 'mov', 'audio/ogg': 'ogg'}
SLOTS = threading.BoundedSemaphore(2)
HISTORY_PAGE_SIZE = 25
CAPTURE_SECONDS = 15
SIGNATURE_SECONDS = 12
PCM_BYTES_PER_SECOND = 16000 * 2


class RecognitionError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def tools():
    return shutil.which('ffmpeg'), shutil.which(os.environ.get('AUDARR_SONGREC', 'songrec'))


def identify(sample, audio_format, ffmpeg, songrec):
    try:
        decoded = subprocess.run(
            [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-threads', '1',
             '-protocol_whitelist', 'pipe', '-f', audio_format, '-i', 'pipe:0',
             '-map', '0:a:0', '-t', str(CAPTURE_SECONDS), '-ac', '1', '-ar', '16000',
             '-c:a', 'pcm_s16le', '-f', 's16le', 'pipe:1'],
            input=sample, capture_output=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RecognitionError(503, 'Audio processing is temporarily unavailable. Try again.') from error
    if decoded.returncode or len(decoded.stdout) < PCM_BYTES_PER_SECOND:
        raise RecognitionError(422, 'The recording was unreadable or too short. Try again.')

    pcm = decoded.stdout
    span = SIGNATURE_SECONDS * PCM_BYTES_PER_SECOND
    # Prefer the end to skip handling noise as the user positions the phone.
    windows = [pcm[-span:]]
    if len(pcm) >= span + PCM_BYTES_PER_SECOND:
        windows.append(pcm[:span])
    deadline = time.monotonic() + 25
    try:
        with TemporaryDirectory(prefix='audarr-recognition-') as directory:
            clip = Path(directory) / 'sample.wav'
            for window in windows:
                with wave.open(str(clip), 'wb') as output:
                    output.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
                    output.writeframes(window)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(songrec, 25)
                result = subprocess.run(
                    [songrec, 'audio-file-to-recognized-song', str(clip)],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=min(20, remaining),
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                )
                if result.returncode:
                    raise ValueError('SongRec returned an error')
                track = _matched_track(json.loads(result.stdout))
                if track:
                    return track
    except subprocess.TimeoutExpired as error:
        raise RecognitionError(504, 'Song recognition timed out. Try again.') from error
    except (OSError, ValueError) as error:
        raise RecognitionError(502, 'SongRec could not reach the recognition service. Try again.') from error
    return None


def _matched_track(payload):
    if not isinstance(payload, dict) or ('track' not in payload and payload.get('matches') != []):
        raise ValueError('Unexpected SongRec response')
    track = payload.get('track')
    if not isinstance(track, dict):
        return None
    title = _label(track.get('title'))
    artist = _label(track.get('subtitle'))
    if not title or not artist:
        return None
    album = next((
        _label(item.get('text'))
        for section in (track.get('sections') or []) if isinstance(section, dict)
        for item in (section.get('metadata') or []) if isinstance(item, dict)
        if str(item.get('title', '')).casefold() == 'album' and _label(item.get('text'))
    ), '')
    return {'title': title, 'artist': artist, 'album': album}


def _label(value):
    return value.strip()[:250] if isinstance(value, str) else ''


def _history_key(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def save_match(track):
    artist, title, album = (track[key] for key in ('artist', 'title', 'album'))
    db.x('''INSERT INTO song_recognition_history (artist,title,album,artist_key,title_key,identified_at)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT (artist_key,title_key) DO UPDATE SET
                artist=excluded.artist, title=excluded.title,
                album=COALESCE(NULLIF(excluded.album,''), song_recognition_history.album),
                identified_at=MAX(excluded.identified_at, song_recognition_history.identified_at)''',
         (artist, title, album, _history_key(artist), _history_key(title), time.time_ns() // 1_000_000))


def history(before=None):
    rows = db.q('''SELECT id,artist,title,album,identified_at FROM song_recognition_history
                   WHERE (identified_at,id) < (?,?)
                   ORDER BY identified_at DESC,id DESC LIMIT ?''',
                (*(before or (2**63 - 1, 2**63 - 1)), HISTORY_PAGE_SIZE + 1))
    entries = rows[:HISTORY_PAGE_SIZE]
    cursor = None
    if len(rows) > HISTORY_PAGE_SIZE:
        last = entries[-1]
        cursor = '%d,%d' % (last['identified_at'], last['id'])
    return {'entries': entries, 'next': cursor}


def saved_match(match_id):
    return db.q1('SELECT artist,title,album FROM song_recognition_history WHERE id=?', (match_id,))


def library_matches(track):
    title, artist, album = (norm(track[key]) for key in ('title', 'artist', 'album'))
    if not title or not artist:
        return []
    db.conn().create_function('audarr_recognition_norm', 1, norm, deterministic=True)
    candidates = db.q('''SELECT t.id,t.album_id,al.title album,al.release_date,al.artist_credit,
                               ar.mbid,ar.name,ar.aliases,ar.extra_names
                        FROM tracks t JOIN albums al ON al.id=t.album_id
                        JOIN artists ar ON ar.id=al.artist_id
                        WHERE t.track_file_id IS NOT NULL AND audarr_recognition_norm(t.title)=?
                        ORDER BY al.release_date,t.id''', (title,))
    candidates.sort(key=lambda row: not album or norm(row['album']) != album)
    matches = []
    for row in candidates:
        if artist not in music_sources.artist_credit_names(row, row['artist_credit']):
            continue
        try:
            playback.track_file(row['id'])
        except (OSError, ValueError):
            continue
        matches.append({key: row[key] for key in ('id', 'album_id', 'album', 'release_date')})
        if len(matches) == 8:
            break
    return matches
