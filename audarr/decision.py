"""Decision engine: is this indexer release the album we want, is it allowed, and how good is it?
Every check yields a human-readable rejection so interactive search can show exactly why something was skipped.
Built from a year of real-world misgrabs: TV episodes named after albums, singles, lone tracks, VA compilations,
"feat." appearances, another album by the same band, malware .exe "FLAC"s, per-file indexer results."""
import re

from . import quality, editions
from .util import credit_names, fold, tokens

VIDEO = re.compile(
    r'\bs\d{1,2}e\d{1,3}\b|\b\d{1,2}x\d{2}\b|\b(480|576|720|1080|2160)[pi]\b|\b(x26[45]|h\.?26[45]|hevc|xvid|divx|web-?dl|'
    r'webrip|bluray|blu-ray|bdrip|brrip|hdtv|pdtv|dvdrip|tvrip|hdr|micro-hd|remux|documentary)\b|'
    r'\.(mkv|mp4|avi|m4v|wmv|mov)\b', re.I)
MALWARE = re.compile(r'\.(exe|scr|msi|bat|cmd|com|vbs|js|jar|lnk|ps1|apk|iso)\b|passworded|password protected', re.I)
SINGLE = re.compile(r'(^|[\s._\-\[(])(single|cdm|cds|maxi)([\s._\-\])]|$)', re.I)
TRACKISH = re.compile(r'^\d{1,2}[\s._-]')
AUDIO_FILE = re.compile(r'\.(mp3|flac|m4a|ogg|opus|wav|wma)\s*$')    # case-sensitive: scene names end in .FLAC
VA = re.compile(r'^(va|v\.a\.|various[ ._-]artists?)[\s._-]', re.I)
FEAT = re.compile(r'[\[(\s._-](feat|ft|featuring)[\s._]', re.I)
DISCOG = re.compile(r'\b(discography|anthology|collection|box[ ._-]?set|complete[ ._-]works|the[ ._-]complete|'
                    r'greatest[ ._-]hits|best[ ._-]of|essential)\b', re.I)
STOP = {'the', 'a', 'an', 'of', 'and', 'in', 'on', 'to', 'for'}
NOISE = {'flac', 'mp3', 'aac', 'alac', 'ogg', 'web', 'webflac', 'cd', 'cdda', 'vinyl', 'lp', 'ep', 'album', 'remastered', 'remaster',
         'deluxe', 'edition', 'expanded', 'reissue', 'retail', 'proper', 'repack', 'bonus', 'tracks', 'lossless', 'hi', 'res',
         'hires', 'bit', 'khz', 'vbr', 'v0', 'cbr', 'kbps', 'us', 'uk', 'jp', 'eu', 'japan', 'japanese', 'german', 'germany',
         'promo', 'advance', 'internal', 'limited', 'special', 'anniversary', 'version', 'stereo', 'mono', 'discography'}


class Decision:
    __slots__ = ('release', 'quality', 'score', 'rejections', 'approved')

    def __init__(self, release):
        self.release = release
        self.quality = quality.from_title(release.get('title'))
        self.score = 0.0
        self.rejections = []
        self.approved = False

    def reject(self, why):
        self.rejections.append(why)

    def to_dict(self):
        r = dict(self.release)
        r.update({'quality': self.quality, 'quality_title': quality.title(self.quality), 'score': round(self.score, 1),
                  'rejections': self.rejections, 'approved': self.approved})
        r['explanation'] = {
            'outcome': 'Suitable for automatic selection' if self.approved else 'Not selected automatically',
            'reasons': self.rejections or ['Artist and album matched; quality and safety checks passed.'],
            'ranking': 'Quality first, then edition preference, title confidence, size, grabs and age.',
        }
        return r


# an alias made only of these ("The Artist", "DJ", "The Band") would match half the indexer: never used to recognise one
COMMON_NAME_WORDS = {'artist', 'band', 'the', 'music', 'dj', 'mc', 'various', 'group', 'orchestra', 'and', 'feat', 'ft'}


def _contains_seq(hay, needle):
    n = len(needle)
    for i in range(len(hay) - n + 1):
        if hay[i:i + n] == needle:
            return i
    return -1


def _album_segment(title, artist_words, artist_position):
    """Text after a clear separator following the artist we actually matched.

    Checking the matched name before the separator avoids splitting Run-DMC
    at its internal hyphen. Extra collaborators on that side are credits,
    whereas 'Alabama 3 - Blues' names the album Blues, not Alabama's #3.
    """
    if not artist_words or artist_position is None or artist_position < 0: return None
    for boundary in re.finditer(r'[-\u2013\u2014]', title):
        if _contains_seq(tokens(title[:boundary.start()]), artist_words) == artist_position:
            return tokens(title[boundary.end():])
    return None


def evaluate(release, artist, album, profile, other_titles=(), have_quality=None, blocklist=(), settings=None,
             expected_tracks=0):
    """release: {title,size,indexer,guid,grabs,age_days,...}. Returns a Decision."""
    s = settings or {}
    d = Decision(release)
    title = release.get('title') or ''
    ft = fold(title)
    tl = tokens(title)
    tset = set(tl)
    size_mb = (release.get('size') or 0) / 1e6

    # --- safety + not-music checks
    if MALWARE.search(title):
        d.reject('Possible malware / executable in name')
    cats = [int(c) for c in (release.get('categories') or []) if str(c).isdigit()]
    if any((c // 1000) % 100 in (2, 5, 6) for c in cats):
        d.reject('Indexer filed it under Movies/TV')
    if VIDEO.search(title):
        d.reject('Looks like a video / TV episode')
    if VA.search(title):
        d.reject('Various-artists compilation')
    if AUDIO_FILE.search(title.strip()):
        d.reject('A single audio file, not an album post')
    if SINGLE.search(ft) and (album.get('album_type') or '').lower() != 'single':
        d.reject('Release is a single')
    if re.search(r'\bep\b', ft) and (album.get('album_type') or '').lower() not in ('ep', 'single') \
            and not re.search(r'\bep\b', fold(album.get('title'))):
        d.reject('Release is an EP')
    if TRACKISH.match(ft):
        d.reject('Looks like one track ("01-…")')
    for w in s.get('reject_words') or []:
        if w and w.lower() in ft:
            d.reject('Contains rejected word "%s"' % w)
    for w in s.get('required_words') or []:
        if w and w.lower() not in ft:
            d.reject('Missing required word "%s"' % w)

    # --- size
    if size_mb:
        if size_mb < (s.get('min_size_mb') or 20):
            d.reject('Too small (%.0f MB)' % size_mb)
        elif s.get('max_size_mb') and size_mb > s['max_size_mb']:
            d.reject('Too large (%.0f MB)' % size_mb)

    # --- artist must be named, as whole words, before any "feat." and before the album words.
    # Any of the artist's names counts (current name, former names, the name on this album's credit): "Kanye West-
    # Graduation" is Ye's. The name found EARLIEST wins, so the 2018 album "ye" is the title in "Kanye West-ye-2018".
    m = FEAT.search(ft)
    head = tokens(ft[:m.start()]) if m else tl
    cands = []
    for n in (artist.get('names') or [artist.get('name')]) + credit_names(album.get('artist_credit')):
        t = [w for w in tokens(n) if w != 'the'] or tokens(n)
        if t and t not in cands and fold(n) not in ('various artists', 'various', 'va') and not set(t) <= COMMON_NAME_WORDS:
            cands.append(t)
    found = sorted(((_contains_seq(head, t), -len(t), i, t) for i, t in enumerate(cands)), key=lambda x: (x[0] < 0, x[0], x[1], x[2]))
    atoks = found[0][3] if found and found[0][0] >= 0 else (cands[0] if cands else [])
    ap = found[0][0] if found and found[0][0] >= 0 else (-1 if cands else 0)
    if ap < 0:
        # tolerate "Artist & The Band" credits: all artist words present in head in order-ish
        loose = next((t for t in cands if all(w in set(head) for w in t)), None)
        if not loose:
            d.reject('Artist name not found (or only as "feat.")')
            ap = None
        else:
            atoks = loose
    # what follows the credited artist(s) is where the album title should be ("Ryan Bingham And The Dead Horses-Junky Star")
    rest = tl
    if ap is not None and ap >= 0:
        ctoks = tokens(album.get('artist_credit') or '')
        if ctoks and len(ctoks) > len(atoks) and _contains_seq(tl, ctoks) == ap:
            rest = tl[ap + len(ctoks):]
        else:
            rest = tl[ap + len(atoks):]
    rset = set(rest)
    words = tokens(album.get('title'))
    core = [w for w in words if w not in STOP] or words
    self_titled = set(core) <= set(atoks)
    if self_titled and core and ap is not None and ap >= 0:
        after = tl[ap + len(atoks):]
        # the artist's name REPEATED RIGHT AWAY ("Beyonce-BEYONCE-2013") is the self-titled album; the name turning up
        # again later ("Grant Miller - Madonna Her Name Is Just Madonna", "Korn-Good God - korn-good god") is not
        lead = list(after)
        while lead and (lead[0] in NOISE or re.match(r'^(19|20)\d\d$', lead[0])):
            lead.pop(0)                                 # "Musikjunkie-Beyonce.2013.BEYONCE": a year in between is fine
        twice = lead[:len(atoks)] == atoks
        partial = not set(atoks) <= set(core)            # "Clapton" by Eric Clapton, "Coltrane" by John Coltrane
        if partial:
            # the album title must stand on its own after the credit: "Eric Clapton-Clapton-2010" yes,
            # "Eric.Clapton-Eric.Clapton" (the album "Eric Clapton") no; skip band words ("John Coltrane Quartet-…")
            # (only EXTRA band words — never the artist's own name: "Eric.Clapton-Eric.Clapton" is the album "Eric Clapton")
            credit = (set(tokens(album.get('artist_credit') or '')) | {'and', 'the', 'quartet', 'trio', 'quintet', 'band',
                                                                       'orchestra', 'his', 'her'}) - set(atoks)
            r = list(rest)
            while r and r[0] in credit - set(core):
                r.pop(0)
            if r[:len(words)] == words:
                remainder = r[len(words):]
            elif r[:len(core)] != core:
                d.reject('Album title not found (expected "%s" right after the artist)' % album.get('title'))
                remainder = []
            else:
                remainder = r[len(core):]
        else:
            remainder = after[len(atoks):] if twice else rest
        # only years and audio-format numbers are "noise"; a bare "4" is a title (Beyoncé's album "4")
        # the last word is the uploader's group only in scene form ("…-FLACME"); in "Patsy Cline - 1961 Showcase" it's a title
        grp = remainder[:-1] if re.search(r'[\w)\]]-[A-Za-z0-9]{2,15}$', title.strip()) else remainder
        extra = [w for w in grp if w not in NOISE and not re.match(
            r'^(19|20)\d\d$|^\d+(bit|khz|k|kbps)$|^(16|24|32|44|48|88|96|176|192|128|256|320)$', w)]
        if extra and not (twice and not partial):
            d.reject('Not the %s album (another title follows the artist name)' % ('self-titled' if not partial else 'right'))
        elif not twice and ap > 0:
            # "Haji Outlaw-Johnny Beyonce-EP", "Rockabye Baby-Lullaby Renditions of Beyonce": someone else's release
            d.reject('Not the self-titled album (the artist\'s name is not at the start)')
    if not self_titled and atoks and _contains_seq(words, atoks) >= 0 and _contains_seq(rest, words) < 0 \
            and _contains_seq(tl, words) < 0:
        # the album title contains the artist's name ("Sings Willie Nelson"): those words are everywhere in a
        # release name, so the whole title must appear as written ("…Summertime Willie Nelson Sings Gershwin" is not it)
        d.reject('Album title not found (as written)')
    if core:
        hit = sum(1 for w in core if w in (tset if self_titled else rset))
        need = len(core) - (1 if len(core) > 3 else 0)
        joined = ''.join(words)
        if hit < need and not (len(joined) >= 4 and joined in ''.join(rest if not self_titled else tl)):     # "E=MC²" vs "EMC2"
            d.reject('Album title not found')
        segment = _album_segment(title, atoks, ap)
        if segment is not None and not self_titled:
            hits = sum(1 for word in core if word in set(segment))
            if hits < need and not (len(joined) >= 4 and joined in ''.join(segment)):
                d.reject('Album title not found after the artist credit')
            position = _contains_seq(segment, words)
            if position > 0:
                allowed_prefix = NOISE | STOP | set(atoks) | set(tokens(album.get('artist_credit')))
                extra = [word for word in segment[:position] if word not in allowed_prefix and not re.fullmatch(r'(?:19|20)\d{2}|\d+(?:st|nd|rd|th)|\d+(?:bit|khz|kbps)', word)]
                if extra: d.reject('Additional album title before "%s"' % album.get('title'))
    alt = [w for w in words if w not in atoks]
    aq = next((i for i, w in enumerate(tl) if w in alt), None)
    if ap is not None and ap >= 0 and aq is not None and ap > aq and core and _contains_seq(rest, words) < 0:
        d.reject('Artist name appears after the album title (different artist?)')

    # --- a mixtape / "DJ X presents" version, or the sequel ("Donda 2" for "Donda")?
    for w, why in (('mixtape', 'A mixtape version, not the album'), ('presents', 'A "… presents" version, not the album'),
                   ('tribute', 'A tribute album'), ('karaoke', 'A karaoke version')):
        if w in tset and w not in set(words) and not (w == 'mixtape' and 'mixtape' in fold(str(album.get('secondary_types') or ''))):
            d.reject(why)
            break
    if words and ap is not None:
        k = _contains_seq(rest, words)
        if k < 0 and core:
            k2 = _contains_seq(rest, core)
            k, n = (k2, len(core)) if k2 >= 0 else (-1, 0)
        else:
            n = len(words)
        nxt = rest[k + n] if k >= 0 and k + n < len(rest) else ''
        if re.match(r'^([2-9]|ii|iii|iv|v|vi)$', nxt) and not re.search(r'(\d|\b(ii|iii|iv|v|vi))$', fold(album.get('title') or '')):
            d.reject('A sequel ("%s %s"), not this album' % (album.get('title'), nxt.upper() if not nxt.isdigit() else nxt))

    # --- another album by the same artist?
    mine = set(words)

    def start(ws):
        i = _contains_seq(rest, ws)
        return i if i >= 0 else min((rest.index(w) for w in ws if w in rest), default=-1)
    my_start = start([w for w in words if w not in STOP] or words)
    for o in other_titles:
        ot = set(tokens(o)) - STOP
        if ot and not ot <= mine and ot <= rset and len(''.join(ot)) >= 5 and len(ot) >= len(mine - STOP):
            # both titles in the name ("…And The Dead Horses-Junky Star"): the LATER one is the album
            if my_start >= 0 and core and all(w in rset for w in core) and start([w for w in tokens(o) if w not in STOP]) < my_start:
                continue
            d.reject('Looks like a different album: %s' % o)
            break

    if DISCOG.search(ft) and not DISCOG.search(fold(album.get('title'))):
        d.reject('Discography / box set / best-of')

    # --- unknown quality (scene "WEB" posts without a codec): infer from size per track
    if d.quality == 'unknown' and size_mb and expected_tracks:
        per = size_mb / float(expected_tracks)
        d.quality = 'flac' if per >= 18 else ('mp3-320' if per >= 6 else 'mp3-vbr')
        release['quality_inferred'] = True

    # --- profile
    if profile:
        if not quality.allowed(profile, d.quality) and not (d.quality == 'unknown' and 'mp3-vbr' in profile['items']):
            d.reject('%s is not allowed by profile "%s"' % (quality.title(d.quality), profile.get('name')))
        if have_quality:
            if not quality.is_upgrade(profile, have_quality, d.quality):
                d.reject('Not an upgrade over existing %s' % quality.title(have_quality))

    # --- blocklist
    bl = {b.lower() for b in blocklist}
    if title.lower() in bl or (release.get('guid') or '').lower() in bl:
        d.reject('Blocklisted (failed or rejected before)')
    elif release.get('size') and ('size:%d' % release['size']) in bl:
        d.reject('Same upload as a release that already failed (identical size, different name)')

    # --- score: quality first, then sanity
    d.score = quality.rank(d.quality) * 10.0 - (20 if release.get('quality_inferred') else 0)
    if ap == 0:
        d.score += 25                                  # "Artist - Album" form is the most reliable
    if size_mb:
        per_track = size_mb / max(expected_tracks or 10, 1)
        if quality.lossless(d.quality):
            d.score += 15 if 12 <= per_track <= 150 else -10
        else:
            d.score += 15 if 3 <= per_track <= 25 else -10
    d.score += min(release.get('grabs') or 0, 100) * 0.1
    if re.search(r'\b(web|cd)\b', ft):
        d.score += 3
    if re.search(r'\b(vinyl|lp)\b', ft) and quality.lossless(d.quality):
        d.score -= 5                                   # vinyl rips: more often noisy/odd track splits
    d.score -= min(release.get('age_days') or 0, 3650) / 365.0
    editions.apply(d, album)
    d.release = dict(d.release, edition=editions.explain(title, album))
    d.approved = not d.rejections
    return d


def rank(decisions):
    return sorted(decisions, key=lambda d: (d.approved, quality.rank(d.quality),
                  d.release.get('edition', {}).get('matches', True), d.score), reverse=True)
