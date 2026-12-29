"""Import a finished download into the library: unpack, sanity-check, match files to the album's tracks, rename,
move/copy/hardlink, set permissions, replace lower-quality files (to the recycle bin), record history."""
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import zipfile

from . import config, db, library, naming, quality, tags
from .util import inside, last_part, log, rename_case_safe, retry_io, same_path, title_match

L = log('import')
ARCHIVES = ('.zip', '.rar', '.7z', '.tar', '.tgz', '.tar.gz')
EXECUTABLE = ('.exe', '.scr', '.msi', '.bat', '.cmd', '.com', '.vbs', '.js', '.jar', '.lnk', '.ps1', '.apk')


class ImportBlocked(Exception):
    pass


def map_remote_path(host, path):
    """Download client reports its own path; translate with Settings > Download Clients > Remote Path Mappings."""
    if not path:
        return path
    for m in db.q('SELECT * FROM remote_path_mappings ORDER BY LENGTH(remote_path) DESC'):
        if m['host'] in (host, '*', '') and path.startswith(m['remote_path'].rstrip('/')):
            return m['local_path'].rstrip('/') + path[len(m['remote_path'].rstrip('/')):]
    return path


def unpack(folder):
    """Extract archives NZBGet/SAB left untouched (some posters zip the whole album)."""
    did = 0
    for root, _d, files in os.walk(folder):
        for fn in files:
            p = os.path.join(root, fn)
            low = fn.lower()
            if '.part' in low and not low.endswith('.part1.rar') and not low.endswith('.part01.rar') and low.endswith('.rar'):
                continue
            try:
                if low.endswith('.zip'):
                    with zipfile.ZipFile(p) as z:
                        for m in z.infolist():
                            target = os.path.realpath(os.path.join(root, m.filename))
                            if not target.startswith(os.path.realpath(root) + os.sep):
                                raise ImportBlocked('archive tries to write outside the download folder')
                        z.extractall(root)
                    did += 1
                elif low.endswith(('.tar', '.tgz', '.tar.gz')):
                    with tarfile.open(p) as t:
                        t.extractall(root, filter='data')
                    did += 1
                elif low.endswith('.rar') and shutil.which('unrar'):
                    subprocess.run(['unrar', 'x', '-o+', '-inul', p, root + os.sep], timeout=600, check=False)
                    did += 1
                elif low.endswith(('.rar', '.7z')) and (shutil.which('7z') or shutil.which('7za')):
                    subprocess.run([shutil.which('7z') or shutil.which('7za'), 'x', '-y', '-bd', '-o' + root, p],
                                   timeout=600, check=False, stdout=subprocess.DEVNULL)
                    did += 1
            except ImportBlocked:
                raise
            except Exception as e:
                L.warning('could not extract %s: %s', p, e)
    return did


def scan_download(folder):
    exts = tuple(config.get('media')['allowed_extensions'])
    audio, extras, bad = [], [], []
    extra_exts = tuple(config.get('media')['extra_files'])
    if os.path.isfile(folder):
        return ([folder] if folder.lower().endswith(exts) else []), [], []
    for root, _d, files in os.walk(folder):
        for fn in files:
            low = fn.lower()
            p = os.path.join(root, fn)
            if low.endswith(EXECUTABLE):
                bad.append(p)
            elif low.endswith(exts) and not fn.startswith('._') and 'sample' not in low.split('.')[0][-7:]:
                audio.append(p)
            elif low.endswith(extra_exts):
                extras.append(p)
    return sorted(audio), extras, bad


def match_files(album_id, files):
    """[(file, info, track|None)] matching each audio file to a track of the album."""
    tracks = db.q('SELECT * FROM tracks WHERE album_id=? ORDER BY medium, number', (album_id,))
    media = {t['medium'] for t in tracks} or {1}
    by_pos = {(t['medium'], t['number']): t for t in tracks}
    used, out = set(), []
    infos = [(f, tags.read(f)) for f in files]
    # disc numbers from folders when tags lack them
    for f, info in infos:
        if not info.get('disc'):
            info['disc'] = library._disc_from_path(f)
    for f, info in infos:
        t = None
        disc = info.get('disc') or 1
        if len(media) == 1:
            disc = min(media)
        cand = by_pos.get((disc, info.get('track')))
        if cand and cand['id'] not in used and (not info.get('title') or not cand['title']
                                                or title_match(info['title'], cand['title']) >= 0.5):
            t = cand
        if t is None and info.get('title'):
            best, bs = None, 0.0
            for c in tracks:
                if c['id'] in used:
                    continue
                sc = title_match(info['title'], c['title'])
                if sc > bs:
                    best, bs = c, sc
            if best and bs >= 0.6:
                t = best
        if t:
            used.add(t['id'])
        out.append((f, info, t))
    # safety net (see library.link_tracks): numbered files fill their empty slot when the album clearly matches
    if tracks and sum(1 for m in out if m[2]) >= 0.6 * len(tracks):
        for i, (f, info, t) in enumerate(out):
            if t is None:
                disc = min(media) if len(media) == 1 else (info.get('disc') or 1)
                cand = by_pos.get((disc, info.get('track')))
                if cand and cand['id'] not in used:
                    used.add(cand['id']); out[i] = (f, info, cand)
    return out, tracks


def _set_perms(path, is_dir):
    m = config.get('media')
    if not m.get('set_permissions') or config.WINDOWS:     # Windows: NTFS permissions are inherited from the folder
        return
    try:
        os.chmod(path, int(m['chmod_folder' if is_dir else 'chmod_file'], 8))
        if m.get('chown') and ':' in m['chown']:
            u, g = m['chown'].split(':', 1)
            os.chown(path, int(u) if u else -1, int(g) if g else -1)
    except (OSError, ValueError):
        pass


def _makedirs(path):
    parts = []
    p = path
    while p and not os.path.isdir(p):
        parts.append(p)
        p = os.path.dirname(p)
    for d in reversed(parts):
        os.mkdir(d)
        _set_perms(d, True)


def _transfer(src, dst, mode):
    if same_path(src, dst):
        rename_case_safe(src, dst)
        return 'renamed'
    if os.path.exists(dst):
        recycle(dst)
    if mode == 'hardlink':
        try:
            os.link(src, dst)
            return 'hardlinked'
        except OSError:
            mode = 'copy'
    if mode == 'move':
        try:
            retry_io(os.rename, src, dst)
            return 'moved'
        except PermissionError:
            raise
        except OSError:
            pass                                    # cross-device: copy then delete
        retry_io(shutil.copy2, src, dst)
        if os.path.getsize(dst) != os.path.getsize(src):
            raise OSError('copy of %s is incomplete' % src)
        retry_io(os.remove, src)
        return 'moved'
    retry_io(shutil.copy2, src, dst)
    return 'copied'


def recycle(path):
    """Delete via the recycle bin when one is configured (Settings > Media Management)."""
    bin_ = config.get('media').get('recycle_bin')
    if not os.path.exists(path):
        return
    if bin_:
        os.makedirs(bin_, exist_ok=True)
        dst = os.path.join(bin_, last_part(path))
        if os.path.exists(dst):
            dst += '.%d' % int(time.time())
        retry_io(shutil.move, path, dst)
        try:
            os.utime(dst, None)
        except OSError:
            pass
    elif os.path.isdir(path):
        retry_io(shutil.rmtree, path)
    else:
        retry_io(os.remove, path)


def free_space_ok(path, need_bytes):
    m = config.get('media')
    if m.get('skip_free_space_check'):
        return True
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    try:
        free = shutil.disk_usage(p or os.path.abspath(os.sep)).free
    except OSError:
        return True
    return free - need_bytes > m.get('min_free_space_mb', 1000) * 1e6


def selected_track_ids(tracks, selection):
    """Resolve a saved selection by identity, never by a recycled database ID alone."""
    ids = set()
    if not selection:
        raise ImportBlocked('empty song selection')
    for wanted in selection:
        candidates = [t for t in tracks if t['title'] == wanted['title'] and
                      t['medium'] == wanted['medium'] and t['number'] == wanted['number'] and
                      (not wanted.get('mbid') or t['mbid'] == wanted['mbid'])]
        if len(candidates) != 1:
            raise ImportBlocked('the tracklist changed after song selection; choose the songs again')
        ids.add(candidates[0]['id'])
    return ids


def _cue_sheets(audio):
    if not audio or not all(f.lower().endswith('.flac') for f in audio):
        return []
    folders = {os.path.dirname(f) for f in audio}
    if len(folders) != 1:
        return []
    return [e.path for e in os.scandir(folders.pop()) if e.name.lower().endswith('.cue')]


def cue_preview(audio, bad):
    if bad:return None
    from pathlib import Path
    from . import cue
    sheets=[Path(p) for p in _cue_sheets(audio)]
    if not sheets:return None
    if len(sheets)!=1:return {'error':'Choose a folder with the FLAC files and one matching CUE sheet.'}
    sheet=sheets[0]
    try:
        images = [Path(p) for p in audio]
        album,rows=cue.tracks(sheet,images)
    except (OSError,ValueError) as error:
        return {'error':str(error)}
    if not shutil.which('ffmpeg'):return {'error':'Install FFmpeg on the Audarr server to split this album.'}
    return {'image':', '.join(dict.fromkeys(r['image'].name for r in rows)),'sheet':sheet.name,'album':album.get('TITLE',''),
            'titles':[r.get('TITLE') or 'Track %d'%(i+1) for i,r in enumerate(rows)],
            'stamp':[[p.name,p.stat().st_size,str(p.stat().st_mtime_ns)] for p in images+[sheet]]}


def verify_cue(source,stamp):
    audio,_,bad=scan_download(source)
    preview=cue_preview(audio,bad)
    if not stamp or not preview or preview.get('stamp')!=stamp:
        raise ImportBlocked('The album files changed. Open Manual import again to review them.')


def track_review(album_id, source, selection=None):
    """Read-only file/track preview. Only strong suggestions are preselected."""
    if not db.q1('SELECT id FROM albums WHERE id=?', (album_id,)):
        raise ValueError('album not found')
    if not source or not os.path.exists(source):
        raise ValueError('download folder not found or no longer accessible')
    audio, _, bad = scan_download(source)
    if len(audio) > 2000:
        raise ValueError('choose a smaller folder (at most 2,000 audio files)')
    matched, tracks = match_files(album_id, audio)
    allowed = selected_track_ids(tracks, selection) if selection is not None else {t['id'] for t in tracks}
    rows = []
    for f, info, t in matched:
        stat = os.stat(f)
        strong = bool(t and info.get('title') and title_match(info['title'], t['title']) >= 0.85)
        rows.append({'path': f, 'size': stat.st_size, 'mtime_ns': str(stat.st_mtime_ns),
                     'title': info.get('title') or '', 'artist': info.get('artist') or '',
                     'album': info.get('album') or '', 'duration': info.get('duration'),
                     'track_id': t['id'] if strong and t['id'] in allowed else None})
    return {'cue':cue_preview(audio,bad) if os.path.isdir(source) and selection is None else None, 'files': rows, 'tracks': [t for t in tracks if t['id'] in allowed],
            'executables': bad, 'limited_selection': selection is not None}


def validate_file_matches(album_id, source, mappings, selection=None):
    """Validate the whole reviewed batch before any file is moved or replaced."""
    if not isinstance(mappings, list) or not 1 <= len(mappings) <= 500:
        raise ImportBlocked('choose between 1 and 500 files to import')
    audio, _, bad = scan_download(source)
    if bad:
        raise ImportBlocked('release contains executables; no songs were imported')
    paths = {os.path.normcase(os.path.realpath(f)): f for f in audio}
    tracks = db.q('SELECT * FROM tracks WHERE album_id=?', (album_id,))
    allowed = selected_track_ids(tracks, selection) if selection is not None else {t['id'] for t in tracks}
    by_id = {t['id']: t for t in tracks}
    used_files, used_tracks, matched = set(), set(), []
    for row in mappings:
        if not isinstance(row, dict) or not isinstance(row.get('path'), str) or type(row.get('track_id')) is not int:
            raise ImportBlocked('each file needs a valid destination track')
        p = os.path.normcase(os.path.realpath(row['path']))
        f, tid = paths.get(p), row['track_id']
        # A symlink inside the selected directory must not turn into a read outside it.
        if not f or (os.path.isdir(source) and not inside(os.path.realpath(f), os.path.realpath(source))) or tid not in allowed:
            raise ImportBlocked('file or destination track is outside this import selection')
        if p in used_files or tid in used_tracks:
            raise ImportBlocked('each file and destination track can be used only once')
        st = os.stat(f)
        if st.st_size != row.get('size') or str(st.st_mtime_ns) != row.get('mtime_ns'):
            raise ImportBlocked('a source file changed; reopen track matching before importing')
        t = by_id[tid]
        if row.get('track') != {k:t.get(k) for k in ('mbid','medium','number','title')}:
            raise ImportBlocked('the tracklist changed; reopen track matching before importing')
        used_files.add(p); used_tracks.add(tid)
        matched.append((f, tags.read(f), t))
    return matched, tracks


def import_album(album_id, source, release_title='', force=False, mode=None, download_id=None, selected_tracks=None,
                 file_matches=None):
    """Import without racing a library scan over the same files."""
    with library._scan_lock:
        return _import_album(album_id, source, release_title, force, mode, download_id, selected_tracks, file_matches)


def _import_album(album_id, source, release_title='', force=False, mode=None, download_id=None, selected_tracks=None,
                  file_matches=None):
    """Returns a dict summary; raises ImportBlocked with a human reason when it refuses."""
    al = db.q1('SELECT * FROM albums WHERE id=?', (album_id,))
    if not al:
        raise ImportBlocked('album no longer in the library')
    ar = db.q1('SELECT * FROM artists WHERE id=?', (al['artist_id'],))
    if not source or not os.path.exists(source):
        raise ImportBlocked('download folder not found: %s (check Remote Path Mappings / container mounts)' % source)
    if os.path.isdir(source):
        unpack(source)
    audio, extras, bad = scan_download(source)
    if bad:
        raise ImportBlocked('release contains executables (%s) — possible malware, not imported' % os.path.basename(bad[0]))
    if not audio:
        raise ImportBlocked('no audio files in the download')
    if not al['track_count']:
        try:
            library.load_tracks(al)
            al = db.q1('SELECT * FROM albums WHERE id=?', (album_id,))
        except Exception:
            pass
    sheets = _cue_sheets(audio) if os.path.isdir(source) else []
    if sheets and file_matches is None:
        from . import cue
        if len(sheets) != 1 or os.path.dirname(sheets[0]) != os.path.dirname(audio[0]):
            raise ImportBlocked('Expected one cue sheet next to the FLAC files')
        with tempfile.TemporaryDirectory(prefix='audarr-cue-') as tmp:
            try:
                split = cue.split(sheets[0], audio, tmp)
            except Exception as exc:
                raise ImportBlocked('Could not split FLAC + CUE: %s' % exc) from exc
            return _import_tracks(al, ar, split, [e for e in extras if e not in sheets], source,
                                  release_title, force, mode, download_id, selected_tracks, None)
    return _import_tracks(al, ar, audio, extras, source, release_title, force, mode,
                          download_id, selected_tracks, file_matches)


def _import_tracks(al, ar, audio, extras, source, release_title, force, mode, download_id,
                   selected_tracks, file_matches):
    album_id = al['id']
    media, dl = config.get('media'), config.get('download')
    matched, tracks = match_files(album_id, audio)
    selected_ids = None
    if file_matches is not None:
        matched, tracks = validate_file_matches(album_id, source, file_matches, selected_tracks)
        selected_ids = {t['id'] for _, _, t in matched}
    elif selected_tracks is not None:
        selected_ids = selected_track_ids(tracks, selected_tracks)
        # Partial imports require strong title evidence; never rely on positional fallback alone.
        matched = [(f, info, t) for f, info, t in matched if t and t['id'] in selected_ids
                   and info.get('title') and title_match(info['title'], t['title']) >= 0.85]
        if {t['id'] for _, _, t in matched} != selected_ids:
            raise ImportBlocked('not all selected songs could be confidently matched; no songs were imported')
    confirmed = file_matches and all(row.get('confirmed_for') == download_id for row in file_matches)
    if str(download_id).startswith('soulseek:') and not confirmed:
        from .util import norm
        for _, info, target in matched:
            if not target or not norm(info.get('title') or '') or norm(info['title'])!=norm(target['title']):
                raise ImportBlocked('Soulseek title differs. Use Choose tracks to confirm the recording or find another source.')
    hits = [m for m in matched if m[2]]
    expected = len(tracks)
    if not force and selected_ids is None:
        if len(audio) < min(dl['min_tracks_for_album'], expected or 99) and (al['album_type'] or '').lower() != 'single':
            raise ImportBlocked('only %d audio file(s) — looks like a single/track, not the album' % len(audio))
        if expected and len(hits) < max(1, int(expected * dl['min_track_match'] + 0.5)):
            raise ImportBlocked('only %d of %d tracks match the album tracklist — probably a different release'
                                % (len(hits), expected))
    total = sum(os.path.getsize(f) for f in (audio if selected_ids is None else [f for f, _, _ in matched]))
    medium_count = max([t['medium'] for t in tracks] or [1])
    folder = library.album_target_folder(ar, al)
    existing_folder = library.album_folder_on_disk(album_id)
    if existing_folder and os.path.isdir(existing_folder):
        folder = existing_folder                    # keep files together when upgrading/filling in
    if not free_space_ok(folder, total):
        raise ImportBlocked('not enough free space for %s' % folder)
    _makedirs(folder)
    mode = mode or media['import_mode']
    imported, replaced, results = 0, 0, []
    # unmatched files are bonus tracks of a deluxe edition only when there are a few of them; in a box set or
    # discography they are other albums and must not be dumped into this album's folder
    keep_unmatched = force or not expected or len(audio) <= max(expected * 1.6, expected + 6)
    for f, info, t in matched:
        ext = os.path.splitext(f)[1].lower()
        if not t and not keep_unmatched:
            results.append({'file': f, 'result': 'skipped', 'reason': 'not on this album\'s tracklist'})
            continue
        q = quality.from_file(ext, info.get('bits'), info.get('bitrate'), info.get('vbr'), info.get('codec'))
        if t and media['rename_tracks']:
            name = naming.track_filename(media, ar, al, t, q, ext, medium_count, original=f)
        elif media['rename_tracks'] and info.get('track') and info.get('title'):
            # bonus/extra track not on the tracklist: same naming, from its own tags
            pseudo = {'number': info['track'], 'title': info['title'], 'medium': info.get('disc') or 1}
            name = naming.track_filename(media, ar, al, pseudo, q, ext, medium_count, original=f)
        else:
            name = naming.clean_component(os.path.splitext(os.path.basename(f))[0], media['colon_replacement']) + ext
        dst = os.path.join(folder, name)
        if t and t.get('track_file_id'):
            old = db.q1('SELECT * FROM track_files WHERE id=?', (t['track_file_id'],))
            if old:
                if selected_tracks and any(x.get('upgrade_only') for x in selected_tracks):
                    profile = library.quality_profile(ar['quality_profile_id'])
                    if not quality.is_upgrade(profile, old['quality'], q):
                        results.append({'file': f, 'result': 'skipped', 'reason': 'not an allowed quality upgrade'})
                        continue
                if not force and quality.rank(old['quality']) >= quality.rank(q) and os.path.exists(old['path']):
                    results.append({'file': f, 'result': 'skipped', 'reason': 'existing file is as good or better'})
                    continue
                if os.path.exists(old['path']) and old['path'] != dst:
                    recycle(old['path'])
                db.x('UPDATE tracks SET track_file_id=NULL WHERE track_file_id=?', (old['id'],))
                db.x('DELETE FROM track_files WHERE id=?', (old['id'],))
                replaced += 1
        if os.path.abspath(f) == os.path.abspath(dst):
            how = 'in place'
        else:
            how = _transfer(f, dst, mode)
        _set_perms(dst, False)
        row = {'album_id': album_id, 'artist_id': ar['id'], 'path': dst, 'size': os.path.getsize(dst), 'quality': q,
               'bits': info.get('bits'), 'bitrate': info.get('bitrate'), 'tag_title': (t or {}).get('title') or info.get('title'),
               'tag_track': (t or {}).get('number') or info.get('track'), 'tag_disc': (t or {}).get('medium') or info.get('disc'),
               'added': db.now(), 'release_group': release_title[:200]}
        existing = db.q1('SELECT id FROM track_files WHERE path=?', (dst,))
        if existing:
            db.update('track_files', existing['id'], row)
            fid = existing['id']
        else:
            fid = db.insert('track_files', row)
        if t:
            db.x('UPDATE tracks SET track_file_id=? WHERE id=?', (fid, t['id']))
        imported += 1
        results.append({'file': f, 'result': how, 'path': dst, 'track': (t or {}).get('title'), 'quality': q})
    if media.get('import_extra_files') and selected_ids is None:
        for e in extras:
            low = os.path.basename(e).lower()
            if low.endswith(('.jpg', '.png')) and not any(k in low for k in ('cover', 'folder', 'front')):
                continue
            dst = os.path.join(folder, 'cover' + os.path.splitext(low)[1] if low.endswith(('.jpg', '.png'))
                               else os.path.basename(e))
            if not os.path.exists(dst):
                try:
                    shutil.copy2(e, dst); _set_perms(dst, False)
                except OSError:
                    pass
    library.link_tracks(album_id)
    qs = [r['quality'] for r in results if r.get('quality')]
    qmain = max(set(qs), key=qs.count) if qs else None
    db.insert('history', {'date': db.now(), 'event': 'imported', 'artist_id': ar['id'], 'album_id': album_id,
                          'source_title': release_title, 'quality': qmain,
                          'data': db.json_dumps({'files': imported, 'replaced': replaced, 'folder': folder,
                                                 'matched': len(hits), 'expected': expected,
                                                 'download_id': download_id})})
    L.info('Imported %s - %s: %d files (%d replaced) -> %s', ar['name'], al['title'], imported, replaced, folder)
    if mode == 'move' and os.path.isdir(source) and media.get('delete_empty_folders'):
        _cleanup_source(source)
    return {'imported': imported, 'replaced': replaced, 'folder': folder, 'matched': len(hits), 'expected': expected,
            'quality': qmain, 'files': results}


def delete_download_folder(path, title):
    """Delete a finished download's own folder (NZBGet's 'delete from history' leaves the files on disk). Only when the
    folder is clearly that download's: its name matches the release, it is not a top-level folder, and it neither is nor
    contains a library root folder."""
    from .util import norm
    if not path or not os.path.isdir(path):
        return False
    p = os.path.normpath(path)
    name, parent = os.path.basename(p), os.path.dirname(p)
    if not name or parent in ('', '/', os.path.dirname(parent)) or len([x for x in p.replace('\\', '/').split('/') if x]) < 3:
        return False
    cats = {'music', 'audio', 'complete', 'completed', 'downloads', 'intermediate'}
    for r in db.q('SELECT settings FROM download_clients'):
        cats.add(str((db.jload(r['settings'], {}) or {}).get('category') or '').lower())
    if name.lower() in cats:
        return False                                    # a client's category / base folder, never a job folder
    a, b = norm(name), norm(title or '')
    if not a or not b or not (a == b or (len(a) >= 8 and (b.startswith(a) or a.startswith(b)))):
        L.info('Not deleting %s: the folder name does not match the release %r', p, title)
        return False
    for r in db.q('SELECT path FROM root_folders'):
        if inside(r['path'], p) or inside(p, r['path']):
            return False
    try:
        shutil.rmtree(p)
        L.info('Removed finished download folder %s', p)
        return True
    except OSError as e:
        L.warning('Could not remove %s: %s', p, e)
        return False


LEFTOVER_EXTS = ('.nfo', '.sfv', '.txt', '.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.m3u', '.m3u8', '.cue', '.log',
                 '.par2', '.nzb', '.url', '.md5', '.sha1', '.ffp', '.st5', '.accurip', '.db', '.ini', '.pdf', '.htm', '.html')


def _cleanup_source(source):
    """Remove a finished download's folder — but only when what is left is release leftovers (nfo, covers, playlists,
    par2…). A folder that still holds anything else (another app's video, a shared downloads root, a library folder) is
    never deleted, whatever path the download client reported."""
    if any(inside(r['path'], source) for r in db.q('SELECT path FROM root_folders')):
        return
    junk = ('.ds_store', 'thumbs.db', 'desktop.ini')
    total = 0
    for root, _d, files in os.walk(source):
        for f in files:
            lf = f.lower()
            if lf in junk or lf.startswith('._'):
                continue
            if not lf.endswith(LEFTOVER_EXTS):
                L.info('Leaving %s in place: it still contains %s', source, f)
                return
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    if total > 100 * 1024 * 1024:
        L.info('Leaving %s in place: %d MB of leftovers', source, total >> 20)
        return
    try:
        shutil.rmtree(source)
    except OSError:
        pass


def manual_import_candidates(path):
    """For the Manual Import dialog: list audio files under a path with tags + guessed album."""
    audio, _x, bad = scan_download(path)
    out = []
    for f in audio[:500]:
        info = tags.read(f)
        q, _ = library.file_quality(f, info)
        out.append({'path': f, 'size': os.path.getsize(f), 'quality': q, 'quality_title': quality.title(q),
                    'artist': info.get('artist'), 'album': info.get('album'), 'title': info.get('title'),
                    'track': info.get('track'), 'disc': info.get('disc')})
    return {'files': out, 'executables': bad}


def rename_files(items):
    from .time_machine import Operation
    with Operation('Rename library files') as history:return _rename_files(items,history)


def _rename_files(items,history):
    """Apply a rename preview (list of {track_file_id,new})."""
    done = 0
    for it in items:
        f = db.q1('SELECT * FROM track_files WHERE id=?', (it['track_file_id'],))
        if not f or not os.path.exists(f['path']) or (os.path.exists(it['new']) and not same_path(it['new'], f['path'])):
            continue
        _makedirs(os.path.dirname(it['new']))
        with history.change('move',f['path'],it['new'],file_id=f['id'],album_id=f.get('album_id')):
            rename_case_safe(f['path'], it['new'])
            db.x('UPDATE track_files SET path=? WHERE id=?', (it['new'], f['id']))
        old_dir = os.path.dirname(f['path'])
        try:
            if not os.listdir(old_dir):
                os.rmdir(old_dir)
        except OSError:
            pass
        done += 1
    return done



def organize_apply(preview):
    from .time_machine import Operation
    with Operation('Organize '+str(preview.get('artist') or 'library files'),artist_id=preview.get('artist_id')) as history:
        return _organize_apply(preview,history)


def _organize_apply(preview,history):
    """Carry out library.organize_preview(): move/rename files, bring cover art & extras along, remove emptied folders."""
    moved, folders = 0, set()
    for al in preview['albums']:
        _makedirs(al['target'])
        for m in al['files']:
            f = db.q1('SELECT * FROM track_files WHERE id=?', (m['track_file_id'],))
            if not f or f['path'] != m['old'] or not os.path.exists(m['old']):
                continue
            if os.path.exists(m['new']) and not same_path(m['new'], m['old']):
                continue                                   # never overwrite
            _makedirs(os.path.dirname(m['new']))
            with history.change('move',m['old'],m['new'],file_id=f['id'],album_id=al['album_id']):
                try:
                    rename_case_safe(m['old'], m['new'])
                except PermissionError:
                    raise
                except OSError:
                    retry_io(shutil.move, m['old'], m['new'])
                db.x('UPDATE track_files SET path=? WHERE id=?', (m['new'], f['id']))
            folders.add(os.path.dirname(m['old']))
            moved += 1
        # non-audio leftovers (cover.jpg, .cue, .log...) follow the album; then drop emptied folders
        for src in al['sources']:
            folders.add(src)
            _move_leftovers(src, al['target'],history,al['album_id'])
    removed = 0
    for d in sorted(folders, key=len, reverse=True):
        removed += _remove_if_empty(d)
    return {'moved': moved, 'folders_removed': removed}


def _move_leftovers(src, target, history=None, album_id=None):
    exts = tuple(config.get('media')['allowed_extensions'])
    if not os.path.isdir(src):
        return
    for root, _d, files in os.walk(src):
        for fn in files:
            if fn.lower().endswith(exts):
                continue                                   # audio not matched to this album stays put
            p = os.path.join(root, fn)
            dst = os.path.join(target, fn)
            if not os.path.exists(dst):
                try:
                    if history:
                        with history.change('move',p,dst,album_id=album_id):shutil.move(p,dst)
                    else:shutil.move(p, dst)
                except OSError:
                    pass


def _remove_if_empty(d):
    """Remove d (and empty sub-folders) when nothing but junk is left in it."""
    junk = ('.ds_store', 'thumbs.db', 'desktop.ini')
    if not os.path.isdir(d):
        return 0
    for root, dirs, files in os.walk(d, topdown=False):
        for fn in files:
            if fn.lower() in junk or fn.startswith('._'):
                try:
                    os.remove(os.path.join(root, fn))
                except OSError:
                    pass
        try:
            os.rmdir(root)
        except OSError:
            pass
    return 0 if os.path.isdir(d) else 1
