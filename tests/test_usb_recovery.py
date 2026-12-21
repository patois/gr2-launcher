import os
from pathlib import Path
import unittest
from unittest.mock import patch

from gr2launcher.usb_recovery import USBRecovery


class RecoveryTests(unittest.TestCase):
    def test_opt_in_required(self):
        with patch.dict(os.environ, {}, clear=True), patch('subprocess.Popen') as spawn:
            recovery = USBRecovery(Path('.'))
            recovery.tick(10)
            recovery.close()
            spawn.assert_not_called()

    def test_bounded_retry_and_reset_after_healthy_run(self):
        with patch.dict(os.environ, GR2_USB_RECOVERY='1'), patch('subprocess.Popen') as spawn:
            recovery = USBRecovery(Path('.'))
            self.assertNotIn('GR2_USB_RECOVERY', os.environ)
            spawn.side_effect = OSError('unavailable')
            now = 0
            for count, delay in enumerate((1, 2, 4, 8, 16, 30, 30), 1):
                recovery.tick(now)
                recovery.tick(now + delay - .1)
                self.assertEqual(spawn.call_count, count)
                now += delay
            spawn.side_effect = None
            recovery.tick(now)
            worker = spawn.return_value
            worker.poll.return_value = None
            recovery.tick(now + 11)
            self.assertEqual(recovery.retry, 1)
            recovery.close()
            worker.terminate.assert_called_once()
            worker.wait.assert_called_once()
