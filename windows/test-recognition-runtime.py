"""Offline check of the bundled Windows executables; no microphone or provider requests."""
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave

tools = Path(sys.argv[1]).resolve()
flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
for name, arguments in [('ffmpeg.exe', ['-version']), ('songrec.exe', ['audio-file-to-recognized-song', '--help'])]:
    process = subprocess.run([str(tools / name), *arguments], capture_output=True, timeout=30, creationflags=flags)
    assert process.returncode == 0 and process.stdout, name + ' did not run'
with tempfile.TemporaryDirectory(prefix='audarr-windows-recognition-') as folder:
    sample = Path(folder) / 'synthetic.wav'
    with wave.open(str(sample), 'wb') as output:
        output.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        output.writeframes(b''.join(struct.pack('<h', int(8000 * math.sin(2 * math.pi * 440 * index / 16000))) for index in range(48000)))
    decoded = subprocess.run([str(tools / 'ffmpeg.exe'), '-nostdin', '-v', 'error', '-i', str(sample), '-ac', '1', '-ar', '16000', '-f', 's16le', 'pipe:1'],
                             capture_output=True, timeout=20, creationflags=flags)
    assert decoded.returncode == 0 and len(decoded.stdout) == 96000, 'Bundled audio decoding failed'
    fingerprint = subprocess.run([str(tools / 'songrec.exe'), 'audio-file-to-fingerprint', str(sample)],
                                 capture_output=True, timeout=30, creationflags=flags)
    assert fingerprint.returncode == 0 and len(fingerprint.stdout.strip()) > 20, 'Bundled offline fingerprinting failed'
print('Bundled FFmpeg decoding and SongRec offline fingerprint generation passed')
