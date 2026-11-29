"""Newznab indexers (direct, or through Prowlarr's per-indexer Newznab proxy: http://prowlarr:9696/<id>/)."""
import html
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from . import db
from .util import http, HttpError, clean_query, log

L = log('indexer')
NS = {'newznab': 'http://www.newznab.com/DTD/2010/feeds/attributes/'}
DEFAULT_CATS = [3000, 3010, 3040]       # Audio, Audio/MP3, Audio/Lossless


def _settings(ix):
    return ix['settings'] if isinstance(ix['settings'], dict) else db.jload(ix['settings'], {})


def _url(ix, params):
    s = _settings(ix)
    base = s.get('url', '').rstrip('/')
    api_path = s.get('api_path') or '/api'
    p = dict(params)
    if s.get('api_key'):
        p['apikey'] = s['api_key']
    p.setdefault('limit', 100)
    return '%s%s?%s' % (base, api_path, urllib.parse.urlencode(p))


def _parse(xml_text, ix_name):
    out = []
    try:
        root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        raise HttpError('indexer returned invalid XML')
    err = root if root.tag == 'error' else root.find('error')
    if err is not None:
        raise HttpError('indexer error %s: %s' % (err.get('code'), err.get('description')))
    if root.tag.split('}')[-1] not in ('rss', 'feed') and root.find('channel') is None:
        # a login page, a Cloudflare check, a proxy error page… that happens to be well-formed
        raise HttpError('indexer returned a <%s> page instead of a Newznab feed (check the URL and API key)' % root.tag[:20])
    for it in root.iter('item'):
        attrs = {}
        for a in it.findall('newznab:attr', NS):
            n, v = a.get('name'), a.get('value')
            if n == 'category':
                attrs.setdefault('categories', []).append(v)
            else:
                attrs[n] = v
        enc = it.find('enclosure')
        link = (enc.get('url') if enc is not None else None) or (it.findtext('link') or '')
        size = int(attrs.get('size') or (enc.get('length') if enc is not None else 0) or 0)
        age = None
        pub = it.findtext('pubDate')
        if pub:
            try:
                age = (time.time() - parsedate_to_datetime(pub).timestamp()) / 86400.0
            except (TypeError, ValueError):
                age = None
        out.append({'title': html.unescape(html.unescape((it.findtext('title') or '').strip())), 'guid': it.findtext('guid') or link,
                    'download_url': link, 'size': size, 'indexer': ix_name,
                    'categories': attrs.get('categories') or [], 'grabs': int(attrs.get('grabs') or 0),
                    'age_days': round(age, 1) if age is not None else None,
                    'info_url': it.findtext('comments') or ''})
    return out


def search(ix, artist_name, album_title, timeout=45):
    s = _settings(ix)
    cats = ','.join(str(c) for c in (s.get('categories') or DEFAULT_CATS))
    results, seen = [], set()
    queries = [{'t': 'search', 'q': clean_query('%s %s' % (artist_name, album_title)), 'cat': cats}]
    if s.get('music_search', True):
        queries.insert(0, {'t': 'music', 'artist': clean_query(artist_name), 'album': clean_query(album_title), 'cat': cats})
    for qp in queries:
        try:
            items = _parse(http(_url(ix, qp), headers={'Accept': 'application/xml'}, timeout=timeout), ix['name'])
        except HttpError:
            if qp['t'] == 'music':            # many indexers don't support t=music; fall through to plain search
                continue
            raise
        for i in items:
            if i['guid'] not in seen:
                seen.add(i['guid']); results.append(i)
        if len(results) >= 5:
            break
    return results


def rss(ix, timeout=45):
    s = _settings(ix)
    cats = ','.join(str(c) for c in (s.get('categories') or DEFAULT_CATS))
    return _parse(http(_url(ix, {'t': 'search', 'cat': cats}), headers={'Accept': 'application/xml'}, timeout=timeout),
                  ix['name'])


def test(ix):
    caps = http(_url(ix, {'t': 'caps'}), headers={'Accept': 'application/xml'}, timeout=20)
    if not isinstance(caps, str) or '<caps' not in caps:
        raise HttpError('no caps response — check URL, API path and key')
    music = bool(re.search(r'<music-search[^>]*available="yes"', caps))
    n = len(rss(ix))
    return {'ok': True, 'music_search': music, 'rss_items': n}


def download_nzb(release):
    body, ctype = http(release['download_url'], headers={'Accept': 'application/x-nzb, */*'}, timeout=60, raw=True)
    if b'<nzb' not in body[:2000] and b'<?xml' not in body[:100]:
        raise HttpError('indexer did not return an NZB (%s)' % (body[:120].decode('utf-8', 'replace')))
    return body


def enabled(kind='search'):
    rows = db.q('SELECT * FROM indexers WHERE enabled=1 AND %s=1 ORDER BY priority, id' % ('rss' if kind == 'rss' else 'search'))
    for r in rows:
        r['settings'] = db.jload(r['settings'], {})
    return rows
