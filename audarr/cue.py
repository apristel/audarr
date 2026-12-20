"""Split FLAC album images into temporary lossless tracks for normal album import."""
import re
import shutil
import subprocess
from pathlib import Path

from mutagen.flac import FLAC


def tracks(sheet, image):
    images = [Path(p) for p in image] if isinstance(image, (list, tuple)) else [Path(image)]
    available = {p.name.casefold():p for p in images}
    if len(available) != len(images) or any(p.is_symlink() or p.parent != sheet.parent
            or p.suffix.lower() != '.flac' or not p.is_file() for p in images):
        raise ValueError('Use distinct FLAC files in the same folder as the CUE.')
    if sheet.is_symlink() or sheet.stat().st_size > 1024 * 1024:
        raise ValueError('Invalid or oversized cue sheet or linked source')
    raw = sheet.read_bytes()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp1252', errors='replace')
    rows, album, files = [], {}, []
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        key, value = parts[0].upper(), parts[1].strip()
        if key == 'FILE':
            name = value.rsplit(None, 1)[0].strip('"').casefold()
            if name not in available or name in files:
                raise ValueError('Missing or repeated FLAC in CUE: ' + name[:180])
            if files and (not rows or rows[-1]['image'] != available[files[-1]]):
                raise ValueError('Each FILE needs at least one audio track')
            files.append(name)
        elif key == 'TRACK':
            if not re.fullmatch(r'\d{1,2}\s+AUDIO', value, re.I) or int(value.split()[0]) != len(rows)+1:
                raise ValueError('Expected consecutive audio tracks')
            if not files:
                raise ValueError('Expected FILE before TRACK')
            rows.append({'image': available[files[-1]]})
        elif key in ('TITLE', 'PERFORMER'):
            (rows[-1] if rows else album)[key] = value.strip('"')[:512]
        elif key == 'INDEX' and value.split()[0] == '01':
            match = re.fullmatch(r'01\s+(\d{1,4}):([0-5]\d):(\d\d)', value)
            if not rows or rows[-1]['image'] != available[files[-1]] or not match or 'start' in rows[-1] or int(match[3]) >= 75:
                raise ValueError('Invalid INDEX 01')
            rows[-1]['start'] = (int(match[1])*60 + int(match[2]))*75 + int(match[3])
    if not files or len(files) != len(images) or not rows or rows[-1]['image'] != available[files[-1]]:
        raise ValueError('The CUE must cover every FLAC in the folder.')
    if len(rows) < 2 or any('start' not in r for r in rows):
        raise ValueError('This CUE is missing track start times. Use a complete CUE with at least two tracks.')
    if any(a['image'] == b['image'] and a['start'] >= b['start'] for a, b in zip(rows, rows[1:])):
        raise ValueError('Cue times must increase')
    return album, rows


def split(sheet, image, tmp):
    album, rows = tracks(Path(sheet), image)
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise ValueError('Install FFmpeg to import FLAC + CUE albums')
    files = []
    audio = None
    for i, row in enumerate(rows):
        image = row['image']
        if i == 0 or rows[i-1]['image'] != image:
            audio = FLAC(image).info
        start = round(row['start'] * audio.sample_rate / 75)
        end = audio.total_samples
        if i+1 < len(rows) and rows[i+1]['image'] == image:
            end = round(rows[i+1]['start'] * audio.sample_rate / 75)
        if not start < end <= audio.total_samples:
            raise ValueError('Cue times outside ' + image.name)
        dest = Path(tmp) / ('%02d.flac' % (i+1))
        samples = end - start
        args = [ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-n', '-f', 'flac',
                '-ss', '%.9f' % (start/audio.sample_rate), '-i', str(image.absolute()),
                '-map', '0:a:0', '-map_metadata', '-1', '-af', 'atrim=end_sample=%d' % samples,
                '-c:a', 'flac', '-metadata', 'track=%d' % (i+1),
                '-metadata', 'album='+album.get('TITLE', ''), '-metadata', 'title='+row.get('TITLE', ''),
                '-metadata', 'artist='+row.get('PERFORMER', album.get('PERFORMER', '')), str(dest)]
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=600)
        if FLAC(dest).info.total_samples != samples:
            raise ValueError('Incomplete split at track %d' % (i+1))
        files.append(str(dest))
    return files
