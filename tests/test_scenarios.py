"""End-to-end scenarios against a fake world: a MusicBrainz-shaped metadata server, a Newznab indexer and an NZBGet
JSON-RPC server, all in-process, plus real FLAC/MP3 files made with ffmpeg. Audarr's own code (HTTP API, job queue,
decision engine, importer, organizer, reconcile, backup/restore) runs unmodified.

Each test is one user story; they share one library and run in order (test_01 ... test_NN)."""
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from audarr import config, db  # noqa: E402

HAVE_FFMPEG = shutil.which('ffmpeg') is not None
ART = '11111111-1111-1111-1111-111111111111'
ART2 = '22222222-2222-2222-2222-222222222222'
ART3 = '33333333-3333-3333-3333-333333333333'
ART4 = '44444444-4444-4444-4444-444444444444'


def tracks(*titles, length=1000):
    return [{'title': t, 'length': length} for t in titles]


# ---------------------------------------------------------------- the fake world
class World:
    def __init__(self):
        self.artists = {
            ART: {'name': 'The Testers', 'sort': 'Testers, The', 'groups': {
                'rg-first': ('First Light', 'Album', [], '2001-03-01', tracks('Dawn', 'Noon', 'Dusk')),
                'rg-second': ('Second Wind', 'Album', [], '2005-06-01', tracks('Gust', 'Gale', 'Calm')),
                'rg-third': ('Third Time', 'Album', [], '2009-09-09', tracks('One', 'Two', 'Three', 'Four')),
                'rg-single': ('Hit Single', 'Single', [], '2006-01-01', tracks('Hit Single')),
                'rg-live': ('Live at Home', 'Album', ['Live'], '2007-01-01', tracks('Dawn (live)', 'Dusk (live)', 'Gale (live)')),
            }},
            'b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d': {'name': 'The Beatles', 'sort': 'Beatles, The', 'groups': {}},
            ART2: {'name': 'Other Band', 'sort': 'Other Band', 'groups': {
                'rg-other': ('Elsewhere', 'Album', [], '2010-01-01', tracks('Far', 'Away', 'Gone')),
            }},
            ART3: {'name': 'Sigur Rós', 'sort': 'Sigur Rós', 'groups': {
                'rg-agaetis': ('Ágætis byrjun', 'Album', [], '1999-06-12', tracks('Svefn-g-englar', 'Starálfur', 'Flugufrelsarinn')),
                'rg-brackets': ('( )', 'Album', [], '2002-10-28', tracks('Untitled #1', 'Untitled #2', 'Untitled #3')),
            }},
            ART4: {'name': 'AC/DC', 'sort': 'AC/DC', 'groups': {
                'rg-acdc-live': ('Live: 2 Disc', 'Album', [], '1992-10-27', [dict(t, disc=1) for t in tracks('Thunderstruck', 'Shoot to Thrill')]
                            + [dict(t, disc=2) for t in tracks('Hells Bells', 'Highway to Hell')]),
                'rg-bib': ('Back in Black', 'Album', [], '1980-07-25', tracks('Hells Bells', 'Shoot to Thrill', 'What Do You Do for Money Honey')),
            }},
        }
        self.releases = []                     # newznab items: dicts with title, size, id
        self.nzb = {}                          # nzbget: id -> {name, category, state, dest}
        self.next_id = 100
        self.calls = []

    # helpers for tests
    def release(self, title, size_mb, rid=None):
        rid = rid or 'r%d' % (len(self.releases) + 1)
        self.releases.append({'title': title, 'size': int(size_mb * 1e6), 'id': rid})
        return rid

    def artist_of(self, rg):
        for k, a in self.artists.items():
            if rg in a['groups']:
                return k, a

    def group(self, rg):
        for a in self.artists.values():
            if rg in a['groups']:
                return a['groups'][rg]


def rel_id(rg):
    """A real-looking (UUID) release id per release group, as MusicBrainz has."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'release:' + rg))


def _mb_group(rgid, g, artist_name):
    title, prim, sec, date, _t = g
    return {'id': rgid, 'title': title, 'primary-type': prim, 'secondary-types': sec, 'first-release-date': date,
            'disambiguation': '', 'artist-credit': [{'name': artist_name, 'joinphrase': ''}]}


def handler_for(world):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _out(self, code, body, ctype='application/json'):
            data = body if isinstance(body, bytes) else (json.dumps(body) if not isinstance(body, str) else body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            world.calls.append(('GET', u.path, q))
            p = u.path
            if p.startswith('/ws/2/'):
                return self.mb(p[len('/ws/2/'):], q)
            if p == '/nz/api':
                return self.newznab(q)
            if p.startswith('/nz/get/'):
                rid = p.rsplit('/', 1)[1]
                return self._out(200, '<?xml version="1.0"?><nzb><file subject="%s"/></nzb>' % rid, 'application/x-nzb')
            if p.startswith('/cover/'):
                return self._out(404, {'error': 'none'})
            return self._out(404, {'error': 'nope'})

        def mb(self, p, q):
            if p.startswith('artist/'):
                mbid = p.split('/')[1]
                a = world.artists.get(mbid)
                if not a:
                    return self._out(404, {'error': 'Not Found'})
                return self._out(200, {'id': mbid, 'name': a['name'], 'sort-name': a['sort'], 'type': 'Group',
                                       'country': 'US', 'disambiguation': '', 'relations': [], 'score': 100})
            if p == 'artist':                              # search
                term = (q.get('query') or '').lower()
                hits = [{'id': k, 'name': a['name'], 'sort-name': a['sort'], 'type': 'Group', 'score': 100}
                        for k, a in world.artists.items() if a['name'].lower() in term or term in a['name'].lower()]
                return self._out(200, {'artists': hits, 'count': len(hits)})
            if p == 'release-group':
                a = world.artists.get(q.get('artist'))
                gs = [_mb_group(k, g, a['name']) for k, g in (a['groups'].items() if a else [])]
                return self._out(200, {'release-groups': gs, 'release-group-count': len(gs)})
            if p == 'release' and q.get('artist'):
                a = world.artists.get(q.get('artist'))
                rels = [{'id': rel_id(k), 'status': 'Official', 'release-group': _mb_group(k, g, a['name']),
                         'artist-credit': [{'name': a['name']}]} for k, g in (a['groups'].items() if a else [])]
                return self._out(200, {'releases': rels, 'release-count': len(rels)})
            if p == 'release' and q.get('release-group'):
                rg = q['release-group']; g = world.group(rg)
                discs = sorted({t.get('disc', 1) for t in g[4]}) if g else []
                rels = [{'id': rel_id(rg), 'title': g[0], 'status': 'Official', 'date': g[3], 'country': 'US', 'disambiguation': '',
                         'media': [{'format': 'CD', 'track-count': len([t for t in g[4] if t.get('disc', 1) == dn])} for dn in discs]}] if g else []
                return self._out(200, {'releases': rels, 'release-count': len(rels)})
            if p.startswith('release-group/'):
                rg = p.split('/')[1]; g = world.group(rg)
                if not g:
                    return self._out(404, {'error': 'Not Found'})
                return self._out(200, _mb_group(rg, g, world.artist_of(rg)[1]['name']))
            if p.startswith('release/'):
                rid = p.split('/')[1]
                rg = next((k for a in world.artists.values() for k in a['groups'] if rel_id(k) == rid), None)
                g = world.group(rg) if rg else None
                if not g:
                    return self._out(404, {'error': 'Not Found'})
                amb, a = world.artist_of(rg)
                media = []
                for dn in sorted({t.get('disc', 1) for t in g[4]}):
                    ts = [t for t in g[4] if t.get('disc', 1) == dn]
                    media.append({'position': dn, 'tracks': [{'position': i, 'title': t['title'], 'length': t['length'] * 1000,
                                                              'recording': {'id': 'rec-%s-%d-%d' % (rg, dn, i)}} for i, t in enumerate(ts, 1)]})
                for m in media:
                    m.update(format='CD', **{'track-count': len(m['tracks'])})
                return self._out(200, {'id': rel_id(rg), 'title': g[0], 'date': g[3], 'media': media,
                                       'artist-credit': [{'name': a['name'], 'artist': {'id': amb}}],
                                       'release-group': _mb_group(rg, g, a['name'])})
            return self._out(404, {'error': 'unknown mb path ' + p})

        def newznab(self, q):
            t = q.get('t')
            if t == 'caps':
                return self._out(200, '<caps><searching><music-search available="yes"/></searching></caps>', 'application/xml')
            words = [w for w in re.split(r'\W+', ' '.join([q.get('q', ''), q.get('artist', ''), q.get('album', '')]).lower()) if w]
            items = [r for r in world.releases if all(w in r['title'].lower() for w in words)] if words else list(world.releases)
            xml = ['<?xml version="1.0"?><rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel>']
            for r in items:
                xml.append('<item><title>%s</title><guid>%s</guid><link>http://127.0.0.1:%d/nz/get/%s</link>'
                           '<pubDate>Mon, 23 Nov 2026 10:00:00 +0000</pubDate>'
                           '<newznab:attr name="category" value="3040"/><newznab:attr name="size" value="%d"/></item>'
                           % (r['title'].replace('&', '&amp;'), r['id'], self.server.server_address[1], r['id'], r['size']))
            xml.append('</channel></rss>')
            return self._out(200, ''.join(xml), 'application/xml')

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(n) or b'{}')
            if self.path.endswith('/jsonrpc'):
                return self._out(200, {'result': self.nzbget(body.get('method'), body.get('params') or [])})
            return self._out(404, {})

        def nzbget(self, m, p):
            world.calls.append(('RPC', m, p[:3] if m == 'append' else p))
            if m == 'version':
                return '24.0'
            if m == 'config':
                return [{'Name': 'Category1.Name', 'Value': 'Music'}]
            if m == 'append':
                world.next_id += 1
                world.nzb[world.next_id] = {'name': p[0][:-4], 'category': p[2], 'state': 'QUEUED', 'dest': None,
                                            'health': 1000}
                return world.next_id
            if m == 'listgroups':
                return [{'NZBID': i, 'NZBName': d['name'], 'Status': d['state'], 'FileSizeMB': 300, 'RemainingSizeMB': 100,
                         'Health': d['health'], 'CriticalHealth': 900}
                        for i, d in world.nzb.items() if d['state'] in ('QUEUED', 'DOWNLOADING', 'PAUSED')]
            if m == 'history':
                return [{'NZBID': i, 'Name': d['name'], 'Status': d['state'], 'FileSizeMB': 300, 'DestDir': d['dest'],
                         'FinalDir': ''} for i, d in world.nzb.items() if d['state'] not in ('QUEUED', 'DOWNLOADING', 'PAUSED')]
            if m == 'editqueue':
                for i in p[2]:
                    world.nzb.pop(i, None)
                return True
            return None
    return H


def make_audio(path, title, track, album, artist, fmt='flac', bitrate='320k', disc=None, tags=True):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    args = ['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=%d:duration=1' % (300 + track * 40)]
    if tags:
        args += ['-metadata', 'title=%s' % title, '-metadata', 'track=%d' % track, '-metadata', 'album=%s' % album,
                 '-metadata', 'artist=%s' % artist] + (['-metadata', 'disc=%d' % disc] if disc else [])
    else:
        args += ['-map_metadata', '-1']
    args += (['-c:a', 'libmp3lame', '-b:a', bitrate] if fmt == 'mp3' else ['-c:a', 'flac'])
    subprocess.run(args + [path], check=True)


@unittest.skipUnless(HAVE_FFMPEG, 'needs ffmpeg')
class Scenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='audarr-scn-')
        cls.music = os.path.join(cls.tmp, 'music'); os.makedirs(cls.music)
        cls.dl = os.path.join(cls.tmp, 'downloads'); os.makedirs(cls.dl)
        cls.bin = os.path.join(cls.tmp, 'recycle')
        cls.world = World()
        cls.fake = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(cls.world))
        cls.fake.daemon_threads = True
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        fport = cls.fake.server_address[1]
        cls.fport = fport

        config.CONFIG_DIR = os.path.join(cls.tmp, 'config')
        cfg = config.load()
        cfg['host'].update(bind='127.0.0.1', port=0, password_hash='', auth_required='disabled_for_local')
        cfg['metadata'].update(musicbrainz_url='http://127.0.0.1:%d/ws/2' % fport, musicbrainz_search_url='http://127.0.0.1:%d/ws/2' % fport,
                               musicbrainz_rate_limit=0, search_rate_limit=0, use_deezer_images=False, use_wikipedia_overview=False)
        cfg['media'].update(recycle_bin=cls.bin, delete_empty_folders=True)
        db.init(config.path('audarr.db'))
        from audarr import __main__ as main, api, jobs, metadata
        main.seed()
        metadata._cache.clear()
        cls.jobs = jobs
        cls.srv = api.bind()
        cls.base = 'http://127.0.0.1:%d/api/v1' % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        # no cover-art lookups to the internet during the run
        cls._cover = mock.patch('audarr.metadata.cover_url', lambda rg, size=500: 'http://127.0.0.1:%d/cover/%s' % (fport, rg))
        cls._cover.start()

    @classmethod
    def tearDownClass(cls):
        cls._cover.stop()
        cls.srv.shutdown(); cls.fake.shutdown()

    # ---------------------------------------------------------------- helpers
    def api(self, method, path, body=None, expect=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                code, out = r.status, json.loads(r.read() or b'null')
        except urllib.error.HTTPError as e:
            code, out = e.code, json.loads(e.read() or b'null')
        if expect is not None:
            self.assertEqual(code, expect, '%s %s -> %s %s' % (method, path, code, out))
        return out

    def run_jobs(self):
        return self.jobs.run_queued()

    def album(self, title):
        return db.q1('SELECT * FROM albums WHERE title=?', (title,))

    def complete(self, nzbid, files, state='SUCCESS/ALL', folder=None):
        """The fake NZBGet finishes a download: write files into a job folder and move it to history."""
        d = self.world.nzb[nzbid]
        dest = folder or os.path.join(self.dl, re.sub(r'[^\w.-]+', '_', d['name']))
        os.makedirs(dest, exist_ok=True)
        for f in files:
            f(dest)
        d.update(state=state, dest=dest)
        return dest

    def album_files(self, album, artist='The Testers', fmt='flac', titles=None, prefix=''):
        g = [g for a in self.world.artists.values() for k, g in a['groups'].items() if g[0] == album][0]
        names = titles or [t['title'] for t in g[4]]
        ext = 'mp3' if fmt == 'mp3' else 'flac'
        return [lambda dest, i=i, t=t: make_audio(os.path.join(dest, '%s%02d - %s.%s' % (prefix, i, t, ext)), t, i, album, artist, fmt)
                for i, t in enumerate(names, 1)]

    def last_nzb(self):
        return max(self.world.nzb)

    # ---------------------------------------------------------------- setup: library, indexer, client
    def test_01_setup(self):
        rf = self.api('POST', '/rootfolder', {'path': self.music}, expect=201)
        self.__class__.root_id = rf['id']
        self.api('POST', '/indexer', {'name': 'FakeIndexer', 'settings': {'url': 'http://127.0.0.1:%d/nz' % self.fport,
                                                                           'api_path': '/api', 'api_key': 'k'}}, expect=201)
        self.api('POST', '/downloadclient', {'name': 'FakeNZBGet', 'kind': 'nzbget', 'settings': {
            'host': '127.0.0.1', 'port': self.fport, 'category': 'Music'}}, expect=201)
        self.assertTrue(self.api('POST', '/indexer/test', {'settings': {'url': 'http://127.0.0.1:%d/nz' % self.fport}})['ok'])
        self.assertTrue(self.api('POST', '/downloadclient/test', {'kind': 'nzbget', 'settings': {'host': '127.0.0.1', 'port': self.fport}})['ok'])
        lossless = next(p for p in self.api('GET', '/qualityprofile') if p['name'] == 'Lossless')
        studio = next(p for p in self.api('GET', '/metadataprofile') if p['name'] == 'Studio Albums')
        self.__class__.qp, self.__class__.mp = lossless['id'], studio['id']

    def test_02_add_artist_gets_only_real_albums(self):
        found = self.api('GET', '/artist/lookup?term=testers')
        self.assertEqual(found[0]['mbid'], ART)
        a = self.api('POST', '/artist', {'mbid': ART, 'root_folder_id': self.root_id, 'quality_profile_id': self.qp,
                                         'metadata_profile_id': self.mp, 'monitor': 'all', 'search': False}, expect=201)
        self.__class__.artist_id = a['id']
        self.run_jobs()
        titles = sorted(al['title'] for al in db.q('SELECT title FROM albums WHERE artist_id=?', (a['id'],)))
        self.assertEqual(titles, ['First Light', 'Second Wind', 'Third Time'])       # no single, no live album
        self.assertEqual(self.album('First Light')['track_count'], 3)
        # adding the same artist twice is refused politely
        self.api('POST', '/artist', {'mbid': ART, 'root_folder_id': self.root_id, 'quality_profile_id': self.qp,
                                     'metadata_profile_id': self.mp}, expect=400)

    def test_03_search_grabs_the_right_release(self):
        self.world.release('The.Testers.S01E02.First.Light.1080p.WEB.h264', 1500)                # TV episode
        self.world.release('The Testers - Hit Single (Single) 2006 WEB FLAC', 30)                   # a single
        self.world.release('The Testers - First Light (2001) [MP3 320]', 100)                       # not lossless
        self.world.release('The Testers - First Light (2001) [FLAC]', 300)                          # the one
        al = self.album('First Light')
        res = self.api('GET', '/release?albumId=%d' % al['id'])
        approved = [r for r in res['releases'] if r['approved']]
        self.assertEqual([r['title'] for r in approved], ['The Testers - First Light (2001) [FLAC]'])
        rejected = {r['title']: r['rejections'] for r in res['releases'] if not r['approved']}
        self.assertTrue(any('TV' in x or 'episode' in x.lower() for x in rejected['The.Testers.S01E02.First.Light.1080p.WEB.h264']))
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]})
        self.run_jobs()
        dlrow = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.assertEqual(dlrow['title'], 'The Testers - First Light (2001) [FLAC]')
        self.assertEqual(self.world.nzb[int(dlrow['download_id'])]['category'], 'Music')
        # searching again while it downloads must not grab a second copy
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]})
        self.run_jobs()
        self.assertEqual(db.q1("SELECT COUNT(*) n FROM downloads WHERE album_id=?", (al['id'],))['n'], 1)

    def test_04_queue_then_import(self):
        nz = self.last_nzb()
        self.world.nzb[nz]['state'] = 'DOWNLOADING'
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        q = self.api('GET', '/queue')
        self.assertTrue(any(x['status'] == 'downloading' for x in q))
        src = self.complete(nz, self.album_files('First Light'))
        with open(os.path.join(src, 'release.nfo'), 'w') as f:
            f.write('nfo')
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        al = self.album('First Light')
        files = db.q('SELECT * FROM track_files WHERE album_id=?', (al['id'],))
        self.assertEqual(len(files), 3)
        for f in files:
            self.assertTrue(f['path'].startswith(os.path.join(self.music, 'The Testers')), f['path'])
            self.assertTrue(os.path.exists(f['path']))
            self.assertEqual(f['quality'], 'flac')
        linked = db.q1('SELECT COUNT(*) n FROM tracks WHERE album_id=? AND track_file_id IS NOT NULL', (al['id'],))['n']
        self.assertEqual(linked, 3)
        self.assertFalse(os.path.exists(src), 'the emptied download folder (only an .nfo left) is cleaned up')
        self.assertTrue(db.q1("SELECT id FROM history WHERE event='imported' AND album_id=?", (al['id'],)))
        self.assertNotIn(nz, self.world.nzb, 'completed download removed from the client')

    def test_05_failed_download_is_blocklisted_and_next_one_grabbed(self):
        self.world.release('The Testers-Second Wind-2005-FLAC', 280)
        self.world.release('The Testers - Second Wind (2005) [FLAC 24bit]', 600)
        al = self.album('Second Wind')
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        first = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.complete(int(first['download_id']), [], state='FAILURE/PAR')
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        bl = self.api('GET', '/blocklist')
        self.assertIn(first['title'], [b['source_title'] for b in (bl.get('records') if isinstance(bl, dict) else bl)])
        self.run_jobs()                                         # the automatic re-search
        second = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.assertNotEqual(second['title'], first['title'])
        self.assertIn(second['status'], ('queued', 'downloading'))

    def test_06_health_paused_download_counts_as_failed(self):
        al = self.album('Second Wind')
        cur = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        n = self.world.nzb[int(cur['download_id'])]
        n.update(state='PAUSED', health=500)
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?', (cur['id'],))['status'], 'failed')

    def test_07_wrong_files_are_blocked_then_import_anyway(self):
        self.world.release('The Testers - Third Time (2009) FLAC', 320)
        al = self.album('Third Time')
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        # the download actually holds another album's songs
        self.complete(int(d['download_id']), self.album_files('First Light', titles=['Alpha', 'Beta', 'Gamma', 'Delta']))
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        d = db.q1('SELECT * FROM downloads WHERE id=?', (d['id'],))
        self.assertEqual(d['status'], 'blocked')
        self.assertIn('match', d['status_message'])
        r = self.api('POST', '/queue/%d/import' % d['id'], {'force': True})
        self.assertTrue(r.get('ok'), r)
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (al['id'],))['n'], 4)
        self.__class__.third_id = al['id']

    def test_08_wrong_files_reconcile_and_delete(self):
        mm = self.api('GET', '/wanted/mismatch')
        recs = mm.get('records', mm) if isinstance(mm, dict) else mm
        ids = [r.get('album_id') or r.get('id') for r in recs]
        self.assertIn(self.third_id, ids)
        rec = self.api('GET', '/reconcile/%d' % self.third_id)
        self.assertIn('action', rec)
        out = self.api('POST', '/reconcile/%d' % self.third_id, {'action': 'delete'}, expect=200)
        self.assertTrue(out)
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (self.third_id,))['n'], 0)
        self.assertTrue(os.path.isdir(os.path.join(self.music, 'The Testers')), 'artist folder kept')
        self.assertTrue(os.listdir(self.bin), 'deleted files went to the recycle bin')

    def test_09_upgrade_replaces_lower_quality(self):
        anyp = next(p for p in self.api('GET', '/qualityprofile') if p['name'] == 'Any')
        self.api('PUT', '/artist/%d' % self.artist_id, {'quality_profile_id': anyp['id']}, expect=200)
        al = self.album('Second Wind')
        # put an MP3 copy into the library by hand, then let a scan pick it up
        folder = os.path.join(self.music, 'The Testers', 'Second Wind (2005)')
        for f in self.album_files('Second Wind', fmt='mp3'):
            f(folder)
        db.x("UPDATE downloads SET status='failed' WHERE album_id=? AND status IN ('queued','downloading')", (al['id'],))
        self.api('POST', '/command', {'name': 'RefreshArtist', 'artist_id': self.artist_id}); self.run_jobs()
        q = [f['quality'] for f in db.q('SELECT quality FROM track_files WHERE album_id=?', (al['id'],))]
        self.assertEqual(len(q), 3)
        self.assertTrue(all(x.startswith('mp3') for x in q), q)
        cut = self.api('GET', '/wanted/cutoff')
        recs = cut.get('records', cut) if isinstance(cut, dict) else cut
        self.assertIn(al['id'], [r.get('album_id') or r.get('id') for r in recs])
        db.x('DELETE FROM blocklist')
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.assertIn('FLAC', d['title'])
        self.complete(int(d['download_id']), self.album_files('Second Wind'))
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        q = sorted(f['quality'] for f in db.q('SELECT quality FROM track_files WHERE album_id=?', (al['id'],)))
        self.assertEqual(q, ['flac'] * 3)
        self.assertEqual(len([p for p in os.listdir(folder) if p.endswith('.mp3')]), 0, 'old MP3s replaced')

    def test_10_library_import_adopts_existing_folder(self):
        folder = os.path.join(self.music, 'Other Band', 'Elsewhere')
        for f in self.album_files('Elsewhere', artist='Other Band'):
            f(folder)
        un = self.api('GET', '/unmapped')
        self.assertIn(os.path.join(self.music, 'Other Band'), [u['path'] for u in un])
        m = self.api('GET', '/libraryimport/match?path=' + urllib.parse.quote(os.path.join(self.music, 'Other Band')))
        self.assertEqual(m['candidates'][0]['mbid'], ART2)
        a = self.api('POST', '/libraryimport', {'mbid': ART2, 'path': os.path.join(self.music, 'Other Band'),
                                                'quality_profile_id': self.qp, 'metadata_profile_id': self.mp}, expect=200)
        self.run_jobs()
        al = db.q1('SELECT * FROM albums WHERE artist_id=? AND title=?', (a['id'], 'Elsewhere'))
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (al['id'],))['n'], 3)
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM tracks WHERE album_id=? AND track_file_id IS NOT NULL', (al['id'],))['n'], 3)
        self.__class__.other_id = a['id']

    def test_11_organize_renames_to_the_format(self):
        prev = self.api('GET', '/artist/%d/organize' % self.other_id)
        self.assertTrue(prev['files'], 'the "Elsewhere" folder is not in the album format yet')
        self.api('POST', '/command', {'name': 'OrganizeArtist', 'artist_id': self.other_id}); self.run_jobs()
        files = [f['path'] for f in db.q('SELECT path FROM track_files WHERE artist_id=?', (self.other_id,))]
        self.assertTrue(all(os.path.exists(p) for p in files))
        self.assertTrue(all('Elsewhere (2010)' in p for p in files), files)
        self.assertFalse(os.path.exists(os.path.join(self.music, 'Other Band', 'Elsewhere')), 'old folder removed')
        self.assertFalse(self.api('GET', '/artist/%d/organize' % self.other_id)['files'], 'organizing twice changes nothing')

    def test_12_rss_sync_grabs_a_wanted_album(self):
        db.x("UPDATE downloads SET status='failed' WHERE status IN ('queued','downloading')")
        self.world.releases.clear()
        self.world.release('The Testers - Third Time (2009) [FLAC] WEB', 310)
        self.world.release('Somebody Else - Random Album (2020) FLAC', 300)
        self.api('POST', '/command', {'name': 'RssSync'}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (self.third_id,))
        self.assertTrue(d and d['title'] == 'The Testers - Third Time (2009) [FLAC] WEB', d)
        self.assertFalse(db.q1("SELECT id FROM downloads WHERE title LIKE 'Somebody Else%'"))

    def test_13_remote_path_mapping(self):
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (self.third_id,))
        local = os.path.join(self.dl, 'mapped')
        self.complete(int(d['download_id']), self.album_files('Third Time'), folder=os.path.join(local, 'job'))
        self.world.nzb[int(d['download_id'])]['dest'] = '/remote/downloads/job'          # what the client reports
        self.api('POST', '/remotepathmapping', {'host': '127.0.0.1', 'remote_path': '/remote/downloads/', 'local_path': local + '/'}, expect=201)
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?', (d['id'],))['status'], 'imported')

    def test_14_zip_release_is_unpacked(self):
        al = self.album('First Light')
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        tmp = tempfile.mkdtemp(dir=self.tmp)
        for f in self.album_files('First Light'):
            f(tmp)
        zpath = os.path.join(self.dl, 'zipped', 'first.zip'); os.makedirs(os.path.dirname(zpath))
        with zipfile.ZipFile(zpath, 'w') as z:
            for n in os.listdir(tmp):
                z.write(os.path.join(tmp, n), n)
        cid = self.api('POST', '/manualimport', {'album_id': al['id'], 'path': os.path.dirname(zpath)})['id']
        self.run_jobs()
        self.assertEqual(db.q1('SELECT status FROM commands WHERE id=?', (cid,))['status'], 'completed')
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (al['id'],))['n'], 3)

    def test_15_rename_after_format_change(self):
        self.api('PUT', '/config/media', {'standard_track_format': '{track:00}. {Track Title}'}, expect=200)
        self.api('POST', '/command', {'name': 'RenameArtist', 'artist_id': self.artist_id}); self.run_jobs()
        al = self.album('First Light')
        names = sorted(os.path.basename(f['path']) for f in db.q('SELECT path FROM track_files WHERE album_id=?', (al['id'],)))
        self.assertEqual(names, ['01. Dawn.flac', '02. Noon.flac', '03. Dusk.flac'])

    def test_16_backup_and_restore_round_trip(self):
        from audarr import restore
        name = self.api('POST', '/system/backup', {})['file']
        n_before = db.q1('SELECT COUNT(*) n FROM artists')['n']
        with mock.patch.object(restore, '_restart'):
            r = self.api('POST', '/system/backup/restore', {'type': 'manual', 'name': name}, expect=200)
        self.assertEqual(r['artists'], n_before)
        self.assertTrue(os.path.isfile(config.path('restore-pending', 'audarr.db')))
        self.assertTrue(os.path.isfile(config.path('Backups', 'manual', r['safety_backup'])))
        shutil.rmtree(config.path('restore-pending'))               # (applied at the next start; not restarted here)

    def test_17_import_from_lidarr_backup(self):
        b = io.BytesIO()
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, 'lidarr.db'); c = sqlite3.connect(p)
            c.executescript('''
              CREATE TABLE ArtistMetadata (Id INTEGER PRIMARY KEY, ForeignArtistId TEXT, Name TEXT);
              CREATE TABLE Artists (Id INTEGER PRIMARY KEY, ArtistMetadataId INT, Path TEXT, Monitored INT, QualityProfileId INT,
                                    MetadataProfileId INT, MonitorNewItems INT, SortName TEXT);
              CREATE TABLE Albums (Id INTEGER PRIMARY KEY, ArtistMetadataId INT, ForeignAlbumId TEXT, Monitored INT, Title TEXT);
              CREATE TABLE RootFolders (Id INTEGER PRIMARY KEY, Path TEXT);
              CREATE TABLE QualityProfiles (Id INTEGER PRIMARY KEY, Name TEXT, Cutoff INT, Items TEXT, UpgradeAllowed INT);
              CREATE TABLE MetadataProfiles (Id INTEGER PRIMARY KEY, Name TEXT, PrimaryAlbumTypes TEXT, SecondaryAlbumTypes TEXT, ReleaseStatuses TEXT);
              CREATE TABLE Indexers (Id INTEGER PRIMARY KEY, Name TEXT, Implementation TEXT, Settings TEXT, ConfigContract TEXT,
                                     EnableRss INT, EnableAutomaticSearch INT, EnableInteractiveSearch INT, Priority INT);
              CREATE TABLE DownloadClients (Id INTEGER PRIMARY KEY, Enable INT, Name TEXT, Implementation TEXT, Settings TEXT, Priority INT);
              CREATE TABLE RemotePathMappings (Id INTEGER PRIMARY KEY, Host TEXT, RemotePath TEXT, LocalPath TEXT);''')
            c.execute("INSERT INTO ArtistMetadata VALUES (1, ?, 'The Testers'), (2, ?, 'Other Band')", (ART, ART2))
            c.execute("INSERT INTO RootFolders VALUES (1, '/lidarr/music')")
            c.execute("INSERT INTO Artists VALUES (1, 1, '/lidarr/music/The Testers', 1, 1, 1, 0, 'Testers'),"
                      " (2, 2, '/lidarr/music/Other Band', 0, 1, 1, 1, 'Other Band')")
            c.execute("INSERT INTO QualityProfiles VALUES (1, 'Lossless', 1005, ?, 1)", (json.dumps([
                {'id': 1005, 'name': 'Lossless', 'allowed': True, 'items': [{'quality': 6, 'allowed': True}, {'quality': 21, 'allowed': True}]}]),))
            c.execute("INSERT INTO MetadataProfiles VALUES (1, 'Standard', ?, ?, ?)", (
                json.dumps([{'primaryAlbumType': 0, 'allowed': True}]), json.dumps([{'secondaryAlbumType': 0, 'allowed': True}]),
                json.dumps([{'releaseStatus': 0, 'allowed': True}])))
            c.execute("INSERT INTO Indexers VALUES (1, 'Geek', 'Newznab', ?, 'NewznabSettings', 1, 1, 1, 25)",
                      (json.dumps({'baseUrl': 'http://127.0.0.1:%d/nz2' % self.fport, 'apiPath': '/api', 'apiKey': 'REALKEY', 'categories': [3040]}),))
            c.execute("INSERT INTO DownloadClients VALUES (1, 1, 'SAB', 'Sabnzbd', ?, 1)", (json.dumps({'host': 'sab', 'port': 8080, 'apiKey': 'SABKEY', 'musicCategory': 'music'}),))
            c.commit(); c.close()
            with zipfile.ZipFile(b, 'w') as z:
                z.write(p, 'lidarr.db'); z.writestr('INFO', 'v3.1.6.5079\n')
        req = urllib.request.Request(self.base + '/lidarr/preview', data=b.getvalue(), method='POST',
                                     headers={'Content-Type': 'application/zip'})
        pv = json.loads(urllib.request.urlopen(req, timeout=60).read())
        self.assertEqual(pv['counts']['artists'], 2)
        self.assertEqual(pv['counts']['new_artists'], 0)                     # both already in Audarr
        self.assertFalse(pv['indexers'][0]['masked'])                         # backup carries the real key
        rep = self.api('POST', '/lidarr/import', {'backup': pv['backup'], 'roots': {'/lidarr/music': {'action': 'root', 'root_id': self.root_id}}})
        self.assertEqual(rep['artists_queued'], 0)
        self.assertIn('Geek', rep['indexers'])
        ix = next(i for i in self.api('GET', '/indexer') if i['name'] == 'Geek')
        self.assertEqual(ix['settings']['api_key'], 'REALKEY')
        self.assertEqual(ix['enabled'], 1)
        self.assertFalse(os.listdir(config.path('lidarr-upload')), 'uploaded backup deleted after the import')

    def test_18_monitoring_controls(self):
        r = self.api('PUT', '/artist/editor', {'ids': [self.artist_id], 'albums': 'none'})
        self.assertEqual(db.q1('SELECT SUM(monitored) n FROM albums WHERE artist_id=?', (self.artist_id,))['n'], 0)
        r = self.api('PUT', '/artist/editor', {'ids': [self.artist_id], 'albums': 'all'})
        self.assertEqual(r['albums'], 3)
        self.api('PUT', '/album/monitor', {'ids': 'nope', 'monitored': True}, expect=400)

    def test_19_delete_artist_with_files_uses_recycle_bin(self):
        folder = db.q1('SELECT path FROM artists WHERE id=?', (self.other_id,))['path']
        self.api('DELETE', '/artist/%d?deleteFiles=true' % self.other_id, expect=200)
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(any('Other Band' in n for n in os.listdir(self.bin)))
        self.assertTrue(os.path.isdir(self.music), 'root folder untouched')
        self.assertFalse(db.q1('SELECT id FROM track_files WHERE artist_id=?', (self.other_id,)))

    # ---------------------------------------------------------------- round two: the awkward cases
    def add(self, mbid):
        a = self.api('POST', '/artist', {'mbid': mbid, 'root_folder_id': self.root_id, 'quality_profile_id': self.qp,
                                         'metadata_profile_id': self.mp, 'monitor': 'all', 'search': False}, expect=201)
        self.run_jobs()
        return a['id']

    def grab_and_import(self, album_title, release_title, files, artist_id=None):
        al = db.q1('SELECT * FROM albums WHERE title=?' + (' AND artist_id=%d' % artist_id if artist_id else ''), (album_title,))
        db.x("UPDATE downloads SET status='failed' WHERE status IN ('queued','downloading')")
        self.world.releases.clear(); self.world.release(release_title, 320)
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.assertTrue(d and d['title'] == release_title, 'not grabbed: %s' % (d and d['title']))
        self.complete(int(d['download_id']), files)
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        return al, db.q1('SELECT * FROM downloads WHERE id=?', (d['id'],))

    def test_21_accents_and_punctuation_only_titles(self):
        aid = self.add(ART3)
        titles = sorted(r['title'] for r in db.q('SELECT title FROM albums WHERE artist_id=?', (aid,)))
        self.assertEqual(titles, ['( )', 'Ágætis byrjun'])
        al, d = self.grab_and_import('Ágætis byrjun', 'Sigur Ros - Agaetis Byrjun (1999) FLAC',
                                     self.album_files('Ágætis byrjun', artist='Sigur Rós'))
        self.assertEqual(d['status'], 'imported', d['status_message'])
        al, d = self.grab_and_import('( )', 'Sigur Ros - ( ) (2002) [FLAC]', self.album_files('( )', artist='Sigur Rós'))
        self.assertEqual(d['status'], 'imported', d['status_message'])
        for f in db.q('SELECT path FROM track_files WHERE artist_id=?', (aid,)):
            self.assertTrue(os.path.exists(f['path']))
            self.assertTrue(f['path'].startswith(os.path.join(self.music, 'Sigur Rós')), f['path'])

    def test_22_slash_in_artist_and_multi_disc_folders(self):
        aid = self.add(ART4)
        a = db.q1('SELECT path FROM artists WHERE id=?', (aid,))
        self.assertEqual(os.path.dirname(a['path']), self.music, 'AC/DC must not become a nested folder')
        def disc_files(dest):
            for dn, names in ((1, ['Thunderstruck', 'Shoot to Thrill']), (2, ['Hells Bells', 'Highway to Hell'])):
                for i, t in enumerate(names, 1):
                    make_audio(os.path.join(dest, 'CD%d' % dn, '%02d - %s.flac' % (i, t)), t, i, 'Live: 2 Disc', 'AC/DC', disc=dn)
        al, d = self.grab_and_import('Live: 2 Disc', 'AC-DC - Live 2 Disc (1992) FLAC', [disc_files], aid)
        self.assertEqual(d['status'], 'imported', d['status_message'])
        rows = db.q('SELECT t.medium, t.number, t.title, f.path FROM tracks t JOIN track_files f ON f.id=t.track_file_id WHERE t.album_id=?', (al['id'],))
        self.assertEqual(len(rows), 4)
        for r in rows:
            self.assertIn(r['title'], os.path.basename(r['path']), 'each disc track linked to its own file')

    def test_23_untagged_numbered_files(self):
        aid = db.q1('SELECT id FROM artists WHERE mbid=?', (ART4,))['id']
        def bare(dest):
            for i in range(1, 4):
                make_audio(os.path.join(dest, '%02d.flac' % i), '', i, '', '', tags=False)
        al, d = self.grab_and_import('Back in Black', 'AC-DC - Back in Black (1980) FLAC', [bare], aid)
        self.assertIn(d['status'], ('imported', 'blocked'))
        if d['status'] == 'imported':
            self.assertEqual(db.q1('SELECT COUNT(*) n FROM tracks WHERE album_id=? AND track_file_id IS NOT NULL', (al['id'],))['n'], 3)
        else:
            self.assertTrue(d['status_message'])                   # it must say why

    def test_24_bonus_tracks_and_nested_folder(self):
        al = self.album('First Light')
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        def nested(dest):
            sub = os.path.join(dest, 'The Testers - First Light (Deluxe)')
            for i, t in enumerate(['Dawn', 'Noon', 'Dusk', 'Midnight (bonus)', 'Dawn (demo)'], 1):
                make_audio(os.path.join(sub, '%02d - %s.flac' % (i, t)), t, i, 'First Light', 'The Testers')
        al, d = self.grab_and_import('First Light', 'The Testers - First Light (Deluxe Edition) FLAC', [nested], self.artist_id)
        self.assertEqual(d['status'], 'imported', d['status_message'])
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM tracks WHERE album_id=? AND track_file_id IS NOT NULL', (al['id'],))['n'], 3)

    def test_25_executable_in_release_is_refused(self):
        al = self.album('Third Time')
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        def evil(dest):
            open(os.path.join(dest, 'codec_setup.exe'), 'wb').write(b'MZ' + b'\0' * 64)
        al, d = self.grab_and_import('Third Time', 'The Testers - Third Time (2009) FLAC-GRP', self.album_files('Third Time') + [evil], self.artist_id)
        self.assertEqual(d['status'], 'blocked')
        self.assertIn('executable', d['status_message'])
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (al['id'],))['n'], 0)

    def test_26_services_down(self):
        dead = 'http://127.0.0.1:9'                                     # discard port: connection refused
        ix = next(i for i in self.api('GET', '/indexer') if i['name'] == 'FakeIndexer')
        self.api('PUT', '/indexer/%d' % ix['id'], {'settings': dict(ix['settings'], url=dead)}, expect=200)
        db.x("UPDATE indexers SET enabled=0 WHERE name<>'FakeIndexer'")
        al = self.album('Third Time')
        db.x("UPDATE downloads SET status='failed' WHERE status IN ('queued','downloading','blocked')")
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        h = db.q1("SELECT * FROM history WHERE album_id=? AND event='searchFailed' ORDER BY id DESC", (al['id'],))
        self.assertTrue(h and 'cannot reach' in h['data'], h)
        self.api('PUT', '/indexer/%d' % ix['id'], {'settings': ix['settings']}, expect=200)
        # download client down: queue keeps its state, nothing crashes
        dc = next(c for c in self.api('GET', '/downloadclient') if c['name'] == 'FakeNZBGet')
        self.world.releases.clear(); self.world.release('The Testers - Third Time (2009) FLAC WEB', 300)
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.api('PUT', '/downloadclient/%d' % dc['id'], {'settings': dict(dc['settings'], port=9)}, expect=200)
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?', (d['id'],))['status'], d['status'])
        self.api('PUT', '/downloadclient/%d' % dc['id'], {'settings': dc['settings']}, expect=200)
        # metadata down: a refresh fails with a message, the artist stays intact
        config.get('metadata')['musicbrainz_url'] = dead + '/ws/2'
        from audarr import metadata
        metadata._cache.clear()
        n = db.q1('SELECT COUNT(*) n FROM albums WHERE artist_id=?', (self.artist_id,))['n']
        with mock.patch('audarr.metadata.time.sleep'):
            self.api('POST', '/command', {'name': 'RefreshArtist', 'artist_id': self.artist_id}); self.run_jobs()
        config.get('metadata')['musicbrainz_url'] = 'http://127.0.0.1:%d/ws/2' % self.fport
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM albums WHERE artist_id=?', (self.artist_id,))['n'], n)
        c = db.q1("SELECT * FROM commands WHERE name='RefreshArtist' ORDER BY id DESC")
        self.assertEqual(c['status'], 'failed'); self.assertTrue(c['message'])
        db.x("DELETE FROM commands WHERE id=?", (c['id'],))              # expected failure; keep the final check honest

    def test_27_files_deleted_outside_audarr(self):
        al = self.album('Second Wind')
        files = db.q('SELECT path FROM track_files WHERE album_id=?', (al['id'],))
        self.assertTrue(files)
        for f in files:
            os.remove(f['path'])
        self.api('POST', '/command', {'name': 'RescanLibrary'}); self.run_jobs()
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (al['id'],))['n'], 0)
        miss = self.api('GET', '/wanted/missing')
        recs = miss.get('records', miss) if isinstance(miss, dict) else miss
        self.assertIn(al['id'], [r.get('album_id') or r.get('id') for r in recs])

    def test_28_complete_album_is_not_grabbed_again(self):
        al = self.album('Ágætis byrjun')
        db.x("UPDATE downloads SET status='failed' WHERE status IN ('queued','downloading')")
        self.world.releases.clear(); self.world.release('Sigur Ros - Agaetis Byrjun (1999) FLAC REPACK', 330)
        before = db.q1('SELECT COUNT(*) n FROM downloads WHERE album_id=?', (al['id'],))['n']
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM downloads WHERE album_id=?', (al['id'],))['n'], before)

    def test_29_copy_and_hardlink_keep_the_source(self):
        for mode in ('copy', 'hardlink'):
            self.api('PUT', '/config/media', {'import_mode': mode}, expect=200)
            al = self.album('Second Wind')
            for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
                self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
            src = os.path.join(self.dl, 'keep-%s' % mode)
            for f in self.album_files('Second Wind'):
                f(src)
            from audarr import importer
            r = importer.import_album(al['id'], src, 'manual %s' % mode)
            self.assertEqual(r['imported'], 3, mode)
            self.assertEqual(len(os.listdir(src)), 3, '%s leaves the download in place' % mode)
        self.api('PUT', '/config/media', {'import_mode': 'move'}, expect=200)

    def test_30_restore_applied_at_startup(self):
        from audarr import restore
        name = self.api('POST', '/system/backup', {})['file']
        n = db.q1('SELECT COUNT(*) n FROM artists')['n']
        with mock.patch.object(restore, '_restart'):
            self.api('POST', '/system/backup/restore', {'type': 'manual', 'name': name}, expect=200)
        db.insert('artists', {'mbid': 'zzz-after-backup', 'name': 'Added after the backup', 'path': '/nowhere'})
        self.assertTrue(restore.apply_pending())                       # what __main__ does at the next start
        db.init(config.path('audarr.db.reopen'))                         # force fresh connections...
        db.init(config.path('audarr.db'))                                # ...on the restored file
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM artists')['n'], n)
        self.assertFalse(db.q1("SELECT id FROM artists WHERE mbid='zzz-after-backup'"))

    # ---------------------------------------------------------------- round three: hostile and broken inputs
    def _reset_downloads(self):
        db.x("UPDATE downloads SET status='failed' WHERE status IN ('queued','downloading','blocked','completed','importing')")

    def test_31_indexer_sends_garbage(self):
        al = self.album('Third Time'); self._reset_downloads()
        with mock.patch('audarr.indexers.http', return_value='<html><body>Cloudflare: checking your browser</body></html>'):
            self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        h = db.q1("SELECT * FROM history WHERE album_id=? AND event='searchFailed' ORDER BY id DESC", (al['id'],))
        self.assertIn('instead of a Newznab feed', h['data'])
        res = self.api('GET', '/release?albumId=%d' % al['id'])           # interactive search still answers
        self.assertIn('releases', res)

    def test_32_download_link_is_not_an_nzb(self):
        al = self.album('Third Time'); self._reset_downloads()
        self.world.releases.clear(); self.world.release('The Testers - Third Time (2009) FLAC-NOTNZB', 300)
        with mock.patch('audarr.indexers.http', side_effect=lambda url, **k: (b'<html>login required</html>', 'text/html')
                        if k.get('raw') else __import__('audarr.util', fromlist=['http']).http(url, **k)):
            self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        c = db.q1("SELECT * FROM commands WHERE name='AlbumSearch' ORDER BY id DESC")
        self.assertNotEqual(c['status'], 'failed', c['message'])
        self.assertFalse(db.q1("SELECT id FROM downloads WHERE title LIKE '%NOTNZB' AND status IN ('queued','downloading')"))

    def test_33_client_refuses_the_nzb(self):
        al = self.album('Third Time'); self._reset_downloads()
        self.world.releases.clear(); self.world.release('The Testers - Third Time (2009) FLAC-REFUSED', 300)
        from audarr import clients
        with mock.patch.object(clients.NZBGet, 'add', side_effect=clients.HttpError('NZBGet refused the NZB')):
            self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        c = db.q1("SELECT * FROM commands WHERE name='AlbumSearch' ORDER BY id DESC")
        self.assertNotEqual(c['status'], 'failed', c['message'])
        self.assertFalse(db.q1("SELECT id FROM downloads WHERE title LIKE '%REFUSED' AND status IN ('queued','downloading')"))

    def test_34_completed_path_missing_then_download_vanishes(self):
        al = self.album('Third Time'); self._reset_downloads()
        self.world.releases.clear(); self.world.release('The Testers - Third Time (2009) FLAC-LOST', 300)
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        n = self.world.nzb[int(d['download_id'])]; n.update(state='SUCCESS/ALL', dest='/no/such/folder')
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        d2 = db.q1('SELECT * FROM downloads WHERE id=?', (d['id'],))
        self.assertEqual(d2['status'], 'blocked')
        self.assertIn('not found', d2['status_message'])
        # a different download that the user deleted in NZBGet
        self._reset_downloads()
        self.world.releases.clear(); self.world.release('The Testers - Third Time (2009) FLAC-GONE', 300)
        self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
        d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
        self.world.nzb.pop(int(d['download_id']))
        db.x('UPDATE downloads SET added=? WHERE id=?', (time.time() - 3600, d['id']))
        self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
        self.assertEqual(db.q1('SELECT status FROM downloads WHERE id=?', (d['id'],))['status'], 'failed')
        self.assertFalse(db.q1('SELECT id FROM blocklist WHERE source_title=?', (d['title'],)), 'a vanished download is not the release\'s fault')

    def test_35_same_download_imported_twice(self):
        al = self.album('Third Time')
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        from audarr import importer
        src = os.path.join(self.dl, 'twice')
        for f in self.album_files('Third Time'):
            f(src)
        importer.import_album(al['id'], src, 'twice', mode='copy')
        importer.import_album(al['id'], src, 'twice', mode='copy')
        self.assertEqual(db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=?', (al['id'],))['n'], 4)
        paths = [f['path'] for f in db.q('SELECT path FROM track_files WHERE album_id=?', (al['id'],))]
        self.assertEqual(len(paths), len(set(paths)))

    def test_36_same_album_title_other_artist(self):
        aid = db.q1('SELECT id FROM artists WHERE mbid=?', (ART3,))['id']
        al = db.q1('SELECT * FROM albums WHERE artist_id=? AND title=?', (aid, '( )'))
        self._reset_downloads()
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        self.world.releases.clear(); self.world.release('Some Other Band - ( ) (2002) FLAC', 300)
        res = self.api('GET', '/release?albumId=%d' % al['id'])
        self.assertFalse([r for r in res['releases'] if r['approved']], 'another band\'s "( )" must not be approved')

    def test_37_corrupt_audio_file(self):
        al = self.album('First Light')
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        src = os.path.join(self.dl, 'corrupt')
        for f in self.album_files('First Light')[:2]:
            f(src)
        open(os.path.join(src, '03 - Dusk.flac'), 'wb').write(b'fLaC' + os.urandom(3000))
        from audarr import importer
        r = importer.import_album(al['id'], src, 'corrupt', mode='copy')
        self.assertEqual(r['imported'], 3)                             # the name still tells us which track it is

    def test_38_unwritable_library_folder(self):
        if os.geteuid() == 0:
            self.skipTest('root can write anywhere')
        al = self.album('Second Wind')
        for f in db.q('SELECT id FROM track_files WHERE album_id=?', (al['id'],)):
            self.api('POST', '/trackfile/delete', {'ids': [f['id']]})
        art = db.q1('SELECT path FROM artists WHERE id=?', (self.artist_id,))['path']
        target = os.path.join(art, 'Second Wind (2005)'); os.makedirs(target, exist_ok=True)
        for x in os.listdir(target):
            p = os.path.join(target, x); shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        os.chmod(target, 0o555)
        try:
            self._reset_downloads()
            self.world.releases.clear(); self.world.release('The Testers - Second Wind (2005) FLAC-RO', 300)
            self.api('POST', '/command', {'name': 'AlbumSearch', 'album_ids': [al['id']]}); self.run_jobs()
            d = db.q1("SELECT * FROM downloads WHERE album_id=? ORDER BY id DESC", (al['id'],))
            src = self.complete(int(d['download_id']), self.album_files('Second Wind'))
            self.api('POST', '/command', {'name': 'CheckDownloads'}); self.run_jobs()
            d2 = db.q1('SELECT * FROM downloads WHERE id=?', (d['id'],))
            self.assertEqual(d2['status'], 'blocked')
            self.assertTrue(d2['status_message'])
            self.assertEqual(len([x for x in os.listdir(src) if x.endswith('.flac')]), 3, 'nothing lost from the download')
        finally:
            os.chmod(target, 0o755)

    def test_39_very_long_non_latin_titles(self):
        from audarr import naming
        title = '東京の夜に輝く星たちと永遠に続く物語' * 8                       # 152 chars, 456 UTF-8 bytes
        comp = naming.clean_component(title)
        self.assertLessEqual(len(comp.encode('utf-8')), 240)
        folder = os.path.join(self.tmp, 'long', comp)
        os.makedirs(folder)                                              # would raise "File name too long" if not cut
        p = os.path.join(folder, naming.clean_component('01 - ' + title) + '.flac')
        open(p, 'wb').close()
        self.assertTrue(os.path.exists(p))

    def test_40_album_dropped_from_musicbrainz(self):
        g = self.world.artists[ART]['groups']
        kept = g.pop('rg-first'); gone = g.pop('rg-third')
        from audarr import metadata
        metadata._cache.clear()
        try:
            self.api('POST', '/command', {'name': 'RefreshArtist', 'artist_id': self.artist_id}); self.run_jobs()
            self.assertTrue(self.album('First Light'), 'an album with files is kept')
            have_third = db.q1('SELECT COUNT(*) n FROM track_files WHERE album_id=(SELECT id FROM albums WHERE title=?)', ('Third Time',))['n']
            self.assertEqual(bool(self.album('Third Time')), bool(have_third))
        finally:
            g['rg-first'] = kept; g['rg-third'] = gone; metadata._cache.clear()
            self.api('POST', '/command', {'name': 'RefreshArtist', 'artist_id': self.artist_id}); self.run_jobs()

    # ---------------------------------------------------------------- CD ripping: station -> verify -> re-read -> FLAC -> library
    def agent(self, method, path, body=None, raw=None, tok=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        h = {'Content-Type': 'application/octet-stream' if raw is not None else 'application/json'}
        if tok:
            h['X-Rip-Token'] = tok
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b'null')

    def test_41_rip_a_cd_outside_the_profile(self):
        from audarr import ripping
        code = self.api('POST', '/rip/agent', {'name': 'Sim'})['code']
        tok = self.agent('POST', '/rip/pair', {'code': code})['token']
        self.agent('POST', '/rip/agent/hello', {'hostname': 'SIM', 'version': ripping.RIPPER_VERSION,
                                               'drives': [{'letter': 'E', 'vendor': 'SIM', 'product': 'DRIVE'}]}, tok=tok)
        ar = {1: [(200, 111)], 2: [(150, 999)], 3: [(4, 777)]}
        pcm = os.urandom(44100 * 4 // 5)                                  # 0.2 s of 16-bit stereo
        with mock.patch.object(ripping, 'drive_offset', return_value=(6, True)), \
                mock.patch.object(ripping, 'identify', return_value=[]), \
                mock.patch.object(ripping, 'accuraterip_lookup', return_value=ar):
            jid = self.agent('POST', '/rip/agent/disc', {'drive': 'E', 'vendor': 'SIM', 'product': 'DRIVE', 'toc': {
                'first': 1, 'last': 3, 'offsets': [0, 20000, 40000], 'leadout': 60000, 'data': []}}, tok=tok)['job_id']
            self.api('POST', '/rip/job/%d/start' % jid, {'release_mbid': rel_id('rg-live')}, expect=200)
            reads = {1: [111], 2: [222, 999], 3: [333, 333]}               # track 2 is bad on the first read
            for rnd in range(3):
                nxt = self.agent('GET', '/rip/agent/next', tok=tok)
                last_action = nxt['action']
                if nxt['action'] != 'rip':
                    break
                for t in nxt['tracks']:
                    crc = reads[t].pop(0)
                    self.agent('POST', '/rip/agent/track?job=%d&track=%d&crc1=%d&crc2=0&errors=0' % (jid, t, crc), raw=pcm, tok=tok)
                self.agent('POST', '/rip/agent/done', {'job_id': jid}, tok=tok)
                self.run_jobs()
            j = db.q1('SELECT * FROM rip_jobs WHERE id=?', (jid,))
        self.assertEqual(j['state'], 'done', j['message'])
        self.assertIn('2/3 accurate', j['message'])
        al = self.album('Live at Home')
        self.assertTrue(al['pinned'])
        files = db.q('SELECT * FROM track_files WHERE album_id=?', (al['id'],))
        self.assertEqual(len(files), 3)
        self.assertTrue(all(f['path'].endswith('.flac') and os.path.exists(f['path']) for f in files))
        self.api('POST', '/command', {'name': 'RefreshArtist', 'artist_id': self.artist_id}); self.run_jobs()
        self.assertTrue(self.album('Live at Home'), 'a ripped album outside the profile survives a refresh')
        self.assertEqual(last_action, 'eject', 'the finished disc is ejected')

    def test_42_rip_station_security(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.agent('GET', '/rip/agent/next', tok='not-a-real-token')
        self.assertEqual(e.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as e:
            with mock.patch('audarr.ripping.time.sleep'):
                self.agent('POST', '/rip/pair', {'code': '000000'})
        self.assertEqual(e.exception.code, 403)

    def test_43_switch_to_a_mirror_and_back(self):
        fake = '127.0.0.1:%d' % self.fport
        r = self.api('POST', '/metadata/check', {'url': fake}, expect=200)
        self.assertEqual(r['url'], 'http://%s/ws/2' % fake)
        self.assertFalse(r.get('saved'))
        r = self.api('POST', '/metadata/check', {'url': 'http://%s/' % fake, 'use': True}, expect=200)
        md = self.api('GET', '/config')['metadata']
        self.assertEqual((md['musicbrainz_url'], md['musicbrainz_rate_limit']), ('http://%s/ws/2' % fake, 0))
        self.api('POST', '/metadata/check', {'url': '127.0.0.1:9'}, expect=400)              # nothing there
        self.api('POST', '/metadata/check', {'url': ''}, expect=400)
        md = self.api('POST', '/metadata/public', {}, expect=200)
        self.assertIn('musicbrainz.org', md['musicbrainz_url'])
        config.update('metadata', {'musicbrainz_url': 'http://%s/ws/2' % fake, 'musicbrainz_rate_limit': 0,
                                   'musicbrainz_search_url': 'http://%s/ws/2' % fake, 'search_rate_limit': 0})

    def test_99_every_page_answers(self):
        for p in ('/artist', '/album?artist_id=%d' % self.artist_id, '/queue', '/history', '/blocklist', '/wanted/missing',
                  '/wanted/cutoff', '/wanted/mismatch', '/calendar', '/command', '/system/status', '/health', '/stats',
                  '/organize', '/rip', '/log', '/system/backup', '/rootfolder/stats', '/unmapped', '/summary'):
            self.api('GET', p, expect=200)
        failed = db.q("SELECT name, message FROM commands WHERE status='failed'")
        self.assertEqual(failed, [], failed)

    def test_98_summary_for_dashboards(self):
        s = self.api('GET', '/summary', expect=200)          # what the Home Assistant integration polls
        self.assertEqual(s['version'], config.VERSION)
        for k in ('health', 'healthy', 'library', 'queue', 'downloading', 'recent', 'upcoming', 'ripping'):
            self.assertIn(k, s)
        self.assertGreaterEqual(s['library']['artists'], 1)
        self.assertIn('cutoff_unmet', s['library']); self.assertIn('wrong_files', s['library'])
        self.assertTrue(any(r['event'] == 'imported' and r['album_id'] for r in s['recent']), s['recent'])


if __name__ == '__main__':
    unittest.main()
