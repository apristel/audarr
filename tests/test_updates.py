"""Update check / install: version order, what each kind of install is offered, the health notice, and that a
download whose checksum doesn't match is never run. GitHub is never contacted (http is replaced)."""
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from audarr import config  # noqa: E402

config.CONFIG_DIR = tempfile.mkdtemp(prefix='audarr-upd-')
config.load()
from audarr import updates  # noqa: E402

REL = {'tag_name': 'v9.9.9', 'name': 'Audarr 9.9.9', 'body': '### New\n- **Thing**', 'html_url': 'https://github.com/apristel/audarr/releases/tag/v9.9.9',
       'published_at': '2030-01-01T00:00:00Z',
       'assets': [{'name': 'AudarrSetup-9.9.9.exe', 'browser_download_url': 'https://github.com/apristel/audarr/releases/download/v9.9.9/AudarrSetup-9.9.9.exe'},
                  {'name': 'SHA256SUMS.txt', 'browser_download_url': 'https://github.com/apristel/audarr/releases/download/v9.9.9/SHA256SUMS.txt'}]}


def wait_install(limit=5):
    t = time.time()
    while time.time() - t < limit and updates._install['state'] in ('downloading', 'verifying', 'starting'):
        time.sleep(0.05)
    # The failure state is visible just before its final disk write. Let the
    # worker finish before the fixture restores CONFIG_DIR or deletes its data.
    for worker in threading.enumerate():
        if getattr(worker, '_target', None) is updates._install_run:
            worker.join(max(0.1, limit - (time.time() - t)))
    return updates._install['state']


class Updates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='audarr-update-test-')
        self.addCleanup(self.temp.cleanup)
        directory = mock.patch.object(config, 'CONFIG_DIR', self.temp.name)
        directory.start()
        self.addCleanup(directory.stop)
        try:
            os.remove(updates._file())
        except OSError:
            pass
        updates._install.clear()
        updates._install.update(state='idle', message='', at=0)

    def test_version_order(self):
        v = updates.vtuple
        self.assertTrue(v('0.9.10') > v('0.9.9') > v('v0.9.6') > v('0.9.5.1') > v('0.9.5'))
        self.assertTrue(v('1.0.0') > v('1.0.0-beta'))
        self.assertEqual(v('0.9.6'), v('v0.9.6'))

    def test_check_and_status(self):
        with mock.patch.object(updates, 'http', return_value=REL):
            s = updates.check(force=True)
        self.assertTrue(s['available'])
        self.assertEqual(s['latest'], '9.9.9')
        self.assertIn('Thing', s['notes'])
        n = updates.health_notice()
        self.assertEqual(n['type'], 'notice')                    # never makes Audarr "unhealthy"
        with mock.patch.object(updates, 'http', side_effect=AssertionError('should use the cache')):
            updates.check()                                      # within 6 h: no second request

    def test_no_update(self):
        rel = dict(REL, tag_name='v' + config.VERSION)
        with mock.patch.object(updates, 'http', return_value=rel):
            s = updates.check(force=True)
        self.assertFalse(s['available'])
        self.assertIsNone(updates.health_notice())

    def test_upgrade_refreshes_recent_release_cache_once(self):
        updates._save({'checked': time.time(), 'latest': {'version': '0.9.7', 'notes': 'Old notes'}})
        self.assertTrue(updates.status()['cached_release_older'])
        with mock.patch.object(updates, 'http', return_value=dict(REL, tag_name='v' + config.VERSION)) as http:
            result = updates.check()
            http.assert_called_once()
        self.assertFalse(result['cached_release_older'])
        self.assertEqual(result['notes'], REL['body'])

    def test_failed_upgrade_refresh_backs_off_and_marks_old_notes(self):
        updates._save({'checked': time.time(), 'latest': {'version': '0.9.7', 'notes': 'Old notes'}})
        with mock.patch.object(updates, 'http', side_effect=OSError('offline')) as http:
            updates.check()
            result = updates.check()
            http.assert_called_once()
        self.assertTrue(result['cached_release_older'])
        self.assertEqual(result['current'], config.VERSION)

    def test_github_down(self):
        with mock.patch.object(updates, 'http', side_effect=OSError('offline')):
            s = updates.check(force=True)
        self.assertIn('offline', s['error'])
        self.assertFalse(s['available'])

    def test_offers_per_kind(self):
        with mock.patch.object(updates, 'http', return_value=REL):
            updates.check(force=True)
        with mock.patch.object(updates, 'kind', return_value='docker'):
            s = updates.status()
            self.assertFalse(s['can_install'])
            self.assertTrue(any('docker pull ghcr.io/apristel/audarr:latest' in x for x in s['steps']))
            with self.assertRaises(ValueError):
                updates.install()                                # never on Docker / source
        with mock.patch.object(updates, 'kind', return_value='windows-service'):
            self.assertTrue(updates.status()['can_install'])

    def test_bad_checksum_never_runs(self):
        with mock.patch.object(updates, 'http', return_value=REL):
            updates.check(force=True)
        good = b'MZ fake installer'
        sums = ('%s  AudarrSetup-9.9.9.exe\n' % ('0' * 64)).encode()   # does not match
        def fake(url, **kw):
            return (sums if url.endswith('SHA256SUMS.txt') else good, 'application/octet-stream')
        with mock.patch.object(updates, 'kind', return_value='windows-service'), mock.patch.object(updates, 'http', side_effect=fake), \
                mock.patch.object(updates, '_launch') as launch:
            updates.install()
            self.assertEqual(wait_install(), 'error')
            launch.assert_not_called()
        self.assertIn('checksum', updates._install['message'])

    def test_good_download_is_launched(self):
        with mock.patch.object(updates, 'http', return_value=REL):
            updates.check(force=True)
        good = b'MZ fake installer'
        sums = ('%s  AudarrSetup-9.9.9.exe\n' % hashlib.sha256(good).hexdigest()).encode()
        def fake(url, **kw):
            return (sums if url.endswith('SHA256SUMS.txt') else good, 'application/octet-stream')
        with mock.patch.object(updates, 'kind', return_value='windows-service'), mock.patch.object(updates, 'http', side_effect=fake), \
                mock.patch.object(updates, '_launch') as launch, mock.patch.object(updates.time, 'sleep'):
            updates.install()
            wait_install()
            launch.assert_called_once()
            exe = launch.call_args[0][0]
        self.assertTrue(exe.endswith('AudarrSetup-9.9.9.exe') and open(exe, 'rb').read() == good)  # noqa

    def attempt(self, **extra):
        updates._install.update(state='starting', at=time.time(), version='9.9.9',
                                receipt=config.path('receipt.json'), **extra)
        updates._persist_install()

    def receipt(self, **values):
        with open(config.path('receipt.json'), 'w', encoding='utf-8') as stream:
            json.dump(values, stream)

    def test_failed_handoff_times_out_and_can_be_retried(self):
        self.attempt()
        with mock.patch.object(updates.time, 'time', return_value=time.time()+61):
            self.assertEqual(updates.status()['install']['state'], 'error')
        self.assertIn('did not start', updates.status()['install']['message'])
        self.assertFalse(updates.busy())

    def test_supervisor_error_is_visible_after_app_restart(self):
        self.attempt()
        self.receipt(state='error', message='Windows installer exited with code 7')
        updates._install.clear()
        self.assertEqual(updates.status()['install']['state'], 'error')
        self.assertIn('code 7', updates.status()['install']['message'])

    def test_dead_helper_does_not_leave_installing_forever(self):
        self.attempt()
        self.receipt(state='installing', pid=12, installer_pid=13)
        with mock.patch.object(config, 'WINDOWS', True), mock.patch.object(updates, '_process_running', return_value=False):
            self.assertEqual(updates.status()['install']['state'], 'error')
        self.assertFalse(updates.busy())

    def test_live_installer_is_not_unlocked_when_helper_dies(self):
        self.attempt()
        self.receipt(state='installing', pid=12, installer_pid=13)
        with mock.patch.object(config, 'WINDOWS', True), mock.patch.object(updates, '_process_running', side_effect=lambda pid: pid==13):
            self.assertTrue(updates.busy())
            with mock.patch.object(updates, 'kind', return_value='windows-service'):
                with self.assertRaisesRegex(ValueError, 'already'):
                    with mock.patch.object(updates, '_load', return_value={'latest':{'version':'9.9.9','assets':{'AudarrSetup-9.9.9.exe':'url'}}}):
                        updates.install()

    def test_new_version_clears_saved_install_state(self):
        self.attempt()
        with mock.patch.object(config, 'VERSION', '9.9.9'):
            self.assertEqual(updates.status()['install']['state'], 'complete')
            self.assertFalse(updates.busy())

    def test_interrupted_download_is_retryable_after_restart(self):
        self.attempt()
        updates._install.update(state='downloading', owner_pid=-1)
        updates._persist_install()
        self.assertEqual(updates.status()['install']['state'], 'error')
        self.assertFalse(updates.busy())

    def test_service_launch_is_independent_and_reports_windows_errors(self):
        self.attempt()
        with mock.patch.object(config, 'WINDOWS_SERVICE', True), mock.patch.object(updates.subprocess, 'run') as run:
            updates._launch(config.path("installer's copy.exe"))
        command = run.call_args.args[0]
        self.assertIn('Invoke-CimMethod', command[-1])
        self.assertIn('ReturnValue', command[-1])
        self.assertNotIn('cmd.exe', command)
        self.assertTrue(run.call_args.kwargs['check'])
        self.assertEqual(run.call_args.kwargs['timeout'], 30)
        script=updates._supervisor_script("C:/installer's copy.exe",'C:/receipt.json')
        self.assertIn("'C:/installer''s copy.exe'",script)
        self.assertIn('$p.WaitForExit()',script)
        self.assertIn('$p.ExitCode',script)

    def test_cancelled_elevation_becomes_error(self):
        self.attempt()
        with mock.patch.object(config, 'WINDOWS_SERVICE', False), mock.patch.object(os, 'startfile', create=True, side_effect=OSError('User cancelled')):
            with self.assertRaisesRegex(OSError, 'cancelled'):
                updates._launch('installer.exe')

    def test_foreign_download_url_refused(self):
        rel = dict(REL, assets=[{'name': 'AudarrSetup-9.9.9.exe', 'browser_download_url': 'https://evil.example/AudarrSetup-9.9.9.exe'},
                                {'name': 'SHA256SUMS.txt', 'browser_download_url': 'https://evil.example/SHA256SUMS.txt'}])
        with mock.patch.object(updates, 'http', return_value=rel):
            updates.check(force=True)
        with mock.patch.object(updates, 'kind', return_value='windows-service'), mock.patch.object(updates, '_launch') as launch, \
                mock.patch.object(updates, 'http', side_effect=AssertionError('must not download')):
            updates.install()
            self.assertEqual(wait_install(), 'error')
            launch.assert_not_called()
        self.assertIn('not from', updates._install['message'])


if __name__ == '__main__':
    unittest.main()
