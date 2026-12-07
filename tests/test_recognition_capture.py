import json
import subprocess
import unittest
import wave
from unittest.mock import patch

from audarr import recognition


class RecognitionCapture(unittest.TestCase):
    def test_retries_earlier_window_when_later_window_has_no_match(self):
        second = recognition.PCM_BYTES_PER_SECOND
        pcm = b'\x01\x00' * (second // 2 * 3) + b'\x02\x00' * (second // 2 * 12)
        frames = []

        def run(args, **kwargs):
            if args[0] == 'ffmpeg':
                return subprocess.CompletedProcess(args, 0, pcm)
            with wave.open(args[-1], 'rb') as clip:
                frames.append(clip.readframes(clip.getnframes()))
            response = {'matches': []} if len(frames) == 1 else {'track': {'title': 'Song', 'subtitle': 'Artist'}}
            return subprocess.CompletedProcess(args, 0, json.dumps(response).encode())

        with patch.object(recognition.subprocess, 'run', side_effect=run):
            match = recognition.identify(b'clip', 'matroska', 'ffmpeg', 'songrec')
        self.assertEqual(match, {'title': 'Song', 'artist': 'Artist', 'album': ''})
        self.assertEqual(frames, [pcm[3 * second:], pcm[:12 * second]])

    def test_short_recording_does_not_repeat_the_same_fingerprint(self):
        steps = [subprocess.CompletedProcess([], 0, b'\x00' * recognition.PCM_BYTES_PER_SECOND),
                 subprocess.CompletedProcess([], 0, b'{"matches":[]}')]
        with patch.object(recognition.subprocess, 'run', side_effect=steps) as run:
            self.assertIsNone(recognition.identify(b'clip', 'matroska', 'ffmpeg', 'songrec'))
        self.assertEqual(run.call_count, 2)
