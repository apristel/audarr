"""Minimal pure-Python tag + stream-info reader (FLAC, MP3/ID3v2, MP4/M4A, Ogg Vorbis/Opus) with a filename
fallback. Returns {'title','artist','album','track','disc','bits','bitrate','vbr','codec'} — whatever is found."""
import os
import re
import struct


def read(path):
    info = {}
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, 'rb') as f:
            head = f.read(4)
            f.seek(0)
            if head == b'fLaC':
                info = _flac(f)
            elif head[:3] == b'ID3' or ext == '.mp3':
                info = _mp3(f)
            elif ext in ('.m4a', '.mp4', '.alac', '.aac') or head[:4] in (b'\x00\x00\x00\x1c', b'\x00\x00\x00\x20'):
                info = _mp4(f)
            elif head == b'OggS':
                info = _ogg(f)
    except Exception:
        info = {}
    fb = from_filename(os.path.basename(path))
    for k, v in fb.items():
        if not info.get(k):
            info[k] = v
    return info


def _int(v):
    m = re.match(r'\s*(\d+)', str(v or ''))
    return int(m.group(1)) if m else None


def _vorbis(data, info):
    try:
        vlen = struct.unpack('<I', data[:4])[0]
        pos = 4 + vlen
        n = struct.unpack('<I', data[pos:pos + 4])[0]
        pos += 4
        for _ in range(min(n, 500)):
            ln = struct.unpack('<I', data[pos:pos + 4])[0]
            pos += 4
            kv = data[pos:pos + ln].decode('utf-8', 'replace')
            pos += ln
            if '=' in kv:
                k, v = kv.split('=', 1)
                k = k.upper()
                if k == 'TITLE':
                    info['title'] = v
                elif k == 'ARTIST':
                    info['artist'] = v
                elif k == 'ALBUM':
                    info['album'] = v
                elif k in ('ALBUMARTIST', 'ALBUM ARTIST'):
                    info['album_artist'] = v
                elif k in ('DATE', 'YEAR'):
                    info['date'] = v
                elif k == 'MUSICBRAINZ_ALBUMID':
                    info['release_mbid'] = v
                elif k == 'MUSICBRAINZ_RELEASEGROUPID':
                    info['rg_mbid'] = v
                elif k == 'TRACKNUMBER':
                    info['track'] = _int(v)
                elif k == 'DISCNUMBER':
                    info['disc'] = _int(v)
                elif k == 'MUSICBRAINZ_TRACKID':
                    info['recording_mbid'] = v
    except Exception:
        pass
    return info


def _flac(f):
    info = {'codec': 'flac'}
    f.read(4)
    for _ in range(64):
        hdr = f.read(4)
        if len(hdr) < 4:
            break
        last, btype, ln = hdr[0] & 0x80, hdr[0] & 0x7F, int.from_bytes(hdr[1:4], 'big')
        data = f.read(ln)
        if btype == 0 and len(data) >= 18:
            v = int.from_bytes(data[10:18], 'big')
            sample_rate = v >> 44
            bits = ((v >> 36) & 0x1F) + 1
            info['bits'] = bits
            info['sample_rate'] = sample_rate
            total = v & 0xFFFFFFFFF
            if sample_rate:
                info['duration'] = int(total / sample_rate)
        elif btype == 4:
            _vorbis(data, info)
        if last:
            break
    return info


_ID3_MAP = {'TIT2': 'title', 'TPE1': 'artist', 'TALB': 'album', 'TRCK': 'track', 'TPOS': 'disc',
            'TPE2': 'album_artist', 'TDRC': 'date', 'TYER': 'date', 'TP2': 'album_artist', 'TYE': 'date',
            'TT2': 'title', 'TP1': 'artist', 'TAL': 'album', 'TRK': 'track', 'TPA': 'disc'}
_BITRATES_V1L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2L3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]


def _text(enc, b):
    try:
        if enc == 0:
            s = b.decode('latin-1')
        elif enc == 1:
            s = b.decode('utf-16')
        elif enc == 2:
            s = b.decode('utf-16-be')
        else:
            s = b.decode('utf-8')
    except Exception:
        s = b.decode('latin-1', 'replace')
    return s.replace('\x00', ' ').strip()


def _mp3(f):
    info = {'codec': 'mp3'}
    hdr = f.read(10)
    audio_start = 0
    if hdr[:3] == b'ID3':
        ver = hdr[3]
        size = (hdr[6] << 21) | (hdr[7] << 14) | (hdr[8] << 7) | hdr[9]
        data = f.read(size)
        audio_start = 10 + size
        pos = 0
        flen = 6 if ver == 2 else 10
        while pos + flen <= len(data):
            if ver == 2:
                fid = data[pos:pos + 3].decode('latin-1', 'replace')
                fsz = int.from_bytes(data[pos + 3:pos + 6], 'big')
            else:
                fid = data[pos:pos + 4].decode('latin-1', 'replace')
                b = data[pos + 4:pos + 8]
                fsz = ((b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]) if ver == 4 else int.from_bytes(b, 'big')
            if not fid.strip('\x00') or fsz <= 0:
                break
            body = data[pos + flen:pos + flen + fsz]
            pos += flen + fsz
            key = _ID3_MAP.get(fid)
            if key and body:
                val = _text(body[0], body[1:])
                info[key] = _int(val) if key in ('track', 'disc') else val
            elif fid == 'TXXX' and body:
                value = _text(body[0], body[1:])
                for key, dest in (('MusicBrainz Album Id', 'release_mbid'), ('MusicBrainz Release Group Id', 'rg_mbid')):
                    if value.lower().startswith(key.lower() + ' '): info[dest] = value[len(key):].strip()
    # first MPEG frame -> bitrate; Xing/Info header -> VBR
    f.seek(audio_start)
    buf = f.read(65536)
    i = 0
    while i < len(buf) - 4:
        if buf[i] == 0xFF and (buf[i + 1] & 0xE0) == 0xE0:
            b1, b2 = buf[i + 1], buf[i + 2]
            ver_bits = (b1 >> 3) & 3
            layer = (b1 >> 1) & 3
            br_idx = b2 >> 4
            if layer == 1 and br_idx not in (0, 15) and ((b2 >> 2) & 3) != 3:
                table = _BITRATES_V1L3 if ver_bits == 3 else _BITRATES_V2L3
                info['bitrate'] = table[br_idx]
                frame = buf[i:i + 200]
                if b'Xing' in frame or b'VBRI' in frame:
                    info['vbr'] = True
                    # average bitrate from Xing frames+bytes when present
                    j = frame.find(b'Xing')
                    if j >= 0 and len(frame) >= j + 16:
                        flags = struct.unpack('>I', frame[j + 4:j + 8])[0]
                        if flags & 3 == 3:
                            frames, nbytes = struct.unpack('>II', frame[j + 8:j + 16])
                            sr = [44100, 48000, 32000, 0][(b2 >> 2) & 3] if ver_bits == 3 else 22050
                            if frames and sr:
                                secs = frames * 1152.0 / sr
                                info['bitrate'] = int(nbytes * 8 / secs / 1000)
                                info['duration'] = int(secs)
                break
            i += 1
        else:
            i += 1
    return info


def _mp4(f):
    info = {'codec': 'aac'}
    data = f.read(8 * 1024 * 1024)        # moov is usually at the start for tagged files

    def atoms(buf, start, end):
        p = start
        while p + 8 <= end:
            size = struct.unpack('>I', buf[p:p + 4])[0]
            name = buf[p + 4:p + 8]
            hl = 8
            if size == 1:
                size = struct.unpack('>Q', buf[p + 8:p + 16])[0]; hl = 16
            if size < hl:
                break
            yield name, p + hl, min(p + size, end)
            p += size

    def walk(buf, start, end, depth=0):
        for name, s, e in atoms(buf, start, end):
            if name in (b'moov', b'udta', b'ilst', b'trak', b'mdia', b'minf', b'stbl'):
                walk(buf, s, e, depth + 1)
            elif name == b'meta':
                walk(buf, s + 4, e, depth + 1)
            elif name == b'stsd':
                fmt = buf[s + 12:s + 16]
                if fmt == b'alac':
                    info['codec'] = 'alac'
            elif name in (b'\xa9nam', b'\xa9ART', b'\xa9alb', b'aART', b'\xa9day', b'trkn', b'disk'):
                for dn, ds, de in atoms(buf, s, e):
                    if dn == b'data':
                        val = buf[ds + 8:de]
                        if name == b'\xa9nam':
                            info['title'] = val.decode('utf-8', 'replace')
                        elif name == b'\xa9ART':
                            info['artist'] = val.decode('utf-8', 'replace')
                        elif name == b'\xa9alb':
                            info['album'] = val.decode('utf-8', 'replace')
                        elif name == b'aART':
                            info['album_artist'] = val.decode('utf-8', 'replace')
                        elif name == b'\xa9day':
                            info['date'] = val.decode('utf-8', 'replace')
                        elif name == b'trkn' and len(val) >= 4:
                            info['track'] = struct.unpack('>H', val[2:4])[0]
                        elif name == b'disk' and len(val) >= 4:
                            info['disc'] = struct.unpack('>H', val[2:4])[0]
    try:
        walk(data, 0, len(data))
    except Exception:
        pass
    return info


def _ogg(f):
    info = {'codec': 'ogg'}
    data = f.read(256 * 1024)
    for marker in (b'\x03vorbis', b'OpusTags'):
        i = data.find(marker)
        if i >= 0:
            _vorbis(data[i + len(marker):], info)
            break
    return info


_FN = [
    re.compile(r'^(?P<disc>\d)[-.](?P<track>\d{2})\s*[-._ ]\s*(?P<title>.+)$'),           # 1-01 - Title
    re.compile(r'^(?P<track>\d{1,3})\s*[-._)]\s*(?:.+?\s+-\s+)?(?P<title>.+)$'),          # 01 - Title / 01. Artist - Title
    re.compile(r'^(?:.+?)\s+-\s+(?:.+?)\s+-\s+(?P<track>\d{1,3})\s+-\s+(?P<title>.+)$'),    # Artist - Album - 01 - Title
    re.compile(r'^(?P<track>\d{2,3})(?P<title>[a-z].+)$', re.I),
]


def from_filename(name):
    from .util import fix_mojibake
    stem = fix_mojibake(os.path.splitext(name)[0]).replace('_', ' ')
    out = {}
    for rx in _FN:
        m = rx.match(stem)
        if m:
            gd = m.groupdict()
            if gd.get('track'):
                out['track'] = int(gd['track'])
                if out['track'] > 100 and not gd.get('disc'):        # 101 -> disc 1 track 01
                    out['disc'], out['track'] = out['track'] // 100, out['track'] % 100
            if gd.get('disc'):
                out['disc'] = int(gd['disc'])
            t = (gd.get('title') or '').strip(' -.')
            t = re.sub(r'-[0-9a-f]{8}$', '', t)                        # scene CRC suffix "-2a0217bc"
            if t:
                out['title'] = t
            break
    if 'title' not in out:
        out['title'] = stem
    return out
