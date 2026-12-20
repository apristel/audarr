"""Split a single FLAC image into temporary lossless tracks for normal album import."""
import re
import shutil
import subprocess
from pathlib import Path

from mutagen.flac import FLAC


def tracks(sheet, image):
    if sheet.is_symlink() or image.is_symlink() or sheet.stat().st_size > 1024 * 1024:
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
            files.append(value.rsplit(None, 1)[0].strip('"'))
        elif key == 'TRACK':
            if not re.fullmatch(r'\d{1,2}\s+AUDIO', value, re.I) or int(value.split()[0]) != len(rows)+1:
                raise ValueError('Expected consecutive audio tracks')
            rows.append({})
        elif key in ('TITLE', 'PERFORMER'):
            (rows[-1] if rows else album)[key] = value.strip('"')[:512]
        elif key == 'INDEX' and value.split()[0] == '01':
            match = re.fullmatch(r'01\s+(\d{1,4}):([0-5]\d):(\d\d)', value)
            if not rows or not match or 'start' in rows[-1] or int(match[3]) >= 75:
                raise ValueError('Invalid INDEX 01')
            rows[-1]['start'] = (int(match[1])*60 + int(match[2]))*75 + int(match[3])
    if len(files) != 1 or files[0].casefold() != image.name.casefold():
        raise ValueError('The CUE names a different file. Use the matching CUE and FLAC from the same album download.')
    if len(rows) < 2 or any('start' not in r for r in rows):
        raise ValueError('This CUE is missing track start times. Use a complete CUE with at least two tracks.')
    if any(a['start'] >= b['start'] for a, b in zip(rows, rows[1:])):
        raise ValueError('Cue times must increase')
    return album, rows


def split(sheet, image, tmp):
    image = Path(image)
    album, rows = tracks(Path(sheet), image)
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise ValueError('Install FFmpeg to import FLAC + CUE albums')
    audio = FLAC(image).info
    starts = [round(row['start'] * audio.sample_rate / 75) for row in rows] + [audio.total_samples]
    if starts[-2] >= starts[-1]:
        raise ValueError('Cue sheet extends past the end of the FLAC')
    files = []
    for i, row in enumerate(rows):
        dest = Path(tmp) / ('%02d.flac' % (i+1))
        samples = starts[i+1] - starts[i]
        args = [ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-n', '-f', 'flac',
                '-ss', '%.9f' % (starts[i]/audio.sample_rate), '-i', str(image.absolute()),
                '-map', '0:a:0', '-map_metadata', '-1', '-af', 'atrim=end_sample=%d' % samples,
                '-c:a', 'flac', '-metadata', 'track=%d' % (i+1),
                '-metadata', 'album='+album.get('TITLE', ''), '-metadata', 'title='+row.get('TITLE', ''),
                '-metadata', 'artist='+row.get('PERFORMER', album.get('PERFORMER', '')), str(dest)]
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=600)
        if FLAC(dest).info.total_samples != samples:
            raise ValueError('Incomplete split at track %d' % (i+1))
        files.append(str(dest))
    return files
