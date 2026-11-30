"""Instance-wide artist discovery. Recommendations never add, monitor or download music."""
import copy
import hashlib
import json
import os
import threading
import time
import urllib.parse
import uuid
from collections import Counter

from . import config, db, metadata, music_sources
from .util import http, norm

_lock = threading.RLock()
_states = {}
_running = set()
TTL = 24 * 60 * 60


def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def _key(name):
    return hashlib.sha256(norm(name).encode()).hexdigest()[:24]


def _preferences():
    row = db.q1("SELECT value FROM meta WHERE key='discover.preferences'")
    value = db.jload(row['value'], {}) if row else {}
    return dict(hidden=value.get('hidden', {}), seeds=value.get('seeds', []))


def _save_preferences(value):
    db.x("INSERT OR REPLACE INTO meta(key,value) VALUES('discover.preferences',?)", (json.dumps(value),))


def _inputs():
    artists = db.q('SELECT id,mbid,name,aliases,extra_names FROM artists ORDER BY added DESC,id DESC')
    known_ids = {a['mbid'] for a in artists}
    known_names = {norm(name) for a in artists for name in
                   [a['name']] + db.jload(a.get('aliases'), []) + db.jload(a.get('extra_names'), [])}
    counts, likes, labels, collections = Counter(), Counter(), {}, {}
    rows = db.q('SELECT title,tracks,updated FROM music_collections ORDER BY updated DESC LIMIT 200')
    remaining = 100000
    for row in rows:
        for track in db.jload(row['tracks'], [])[:remaining]:
            remaining -= 1
            for name in (track.get('artists') or [])[:10]:
                n = norm(name)
                likes[n] += 1
                if not n or n in known_names or n in ('unknown', 'various artists'):
                    continue
                counts[n] += 1
                labels[n] = name[:200]
                collections.setdefault(n, row['title'])
        if remaining <= 0:
            break
    playlist = [dict(key=_key(labels[n]), name=labels[n], mbid=None, source='playlist',
                     reason='In ' + collections[n], mentions=count)
                for n, count in counts.most_common(80)]
    prefs = _preferences()
    seeds = [dict(mbid=a['mbid'], name=a['name']) for a in artists if _uuid(a['mbid'])]
    custom = [s for s in prefs['seeds'] if _uuid(s.get('mbid'))]
    # A daily rotation covers the collection without calling a provider for every artist.
    day = time.strftime('%Y-%m-%d', time.gmtime())
    seeds.sort(key=lambda a: (-min(likes[norm(a['name'])], 10), hashlib.sha256((day + a['mbid']).encode()).hexdigest()))
    signature = hashlib.sha256(json.dumps([sorted(known_ids), custom, [(r['title'], r['updated']) for r in rows]], sort_keys=True).encode()).hexdigest()
    return artists, known_ids, known_names, playlist, custom, seeds, prefs, signature, len(rows)


def _state():
    path = config.path('discover-cache.json')
    with _lock:
        if path not in _states:
            try:
                with open(path, encoding='utf-8') as f:
                    value = json.load(f)
                if value.get('version') != 1:
                    value = {}
            except (OSError, ValueError, AttributeError):
                value = {}
            state = dict(version=1, updated=0, attempted=0, signature='', round=0, similar=[], adventurous=[], errors=0)
            state.update(value)
            _states[path] = state
        return path, _states[path]


def similar_artists(seed, mode):
    params = urllib.parse.urlencode(dict(mode=mode, max_similar_artists=12, max_recordings_per_artist=1,
                                        pop_begin=0, pop_end=100))
    response = http('https://api.listenbrainz.org/1/lb-radio/artist/' + seed['mbid'] + '?' + params, timeout=15)
    if not isinstance(response, dict) or 'error' in response:
        raise ValueError('Recommendation service unavailable')
    out = []
    for mbid, recordings in response.items():
        if not _uuid(mbid) or mbid == seed['mbid'] or not isinstance(recordings, list):
            continue
        name = next((r.get('similar_artist_name') for r in recordings if isinstance(r, dict) and r.get('similar_artist_name')), None)
        if not isinstance(name, str) or not name.strip():
            continue
        out.append(dict(key=_key(name), mbid=mbid, name=name[:200], source='similar' if mode == 'easy' else 'adventurous',
                        reason=('Because you like ' if mode == 'easy' else 'A different direction from ') + seed['name'],
                        seeds=[seed['name']], score=1))
    return out


def _merge(rows):
    merged = {}
    for row in rows:
        item = merged.setdefault(row['key'], dict(row, seeds=list(row['seeds']), score=0))
        item['score'] += 1
        item['seeds'] = list(dict.fromkeys(item['seeds'] + row['seeds']))[:4]
    return sorted(merged.values(), key=lambda r: (-r['score'], r['name'].casefold()))[:100]


def _build(path, seeds, signature):
    similar, adventurous, errors = [], [], 0
    try:
        for i, seed in enumerate(seeds):
            for mode, target in [('easy', similar)] + ([('medium', adventurous)] if i < 3 else []):
                try:
                    target.extend(similar_artists(seed, mode))
                except Exception:
                    errors += 1
                with _lock:
                    state = _states[path]
                    if similar:
                        state['similar'] = _merge(similar)
                    if adventurous:
                        state['adventurous'] = _merge(adventurous)
                    state['errors'] = errors
                    state['progress'] = 'Finding artists inspired by ' + seed['name']
        with _lock:
            state = _states[path]
            state.update(signature=signature, updated=time.time(), errors=errors, progress='')
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + '.tmp', 'w', encoding='utf-8') as f:
                json.dump(state, f)
            os.replace(path + '.tmp', path)
    finally:
        with _lock:
            _running.discard(path)


def feed(refresh=False):
    artists, ids, names, playlist, custom, library_seeds, prefs, signature, playlist_count = _inputs()
    path, state = _state()
    with _lock:
        now = time.time()
        due = refresh or state['signature'] != signature or now - state['updated'] > (600 if state['errors'] else TTL)
        if due and path not in _running and now - state['attempted'] > 60 and (custom or library_seeds):
            if refresh:
                state['round'] += 1
            offset = (state['round'] * 5) % max(len(library_seeds), 1)
            rotated = library_seeds[offset:] + library_seeds[:offset]
            seeds = list({s['mbid']: s for s in custom + rotated}.values())[:6]
            state['attempted'] = now
            _running.add(path)
            threading.Thread(target=_build, args=(path, seeds, signature), daemon=True).start()
        data = copy.deepcopy(state)
        refreshing = path in _running or bool(due and (custom or library_seeds) and state['signature'] != signature)
    hidden = prefs['hidden']
    inspirations = {norm(s['name']) for s in custom + library_seeds}
    seen = set()
    def visible(rows):
        out = []
        for row in rows:
            if row['key'] in hidden or row['key'] in seen or row.get('mbid') in ids or norm(row['name']) in names:
                continue
            if row.get('seeds'):
                current_seeds = [name for name in row['seeds'] if norm(name) in inspirations]
                if not current_seeds:
                    continue
                row = dict(row, seeds=current_seeds, reason=('Because you like ' if row['source'] == 'similar' else 'A different direction from ') + current_seeds[0])
            seen.add(row['key']); out.append(row)
            if len(out) == 18:
                break
        return out[:18]
    # Real artists in saved playlists are useful even if the recommendation provider is offline.
    playlist = visible(playlist)
    similar = visible(data['similar'])
    adventurous = visible(data['adventurous'])
    return dict(similar=similar, adventurous=adventurous, playlist=playlist, refreshing=refreshing,
                progress=data.get('progress', ''), updated=data['updated'], errors=data['errors'],
                library_count=len(artists), playlist_count=playlist_count,
                connected=music_sources.status()['connected'], custom_seeds=custom,
                seeds=(custom + library_seeds)[:12], hidden=list(hidden.values()))


def dismiss(key, name, hidden=True):
    if not isinstance(name, str) or not name.strip() or len(name) > 200 or key != _key(name):
        raise ValueError('Invalid artist')
    with _lock:
        prefs = _preferences()
        if hidden:
            if len(prefs['hidden']) >= 2000:
                raise ValueError('Restore some hidden artists first')
            prefs['hidden'][key] = dict(key=key, name=name)
        else:
            prefs['hidden'].pop(key, None)
        _save_preferences(prefs)
    return {'ok': True}


def seed(mbid, name, remove=False):
    if not _uuid(mbid) or not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ValueError('Choose a valid artist')
    with _lock:
        prefs = _preferences()
        prefs['seeds'] = [s for s in prefs['seeds'] if s['mbid'] != mbid]
        if not remove:
            prefs['seeds'] = [dict(mbid=mbid, name=name)] + prefs['seeds'][:11]
        _save_preferences(prefs)
    return {'ok': True}


def detail(mbid):
    mbid = _uuid(mbid)
    if not mbid:
        raise ValueError('Choose a valid artist')
    artist = metadata.artist(mbid)
    releases = metadata._mb('release-group', {'artist': mbid, 'type': 'album', 'limit': 8}) or {}
    artist['albums'] = [dict(title=r.get('title', ''), date=r.get('first-release-date', ''), mbid=r.get('id'))
                        for r in releases.get('release-groups', [])]
    return artist
