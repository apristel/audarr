"""Conservative edition labels and explicit per-album download preferences."""
import re
from . import db

LABELS = {'any': 'Any edition', 'standard': 'Standard / no special edition label',
          'remaster': 'Remastered', 'deluxe': 'Deluxe / expanded', 'anniversary': 'Anniversary',
          'live': 'Live', 'mono': 'Mono', 'stereo': 'Stereo'}
PATTERNS = {'remaster': r'\bremaster(?:ed)?\b', 'deluxe': r'\b(?:deluxe|expanded|bonus)\b',
            'anniversary': r'\banniversary\b', 'live': r'\blive\b',
            'mono': r'\bmono\b', 'stereo': r'\bstereo\b'}


def labels(text, album_title=''):
    # An album actually named "Live" or "Deluxe" isn't itself an edition label.
    text = str(text or '')
    if album_title:
        text = re.sub(re.escape(album_title), '', text, count=1, flags=re.I)
    return [key for key, pattern in PATTERNS.items() if re.search(pattern, text, re.I)]


def policy(value):
    value = db.jload(value, {}) if isinstance(value, str) else value or {}
    if not isinstance(value, dict) or value.get('prefer', 'any') not in LABELS:
        raise ValueError('Choose a supported edition preference')
    if type(value.get('strict', False)) is not bool:
        raise ValueError('Edition matching must be on or off')
    return {'prefer': value.get('prefer', 'any'), 'strict': value.get('strict', False)}


def explain(title, album):
    found = labels(title, album.get('title', ''))
    wanted = policy(album.get('edition_policy'))
    key = wanted['prefer']
    match = key == 'any' or (not found if key == 'standard' else key in found)
    return {'labels': [LABELS[k] for k in found], 'preference': LABELS[key],
            'matches': match, 'strict': wanted['strict'],
            'note': 'Edition inferred from the release name; mastering cannot be verified.'}


def apply(decision, album):
    info = explain(decision.release.get('title'), album)
    if policy(album.get('edition_policy'))['prefer'] == 'any': return
    if not info['matches'] and info['strict']:
        decision.reject('Edition does not match: ' + info['preference'])
    elif info['matches']:
        decision.score += 40  # tie-break within a quality, never outweigh a quality tier


def preview(album_id, release_mbid):
    from . import metadata
    al = db.q1('SELECT * FROM albums WHERE id=?', (album_id,))
    if not al: raise ValueError('Album not found')
    rels = db.jload(al.get('releases'), [])
    selected = next((r for r in rels if r['mbid'] == release_mbid), None)
    if not selected:
        selected = next((r for r in metadata.releases(al['mbid']) if r['mbid'] == release_mbid), None)
    if not selected: raise ValueError('This edition does not belong to this album')
    tracks = metadata.tracklist(release_mbid)
    current = db.q('SELECT title,medium,number FROM tracks WHERE album_id=? ORDER BY medium,number', (album_id,))
    files = db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (album_id,))['n']
    old = {(t['medium'], t['number'], t['title']) for t in current}
    new = {(t['medium'], t['number'], t['title']) for t in tracks}
    return {'edition': selected, 'tracks': tracks, 'current_tracks': len(current), 'new_tracks': len(tracks),
            'added': len(new-old), 'removed': len(old-new), 'files': files,
            'message': 'Changes the expected tracklist and re-matches existing files. Audio files are not moved, retagged or deleted.'}
