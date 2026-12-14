"""Naming tokens -> paths. Tokens (case-insensitive, Lidarr style):
  {Artist Name} {Artist CleanName} {Artist SortName} {Artist Disambiguation}
  {Album Title} {Album CleanTitle} {Album Type} {Album Disambiguation} {Release Year} {Release Date}
  {Track Title} {track:00} {track:0} {medium:0} {medium:00} {Medium Count} {Track Count}
  {Quality Title} {Quality Full} {Original Title} {Original Filename}
Empty tokens collapse cleanly: "{Album Title} ({Release Year})" with no year -> "Album Title"."""
import os
import re

from . import quality
from .util import fold

ILLEGAL = '\\/:*?"<>|'
RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % i for i in range(1, 10)} | {'LPT%d' % i for i in range(1, 10)}
TOKEN = re.compile(r'\{([^{}]+)\}')


def clean_component(s, colon='smart'):
    s = str(s or '').replace('\u2010', '-').replace('\u2011', '-').replace('\u2012', '-')   # Unicode hyphens -> '-'
    if colon == 'delete':
        s = s.replace(':', '')
    elif colon == 'dash':
        s = s.replace(':', '-')
    elif colon == 'space_dash':
        s = s.replace(':', ' -')
    elif colon == 'underscore':
        s = s.replace(':', '_')
    else:                                       # smart: "Title: Sub" -> "Title - Sub", "1:23" -> "1-23"
        s = re.sub(r'(?<=\S):\s', ' - ', s).replace(':', '-')
    for c in ILLEGAL:
        s = s.replace(c, '_' if c in '?*"<>|' and colon == 'underscore' else ('' if c in '?*"<>|' else '-'))
    s = s.replace('\t', ' ').replace('\n', ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    s = s.rstrip('. ')                          # Windows/SMB hate trailing dots/spaces
    if s in ('', '.', '..'):
        s = '_'
    stem, dot, rest = s.partition('.')
    if stem.upper() in RESERVED:                # CON, PRN, NUL, COM1… (with any extension) are invalid on Windows / SMB
        s = stem + '_' + dot + rest
    s = s[:180]
    while len(s.encode('utf-8')) > 200:             # file systems count BYTES (255 max): long CJK titles are 3 bytes/char
        s = s[:-1]
    return s.rstrip('. ') or '_'


def _clean_name(s):
    return re.sub(r'[^0-9A-Za-z ]+', '', fold(s)).strip()


def render(fmt, ctx, colon='smart'):
    def sub(m):
        raw = m.group(1)
        key = raw.lower().strip()
        pad = None
        if ':' in key:
            key, pad = key.split(':', 1)
        val = ctx.get(key)
        if val is None or val == '':
            return '\x00'
        if pad is not None and str(val).isdigit():
            val = str(int(val)).zfill(len(pad))
        return str(val)
    out = TOKEN.sub(sub, fmt)
    # remove brackets/separators left around empty tokens
    out = re.sub(r'\(\s*\x00\s*\)|\[\s*\x00\s*\]|\{\s*\x00\s*\}', '', out)
    out = re.sub(r'\s*-\s*\x00|\x00\s*-\s*', '', out)
    out = out.replace('\x00', '')
    out = re.sub(r'\s+', ' ', out).strip(' -')
    return clean_component(out, colon)


def context(artist, album=None, track=None, qid=None, original=None, medium_count=1):
    ctx = {
        'artist name': artist.get('name'), 'artist cleanname': _clean_name(artist.get('name')),
        'artist sortname': artist.get('sort_name') or artist.get('name'),
        'artist disambiguation': artist.get('disambiguation') or '',
    }
    if album:
        y = (album.get('release_date') or '')[:4]
        ctx.update({'album title': album.get('title'), 'album cleantitle': _clean_name(album.get('title')),
                    'album type': album.get('album_type') or '', 'album disambiguation': album.get('disambiguation') or '',
                    'release year': y if y.isdigit() else '', 'release date': album.get('release_date') or '',
                    'track count': album.get('track_count') or '', 'medium count': medium_count})
    if track:
        ctx.update({'track title': track.get('title'), 'track': track.get('number'),
                    'medium': track.get('medium') or 1})
    if qid:
        ctx['quality title'] = quality.title(qid)
        ctx['quality full'] = quality.title(qid)
    if original:
        ctx['original title'] = os.path.splitext(os.path.basename(original))[0]
        ctx['original filename'] = os.path.splitext(os.path.basename(original))[0]
    return ctx


def artist_folder(media, artist):
    return render(media['artist_folder_format'], context(artist), media['colon_replacement'])


def album_folder(media, artist, album):
    return render(media['album_folder_format'], context(artist, album), media['colon_replacement'])


def track_filename(media, artist, album, track, qid, ext, medium_count=1, original=None):
    fmt = media['multi_disc_track_format'] if medium_count > 1 else media['standard_track_format']
    return render(fmt, context(artist, album, track, qid, original, medium_count), media['colon_replacement']) + ext.lower()


def examples(media):
    a = {'name': 'The Beatles', 'sort_name': 'Beatles, The', 'disambiguation': 'English rock band'}
    al = {'title': 'Abbey Road', 'release_date': '1969-09-26', 'album_type': 'Album', 'track_count': 17,
          'disambiguation': 'example edition'}
    t = {'title': 'Come Together', 'number': 1, 'medium': 1}
    al2 = {'title': 'The Beatles (White Album)', 'release_date': '1968-11-22', 'album_type': 'Album', 'track_count': 30,
           'disambiguation': 'example edition'}
    t2 = {'title': 'Back in the U.S.S.R.', 'number': 1, 'medium': 2}
    root = '/music'
    single = os.path.join(root, artist_folder(media, a), album_folder(media, a, al),
                          track_filename(media, a, al, t, 'flac', '.flac'))
    multi = os.path.join(root, artist_folder(media, a), album_folder(media, a, al2),
                         track_filename(media, a, al2, t2, 'flac', '.flac', medium_count=2))
    return {'single': single, 'multi': multi, 'artist_folder': artist_folder(media, a),
            'album_folder': album_folder(media, a, al)}
