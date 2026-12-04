import unittest
from unittest import mock
from audarr import lifecycle

class Lifecycle(unittest.TestCase):
    def setUp(self):
        lifecycle._restarting=False

    def test_restart_once_after_response_delay(self):
        with mock.patch.object(lifecycle.updates, 'busy', return_value=False), mock.patch.object(lifecycle.threading, 'Thread') as thread:
            self.assertTrue(lifecycle.restart()['restarting'])
            lifecycle.restart()
            thread.assert_called_once_with(target=lifecycle.restore._restart, daemon=True)
            thread.return_value.start.assert_called_once()

    def test_reject_restart_during_update(self):
        with mock.patch.object(lifecycle.updates, 'busy', return_value=True), mock.patch.object(lifecycle.threading, 'Thread') as thread:
            with self.assertRaisesRegex(ValueError,'update is running'):
                lifecycle.restart()
            thread.assert_not_called()
