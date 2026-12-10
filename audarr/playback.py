"""Authenticated, bounded-memory streaming of linked library audio."""
import os
import re
import stat

from . import db
from .util import inside

MIME = {'.flac':'audio/flac', '.mp3':'audio/mpeg', '.m4a':'audio/mp4', '.aac':'audio/aac',
        '.ogg':'audio/ogg', '.opus':'audio/ogg', '.wav':'audio/wav', '.alac':'audio/mp4',
        '.aiff':'audio/aiff', '.wma':'audio/x-ms-wma', '.ape':'audio/x-ape', '.wv':'audio/wavpack'}


def track_file(tid):
    row = db.q1('''SELECT t.id,t.title,t.medium,t.number,t.duration,al.id album_id,al.title album,
                  ar.name artist,f.path,ar.path artist_path,rf.path root_path,al.source_path
                  FROM tracks t JOIN albums al ON al.id=t.album_id
                  JOIN artists ar ON ar.id=al.artist_id JOIN root_folders rf ON rf.id=ar.root_folder_id
                  JOIN track_files f ON f.id=t.track_file_id AND f.album_id=al.id AND f.artist_id=ar.id
                  WHERE t.id=?''', (tid,))
    if not row:
        raise FileNotFoundError('This song has no library file')
    path = os.path.realpath(row['path']); mime = MIME.get(os.path.splitext(path)[1].lower())
    normal = inside(path, os.path.realpath(row['root_path'])) and inside(path, os.path.realpath(row['artist_path']))
    from .library import _managed_album_source
    adopted = bool(row.get('source_path') and _managed_album_source(row['source_path'])
                   and inside(path, os.path.realpath(row['source_path'])))
    if not mime or not (normal or adopted) or not os.path.isfile(path):
        raise FileNotFoundError('This song is no longer available in its music folder')
    return row, path, mime


def album_queue(alid):
    album = db.q1('SELECT al.id,al.title,ar.name artist FROM albums al JOIN artists ar ON ar.id=al.artist_id WHERE al.id=?', (alid,))
    if not album:
        raise FileNotFoundError('Album not found')
    tracks = []
    for track in db.q('SELECT id FROM tracks WHERE album_id=? AND track_file_id IS NOT NULL ORDER BY medium,number,id', (alid,)):
        try:
            row, _, mime = track_file(track['id'])
        except (OSError, ValueError):
            continue
        tracks.append({**{k:row[k] for k in ('id','title','medium','number','duration')}, 'mime':mime})
    return {**album, 'tracks':tracks}


def byte_range(value, size):
    """Single byte ranges; ignore unsupported units/multipart, reject invalid bounds."""
    if not value or not value.startswith('bytes=') or ',' in value:
        return 0, size-1, False
    if len(value) > 100:
        raise ValueError('Invalid range')
    match = re.fullmatch(r'bytes=(\d*)-(\d*)', value)
    if not match or not any(match.groups()) or not size:
        raise ValueError('Invalid range')
    first, last = match.groups()
    if not first:
        suffix = int(last)
        if suffix <= 0:raise ValueError('Invalid range')
        return max(0,size-suffix),size-1,True
    start = int(first); end = min(int(last),size-1) if last else size-1
    if start >= size or end < start:
        raise ValueError('Invalid range')
    return start,end,True


def stream(h, tid):
    if h.headers.get('Sec-Fetch-Site') == 'cross-site':
        return h._send(403, {'error':'Open this song from Audarr'})
    try:
        _, path, mime = track_file(tid)
        source = open(path, 'rb')
    except (OSError, ValueError):
        return h._send(404, {'error':'This song is no longer available in its music folder'})
    with source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):return h._send(404, {'error':'Song file unavailable'})
        size = info.st_size
        etag = '"%x-%x-%x"' % (tid,size,info.st_mtime_ns)
        value = h.headers.get('Range') if h.command == 'GET' else None
        if h.headers.get('If-Range') and h.headers['If-Range'] != etag:value = None
        try:
            start,end,partial = byte_range(value,size)
        except ValueError:
            return h._send(416, b'', mime, {'Content-Range':'bytes */%d' % size,'Cache-Control':'private, no-store'})
        count = max(0,end-start+1)
        h.send_response(206 if partial else 200)
        for key,value in {'Content-Type':mime,'Content-Length':str(count),'Accept-Ranges':'bytes',
                          'ETag':etag,'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff',
                          'Cross-Origin-Resource-Policy':'same-origin'}.items():h.send_header(key,value)
        if partial:h.send_header('Content-Range','bytes %d-%d/%d' % (start,end,size))
        h.end_headers()
        if h.command == 'HEAD':return
        source.seek(start)
        while count:
            block = source.read(min(count,256*1024))
            if not block:break
            h.wfile.write(block);count -= len(block)
