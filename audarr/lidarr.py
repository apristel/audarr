"""Import an existing Lidarr setup: root folders, quality + metadata profiles, Newznab indexers, usenet download
clients, remote path mappings, and every artist with Lidarr's per-album monitoring.

Lidarr and Audarr both key artists and albums by MusicBrainz ids (artist id, release-group id) and use the same
release-type vocabulary, so the mapping is exact. Lidarr's API masks passwords and API keys ("********"); items
whose secret comes back masked are imported DISABLED unless the user types the secret in during the import.

Two sources: a running Lidarr (URL + API key) or a Lidarr backup zip (lidarr.db inside). The backup also carries
the real API keys and passwords that the API masks.

Nothing is changed in Lidarr; it is only read."""
import io
import json
import secrets as _secrets
import sqlite3
import tempfile
import time
import zipfile
import ntpath
import re
import os
import posixpath

from . import db, library, quality
from .util import http, HttpError, log

L = log('lidarr')

# Lidarr quality name -> Audarr quality id (None = no Audarr equivalent, dropped)
QUALITY_MAP = {
    'Unknown': 'unknown',
    'MP3-8': 'mp3-128', 'MP3-16': 'mp3-128', 'MP3-24': 'mp3-128', 'MP3-32': 'mp3-128', 'MP3-40': 'mp3-128',
    'MP3-48': 'mp3-128', 'MP3-56': 'mp3-128', 'MP3-64': 'mp3-128', 'MP3-80': 'mp3-128', 'MP3-96': 'mp3-128',
    'MP3-112': 'mp3-128', 'MP3-128': 'mp3-128', 'MP3-160': 'mp3-192', 'MP3-192': 'mp3-192', 'MP3-224': 'mp3-192',
    'MP3-256': 'mp3-256', 'MP3-320': 'mp3-320', 'MP3-VBR-V0': 'mp3-v0', 'MP3-VBR-V2': 'mp3-vbr',
    'AAC-192': 'aac', 'AAC-VBR': 'aac', 'AAC-256': 'aac-256', 'AAC-320': 'aac-256',
    'OGG Vorbis Q5': 'ogg', 'OGG Vorbis Q6': 'ogg', 'OGG Vorbis Q7': 'ogg', 'OGG Vorbis Q8': 'ogg',
    'OGG Vorbis Q9': 'ogg', 'OGG Vorbis Q10': 'ogg', 'Opus': 'ogg',
    'WMA': None, 'APE': None,
    'WavPack': 'wavpack', 'WAV': 'wav', 'ALAC': 'alac', 'ALAC 24bit': 'alac', 'FLAC': 'flac', 'FLAC 24bit': 'flac-24',
}


def _masked(v):
    return isinstance(v, str) and v and set(v) == {'*'}


class Lidarr:
    def __init__(self, url, api_key):
        url = (url or '').strip().rstrip('/')
        if not url:
            raise ValueError('Lidarr URL is required')
        if '://' not in url:
            url = 'http://' + url
        if url.endswith('/api/v1'):
            url = url[:-7]
        self.base, self.key = url, (api_key or '').strip()
        if not self.key:
            raise ValueError('Lidarr API key is required (Lidarr › Settings › General › Security)')

    def get(self, path):
        try:
            return http('%s/api/v1/%s' % (self.base, path), headers={'X-Api-Key': self.key}, timeout=60)
        except HttpError as e:
            if e.status in (401, 403):
                raise ValueError('Lidarr rejected the API key')
            if e.status == 404:
                raise ValueError('%s answered, but not like Lidarr (check the URL and URL base)' % self.base)
            raise ValueError('cannot reach Lidarr at %s — %s' % (self.base, e))

    def fetch(self):
        st = self.get('system/status') or {}
        if not isinstance(st, dict) or st.get('appName', 'Lidarr') != 'Lidarr':
            raise ValueError('that address is not a Lidarr server (it says it is %s)' % st.get('appName'))
        d = {'status': st}
        for k, p in [('artists', 'artist'), ('albums', 'album'), ('roots', 'rootfolder'), ('qprofiles', 'qualityprofile'),
                     ('mprofiles', 'metadataprofile'), ('indexers', 'indexer'), ('clients', 'downloadclient'),
                     ('mappings', 'remotepathmapping')]:
            try:
                d[k] = self.get(p) or []
            except ValueError:
                if k in ('artists', 'roots'):
                    raise
                d[k] = []
        return d


# Lidarr's stored enum ids (NzbDrone.Core.Qualities / Music types), as names
_LQ = {0: 'Unknown', 1: 'MP3-192', 2: 'MP3-VBR-V0', 3: 'MP3-256', 4: 'MP3-320', 5: 'MP3-160', 6: 'FLAC', 7: 'ALAC',
       8: 'MP3-VBR-V2', 9: 'AAC-192', 10: 'AAC-256', 11: 'AAC-320', 12: 'AAC-VBR', 13: 'WAV', 14: 'OGG Vorbis Q10',
       15: 'OGG Vorbis Q9', 16: 'OGG Vorbis Q8', 17: 'OGG Vorbis Q7', 18: 'OGG Vorbis Q6', 19: 'OGG Vorbis Q5', 20: 'WMA',
       21: 'FLAC 24bit', 22: 'MP3-128', 23: 'MP3-96', 24: 'MP3-80', 25: 'MP3-64', 26: 'MP3-56', 27: 'MP3-48', 28: 'MP3-40',
       29: 'MP3-32', 30: 'MP3-24', 31: 'MP3-16', 32: 'MP3-8', 33: 'MP3-112', 34: 'MP3-224', 35: 'APE', 36: 'WavPack',
       37: 'ALAC 24bit'}
_LPRIM = {0: 'Album', 1: 'EP', 2: 'Single', 3: 'Broadcast', 4: 'Other'}
_LSEC = {0: 'Studio', 1: 'Compilation', 2: 'Soundtrack', 3: 'Spokenword', 4: 'Interview', 6: 'Live', 7: 'Remix',
         8: 'DJ-mix', 9: 'Mixtape/Street', 10: 'Demo', 11: 'Audio drama'}
_LSTATUS = {0: 'Official', 1: 'Promotion', 2: 'Bootleg', 3: 'Pseudo-Release'}
_LNEW = {0: 'all', 1: 'none', 2: 'new'}


class LidarrBackup:
    """A Lidarr backup zip, read into the same shapes the Lidarr API returns."""
    def __init__(self, data):
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise ValueError('that file is not a zip')
        dbn = next((n for n in z.namelist() if n.replace('\\', '/').rsplit('/', 1)[-1].lower() == 'lidarr.db'), None)
        if not dbn:
            raise ValueError('that zip is not a Lidarr backup (no lidarr.db inside). Lidarr makes them under '
                             'System › Backup; the file is named lidarr_backup_<version>_<date>.zip')
        self.raw = z.read(dbn)
        info = next((n for n in z.namelist() if n.rsplit('/', 1)[-1] == 'INFO'), None)
        self.version = (z.read(info).decode('utf-8', 'replace').split()[0].lstrip('v') if info else '') or 'backup'

    def fetch(self):
        fd, tmp = tempfile.mkstemp(suffix='.db')
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(self.raw)
            c = sqlite3.connect(tmp)
            c.row_factory = sqlite3.Row
            try:
                return self._read(c)
            except sqlite3.DatabaseError as e:
                raise ValueError('cannot read that Lidarr backup (%s) — is it from Lidarr 1.x or newer?' % e)
            finally:
                c.close()
        finally:
            os.remove(tmp)

    def _read(self, c):
        J = lambda v, d=None: json.loads(v) if v else d
        rows = lambda sql: [dict(r) for r in c.execute(sql)]
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        meta = {r['Id']: r for r in rows('SELECT Id, ForeignArtistId, Name FROM ArtistMetadata')}
        roots = rows('SELECT Path FROM RootFolders')
        artists, by_meta = [], {}
        for a in rows('SELECT * FROM Artists'):
            m = meta.get(a['ArtistMetadataId']) or {}
            by_meta[a['ArtistMetadataId']] = a['Id']
            root = _root_of(a['Path'] or '', [{'path': r['Path']} for r in roots])
            artists.append({'id': a['Id'], 'foreignArtistId': m.get('ForeignArtistId'), 'artistName': m.get('Name'),
                            'sortName': a.get('SortName'), 'path': a['Path'], 'monitored': bool(a['Monitored']),
                            'monitorNewItems': _LNEW.get(a.get('MonitorNewItems'), 'all'),
                            'qualityProfileId': a['QualityProfileId'], 'metadataProfileId': a['MetadataProfileId'],
                            'rootFolderPath': root['path'] if root else None})
        albums = [{'artistId': by_meta.get(al['ArtistMetadataId']), 'foreignAlbumId': al['ForeignAlbumId'],
                   'monitored': bool(al['Monitored']), 'title': al['Title']}
                  for al in rows('SELECT ArtistMetadataId, ForeignAlbumId, Monitored, Title FROM Albums')]

        def qitem(i):
            if i.get('items'):
                return {'id': i.get('id'), 'name': i.get('name'), 'allowed': i.get('allowed'), 'items': [qitem(x) for x in i['items']]}
            q = i.get('quality')
            return {'quality': {'id': q, 'name': _LQ.get(q)}, 'allowed': i.get('allowed'), 'items': []}
        qprofiles = [{'id': p['Id'], 'name': p['Name'], 'cutoff': p['Cutoff'], 'upgradeAllowed': bool(p['UpgradeAllowed']),
                      'items': [qitem(i) for i in J(p['Items'], [])]} for p in rows('SELECT * FROM QualityProfiles')]
        mprofiles = [{'id': p['Id'], 'name': p['Name'],
                      'primaryAlbumTypes': [{'albumType': {'name': _LPRIM.get(x.get('primaryAlbumType'))}, 'allowed': x.get('allowed')}
                                            for x in J(p['PrimaryAlbumTypes'], [])],
                      'secondaryAlbumTypes': [{'albumType': {'name': _LSEC.get(x.get('secondaryAlbumType'))}, 'allowed': x.get('allowed')}
                                              for x in J(p['SecondaryAlbumTypes'], [])],
                      'releaseStatuses': [{'releaseStatus': {'name': _LSTATUS.get(x.get('releaseStatus'))}, 'allowed': x.get('allowed')}
                                          for x in J(p['ReleaseStatuses'], [])]} for p in rows('SELECT * FROM MetadataProfiles')]
        fields = lambda st: [{'name': k, 'value': v} for k, v in (J(st, {}) or {}).items()]
        indexers = [{'id': i['Id'], 'name': i['Name'], 'implementation': i['Implementation'], 'protocol': None
                     if 'newznab' in (i['ConfigContract'] or '').lower() else 'torrent',
                     'enableRss': bool(i['EnableRss']), 'enableAutomaticSearch': bool(i['EnableAutomaticSearch']),
                     'enableInteractiveSearch': bool(i['EnableInteractiveSearch']), 'priority': i['Priority'],
                     'fields': fields(i['Settings'])} for i in rows('SELECT * FROM Indexers')]
        clients = [{'id': d['Id'], 'name': d['Name'], 'implementation': d['Implementation'], 'enable': bool(d['Enable']),
                    'priority': d['Priority'], 'fields': fields(d['Settings'])} for d in rows('SELECT * FROM DownloadClients')]
        mappings = [{'host': m['Host'], 'remotePath': m['RemotePath'], 'localPath': m['LocalPath']}
                    for m in rows('SELECT * FROM RemotePathMappings')] if 'RemotePathMappings' in tables else []
        return {'status': {'appName': 'Lidarr', 'version': self.version}, 'artists': artists, 'albums': albums,
                'roots': [{'path': r['Path']} for r in roots], 'qprofiles': qprofiles, 'mprofiles': mprofiles,
                'indexers': indexers, 'clients': clients, 'mappings': mappings}


# Uploaded backups wait here between preview and import (they hold real secrets: kept private, deleted after use/1 h)
def _upload_dir():
    from . import config
    d = config.path('lidarr-upload')
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        if time.time() - os.path.getmtime(os.path.join(d, f)) > 3600:
            os.remove(os.path.join(d, f))
    return d


def stash(data):
    LidarrBackup(data).fetch()                                 # validate before keeping it
    tok = _secrets.token_hex(16)
    p = os.path.join(_upload_dir(), tok + '.zip')
    with open(p, 'wb') as f:
        f.write(data)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return tok


def source(url=None, api_key=None, backup=None):
    if backup:
        if not re.fullmatch(r'[0-9a-f]{32}', str(backup)):
            raise ValueError('bad upload id')
        p = os.path.join(_upload_dir(), backup + '.zip')
        if not os.path.isfile(p):
            raise ValueError('the uploaded backup has expired — choose the file again')
        with open(p, 'rb') as f:
            return LidarrBackup(f.read())
    return Lidarr(url, api_key)


def forget(backup):
    if backup and re.fullmatch(r'[0-9a-f]{32}', str(backup)):
        try:
            os.remove(os.path.join(_upload_dir(), backup + '.zip'))
        except OSError:
            pass


# ------------------------------------------------------------------ translation helpers
def _fields(item):
    return {f.get('name'): f.get('value') for f in item.get('fields') or []}


def translate_quality_profile(p):
    """Lidarr items are qualities or named groups of them; the cutoff is a quality id or a group id. A group cutoff
    means "any quality in the group is good enough", i.e. the group's lowest quality."""
    allowed, by_lid = [], {}
    for it in p.get('items') or []:
        members = it.get('items') or [it]
        aqs = [QUALITY_MAP.get((m.get('quality') or {}).get('name')) for m in members]
        for m, aq in zip(members, aqs):
            by_lid[(m.get('quality') or {}).get('id')] = aq
            if aq and (m.get('allowed') or it.get('allowed')) and aq not in allowed:
                allowed.append(aq)
        if it.get('items'):
            real = [a for a in aqs if a]
            by_lid[it.get('id')] = min(real, key=quality.rank) if real else None
    allowed.sort(key=quality.rank)
    if 'unknown' in allowed and len(allowed) > 1:
        allowed.remove('unknown')
    cutoff = by_lid.get(p.get('cutoff'))
    if cutoff not in allowed:
        higher = [a for a in allowed if cutoff and quality.rank(a) >= quality.rank(cutoff)]
        cutoff = higher[0] if higher else (allowed[-1] if allowed else None)
    return {'name': p['name'], 'items': allowed, 'cutoff': cutoff, 'upgrade_allowed': 1 if p.get('upgradeAllowed') else 0}


def translate_metadata_profile(p):
    def names(key, sub, valid):
        out = []
        for x in p.get(key) or []:
            if x.get('allowed'):
                n = (x.get(sub) or {}).get('name')
                hit = next((v for v in valid if v.lower() == str(n).lower()), None)
                if hit and hit not in out:
                    out.append(hit)
        return out
    prim = names('primaryAlbumTypes', 'albumType', quality.PRIMARY_TYPES)
    sec = names('secondaryAlbumTypes', 'albumType', quality.SECONDARY_TYPES)
    st = names('releaseStatuses', 'releaseStatus', quality.RELEASE_STATUSES)
    return {'name': p['name'], 'primary_types': prim, 'secondary_types': sec, 'release_statuses': st,
            'empty': not (prim and st)}


def translate_indexer(ix):
    if ix.get('implementation') != 'Newznab' or 'usenet' not in str(ix.get('protocol') or 'usenet').lower():
        return None
    f = _fields(ix)
    return {'lidarr_id': ix['id'], 'name': ix.get('name') or 'Lidarr indexer',
            'enabled': 1 if (ix.get('enableRss') or ix.get('enableAutomaticSearch') or ix.get('enableInteractiveSearch')) else 0,
            'rss': 1 if ix.get('enableRss') else 0,
            'search': 1 if (ix.get('enableAutomaticSearch') or ix.get('enableInteractiveSearch')) else 0,
            'priority': int(ix.get('priority') or 25),
            'masked': _masked(f.get('apiKey')),
            'settings': {'url': (f.get('baseUrl') or '').rstrip('/'), 'api_path': f.get('apiPath') or '/api',
                         'api_key': '' if _masked(f.get('apiKey')) else (f.get('apiKey') or ''),
                         'categories': [int(c) for c in (f.get('categories') or []) if str(c).isdigit()] or None,
                         'music_search': True}}


def translate_client(c):
    impl = c.get('implementation')
    if impl not in ('Nzbget', 'Sabnzbd'):
        return None
    f = _fields(c)
    kind = 'nzbget' if impl == 'Nzbget' else 'sabnzbd'
    secret_key = 'password' if kind == 'nzbget' else 'apiKey'
    s = {'host': f.get('host') or 'localhost', 'port': int(f.get('port') or (6789 if kind == 'nzbget' else 8080)),
         'ssl': bool(f.get('useSsl')), 'url_base': f.get('urlBase') or '',
         'category': f.get('musicCategory') or ('Music' if kind == 'nzbget' else 'music')}
    if kind == 'nzbget':
        s['username'] = f.get('username') or ''
        s['password'] = '' if _masked(f.get('password')) else (f.get('password') or '')
    else:
        s['api_key'] = '' if _masked(f.get('apiKey')) else (f.get('apiKey') or '')
    return {'lidarr_id': c['id'], 'name': c.get('name') or impl, 'kind': kind, 'enabled': 1 if c.get('enable') else 0,
            'priority': int(c.get('priority') or 1), 'masked': _masked(f.get(secret_key)),
            'secret_label': 'Password' if kind == 'nzbget' else 'API key', 'settings': s}


def _pathmod(p):
    return ntpath if (len(p) > 1 and p[1] == ':') or p.startswith('\\\\') else posixpath


def remap(path, lroot, aroot):
    """/data/media/Audio/Skid Row under Lidarr root /data/media/Audio -> <aroot>/Skid Row (handles \\ vs /)."""
    lm = _pathmod(lroot)
    rel = path[len(lroot):].lstrip('/\\') if path.lower().startswith(lroot.rstrip('/\\').lower()) else lm.basename(path.rstrip('/\\'))
    parts = [x for x in rel.replace('\\', '/').split('/') if x]
    return os.path.join(aroot, *parts) if parts else aroot


def _slash(p):
    return (p or '').replace('\\', '/').rstrip('/').lower()


def _root_of(path, roots):
    """The (longest) Lidarr root folder that contains path."""
    pp = _slash(path)
    hits = [r for r in roots if pp == _slash(r['path']) or pp.startswith(_slash(r['path']) + '/')]
    return max(hits, key=lambda r: len(r['path'])) if hits else None


def _suggest_root(lroot):
    """Which Audarr root folder a Lidarr root folder most likely is: same path, else same last folder name."""
    aroots = db.q('SELECT * FROM root_folders')
    lp = os.path.normpath(lroot)
    for r in aroots:
        if os.path.normpath(r['path']).lower() == lp.lower():
            return {'action': 'root', 'root_id': r['id']}
    last = _pathmod(lroot).basename(lroot.rstrip('/\\')).lower()
    for r in aroots:
        if os.path.basename(r['path'].rstrip('/\\')).lower() == last:
            return {'action': 'root', 'root_id': r['id']}
    if os.path.isdir(lp):
        return {'action': 'add'}
    return {'action': 'root', 'root_id': aroots[0]['id']} if aroots else {'action': 'skip'}


# ------------------------------------------------------------------ preview
def preview(url, api_key, backup=None):
    d = source(url, api_key, backup).fetch()
    have = {r['mbid'] for r in db.q('SELECT mbid FROM artists')}
    albums_by_artist = {}
    for al in d['albums']:
        albums_by_artist.setdefault(al.get('artistId'), []).append(al)
    mprof = {p['id']: translate_metadata_profile(p) for p in d['mprofiles']}
    qprof = {p['id']: translate_quality_profile(p) for p in d['qprofiles']}
    roots = [{'path': r['path'], 'artists': 0, 'exists_here': os.path.isdir(os.path.normpath(r['path'])),
              'suggest': _suggest_root(r['path'])} for r in d['roots']]
    artists = []
    for a in sorted(d['artists'], key=lambda a: (a.get('sortName') or a.get('artistName') or '').lower()):
        root = _root_of(a.get('path') or '', roots) or next((r for r in roots if r['path'] == a.get('rootFolderPath')), None)
        if root:
            root['artists'] += 1
        als = albums_by_artist.get(a['id'], [])
        artists.append({'mbid': a.get('foreignArtistId'), 'name': a.get('artistName'), 'path': a.get('path'),
                        'root': root['path'] if root else None, 'monitored': bool(a.get('monitored')),
                        'albums': len(als), 'albums_monitored': sum(1 for x in als if x.get('monitored')),
                        'quality_profile': (qprof.get(a.get('qualityProfileId')) or {}).get('name'),
                        'metadata_profile': (mprof.get(a.get('metadataProfileId')) or {}).get('name'),
                        'in_library': a.get('foreignArtistId') in have})
    ixs = [x for x in (translate_indexer(i) for i in d['indexers']) if x]
    cls = [x for x in (translate_client(c) for c in d['clients']) if x]
    for x in ixs + cls:
        x['settings'] = {k: v for k, v in x['settings'].items() if k not in ('api_key', 'password')}   # never echo secrets
    for x in ixs:
        x['exists'] = bool(_existing_indexer(x))
    for x in cls:
        x['exists'] = bool(_existing_client(x))
    skipped = [i.get('name') for i in d['indexers'] if not translate_indexer(i)] + \
              [c.get('name') for c in d['clients'] if not translate_client(c)]
    return {
        'version': d['status'].get('version'),
        'counts': {'artists': len(artists), 'new_artists': sum(1 for a in artists if not a['in_library']),
                   'albums': len(d['albums']), 'albums_monitored': sum(1 for x in d['albums'] if x.get('monitored'))},
        'roots': roots, 'artists': artists,
        'quality_profiles': list(qprof.values()), 'metadata_profiles': list(mprof.values()),
        'indexers': ixs, 'clients': cls, 'skipped': skipped,
        'mappings': [{'host': m.get('host'), 'remote_path': m.get('remotePath'), 'local_path': m.get('localPath')}
                     for m in d['mappings']],
        'audarr_roots': db.q('SELECT id, path FROM root_folders'),
    }


def _existing_indexer(x):
    u = x['settings'].get('url', '').rstrip('/').lower()
    for r in db.q('SELECT * FROM indexers'):
        s = db.jload(r['settings'], {})
        if r['name'] == x['name'] or (u and (s.get('url') or '').rstrip('/').lower() == u):
            return r
    return None


def _existing_client(x):
    for r in db.q('SELECT * FROM download_clients WHERE kind=?', (x['kind'],)):
        s = db.jload(r['settings'], {})
        if str(s.get('host')).lower() == str(x['settings']['host']).lower() and int(s.get('port') or 0) == x['settings']['port']:
            return r
    return None


# ------------------------------------------------------------------ import (settings now, artists as a job)
def run_import(url, api_key, opts, backup=None):
    """opts: {roots: {lidarr_path: {'action': 'root'|'add'|'skip', 'root_id'}}, artists, profiles, indexers, clients,
    mappings: bools; secrets: {'indexer:<lidarr id>': key, 'client:<lidarr id>': secret}; search: bool;
    only: [mbids] (optional subset)}. Imports settings immediately and returns the artist plan for the job."""
    d = source(url, api_key, backup).fetch()
    secrets = opts.get('secrets') or {}
    report = {'root_folders': [], 'quality_profiles': [], 'metadata_profiles': [], 'indexers': [], 'clients': [],
              'mappings': 0, 'disabled': [], 'artists_queued': 0, 'artists_skipped': 0, 'problems': []}

    # root folders
    rootmap = {}
    for r in d['roots']:
        choice = (opts.get('roots') or {}).get(r['path']) or _suggest_root(r['path'])
        if choice.get('action') == 'skip':
            continue
        if choice.get('action') == 'add':
            p = os.path.normpath(r['path'])
            ex = db.q1('SELECT * FROM root_folders WHERE path=?', (p,))
            if ex:
                rootmap[r['path']] = ex
            elif not os.path.isdir(p):
                report['problems'].append('%s does not exist on this machine; artists in it were skipped' % r['path'])
            else:
                rid = db.insert('root_folders', {'path': p, 'name': os.path.basename(p) or p})
                rootmap[r['path']] = library.root_folder(rid)
                report['root_folders'].append(p)
        else:
            rf = library.root_folder(int(choice.get('root_id') or 0))
            if rf:
                rootmap[r['path']] = rf

    # profiles (always needed for the artists; 'profiles' False -> fall back to Audarr's first profiles)
    qmap, mmap = {}, {}
    want_profiles = opts.get('profiles', True)
    for p in d['qprofiles']:
        t = translate_quality_profile(p)
        if not want_profiles or not t['items']:
            continue
        same = next((x for x in db.q('SELECT * FROM quality_profiles') if x['name'] in (t['name'], t['name'] + ' (Lidarr)')
                     and sorted(db.jload(x['items'], [])) == sorted(t['items']) and x['cutoff'] == t['cutoff']), None)
        if same:
            qmap[p['id']] = same['id']
            continue
        name = t['name'] if not db.q1('SELECT id FROM quality_profiles WHERE name=?', (t['name'],)) else t['name'] + ' (Lidarr)'
        if db.q1('SELECT id FROM quality_profiles WHERE name=?', (name,)):
            qmap[p['id']] = db.q1('SELECT id FROM quality_profiles WHERE name=?', (name,))['id']
            continue
        qmap[p['id']] = db.insert('quality_profiles', {'name': name, 'items': db.json_dumps(t['items']), 'cutoff': t['cutoff'],
                                                       'upgrade_allowed': t['upgrade_allowed']})
        report['quality_profiles'].append(name)
    studio = db.q1("SELECT id FROM metadata_profiles ORDER BY id LIMIT 1")
    for p in d['mprofiles']:
        t = translate_metadata_profile(p)
        if t['empty']:
            mmap[p['id']] = ('empty', None)              # Lidarr's "None": keep only albums the artist already has
            continue
        if not want_profiles:
            continue
        sig = (sorted(t['primary_types']), sorted(t['secondary_types']), sorted(t['release_statuses']))
        same = next((x for x in db.q('SELECT * FROM metadata_profiles')
                     if (sorted(db.jload(x['primary_types'], [])), sorted(db.jload(x['secondary_types'], [])),
                         sorted(db.jload(x['release_statuses'], []))) == sig), None)
        if same:
            mmap[p['id']] = ('ok', same['id'])
            continue
        name = t['name'] if not db.q1('SELECT id FROM metadata_profiles WHERE name=?', (t['name'],)) else t['name'] + ' (Lidarr)'
        n = 2
        while db.q1('SELECT id FROM metadata_profiles WHERE name=?', (name,)):
            name = '%s (Lidarr %d)' % (t['name'], n); n += 1
        mmap[p['id']] = ('ok', db.insert('metadata_profiles', {
            'name': name, 'primary_types': db.json_dumps(t['primary_types']),
            'secondary_types': db.json_dumps(t['secondary_types']), 'release_statuses': db.json_dumps(t['release_statuses'])}))
        report['metadata_profiles'].append(name)

    # indexers / clients / remote path mappings
    if opts.get('indexers', True):
        for ix in d['indexers']:
            t = translate_indexer(ix)
            if not t or _existing_indexer(t):
                continue
            key = (secrets.get('indexer:%s' % t['lidarr_id']) or '').strip()
            if key:
                t['settings']['api_key'] = key
            enabled = t['enabled'] and not (t['masked'] and not key)
            if t['settings'].get('categories') is None:
                t['settings'].pop('categories')
                from . import indexers
                t['settings']['categories'] = indexers.DEFAULT_CATS
            db.insert('indexers', {'name': t['name'], 'kind': 'newznab', 'enabled': 1 if enabled else 0, 'rss': t['rss'],
                                   'search': t['search'], 'priority': t['priority'], 'settings': db.json_dumps(t['settings'])})
            report['indexers'].append(t['name'])
            if t['enabled'] and not enabled:
                report['disabled'].append('indexer "%s" (enter its API key)' % t['name'])
    if opts.get('clients', True):
        for c in d['clients']:
            t = translate_client(c)
            if not t or _existing_client(t):
                continue
            sec = (secrets.get('client:%s' % t['lidarr_id']) or '').strip()
            if sec:
                t['settings']['password' if t['kind'] == 'nzbget' else 'api_key'] = sec
            enabled = t['enabled'] and not (t['masked'] and not sec)
            db.insert('download_clients', {'name': t['name'], 'kind': t['kind'], 'enabled': 1 if enabled else 0,
                                           'priority': t['priority'], 'settings': db.json_dumps(t['settings'])})
            report['clients'].append(t['name'])
            if t['enabled'] and not enabled:
                report['disabled'].append('download client "%s" (enter its %s)' % (t['name'], t['secret_label'].lower()))
    if opts.get('mappings', True):
        for m in d['mappings']:
            if m.get('host') and m.get('remotePath') and m.get('localPath') and not db.q1(
                    'SELECT id FROM remote_path_mappings WHERE host=? AND remote_path=?', (m['host'], m['remotePath'])):
                db.insert('remote_path_mappings', {'host': m['host'], 'remote_path': m['remotePath'], 'local_path': m['localPath']})
                report['mappings'] += 1

    # artists -> plan for the ImportLidarr job (no secrets in it)
    plan = []
    if opts.get('artists', True):
        only = set(opts.get('only') or [])
        have = {r['mbid'] for r in db.q('SELECT mbid FROM artists')}
        albums_by_artist = {}
        for al in d['albums']:
            albums_by_artist.setdefault(al.get('artistId'), {})[al.get('foreignAlbumId')] = bool(al.get('monitored'))
        lroots = [{'path': r['path']} for r in d['roots']]
        q_default = db.q1('SELECT id FROM quality_profiles ORDER BY id LIMIT 1')['id']
        for a in d['artists']:
            mbid = a.get('foreignArtistId')
            if not mbid or mbid in have or (only and mbid not in only):
                report['artists_skipped'] += 1
                continue
            lr = _root_of(a.get('path') or '', lroots) or {'path': a.get('rootFolderPath') or ''}
            rf = rootmap.get(lr['path'])
            if not rf:
                report['artists_skipped'] += 1
                continue
            mp = mmap.get(a.get('metadataProfileId'), ('ok', None))
            plan.append({'mbid': mbid, 'name': a.get('artistName'), 'root_id': rf['id'],
                         'path': remap(a.get('path') or a.get('artistName'), lr['path'], rf['path']),
                         'quality_profile_id': qmap.get(a.get('qualityProfileId')) or q_default,
                         'metadata_profile_id': mp[1] or studio['id'], 'owned_only': mp[0] == 'empty',
                         'monitored': bool(a.get('monitored')),
                         'monitor_new': 'none' if a.get('monitorNewItems') == 'none' else 'all',
                         'albums': albums_by_artist.get(a['id'], {})})
        report['artists_queued'] = len(plan)
    return report, plan


def _add_lidarr_only_albums(aid, p):
    """Albums Lidarr monitors that Audarr's profile left out (a live album or compilation picked by hand, common with
    Lidarr's "None" profile): add them and pin them so later refreshes keep them."""
    have = {r['mbid'] for r in db.q('SELECT mbid FROM albums WHERE artist_id=?', (aid,))}
    want = [m for m, mon in p['albums'].items() if mon and m not in have]
    if not want:
        return 0
    from . import metadata
    full = {d['mbid']: d for d in metadata.discography(p['mbid'], library.ALL_TYPES)}
    n = 0
    for m in want:
        d = full.get(m)
        if not d:
            continue
        alid = db.insert('albums', {'artist_id': aid, 'mbid': m, 'title': d['title'], 'disambiguation': d['disambiguation'],
                                    'album_type': d['album_type'], 'secondary_types': db.json_dumps(d['secondary_types']),
                                    'release_date': d['release_date'], 'artist_credit': d.get('artist_credit') or '',
                                    'monitored': 1, 'pinned': 1, 'added': db.now(), 'cover_url': metadata.cover_url(m)})
        try:
            library.load_tracks(db.q1('SELECT * FROM albums WHERE id=?', (alid,)))
        except Exception as e:
            L.warning('tracklist for %s failed: %s', d['title'], e)
        n += 1
    if n:
        library.scan_artist(aid)
    return n


def import_artists(plan, search=False, progress=None):
    """Job body: add each planned artist, refresh it now, then apply Lidarr's album monitoring."""
    from . import jobs
    search = bool(search) and not config.library_only()
    done = failed = 0
    errors = []
    for i, p in enumerate(plan):
        if progress:
            progress('%d of %d: %s' % (i + 1, len(plan), p.get('name')))
        try:
            if db.q1('SELECT id FROM artists WHERE mbid=?', (p['mbid'],)):
                continue
            a = library.add_artist(p['mbid'], p['root_id'], p['quality_profile_id'], p['metadata_profile_id'],
                                   monitor='none', search=False, monitor_new=p['monitor_new'], refresh=False)
            if os.path.isdir(p['path']) and os.path.normpath(a['path']) != os.path.normpath(p['path']):
                db.update('artists', a['id'], {'path': p['path']})      # Lidarr's folder, as it is on disk
            library.refresh_artist(a['id'], initial_monitor='none')
            _add_lidarr_only_albums(a['id'], p)
            for al in db.q('SELECT a.id, a.mbid, (SELECT COUNT(*) FROM track_files f WHERE f.album_id=a.id) files '
                           'FROM albums a WHERE artist_id=?', (a['id'],)):
                if al['mbid'] in p['albums']:
                    mon = p['albums'][al['mbid']]
                elif p['owned_only']:
                    mon = False
                else:                                    # not in Lidarr: treat like a new release
                    mon = p['monitored'] and p['monitor_new'] == 'all'
                db.update('albums', al['id'], {'monitored': 1 if mon else 0})
            db.update('artists', a['id'], {'monitored': 1 if p['monitored'] else 0})
            if search and p['monitored']:
                jobs.enqueue('ArtistSearch', {'artist_id': a['id']}, trigger='lidarr')
            done += 1
        except Exception as e:
            failed += 1
            errors.append('%s: %s' % (p.get('name'), e))
            L.warning('Lidarr import of %s failed: %s', p.get('name'), e)
    if errors:
        L.warning('Lidarr import: %d failed — %s', failed, '; '.join(errors[:10]))
    return {'imported': done, 'failed': failed}
