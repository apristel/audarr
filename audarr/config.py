"""App configuration: /config/config.json. Host settings (port, auth, API key) plus media-management, search and
download-handling options. Everything has a default so a fresh install starts with zero setup."""
import copy
import hashlib
import json
import os
import secrets
import threading

VERSION = '0.9.35'
WINDOWS = os.name == 'nt'
WINDOWS_SERVICE = WINDOWS and os.environ.get('AUDARR_SERVICE') == '1'    # set by AudarrService.xml
CONFIG_DIR = os.environ.get('AUDARR_CONFIG') or (
    os.path.join(os.environ.get('ProgramData', r'C:\ProgramData'), 'Audarr') if WINDOWS else '/config')
_lock = threading.RLock()
_cfg = None

DEFAULTS = {
    'host': {
        'bind': '0.0.0.0', 'port': 8690, 'url_base': '', 'api_key': '',
        'auth_method': 'forms',                  # none | forms | basic
        'auth_required': 'disabled_for_local',   # enabled | disabled_for_local
        'username': '', 'password_hash': '', 'session_secret': '',
        'instance_name': 'Audarr', 'log_level': 'info',
        'public_url': '',                     # learned: the https address Audarr is reached at (for 'Install app')
        'library_only': False,                # organize/play local media without indexers or download clients
        'update_check': True,                 # once a day, ask GitHub (anonymously) whether a newer Audarr is out
    },
    'media': {
        'rename_tracks': True,
        'standard_track_format': '{Artist Name} - {Album Title} - {track:00} - {Track Title}',
        'multi_disc_track_format': '{Artist Name} - {Album Title} - {medium:0}-{track:00} - {Track Title}',
        'artist_folder_format': '{Artist Name}',
        'album_folder_format': '{Album Title} ({Release Year})',
        'colon_replacement': 'smart',          # delete | dash | space_dash | smart | underscore
        'replace_illegal': True,
        'create_empty_artist_folders': False,
        'delete_empty_folders': True,
        'import_mode': 'move',                 # move | copy | hardlink (falls back to copy)
        'set_permissions': True, 'chmod_folder': '775', 'chmod_file': '664', 'chown': '',   # chown "uid:gid" (optional)
        'skip_free_space_check': False, 'min_free_space_mb': 1000,
        'recycle_bin': '', 'recycle_bin_days': 7,
        'allowed_extensions': ['.flac', '.mp3', '.m4a', '.aac', '.ogg', '.opus', '.wav', '.alac', '.aiff', '.wma', '.ape', '.wv'],
        'extra_files': ['.jpg', '.png', '.cue', '.log'],   # copied next to the album when present (cover art etc.)
        'import_extra_files': True,
        'watch_library': False,
    },
    'download': {
        'enable_completed_handling': True, 'remove_completed': True, 'remove_failed': True,
        'redownload_failed': True, 'check_interval_s': 60,
        'min_track_match': 0.6,                # fraction of expected tracks that must match to import
        'min_tracks_for_album': 3,
    },
    'download_plugins': {'youtube_enabled': False, 'youtube_command': 'audarr-youtube', 'auto_import_confident': True},
    'search': {
        'min_size_mb': 20, 'max_size_mb': 6000, 'retention_days': 0,
        'rss_interval_min': 30, 'missing_search_interval_h': 12, 'search_on_add': True,
        'prefer_artist_first': True, 'max_grabs_per_run': 50,
        'source_priority': ['usenet', 'torrent', 'soulseek'], 'automatic_soulseek': False,
        'reject_words': ['karaoke', 'tribute', 'cover version', 'ringtone'],
        'required_words': [],
    },
    'metadata': {
        'musicbrainz_url': 'https://musicbrainz.org/ws/2',
        'musicbrainz_search_url': 'https://musicbrainz.org/ws/2',   # artist search (a local mirror often has no search index)
        'musicbrainz_rate_limit': 1.0,          # requests/second for the PUBLIC server; 0 = unlimited (local mirror)
        'search_rate_limit': 1.0,
        'use_deezer_images': True, 'use_wikipedia_overview': True, 'fanart_api_key': '',
        'refresh_interval_h': 24,
    },
    'ui': {'sidebar_layout': '', 'theme': 'dark', 'first_day_of_week': 0, 'show_relative_dates': True, 'date_format': 'MMM D YYYY'},
    'library_mode': {'calendar': False, 'discover': False, 'youtube': False, 'rip': False, 'buddies': True},
    'backup': {'interval_days': 7, 'retention_days': 28},
    'time_machine': {'enabled': True, 'max_mb': 2048},
    'buddies': {'enabled': False, 'relay_url': 'https://audarr-buddies.asecomputerrepair.com'},
    'rip': {
        'max_rereads': 3,            # extra reads of a track that doesn't match AccurateRip
        'verify_unknown': True,      # disc not in AccurateRip: read every track twice and compare (test & copy)
        'agent_url': '',             # address the ripper uses (LAN, plain http). Empty = the address the page was opened on
        'local_station': True,       # Windows: rip with this PC's own CD drive (Audarr runs the ripper itself, hidden)
    },
}


def path(*p):
    return os.path.join(CONFIG_DIR, *p)


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load():
    global _cfg
    with _lock:
        raw = {}
        try:
            with open(path('config.json')) as f:
                raw = json.load(f)
        except FileNotFoundError:
            pass
        _cfg = _merge(DEFAULTS, raw)
        changed = False
        if not _cfg['host']['api_key']:
            _cfg['host']['api_key'] = secrets.token_hex(16); changed = True
        if not _cfg['host']['session_secret']:
            _cfg['host']['session_secret'] = secrets.token_hex(32); changed = True
        env_port = os.environ.get('AUDARR_PORT')
        if env_port:
            _cfg['host']['port'] = int(env_port)
        if changed or not raw:
            save()
        return _cfg


def get(section=None):
    if _cfg is None:
        load()
    return _cfg[section] if section else _cfg


def save():
    with _lock:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = path('config.json.tmp')
        with open(tmp, 'w') as f:
            json.dump(_cfg, f, indent=2)
        os.replace(tmp, path('config.json'))


def update(section, values):
    """Validate + store one section. Unknown keys are dropped; types are coerced to the default's type."""
    with _lock:
        cur = get(section)
        if section == 'search' and 'source_priority' in (values or {}):
            priority=values['source_priority']
            if not isinstance(priority,list) or len(priority)!=3 or any(not isinstance(x,str) for x in priority) or set(priority)!={'usenet','torrent','soulseek'}:
                raise ValueError('Choose each source exactly once: usenet, torrent, soulseek')
        if section == 'ui' and 'sidebar_layout' in (values or {}):
            validate_sidebar(values['sidebar_layout'])
        for k, v in (values or {}).items():
            if k not in DEFAULTS[section] or k in ('password_hash', 'session_secret'):
                continue
            d = DEFAULTS[section][k]
            try:
                if isinstance(d, bool):
                    v = v if isinstance(v, bool) else str(v).lower() in ('1', 'true', 'yes', 'on')
                elif isinstance(d, int):
                    v = int(v)
                elif isinstance(d, float):
                    v = float(v)
                elif isinstance(d, list):
                    v = [str(i).strip() for i in (v if isinstance(v, list) else str(v).split(',')) if str(i).strip()]
                else:
                    v = str(v)
            except (TypeError, ValueError):
                raise ValueError('invalid value for %s' % k)
            cur[k] = v
        save()
        return cur


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 200000).hex()
    return '%s$%s' % (salt, h)


def check_password(pw, stored):
    if not stored or '$' not in stored:
        return False
    salt = stored.split('$', 1)[0]
    return secrets.compare_digest(hash_password(pw, salt), stored)


def public(section=None):
    """Settings as exposed over the API (no password hash / session secret)."""
    c = copy.deepcopy(get())
    c['host'].pop('password_hash', None)
    c['host'].pop('session_secret', None)
    c['host']['music_assistant_connected'] = bool(c['host'].pop('_music_assistant_key_hash', ''))
    mfa = c['host'].pop('_two_factor', {})
    c['host']['two_factor_enabled'] = bool(mfa.get('secret'))
    c['host']['recovery_codes_remaining'] = len(mfa.get('recovery', []))
    c['host']['password_set'] = bool(get('host').get('password_hash'))
    return c[section] if section else c


def library_only():
    return bool(get('host').get('library_only', False))


def feature_enabled(name):
    """Optional library-mode features never enable a globally disabled integration."""
    return not library_only() or bool(get('library_mode').get(name, False))


def validate_sidebar(value):
    if value == '':
        return
    if not isinstance(value, str) or len(value) > 20000:
        raise ValueError('Invalid sidebar layout')
    try:
        groups = json.loads(value)
        if not isinstance(groups, list) or not 1 <= len(groups) <= 12:
            raise ValueError()
        seen, names = set(), set()
        allowed = {'library','discover','buddies','calendar','rip','youtube','activity','wanted','settings','system','buddy-browser','plugins'}
        for group in groups:
            name = group['name']
            if not isinstance(name,str) or not name.strip() or name != name.strip() or len(name)>40 or name in names or any(ord(c)<32 for c in name):
                raise ValueError()
            names.add(name)
            if not isinstance(group['items'], list):
                raise ValueError()
            for item in group['items']:
                identity = item['id']
                if identity not in allowed or identity in seen or type(item.get('visible')) is not bool:
                    raise ValueError()
                seen.add(identity)
        if not allowed - {'buddy-browser','plugins'} <= seen <= allowed:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise ValueError('Choose unique group names and include each sidebar item once') from None
