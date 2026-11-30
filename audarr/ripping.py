"""Remote CD ripping. A small program on any PC with a CD drive (Windows: AudarrRipper.exe, nothing to install)
reads the disc's table of contents and the audio; Audarr identifies the exact release by its MusicBrainz Disc ID,
verifies every track against AccurateRip, encodes FLAC, tags it and imports it like any download.

Agent protocol (header X-Rip-Token):
  POST /api/v1/rip/agent/hello    {hostname, drives:[{letter,vendor,product}]}
  POST /api/v1/rip/agent/disc     {drive, vendor, product, toc:{first,last,offsets:[lba..],leadout:lba,data:[track..]}} | {drive, toc:null}
  GET  /api/v1/rip/agent/next     -> {action:'wait'} | {action:'rip', job_id, drive, offset, tracks:[..]} | {action:'eject', drive}
  POST /api/v1/rip/agent/progress {job_id, track, pct, speed}
  POST /api/v1/rip/agent/track?job=&track=&crc1=&crc2=&errors=   body = raw PCM (16-bit LE stereo 44.1 kHz), offset-corrected
  POST /api/v1/rip/agent/done     {job_id, error?}"""
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import threading
import time

from . import config, db, library, metadata
from .util import HttpError, http, log, norm

L = log('rip')
_offsets_cache = {'t': 0, 'map': {}}
RIPPER_VERSION = '0.9.4'          # newest AudarrRipper.exe; older stations are told to download it again
_lock = threading.Lock()


def rip_dir(job_id=None):
    base = os.path.join('/data/downloads', 'audarr-rips') if os.path.isdir('/data/downloads') else config.path('rips')
    return os.path.join(base, str(job_id)) if job_id else base


# ------------------------------------------------------------------ disc ids
def musicbrainz_discid(first, last, offsets, leadout):
    """offsets/leadout are LBAs (no 150 lead-in). Returns the MusicBrainz Disc ID."""
    s = '%02X%02X%08X' % (first, last, leadout + 150)
    for i in range(1, 100):
        s += '%08X' % (offsets[i - 1] + 150 if i - 1 < len(offsets) else 0)
    b = base64.b64encode(hashlib.sha1(s.encode()).digest()).decode()
    return b.replace('+', '.').replace('/', '_').replace('=', '-')


def musicbrainz_toc(first, last, offsets, leadout):
    return ' '.join(str(x) for x in [first, last, leadout + 150] + [o + 150 for o in offsets])


def accuraterip_ids(offsets, leadout):
    """AccurateRip disc ids for an all-audio disc (offsets/leadout in LBA)."""
    n = len(offsets)
    id1 = sum(offsets) + leadout
    id2 = sum(max(o, 1) * (i + 1) for i, o in enumerate(offsets)) + leadout * (n + 1)
    digits = lambda x: sum(int(c) for c in str(x))
    cddb_n = sum(digits((o + 150) // 75) for o in offsets)
    t = (leadout + 150) // 75 - (offsets[0] + 150) // 75
    cddb = ((cddb_n % 0xff) << 24) | (t << 8) | n
    return id1 & 0xFFFFFFFF, id2 & 0xFFFFFFFF, cddb & 0xFFFFFFFF


def accuraterip_url(offsets, leadout):
    id1, id2, cddb = accuraterip_ids(offsets, leadout)
    return 'http://www.accuraterip.com/accuraterip/%x/%x/%x/dBAR-%03d-%08x-%08x-%08x.bin' % (
        id1 & 0xF, (id1 >> 4) & 0xF, (id1 >> 8) & 0xF, len(offsets), id1, id2, cddb)


def accuraterip_lookup(offsets, leadout):
    """{track_no: [(confidence, crc), ...]} from every pressing in the AccurateRip database; {} if unknown."""
    try:
        data, _ct = http(accuraterip_url(offsets, leadout), raw=True, timeout=20, headers={'Accept': '*/*'})
    except HttpError as e:
        if e.status == 404:
            return {}
        raise
    out, pos = {}, 0
    while pos + 13 <= len(data):
        count = data[pos]
        pos += 13
        for t in range(1, count + 1):
            if pos + 9 > len(data):
                break
            conf, crc, _c450 = struct.unpack('<BII', data[pos:pos + 9])
            out.setdefault(t, []).append((conf, crc))
            pos += 9
    return out


def drive_offset(vendor, product):
    """Read-offset correction for a drive model from AccurateRip's drive list (cached for a day)."""
    if time.time() - _offsets_cache['t'] > 86400 or not _offsets_cache['map']:
        try:
            html, _ = http('http://www.accuraterip.com/driveoffsets.htm', raw=True, timeout=30, headers={'Accept': 'text/html'})
            html = html.decode('latin-1')
            m = {}
            for name, off in re.findall(r'<td[^>]*>\s*<font[^>]*>\s*([^<]+?)\s*</font>\s*</td>\s*<td[^>]*>\s*<font[^>]*>\s*([+-]?\d+)\s*</font>',
                                        html, re.I):
                m[norm(name)] = int(off)
            if m:
                _offsets_cache.update(t=time.time(), map=m)
        except HttpError as e:
            L.warning('cannot load AccurateRip drive offsets: %s', e)
    key = norm('%s - %s' % (vendor or '', product or ''))
    mp = _offsets_cache['map']
    if key in mp:
        return mp[key], True
    p = norm(product)
    for k, v in mp.items():                                  # vendor strings differ between OSes; model is reliable
        if p and len(p) >= 5 and k.endswith(p):
            return v, True
    return 0, False


# ------------------------------------------------------------------ agents
PAIR_MINUTES = 15
_pair_fail = {'n': 0, 't': 0.0}


def new_agent(name):
    tok = secrets.token_urlsafe(24)
    aid = db.insert('rip_agents', {'name': name or 'Ripping station', 'token': tok, 'created': db.now()})
    return dict(pair_code(aid), id=aid)


def pair_code(agent_id):
    """A short-lived 6-digit code the ripper exchanges for its key (like pairing a TV app)."""
    code = '%06d' % secrets.randbelow(1000000)
    exp = time.time() + PAIR_MINUTES * 60
    db.update('rip_agents', agent_id, {'pair_code': code, 'pair_expires': exp})
    return {'code': code, 'expires': exp, 'minutes': PAIR_MINUTES}


def pair(body):
    """Called by the ripper (no login): code -> this station's key. Brute force is slowed and capped."""
    now = time.time()
    if _pair_fail['n'] >= 20 and now - _pair_fail['t'] < 600:
        time.sleep(2)
        raise ValueError('too many wrong codes - wait 10 minutes')
    code = re.sub(r'\D', '', str(body.get('code') or ''))
    a = db.q1('SELECT * FROM rip_agents WHERE pair_code=? AND pair_expires>?', (code, now)) if len(code) == 6 else None
    if not a:
        _pair_fail['n'] = _pair_fail['n'] + 1 if now - _pair_fail['t'] < 600 else 1
        _pair_fail['t'] = now
        time.sleep(1)
        raise ValueError('wrong or expired pairing code - get a new one in Audarr > Rip CD')
    db.update('rip_agents', a['id'], {'pair_code': None, 'pair_expires': None})
    _pair_fail['n'] = 0
    return {'token': a['token'], 'name': a['name']}


def agent_by_token(tok):
    return db.q1('SELECT * FROM rip_agents WHERE token=?', (tok or '',)) if tok else None


def hello(agent, body):
    db.update('rip_agents', agent['id'], {'last_seen': db.now(), 'hostname': (body.get('hostname') or '')[:100],
                                          'drives': json.dumps(body.get('drives') or []),
                                          'version': (body.get('version') or '0.9.1')[:20]})
    return {'agent_id': agent['id'], 'name': agent['name']}


def disc(agent, body):
    """The agent reports what is in a drive (or that it is empty). New disc -> new job, identified straight away."""
    db.update('rip_agents', agent['id'], {'last_seen': db.now()})
    drive = (body.get('drive') or '')[:8]
    toc = body.get('toc')
    cur = db.q1("SELECT * FROM rip_jobs WHERE agent_id=? AND drive=? AND state IN ('identified','unknown','queued','ripping') "
                "ORDER BY id DESC LIMIT 1", (agent['id'], drive))
    if not toc:
        if cur and cur['state'] in ('identified', 'unknown'):
            db.update('rip_jobs', cur['id'], {'state': 'removed', 'updated': db.now()})
        return {'ok': True}
    audio = [o for i, o in enumerate(toc['offsets'], toc['first']) if i not in (toc.get('data') or [])]
    if not audio:
        return {'ok': False, 'error': 'no audio tracks on this disc'}
    first, last = toc['first'], toc['last']
    offsets, leadout = toc['offsets'], toc['leadout']
    data_tracks = toc.get('data') or []
    # enhanced CD (audio + trailing data session): MusicBrainz ids use only the audio session
    if data_tracks and data_tracks[-1] == last and last > first:
        last -= 1
        leadout = offsets[-1] - 11400
        offsets = offsets[:-1]
    did = musicbrainz_discid(first, last, offsets, leadout)
    if cur and cur['discid'] == did:
        return {'job_id': cur['id']}
    if cur and cur['state'] in ('identified', 'unknown'):
        db.update('rip_jobs', cur['id'], {'state': 'removed', 'updated': db.now()})
    off, known = drive_offset(body.get('vendor'), body.get('product'))
    toc_n = {'first': first, 'last': last, 'offsets': offsets, 'leadout': leadout}
    cands = identify(first, last, offsets, leadout)
    jid = db.insert('rip_jobs', {'agent_id': agent['id'], 'drive': drive, 'state': 'identified' if cands else 'unknown',
                                 'toc': json.dumps(toc_n), 'discid': did, 'candidates': json.dumps(cands),
                                 'drive_model': ('%s %s' % (body.get('vendor') or '', body.get('product') or '')).strip(),
                                 'read_offset': off, 'offset_known': 1 if known else 0, 'created': db.now(), 'updated': db.now(),
                                 'tracks': json.dumps({})})
    L.info('Disc in %s on %s: %s (%d match(es))', drive, agent['name'], did, len(cands))
    return {'job_id': jid}


def identify(first, last, offsets, leadout):
    """Releases this disc belongs to: exact Disc ID first, then MusicBrainz's fuzzy TOC lookup."""
    did = musicbrainz_discid(first, last, offsets, leadout)
    out = []
    for path, params in (('discid/%s' % did, {'inc': 'artist-credits+release-groups+recordings', 'cdstubs': 'no'}),
                         ('discid/-', {'toc': musicbrainz_toc(first, last, offsets, leadout),
                                       'inc': 'artist-credits+release-groups+recordings', 'cdstubs': 'no'})):
        try:
            r = metadata._mb(path, params) or {}
        except HttpError:
            continue
        for rel in r.get('releases') or []:
            if any(c['release_mbid'] == rel['id'] for c in out):
                continue
            media = rel.get('media') or []
            medium = next((m for m in media if any(d.get('id') == did for d in m.get('discs') or [])), None) or \
                next((m for m in media if (m.get('track-count') or 0) == last - first + 1), None) or (media[0] if media else {})
            credit = rel.get('artist-credit') or []
            out.append({'release_mbid': rel['id'], 'title': rel.get('title'), 'date': rel.get('date') or '',
                        'country': rel.get('country') or '', 'status': rel.get('status') or '',
                        'disambiguation': rel.get('disambiguation') or '',
                        'artist': ''.join((c.get('name') or '') + (c.get('joinphrase') or '') for c in credit),
                        'artist_mbid': (credit[0].get('artist') or {}).get('id') if credit else None,
                        'rg_mbid': (rel.get('release-group') or {}).get('id'),
                        'rg_type': (rel.get('release-group') or {}).get('primary-type') or '',
                        'medium': medium.get('position') or 1, 'media': len(media),
                        'format': medium.get('format') or '', 'exact': path != 'discid/-',
                        'tracks': [{'number': int(t.get('position') or 0), 'title': t.get('title') or ''}
                                   for t in medium.get('tracks') or []]})
        if out:
            break
    return out[:15]


# ------------------------------------------------------------------ user actions
def state():
    agents = db.q('SELECT * FROM rip_agents ORDER BY id')
    out = []
    for a in agents:
        a.pop('token', None)
        if not a.get('pair_expires') or a['pair_expires'] < time.time():
            a['pair_code'] = None
        a['drives'] = db.jload(a.get('drives'), [])
        a['online'] = bool(a.get('last_seen') and time.time() - a['last_seen'] < 15)
        a['outdated'] = _ver(a.get('version') or '0.9.1') < _ver(RIPPER_VERSION)
        a['latest_version'] = RIPPER_VERSION
        jobs = db.q("SELECT * FROM rip_jobs WHERE agent_id=? AND (state NOT IN ('removed','cancelled') OR updated>?) "
                    "ORDER BY id DESC LIMIT 5", (a['id'], time.time() - 600))
        a['jobs'] = [_job_out(j) for j in jobs]
        out.append(a)
    recent = db.q("SELECT * FROM rip_jobs WHERE state IN ('done','failed') ORDER BY id DESC LIMIT 10")
    return {'agents': out, 'recent': [_job_out(j) for j in recent]}


def _ver(v):
    try:
        return tuple(int(x) for x in str(v).split('.'))
    except ValueError:
        return (0,)


def _job_out(j):
    j = dict(j)
    for k, d in (('toc', {}), ('candidates', []), ('tracks', {}), ('result', {})):
        j[k] = db.jload(j.get(k), d)
    # link to the artist page when the artist is in the library
    lib = lambda mbid: (db.q1('SELECT id FROM artists WHERE mbid=?', (mbid,)) or {}).get('id') if mbid else None
    for c in j['candidates']:
        c['artist_id'] = lib(c.get('artist_mbid'))
    al = db.q1('SELECT artist_id FROM albums WHERE id=?', (j['album_id'],)) if j.get('album_id') else None
    j['artist_id'] = (al or {}).get('artist_id') or lib(db.jload(j.get('chosen'), {}).get('artist_mbid'))
    return j


def start(job_id, release_mbid):
    j = db.q1('SELECT * FROM rip_jobs WHERE id=?', (job_id,))
    if not j or j['state'] not in ('identified', 'unknown', 'failed', 'done'):
        raise ValueError('this disc is not waiting to be ripped')
    cands = db.jload(j['candidates'], [])
    c = next((x for x in cands if x['release_mbid'] == release_mbid), None)
    if not c:
        c = _candidate_for_release(release_mbid, db.jload(j['toc'], {}))
    album_id = ensure_album(c)
    toc = db.jload(j['toc'], {})
    n = toc['last'] - toc['first'] + 1
    db.update('rip_jobs', job_id, {'state': 'queued', 'release_mbid': c['release_mbid'], 'album_id': album_id,
                                   'chosen': json.dumps(c), 'updated': db.now(), 'message': '',
                                   'tracks': json.dumps({str(i): {'state': 'queued', 'pct': 0}
                                                         for i in range(toc['first'], toc['first'] + n)})})
    return _job_out(db.q1('SELECT * FROM rip_jobs WHERE id=?', (job_id,)))


def _candidate_for_release(release_mbid, toc):
    rel = metadata._mb('release/%s' % release_mbid, {'inc': 'artist-credits+release-groups+media+recordings'}) or {}
    if not rel.get('id'):
        raise ValueError('release not found on MusicBrainz')
    n = toc['last'] - toc['first'] + 1
    media = rel.get('media') or []
    medium = next((m for m in media if (m.get('track-count') or 0) == n), media[0] if media else {})
    credit = rel.get('artist-credit') or []
    return {'release_mbid': rel['id'], 'title': rel.get('title'), 'date': rel.get('date') or '',
            'artist': ''.join((c.get('name') or '') + (c.get('joinphrase') or '') for c in credit),
            'artist_mbid': (credit[0].get('artist') or {}).get('id') if credit else None,
            'rg_mbid': (rel.get('release-group') or {}).get('id'), 'medium': medium.get('position') or 1,
            'media': len(media), 'tracks': [{'number': int(t.get('position') or 0), 'title': t.get('title') or ''}
                                            for t in medium.get('tracks') or []]}


def ensure_album(c):
    """The album the rip goes into: existing album, else add it (and the artist if needed)."""
    al = db.q1('SELECT al.* FROM albums al WHERE al.mbid=?', (c['rg_mbid'],))
    if not al:
        ar = db.q1('SELECT * FROM artists WHERE mbid=?', (c['artist_mbid'],))
        if not ar:
            rf = db.q1('SELECT * FROM root_folders ORDER BY id LIMIT 1')
            if not rf:
                raise ValueError('add a root folder first (Settings > Media Management)')
            qp = db.q1("SELECT id FROM quality_profiles WHERE name='Prefer Lossless'") or db.q1('SELECT id FROM quality_profiles ORDER BY id')
            mp = db.q1('SELECT id FROM metadata_profiles ORDER BY id')
            ar = library.add_artist(c['artist_mbid'], rf['id'], qp['id'], mp['id'], monitor='none', search=False)
        rg = metadata._mb('release-group/%s' % c['rg_mbid'], {'inc': 'artist-credits'}) or {}
        alid = db.insert('albums', {'artist_id': ar['id'], 'mbid': c['rg_mbid'], 'title': rg.get('title') or c['title'],
                                    'album_type': rg.get('primary-type') or 'Album',
                                    'secondary_types': json.dumps(rg.get('secondary-types') or []),
                                    'release_date': rg.get('first-release-date') or c.get('date') or '',
                                    'artist_credit': c.get('artist') or '', 'monitored': 1, 'pinned': 1, 'added': db.now(),
                                    'cover_url': metadata.cover_url(c['rg_mbid'])})
        al = db.q1('SELECT * FROM albums WHERE id=?', (alid,))
    library.load_tracks(al, c['release_mbid'])       # the tracklist of THIS pressing
    return al['id']


def cancel(job_id):
    db.update('rip_jobs', job_id, {'state': 'cancelled', 'updated': db.now()})
    shutil.rmtree(rip_dir(job_id), ignore_errors=True)


# ------------------------------------------------------------------ agent work
def next_action(agent):
    db.update('rip_agents', agent['id'], {'last_seen': db.now()})
    j = db.q1("SELECT * FROM rip_jobs WHERE agent_id=? AND state IN ('queued','ripping','rereading') ORDER BY id LIMIT 1",
              (agent['id'],))
    if j:
        toc = db.jload(j['toc'], {})
        trk = db.jload(j['tracks'], {})
        todo = [int(k) for k, v in sorted(trk.items(), key=lambda kv: int(kv[0])) if v.get('state') not in ('uploaded', 'verified')]
        if j['state'] == 'queued':
            db.update('rip_jobs', j['id'], {'state': 'ripping', 'started': db.now(), 'updated': db.now()})
        return {'action': 'rip', 'job_id': j['id'], 'drive': j['drive'], 'offset': j['read_offset'] or 0,
                'tracks': todo, 'toc': toc, 'reread': j['state'] == 'rereading'}
    e = db.q1("SELECT * FROM rip_jobs WHERE agent_id=? AND eject=1 ORDER BY id DESC LIMIT 1", (agent['id'],))
    if e:
        db.update('rip_jobs', e['id'], {'eject': 0})
        return {'action': 'eject', 'drive': e['drive']}
    return {'action': 'wait'}


def progress(agent, body):
    with _lock:
        j = db.q1('SELECT * FROM rip_jobs WHERE id=? AND agent_id=?', (body.get('job_id'), agent['id']))
        if not j:
            return {'ok': False}
        trk = db.jload(j['tracks'], {})
        t = trk.setdefault(str(body.get('track')), {})
        if t.get('state') not in ('uploaded', 'verified'):
            t.update({'state': 'ripping', 'pct': body.get('pct') or 0, 'speed': body.get('speed')})
        db.update('rip_jobs', j['id'], {'tracks': json.dumps(trk), 'updated': db.now()})
    db.update('rip_agents', agent['id'], {'last_seen': db.now()})
    return {'ok': True, 'cancel': j['state'] == 'cancelled'}


def upload_track(agent, q, stream, length):
    jid, tn = int(q.get('job') or 0), int(q.get('track') or 0)
    j = db.q1('SELECT * FROM rip_jobs WHERE id=? AND agent_id=?', (jid, agent['id']))
    if not j or j['state'] not in ('ripping', 'rereading'):
        raise ValueError('job is not ripping')
    d = rip_dir(jid)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, '%02d.pcm' % tn)
    left = length
    try:
        with open(p + '.part', 'wb') as f:
            while left > 0:
                chunk = stream.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            os.remove(p + '.part')
            raise ValueError('upload incomplete')
        os.replace(p + '.part', p)
    except FileNotFoundError:
        # the rip was cancelled (its folder removed) while this track was uploading
        while left > 0:                                  # drain the request so the connection stays sane
            chunk = stream.read(min(1 << 20, left))
            if not chunk:
                break
            left -= len(chunk)
        raise ValueError('this rip was cancelled')
    with _lock:
        j = db.q1('SELECT * FROM rip_jobs WHERE id=?', (jid,))
        if not j or j['state'] not in ('ripping', 'rereading'):
            raise ValueError('this rip was cancelled')
        trk = db.jload(j['tracks'], {})
        t = trk.get(str(tn)) or {}
        c1, c2, er = int(q.get('crc1') or 0), int(q.get('crc2') or 0), int(q.get('errors') or 0)
        rips = t.get('rips') or []
        rips.append([c1, c2, er])                           # every read of this track, for the consistency check
        t.update({'state': 'uploaded', 'pct': 100, 'size': length, 'crc1': c1, 'crc2': c2, 'errors': er, 'rips': rips})
        trk[str(tn)] = t
        db.update('rip_jobs', jid, {'tracks': json.dumps(trk), 'updated': db.now()})
    return {'ok': True}


def done(agent, body):
    j = db.q1('SELECT * FROM rip_jobs WHERE id=? AND agent_id=?', (body.get('job_id'), agent['id']))
    if not j:
        return {'ok': False}
    if j['state'] == 'cancelled':
        return {'ok': True}
    if body.get('error'):
        db.update('rip_jobs', j['id'], {'state': 'failed', 'message': str(body['error'])[:400], 'updated': db.now()})
        return {'ok': True}
    db.update('rip_jobs', j['id'], {'state': 'finalizing', 'updated': db.now()})
    from . import jobs
    jobs.enqueue('RipFinalize', {'job_id': j['id']}, trigger='rip')
    return {'ok': True}


# ------------------------------------------------------------------ finalize: verify, encode, tag, import
def finalize(job_id):
    from . import importer
    j = db.q1('SELECT * FROM rip_jobs WHERE id=?', (job_id,))
    toc, trk, c = db.jload(j['toc'], {}), db.jload(j['tracks'], {}), db.jload(j['chosen'], {})
    d = rip_dir(job_id)
    try:
        ar = accuraterip_lookup(toc['offsets'], toc['leadout'])
    except HttpError as e:
        L.warning('AccurateRip lookup failed: %s', e)
        ar = None
    # ---- 1) verify every track; re-read the ones that don't verify (the ripper flushes the drive cache first)
    cfg = config.get('rip')
    verdicts, reread = {}, []
    for k in sorted(trk, key=int):
        t = trk[k]
        n = int(k) - toc['first'] + 1
        if not os.path.exists(os.path.join(d, '%02d.pcm' % int(k))):
            raise RuntimeError('track %s was not uploaded' % k)
        v = track_verdict(t, ar, n, cfg)
        verdicts[k] = v
        if v == 'reread':
            reread.append(k)
    if reread:
        attempt = max(len(trk[k].get('rips') or [1]) for k in reread) + 1
        for k in reread:
            trk[k].update({'state': 'queued', 'pct': 0, 'ar': 'rereading'})
        msg = 'Re-reading %d track(s) that did not verify (read %d)' % (len(reread), attempt)
        db.update('rip_jobs', job_id, {'state': 'rereading', 'tracks': json.dumps(trk), 'message': msg, 'updated': db.now()})
        L.info('Rip %s: %s', job_id, msg)
        return {'rereading': len(reread)}

    # ---- 2) encode, tag, import
    al = db.q1('SELECT al.*, ar.name artist_name FROM albums al JOIN artists ar ON ar.id=al.artist_id WHERE al.id=?',
               (j['album_id'],))
    titles = {t['number']: t['title'] for t in c.get('tracks') or []}
    out = os.path.join(d, 'flac')
    os.makedirs(out, exist_ok=True)
    summary = {'accurate': 0, 'consistent': 0, 'inconsistent': 0, 'mismatch': 0, 'unknown': 0, 'confidence': [], 'rereads': 0}
    for k in sorted(trk, key=int):
        t = trk[k]
        n = int(k) - toc['first'] + 1                       # position on this disc
        pcm = os.path.join(d, '%02d.pcm' % int(k))
        v = verdicts[k]
        t['ar'] = v
        summary['rereads'] += max(0, len(t.get('rips') or [1]) - 1)
        if v == 'accurate':
            t['confidence'] = _ar_hits(t, ar, n)
            summary['accurate'] += 1; summary['confidence'].append(t['confidence'])
        elif v in summary:
            summary[v] += 1
        else:
            summary['unknown'] += 1
        title = titles.get(n) or 'Track %d' % n
        dst = os.path.join(out, '%d-%02d - %s.flac' % (c.get('medium') or 1, n, re.sub(r'[\\/:*?"<>|]', '_', title)[:120]))
        tagv = {'TITLE': title, 'ARTIST': c.get('artist') or al['artist_name'], 'ALBUM': al['title'],
                'ALBUMARTIST': al['artist_name'], 'TRACKNUMBER': str(n), 'TRACKTOTAL': str(len(trk)),
                'DISCNUMBER': str(c.get('medium') or 1), 'DISCTOTAL': str(c.get('media') or 1), 'DATE': (c.get('date') or '')[:10],
                'MUSICBRAINZ_ALBUMID': c.get('release_mbid') or '', 'MUSICBRAINZ_RELEASEGROUPID': c.get('rg_mbid') or '',
                'MUSICBRAINZ_DISCID': j['discid'], 'COMMENT': 'Ripped by Audarr; AccurateRip: %s' % t['ar']}
        cmd = ['flac', '--silent', '-5', '-f', '--force-raw-format', '--endian=little', '--sign=signed', '--channels=2',
               '--bps=16', '--sample-rate=44100', '-o', dst]
        for kk, vv in tagv.items():
            if vv:
                cmd += ['-T', '%s=%s' % (kk, vv)]
        r = subprocess.run(cmd + [pcm], capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            raise RuntimeError('flac failed on track %s: %s' % (k, r.stderr[-300:]))
        t['state'] = 'encoded'
    db.update('rip_jobs', job_id, {'tracks': json.dumps(trk), 'updated': db.now()})
    try:
        img, _ = http(metadata.cover_url(c['rg_mbid'], 1200), raw=True, timeout=30, headers={'Accept': 'image/*'})
        with open(os.path.join(out, 'cover.jpg'), 'wb') as f:
            f.write(img)
    except Exception:
        pass
    rel_title = 'CD rip: %s - %s [%s]' % (al['artist_name'], al['title'], j['discid'])
    res = importer.import_album(al['id'], out, rel_title, force=False, mode='move')
    verdict = verdict_text(summary, len(trk), bool(ar))
    db.insert('history', {'date': db.now(), 'event': 'ripped', 'artist_id': al['artist_id'], 'album_id': al['id'],
                          'source_title': rel_title, 'quality': 'flac',
                          'data': json.dumps({'files': res['imported'], 'folder': res['folder'], 'verdict': verdict,
                                              'drive': j['drive_model'], 'offset': j['read_offset'], 'summary': summary})})
    db.update('rip_jobs', job_id, {'state': 'done', 'result': json.dumps(dict(summary, verdict=verdict, folder=res['folder'],
                                                                             imported=res['imported'])),
                                   'message': verdict, 'updated': db.now(), 'eject': 1})
    shutil.rmtree(d, ignore_errors=True)
    from . import notify
    notify.send('rip', album_id=al['id'], title=rel_title, verdict=verdict, tracks=len(trk),
                accurate=summary['accurate'], drive=j['drive_model'])
    return {'imported': res['imported'], 'verdict': verdict}


def _ar_hits(t, ar, n):
    """Best AccurateRip confidence among this track's reads (0 = no match)."""
    best = 0
    for c1, c2, _e in t.get('rips') or [[t.get('crc1'), t.get('crc2'), 0]]:
        for conf, crc in (ar or {}).get(n, []):
            if crc and crc in (c1, c2):
                best = max(best, conf)
    return best


def track_verdict(t, ar, n, cfg):
    """accurate | consistent | inconsistent | mismatch | not in database | reread
    accurate     – a read matches AccurateRip
    consistent   – two reads are bit-identical (cache flushed in between) but AccurateRip doesn't list them
                   (disc not in the database, or a different pressing)
    inconsistent – reads keep differing: damaged disc; the last read is kept and the album is flagged"""
    rips = t.get('rips') or [[t.get('crc1'), t.get('crc2'), t.get('errors') or 0]]
    reads = len(rips)
    limit = 1 + int(cfg.get('max_rereads', 3))
    if ar and _ar_hits(t, ar, n):
        if rips[-1][0] and _ar_hits({'rips': [rips[-1]]}, ar, n):
            return 'accurate'
        # an earlier read matched but the kept (latest) one doesn't: read again to get a matching copy
        return 'reread' if reads < limit else 'inconsistent'
    if ar is None or not ar:
        if not cfg.get('verify_unknown', True):
            return 'not in database'
    if reads >= 2 and rips[-1][:2] == rips[-2][:2] and not rips[-1][2]:
        return 'consistent'
    if reads < limit:
        return 'reread'
    return 'inconsistent' if len({tuple(r[:2]) for r in rips}) > 1 else ('mismatch' if ar else 'consistent')


def verdict_text(s, total, in_db):
    parts = []
    if in_db:
        parts.append('AccurateRip: %d/%d accurate' % (s['accurate'], total))
    else:
        parts.append('Not in AccurateRip')
    if s['consistent']:
        parts.append('%d consistent (read twice, identical)' % s['consistent'])
    if s['inconsistent']:
        parts.append('%d INCONSISTENT — disc may be damaged' % s['inconsistent'])
    if s['mismatch']:
        parts.append('%d not verified' % s['mismatch'])
    if s.get('rereads'):
        parts.append('%d re-read(s)' % s['rereads'])
    return ', '.join(parts)



# ------------------------------------------------------------------ local station (Windows: this PC's own drive)
LOCAL_NAME = 'This PC'
_local = {'proc': None, 'stop': False}


def _has_cd_drive():
    try:
        import ctypes
        import string
        return any(ctypes.windll.kernel32.GetDriveTypeW('%s:\\' % d) == 5 for d in string.ascii_uppercase)   # DRIVE_CDROM
    except Exception:
        return False


def _ripper_exe():
    from .api import WEB
    p = os.path.join(WEB, 'AudarrRipper.exe')
    return p if os.path.isfile(p) else None


def start_local_station():
    """When Audarr itself runs on Windows with a CD drive, run the bundled ripper hidden and paired — no download,
    no code. Restarted if it stops; switch off with Rip options > Use this PC's CD drive."""
    if not config.WINDOWS:
        return
    threading.Thread(target=_local_loop, daemon=True, name='local-ripper').start()


def _local_loop():
    while not _local['stop']:
        try:
            if config.get('rip').get('local_station', True) and _has_cd_drive() and _ripper_exe():
                if _local['proc'] is None or _local['proc'].poll() is not None:
                    _spawn_local()
            elif _local['proc'] is not None and _local['proc'].poll() is None:
                _local['proc'].terminate()                 # switched off in settings
        except Exception as e:
            L.warning('local ripping station: %s', e)
        time.sleep(30)


def _spawn_local():
    a = db.q1('SELECT * FROM rip_agents WHERE name=? ORDER BY id LIMIT 1', (LOCAL_NAME,))
    aid = a['id'] if a else new_agent(LOCAL_NAME)['id']
    code = pair_code(aid)['code']
    h = config.get('host')
    server = 'http://127.0.0.1:%d%s' % (h['port'], h['url_base'])
    _local['proc'] = subprocess.Popen([_ripper_exe(), server, code, '--headless'], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    L.info('Local ripping station started (this PC\'s CD drive)')


def stop_local_station():
    _local['stop'] = True
    if _local['proc'] is not None and _local['proc'].poll() is None:
        _local['proc'].terminate()
