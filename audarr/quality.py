"""Quality definitions (ordered worst -> best), detection from release titles and from files, profile helpers."""
import re

# id, title, lossless, rank. Rank decides "better"; profiles pick an allowed subset + a cutoff.
QUALITIES = [
    ('unknown', 'Unknown', False, 0),
    ('mp3-128', 'MP3-128', False, 10),
    ('mp3-192', 'MP3-192', False, 20),
    ('mp3-vbr', 'MP3-VBR', False, 30),
    ('aac', 'AAC', False, 32),
    ('ogg', 'OGG Vorbis / Opus', False, 34),
    ('mp3-256', 'MP3-256', False, 40),
    ('mp3-v0', 'MP3-V0', False, 45),
    ('mp3-320', 'MP3-320', False, 50),
    ('aac-256', 'AAC-256', False, 52),
    ('wavpack', 'WavPack', True, 70),
    ('alac', 'ALAC', True, 75),
    ('wav', 'WAV', True, 78),
    ('flac', 'FLAC', True, 80),
    ('flac-24', 'FLAC 24bit', True, 90),
]
BY_ID = {q[0]: q for q in QUALITIES}
IDS = [q[0] for q in QUALITIES]


def title(qid):
    return BY_ID.get(qid, BY_ID['unknown'])[1]


def rank(qid):
    return BY_ID.get(qid, BY_ID['unknown'])[3]


def lossless(qid):
    return BY_ID.get(qid, BY_ID['unknown'])[2]


_HIRES = re.compile(r'(24[ ._-]?bits?|\b24b\b|hi[ ._-]?res|\b(88|96|176|192)[ ._]?k(hz)?\b|\b(88\.2|176\.4)\b)', re.I)


def from_title(t):
    """Best guess of a release's quality from its name (scene/P2P conventions)."""
    s = (t or '').lower()
    if re.search(r'\bflac\b|lossless', s):
        return 'flac-24' if _HIRES.search(s) else 'flac'
    if re.search(r'\balac\b', s):
        return 'alac'
    if re.search(r'wavpack|\bwv\b', s):
        return 'wavpack'
    if re.search(r'\bwav\b', s):
        return 'wav'
    if re.search(r'\b(v0|vbr[ ._-]?v0)\b', s):
        return 'mp3-v0'
    if re.search(r'\b320\b|320kbps|320k\b', s):
        return 'mp3-320'
    if re.search(r'\b256\b|256kbps', s):
        return 'aac-256' if re.search(r'\b(aac|m4a|itunes)\b', s) else 'mp3-256'
    if re.search(r'\b(v2|vbr)\b', s):
        return 'mp3-vbr'
    if re.search(r'\b192\b|192kbps', s):
        return 'mp3-192'
    if re.search(r'\b128\b|128kbps', s):
        return 'mp3-128'
    if re.search(r'\b(aac|m4a|itunes)\b', s):
        return 'aac'
    if re.search(r'\b(ogg|opus|vorbis)\b', s):
        return 'ogg'
    if re.search(r'\bmp3\b', s):
        return 'mp3-vbr'
    return 'unknown'


def from_file(ext, bits=None, bitrate=None, vbr=False, codec=None):
    ext = (ext or '').lower()
    if ext == '.flac':
        return 'flac-24' if (bits or 16) > 16 else 'flac'
    if ext in ('.wav', '.aiff', '.aif'):
        return 'wav'
    if ext in ('.wv', '.ape'):
        return 'wavpack'
    if ext in ('.m4a', '.mp4', '.alac', '.aac'):
        if codec == 'alac' or ext == '.alac':
            return 'alac'
        return 'aac-256' if (bitrate or 0) >= 250 else 'aac'
    if ext in ('.ogg', '.opus'):
        return 'ogg'
    if ext == '.mp3':
        if vbr:
            return 'mp3-v0' if (bitrate or 0) >= 220 else 'mp3-vbr'
        b = bitrate or 0
        if b >= 310:
            return 'mp3-320'
        if b >= 250:
            return 'mp3-256'
        if b >= 180:
            return 'mp3-192'
        if b > 0:
            return 'mp3-128'
        return 'mp3-vbr'
    return 'unknown'


# ------------------------------------------------------------------ profiles
DEFAULT_PROFILES = [
    {'name': 'Any', 'items': IDS[1:], 'cutoff': 'flac', 'upgrade_allowed': 1},
    {'name': 'Lossless', 'items': ['wavpack', 'alac', 'wav', 'flac', 'flac-24'], 'cutoff': 'flac', 'upgrade_allowed': 1},
    {'name': 'Lossless (Hi-Res)', 'items': ['flac', 'flac-24'], 'cutoff': 'flac-24', 'upgrade_allowed': 1},
    {'name': 'Standard', 'items': ['mp3-v0', 'mp3-320', 'aac-256', 'alac', 'flac', 'flac-24'], 'cutoff': 'mp3-320', 'upgrade_allowed': 1},
]

PRIMARY_TYPES = ['Album', 'EP', 'Single', 'Broadcast', 'Other']
SECONDARY_TYPES = ['Studio', 'Compilation', 'Soundtrack', 'Spokenword', 'Interview', 'Audiobook', 'Audio drama',
                   'Live', 'Remix', 'DJ-mix', 'Mixtape/Street', 'Demo', 'Field recording']
RELEASE_STATUSES = ['Official', 'Promotion', 'Bootleg', 'Pseudo-Release']

DEFAULT_METADATA_PROFILES = [
    {'name': 'Studio Albums', 'primary_types': ['Album'], 'secondary_types': ['Studio'], 'release_statuses': ['Official']},
    {'name': 'Standard', 'primary_types': ['Album', 'EP'], 'secondary_types': ['Studio', 'Soundtrack'], 'release_statuses': ['Official']},
    {'name': 'Albums + Live', 'primary_types': ['Album', 'EP'], 'secondary_types': ['Studio', 'Live'], 'release_statuses': ['Official']},
    {'name': 'Everything', 'primary_types': PRIMARY_TYPES, 'secondary_types': SECONDARY_TYPES, 'release_statuses': ['Official']},
]


def allowed(profile, qid):
    return qid in (profile or {}).get('items', [])


def cutoff_met(profile, qid):
    return rank(qid) >= rank((profile or {}).get('cutoff', 'flac'))


def is_upgrade(profile, have_qid, new_qid):
    """Would grabbing new_qid improve on what we have, within the profile?"""
    if not profile or not profile.get('upgrade_allowed'):
        return False
    if cutoff_met(profile, have_qid):
        return False
    return rank(new_qid) > rank(have_qid) and allowed(profile, new_qid)
