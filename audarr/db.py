"""SQLite storage: schema, migrations and small helpers. One file (/config/audarr.db), WAL mode, thread-local
connections so the HTTP server, the job workers and the scheduler can all use it at once."""
import json
import os
import sqlite3
import threading
import time

_local = threading.local()
_path = None
_write_lock = threading.RLock()          # SQLite allows one writer; serialise writes to avoid "database is locked"

SCHEMA_VERSION = 23

SCHEMA = [
    # ---- v1
    """
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS root_folders (
        id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, name TEXT,
        default_quality_profile_id INTEGER, default_metadata_profile_id INTEGER);
    CREATE TABLE IF NOT EXISTS quality_profiles (
        id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, items TEXT NOT NULL,   -- JSON list of allowed quality ids (low->high)
        cutoff TEXT NOT NULL, upgrade_allowed INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS metadata_profiles (
        id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
        primary_types TEXT NOT NULL, secondary_types TEXT NOT NULL,               -- JSON lists of allowed types
        release_statuses TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS artists (
        id INTEGER PRIMARY KEY, mbid TEXT UNIQUE NOT NULL, name TEXT NOT NULL, sort_name TEXT,
        disambiguation TEXT, artist_type TEXT, country TEXT, overview TEXT, image_url TEXT,
        path TEXT NOT NULL, root_folder_id INTEGER, quality_profile_id INTEGER, metadata_profile_id INTEGER,
        monitored INTEGER NOT NULL DEFAULT 1, monitor_new TEXT NOT NULL DEFAULT 'all',
        tags TEXT NOT NULL DEFAULT '[]', added REAL, last_refreshed REAL, status TEXT);
    CREATE TABLE IF NOT EXISTS albums (
        id INTEGER PRIMARY KEY, artist_id INTEGER NOT NULL REFERENCES artists(id) ON DELETE CASCADE,
        mbid TEXT NOT NULL, title TEXT NOT NULL, disambiguation TEXT, album_type TEXT, secondary_types TEXT,
        release_date TEXT, monitored INTEGER NOT NULL DEFAULT 1, release_mbid TEXT,
        track_count INTEGER DEFAULT 0, cover_url TEXT, added REAL, last_search REAL,
        UNIQUE(artist_id, mbid));
    CREATE INDEX IF NOT EXISTS ix_albums_artist ON albums(artist_id);
    CREATE TABLE IF NOT EXISTS tracks (
        id INTEGER PRIMARY KEY, album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
        mbid TEXT, medium INTEGER NOT NULL DEFAULT 1, number INTEGER NOT NULL, title TEXT NOT NULL,
        duration INTEGER, track_file_id INTEGER);
    CREATE INDEX IF NOT EXISTS ix_tracks_album ON tracks(album_id);
    CREATE TABLE IF NOT EXISTS track_files (
        id INTEGER PRIMARY KEY, album_id INTEGER REFERENCES albums(id) ON DELETE CASCADE, artist_id INTEGER,
        path TEXT UNIQUE NOT NULL, size INTEGER, quality TEXT, bits INTEGER, bitrate INTEGER,
        tag_title TEXT, tag_track INTEGER, tag_disc INTEGER, added REAL, release_group TEXT);
    CREATE INDEX IF NOT EXISTS ix_files_album ON track_files(album_id);
    CREATE TABLE IF NOT EXISTS indexers (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'newznab', enabled INTEGER DEFAULT 1,
        rss INTEGER DEFAULT 1, search INTEGER DEFAULT 1, priority INTEGER DEFAULT 25, settings TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS download_clients (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, enabled INTEGER DEFAULT 1,
        priority INTEGER DEFAULT 1, settings TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS remote_path_mappings (
        id INTEGER PRIMARY KEY, host TEXT NOT NULL, remote_path TEXT NOT NULL, local_path TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS downloads (
        id INTEGER PRIMARY KEY, album_id INTEGER, artist_id INTEGER, client_id INTEGER, download_id TEXT,
        title TEXT, indexer TEXT, quality TEXT, size INTEGER, status TEXT NOT NULL,      -- queued|downloading|completed|importing|imported|failed|blocked|removed
        status_message TEXT, output_path TEXT, added REAL, updated REAL, guid TEXT);
    CREATE INDEX IF NOT EXISTS ix_dl_status ON downloads(status);
    CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY, date REAL NOT NULL, event TEXT NOT NULL, artist_id INTEGER, album_id INTEGER,
        source_title TEXT, quality TEXT, data TEXT);
    CREATE INDEX IF NOT EXISTS ix_hist_date ON history(date);
    CREATE TABLE IF NOT EXISTS blocklist (
        id INTEGER PRIMARY KEY, date REAL NOT NULL, artist_id INTEGER, album_id INTEGER, source_title TEXT NOT NULL,
        guid TEXT, indexer TEXT, reason TEXT);
    CREATE TABLE IF NOT EXISTS commands (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, body TEXT, status TEXT NOT NULL,     -- queued|started|completed|failed
        queued REAL, started REAL, ended REAL, message TEXT, trigger TEXT);
    CREATE INDEX IF NOT EXISTS ix_cmd_status ON commands(status);
    CREATE TABLE IF NOT EXISTS logs (
        id INTEGER PRIMARY KEY, time REAL NOT NULL, level TEXT NOT NULL, logger TEXT, message TEXT);
    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, enabled INTEGER DEFAULT 1,
        on_grab INTEGER DEFAULT 1, on_import INTEGER DEFAULT 1, on_failure INTEGER DEFAULT 1, settings TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS unmapped_folders (
        id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, root_folder_id INTEGER, kind TEXT, artist_id INTEGER,
        files INTEGER, found REAL);
    """,
    # ---- v2: per-album "any release" selection + task bookkeeping
    """
    CREATE TABLE IF NOT EXISTS tasks (name TEXT PRIMARY KEY, interval_min INTEGER NOT NULL, last_run REAL, last_duration REAL);
    """,
    # ---- v3: album overview + rating stub, release choice list cache
    """
    ALTER TABLE albums ADD COLUMN overview TEXT;
    ALTER TABLE albums ADD COLUMN releases TEXT;
    """,
    # ---- v4: the album's own artist credit ("Ryan Bingham & The Dead Horses") for release matching
    """
    ALTER TABLE albums ADD COLUMN artist_credit TEXT;
    """,
    # ---- v5: remote CD ripping
    """
    CREATE TABLE IF NOT EXISTS rip_agents (
        id INTEGER PRIMARY KEY, name TEXT, token TEXT UNIQUE NOT NULL, hostname TEXT, drives TEXT,
        created REAL, last_seen REAL);
    CREATE TABLE IF NOT EXISTS rip_jobs (
        id INTEGER PRIMARY KEY, agent_id INTEGER REFERENCES rip_agents(id) ON DELETE CASCADE, drive TEXT,
        state TEXT NOT NULL, toc TEXT, discid TEXT, candidates TEXT, chosen TEXT, release_mbid TEXT, album_id INTEGER,
        drive_model TEXT, read_offset INTEGER, offset_known INTEGER, tracks TEXT, result TEXT, message TEXT,
        eject INTEGER DEFAULT 0, created REAL, started REAL, updated REAL);
    CREATE INDEX IF NOT EXISTS ix_rip_agent ON rip_jobs(agent_id, state);
    """,
    # ---- v6: ripper version (tell the user when to download a newer one)
    """
    ALTER TABLE rip_agents ADD COLUMN version TEXT;
    """,
    # ---- v7: "keep as is" for albums whose files don't match (Wrong Files > Reconcile)
    """
    ALTER TABLE albums ADD COLUMN accept_files INTEGER DEFAULT 0;
    """,
    # ---- v8: blocklist remembers the release size (the same upload is often listed under several names)
    """
    ALTER TABLE blocklist ADD COLUMN size INTEGER;
    """,
    # ---- v9: pairing codes for ripping stations (one identical ripper for everyone; no per-download files)
    """
    ALTER TABLE rip_agents ADD COLUMN pair_code TEXT;
    ALTER TABLE rip_agents ADD COLUMN pair_expires REAL;
    """,
    # ---- v10: albums kept even when the metadata profile doesn't include them (picked by hand, e.g. in Lidarr)
    """
    ALTER TABLE albums ADD COLUMN pinned INTEGER DEFAULT 0;
    """,
    # ---- v11: an artist's other names (MusicBrainz aliases: "Kanye West" for Ye) + names added by hand
    """
    ALTER TABLE artists ADD COLUMN aliases TEXT DEFAULT '[]';
    ALTER TABLE artists ADD COLUMN extra_names TEXT DEFAULT '[]';
    """,
    # ---- v12: explicit song selections and a browse-only external music library
    """
    ALTER TABLE downloads ADD COLUMN selected_tracks TEXT;
    CREATE TABLE IF NOT EXISTS music_collections (
        id INTEGER PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL,
        title TEXT NOT NULL, tracks TEXT NOT NULL, updated REAL NOT NULL,
        UNIQUE(source, source_id));
    """,
    # ---- v13: optional private buddy connections and durable manual transfers
    """
    CREATE TABLE IF NOT EXISTS buddies (
        id INTEGER PRIMARY KEY, room TEXT UNIQUE NOT NULL, role INTEGER NOT NULL,
        relay_url TEXT NOT NULL, relay_token TEXT NOT NULL, guest_token TEXT,
        invite_secret TEXT NOT NULL, private_key TEXT NOT NULL, peer_public TEXT,
        name TEXT NOT NULL, status TEXT NOT NULL, share_all INTEGER NOT NULL DEFAULT 0,
        artist_ids TEXT NOT NULL DEFAULT '[]', expires REAL, created REAL, last_seen REAL);
    CREATE TABLE IF NOT EXISTS buddy_transfers (
        id INTEGER PRIMARY KEY, buddy_id INTEGER NOT NULL REFERENCES buddies(id),
        remote_album INTEGER NOT NULL, selection TEXT NOT NULL, settings TEXT NOT NULL,
        manifest TEXT, status TEXT NOT NULL, message TEXT, done INTEGER DEFAULT 0,
        total INTEGER DEFAULT 0, artist_id INTEGER, album_id INTEGER, title TEXT,
        created REAL, updated REAL);
    CREATE INDEX IF NOT EXISTS ix_buddy_transfer_status ON buddy_transfers(status);
    """,
    # ---- v14: local buddy nicknames, independent of the peer's instance name
    """
    ALTER TABLE buddies ADD COLUMN nickname TEXT NOT NULL DEFAULT '';
    """,
    # ---- v15: invalidate browser artwork caches when a custom album cover changes
    """
    ALTER TABLE albums ADD COLUMN artwork_version INTEGER NOT NULL DEFAULT 0;
    """,

    # ---- v16: small buddy profile images, included in normal database backups
    """
    CREATE TABLE buddy_avatars (buddy_id INTEGER PRIMARY KEY, digest TEXT NOT NULL, image BLOB NOT NULL);
    """,
    # ---- v17: optional per-album download edition preference (tracklist remains independent)
    """
    ALTER TABLE albums ADD COLUMN edition_policy TEXT;
    """,
    # ---- v18: explicitly enabled, receive-only BuddySync policies
    """
    CREATE TABLE buddy_sync (
        buddy_id INTEGER PRIMARY KEY REFERENCES buddies(id) ON DELETE CASCADE,
        enabled INTEGER NOT NULL DEFAULT 0, scope TEXT NOT NULL DEFAULT 'all',
        artist_ids TEXT NOT NULL DEFAULT '[]', settings TEXT NOT NULL DEFAULT '{}',
        interval_min INTEGER NOT NULL DEFAULT 60, last_run REAL, status TEXT,
        report_id TEXT, updated REAL NOT NULL);
    """,
    # ---- v19: distinguish receive-only sync computers from music-sharing buddies
    """
    ALTER TABLE buddies ADD COLUMN kind TEXT NOT NULL DEFAULT 'buddy';
    """,
    # ---- v20: song recognition history, without recordings or fingerprints
    """
    CREATE TABLE IF NOT EXISTS song_recognition_history (
        id INTEGER PRIMARY KEY,
        artist TEXT NOT NULL, title TEXT NOT NULL, album TEXT NOT NULL,
        artist_key TEXT NOT NULL, title_key TEXT NOT NULL,
        identified_at INTEGER NOT NULL,
        UNIQUE (artist_key, title_key)
    );
    CREATE INDEX IF NOT EXISTS song_recognition_recent
        ON song_recognition_history (identified_at DESC, id DESC);
    """,
    # ---- v21: persist explicit file-to-track choices across restarts and retries
    """
    ALTER TABLE downloads ADD COLUMN file_matches TEXT;
    """,
    # ---- v22: adopt flat album/compilation folders without moving their files
    """
    ALTER TABLE albums ADD COLUMN source_path TEXT;
    """,
    # ---- v23: cover artist file counts, distinct albums and disk usage
    """
    CREATE INDEX IF NOT EXISTS ix_files_artist ON track_files(artist_id, album_id, size);
    """,
]


def init(path):
    global _path
    if _path != path:                                  # (re)opening another database: drop this thread's old connection
        old = getattr(_local, 'c', None)
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
            _local.c = None
    _path = path
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    c = conn()
    c.execute('PRAGMA journal_mode=WAL')
    ver = 0
    try:
        r = c.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        ver = int(r[0]) if r else 0
    except sqlite3.OperationalError:
        ver = 0
    with _write_lock:
        for i in range(ver, SCHEMA_VERSION):
            c.executescript(SCHEMA[i])
            c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema',?)", (str(i + 1),))
            c.commit()


def conn():
    c = getattr(_local, 'c', None)
    if c is None:
        c = sqlite3.connect(_path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA busy_timeout=30000')
        _local.c = c
    return c


def q(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def x(sql, args=()):
    """Execute a write; returns lastrowid."""
    with _write_lock:
        c = conn()
        cur = c.execute(sql, args)
        c.commit()
        return cur.lastrowid


def xmany(sql, rows):
    with _write_lock:
        c = conn()
        c.executemany(sql, rows)
        c.commit()


class tx:
    """with db.tx() as c: ... several writes committed together."""
    def __enter__(self):
        _write_lock.acquire()
        self.c = conn()
        return self.c

    def __exit__(self, et, ev, tb):
        try:
            if et is None:
                self.c.commit()
            else:
                self.c.rollback()
        finally:
            _write_lock.release()
        return False


def insert(table, row):
    keys = list(row)
    return x('INSERT INTO %s (%s) VALUES (%s)' % (table, ','.join(keys), ','.join('?' * len(keys))),
             [row[k] for k in keys])


def update(table, rid, row):
    if not row:
        return
    keys = list(row)
    x('UPDATE %s SET %s WHERE id=?' % (table, ','.join('%s=?' % k for k in keys)), [row[k] for k in keys] + [rid])


def jload(s, default=None):
    try:
        return json.loads(s) if s else default
    except Exception:
        return default


def json_dumps(v):
    return json.dumps(v)


def now():
    return time.time()
