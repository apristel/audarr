"""Shared helpers: HTTP, text normalisation, logging."""
import json
import logging
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from . import db
from .config import VERSION

USER_AGENT = 'Audarr/%s ( https://github.com/apristel/audarr )' % VERSION


# ------------------------------------------------------------------ logging (stdout + DB ring for the Logs page)
class _DbHandler(logging.Handler):
    def emit(self, rec):
        try:
            db.x('INSERT INTO logs(time,level,logger,message) VALUES(?,?,?,?)',
                 (rec.created, rec.levelname.lower(), rec.name.replace('audarr.', ''), self.format(rec)[:4000]))
        except Exception:
            pass


def setup_logging(level='info'):
    root = logging.getLogger('audarr')
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        fmt = logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s')
        if sys.stdout is not None:
            h = logging.StreamHandler(sys.stdout)
            h.setFormatter(fmt)
            root.addHandler(h)
        from . import config
        if sys.stdout is None or config.WINDOWS:
            # no console (pythonw / Windows service): keep a rotating log file in the config folder
            from logging.handlers import RotatingFileHandler
            os.makedirs(config.path('logs'), exist_ok=True)
            fh = RotatingFileHandler(config.path('logs', 'audarr.log'), maxBytes=2_000_000, backupCount=3, encoding='utf-8')
            fh.setFormatter(fmt)
            root.addHandler(fh)
        d = _DbHandler()
        d.setFormatter(logging.Formatter('%(message)s'))
        root.addHandler(d)
    return root


def log(name):
    return logging.getLogger('audarr.' + name)


# ------------------------------------------------------------------ HTTP
class HttpError(Exception):
    def __init__(self, msg, status=None, retry_after=None):
        super().__init__(msg)
        self.status = status
        self.retry_after = retry_after


def http(url, data=None, headers=None, timeout=30, method=None, raw=False):
    h = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    h.update(headers or {})
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode()
        h.setdefault('Content-Type', 'application/json')
    elif isinstance(data, str):
        data = data.encode()
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            if raw:
                return body, r.headers.get('Content-Type', '')
            if not body:
                return None
            try:
                return json.loads(body)
            except ValueError:
                return body.decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode('utf-8', 'replace')[:300]
        except Exception:
            detail = ''
        raise HttpError(('HTTP %s from %s %s' % (e.code, urllib.parse.urlsplit(url).netloc, detail)).strip(), e.code, (e.headers or {}).get('Retry-After'))
    except urllib.error.URLError as e:
        raise HttpError('cannot reach %s (%s)' % (urllib.parse.urlsplit(url).netloc, e.reason))
    except (TimeoutError, OSError) as e:
        raise HttpError('cannot reach %s (%s)' % (urllib.parse.urlsplit(url).netloc, e))


class RateLimiter:
    def __init__(self, per_second):
        self.per_second = per_second
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self):
        if not self.per_second or self.per_second <= 0:
            return
        with self._lock:
            gap = 1.0 / self.per_second
            delay = self._last + gap - time.time()
            if delay > 0:
                time.sleep(delay)
            self._last = time.time()


# ------------------------------------------------------------------ text
# letters that are not "a letter + accent", so NFKD leaves them alone (Ágætis, Røyksopp, Œuvre, Łódź, Þór, Straße)
_TRANSLIT = str.maketrans({'Я': 'R', 'я': 'r', 'ß': 'ss', 'ẞ': 'SS', 'ø': 'o', 'Ø': 'O', 'æ': 'ae', 'Æ': 'AE', 'œ': 'oe',
                           'Œ': 'OE', 'ł': 'l', 'Ł': 'L', 'đ': 'd', 'Đ': 'D', 'ð': 'd', 'Ð': 'D', 'þ': 'th', 'Þ': 'TH',
                           'ı': 'i', 'ħ': 'h', 'Ħ': 'H', 'ŋ': 'ng', 'ĸ': 'k', 'ſ': 's', '‐': '-', '–': '-', '—': '-'})


def fold(s):
    """Lower-case and strip accents ("Mötley Crüe" -> "motley crue", "KoЯn" -> "korn", "²" -> "2")."""
    s = (s or '').translate(_TRANSLIT)
    s = unicodedata.normalize('NFKD', s)
    return ''.join(c for c in s if not unicodedata.combining(c)).lower()


def tokens(s):
    """Whole words for matching. & and + become "and"; commas/apostrophes vanish ("10,000" -> "10000")."""
    s = fold(s).replace('&', ' and ').replace('+', ' and ')
    s = re.sub(r"[,'’`´]", '', s)
    return [w for w in re.split(r'[^a-z0-9]+', s) if w]


def norm(s):
    return ''.join(tokens(s))


def credit_names(credit):
    """Album-specific credited names, including the lead before a guest lineup.

    Never split a band's '&' name into globally interchangeable artists. The
    lead is used only for this album, and needs at least two meaningful words.
    """
    credit = (credit or '').strip()
    if not credit or norm(credit) in ('variousartists', 'various', 'va'):
        return []
    lead = re.split(r'\s+(?:with|featuring|feat\.?|ft\.?)\s+|,\s+(?!(?:jr|sr|ii|iii|iv)\b)|\s+/\s+', credit, maxsplit=1, flags=re.I)[0].strip()
    meaningful = [w for w in tokens(lead) if w not in {'the','and','band','orchestra','quartet','quintet','trio','music','artist','various'}]
    return ([lead] if lead != credit and len(meaningful) >= 2 else []) + [credit]


def clean_query(s):
    s = fold(s).replace('&', ' and ')
    s = re.sub(r"[,'’`´.]", '', s)
    s = re.sub(r'[^0-9a-z]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def year_of(date):
    m = re.match(r'(\d{4})', str(date or ''))
    return int(m.group(1)) if m else None


def human_size(n):
    n = float(n or 0)
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or u == 'TB':
            return ('%.0f %s' if u in ('B', 'KB') else '%.1f %s') % (n, u)
        n /= 1024


def similarity(a, b):
    """Token-set similarity 0..1 (order-insensitive), good enough for track/album title matching."""
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(max(len(ta), len(tb)))


def core_title(s):
    """Track/album title without decorations: "(Produced By Dr. Dre)", "[Remastered]", "feat. X", "- 2011 Remaster"."""
    s = re.sub(r'[\(\[][^\)\]]*[\)\]]', ' ', s or '')
    s = re.split(r'(?i)\s(?:feat\.?|ft\.?|featuring|prod\.? by|produced by)\s', s)[0]
    s = re.sub(r'(?i)\s-\s.*(remaster|version|mix|edit|live|mono|stereo).*$', '', s)
    return s


def title_match(a, b):
    """0..1 — how well two track titles match, ignoring decorations; containment-based so
    "Evil Deeds (Produced By Dr. Dre)" == "Evil Deeds" but "Butterfly (Meme Club Radio)" != "Honey"."""
    full = similarity(a, b)
    ta, tb = set(tokens(core_title(a))), set(tokens(core_title(b)))
    if not ta or not tb:
        return full
    small, big = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    contain = len(small & big) / float(len(small))
    if len(small) == 1 and len(big) > 2:
        contain *= 0.8                     # one-word titles shouldn't match long ones too eagerly
    return max(full, min(contain, similarity(core_title(a), core_title(b)) + 0.5))


def retry_io(fn, *args, attempts=6, delay=0.5):
    """Run a filesystem operation, retrying briefly when another program holds the file (common on Windows:
    media players, Explorer previews, antivirus). Re-raises after the last attempt."""
    for i in range(attempts):
        try:
            return fn(*args)
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay * (i + 1))


def same_path(a, b):
    """Same file path on this OS (case-insensitive on Windows)."""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def rename_case_safe(src, dst):
    """Rename that also works when only the letter case changes ("abbey road" -> "Abbey Road") on Windows."""
    if src != dst and same_path(src, dst):
        tmp = dst + '.audarr-tmp'
        retry_io(os.rename, src, tmp)
        retry_io(os.rename, tmp, dst)
    else:
        retry_io(os.rename, src, dst)


def fix_mojibake(s):
    """File names written by Windows tools in an 8-bit code page arrive on Linux as undecodable bytes
    ("Se\\udcf1orita"); read those bytes as Windows-1252 ("Señorita")."""
    if not s or not any('\udc80' <= c <= '\udcff' for c in s):
        return s
    try:
        b = s.encode('utf-8', 'surrogateescape')
        try:
            return b.decode('utf-8')
        except UnicodeDecodeError:
            return b.decode('cp1252', errors='replace')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def inside(path, root):
    """True if path is root or inside it — OS rules (case-insensitive and backslashes on Windows, UNC shares ok)."""
    try:
        a = os.path.normcase(os.path.normpath(path))
        b = os.path.normcase(os.path.normpath(root))
        return os.path.commonpath([a, b]) == b
    except ValueError:                                     # different drives / UNC vs local
        return False


def last_part(p):
    """Folder or file name at the end of a path, whichever slash style it uses."""
    return os.path.basename(str(p or '').rstrip('\\/'))
