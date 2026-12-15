"""Newznab indexers (direct, or through Prowlarr's per-indexer Newznab proxy: http://prowlarr:9696/<id>/)."""
import html
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from . import db
from .util import http, HttpError, clean_query, log

L = log('indexer')
NS = {'newznab': 'http://www.newznab.com/DTD/2010/feeds/attributes/'}
DEFAULT_CATS = [3000, 3010, 3040]       # Audio, Audio/MP3, Audio/Lossless
SEARCH_PAGE_SIZE = 100
MAX_SEARCH_PAGES = 5
_cooldowns = {}
_cooldown_lock = threading.Lock()


class _Feed(list):
    """A normal list with optional Newznab paging metadata."""
    total = None
    offset = None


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
    out = _Feed()
    try:
        root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        raise HttpError('indexer returned invalid XML')
    err = root if root.tag == 'error' else root.find('error')
    if err is not None:
        raise HttpError('indexer error %s: %s' % (err.get('code'), err.get('description')),
                        429 if err.get('code') == '500' else None)
    if root.tag.split('}')[-1] not in ('rss', 'feed') and root.find('channel') is None:
        # a login page, a Cloudflare check, a proxy error page… that happens to be well-formed
        raise HttpError('indexer returned a <%s> page instead of a Newznab feed (check the URL and API key)' % root.tag[:20])
    response = next((node for node in root.iter() if node.tag.split('}')[-1] == 'response'), None)
    if response is not None:
        for key in ('total', 'offset'):
            value = response.get(key, '')
            if value.isdigit(): setattr(out, key, int(value))
    for it in root.iter('item'):
        attrs = {}
        for a in (node for node in it if node.tag.split('}')[-1] == 'attr'):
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


def _feed(ix, params, timeout):
    settings = _settings(ix)
    key = (ix.get('id'), settings.get('url'), settings.get('api_path'))
    with _cooldown_lock:
        remaining = _cooldowns.get(key, 0) - time.monotonic()
    if remaining > 0:
        raise HttpError('Indexer request limit reached; retry in %d seconds' % (remaining + 1), 429, remaining)
    try:
        items=_parse(http(_url(ix, params), headers={'Accept': 'application/xml'}, timeout=timeout), ix['name'])
        for item in items:item['protocol']='torrent' if ix.get('kind')=='torznab' else 'usenet'
        return items
    except HttpError as error:
        if error.status == 429:
            value = getattr(error, 'retry_after', None)
            try: delay = float(value)
            except (TypeError, ValueError):
                try: delay = parsedate_to_datetime(value).timestamp() - time.time()
                except (TypeError, ValueError, OverflowError): delay = 60
            delay = max(1, min(delay, 86400))
            with _cooldown_lock: _cooldowns[key] = time.monotonic() + delay
        raise


def search(ix, artist_name, album_title, timeout=45, accept=None, diagnostics=None, deadline=None):
    """Try both query forms, then bounded older pages until a usable match exists.

    A page full of unrelated posts is not a successful album search. Callers
    can supply the real decision engine to stop as soon as a usable match is
    found. Indexers that ignore offset are detected by their repeated GUIDs.
    """
    s = _settings(ix)
    cats = ','.join(str(c) for c in (s.get('categories') or DEFAULT_CATS))
    results, seen = [], set()
    queries = [{'t': 'search', 'q': clean_query('%s %s' % (artist_name, album_title)), 'cat': cats}]
    if s.get('music_search', True):
        queries.insert(0, {'t': 'music', 'artist': clean_query(artist_name), 'album': clean_query(album_title), 'cat': cats})
    states = [{'params': qp, 'offset': 0, 'more': True, 'seen': set()} for qp in queries]
    for page in range(MAX_SEARCH_PAGES):
        for state in states:
            if not state['more']: continue
            qp = dict(state['params'], offset=state['offset'], limit=SEARCH_PAGE_SIZE)
            report = {'indexer': ix['name'], 'type': qp['t'], 'artist': artist_name,
                      'album': album_title, 'offset': state['offset']}
            if diagnostics is not None: diagnostics.append(report)
            remaining = deadline - time.monotonic() if deadline is not None else timeout
            if remaining <= 0:
                report.update(error='Search time budget reached', limited=True)
                return results
            try:
                items = _feed(ix, qp, min(timeout, remaining))
            except HttpError as error:
                state['more'] = False
                report['error'] = 'Indexer request failed' + (' (HTTP %s)' % error.status if error.status else '')
                report['fallback'] = qp['t'] == 'music' and page == 0 and error.status != 429
                if error.status == 429:
                    report.update(limited=True, rate_limited=True)
                    if results: return results
                    raise
                if qp['t'] == 'music' or results: continue
                raise
            page_keys = set()
            for item in items:
                key = item.get('guid') or item.get('download_url') or (item.get('title'), item.get('size'))
                page_keys.add(key)
                if key not in seen:
                    seen.add(key); results.append(item)
            total = getattr(items, 'total', None)
            response_offset = getattr(items, 'offset', None)
            next_offset = state['offset'] + len(items)
            state['more'] = bool(items) and (next_offset < total if total is not None else len(items) >= SEARCH_PAGE_SIZE)
            # The first generic page can overlap the structured page completely;
            # only an older page with no new results proves paging is stuck.
            if page and (not page_keys - state['seen'] or response_offset is not None and response_offset != state['offset']):
                report['paging_unavailable'] = state['more']
                state['more'] = False
            report.update(returned=len(items), total=total, more=state['more'],
                          limited=bool(state['more'] and page == MAX_SEARCH_PAGES - 1))
            state['offset'] = next_offset
            state['seen'].update(page_keys)
            if accept is not None and accept(results): return results
        if not any(state['more'] for state in states): break
    return results


def rss(ix, timeout=45):
    s = _settings(ix)
    cats = ','.join(str(c) for c in (s.get('categories') or DEFAULT_CATS))
    return _feed(ix, {'t': 'search', 'cat': cats}, timeout)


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
