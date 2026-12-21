"""Supervise the optional launcher-owned USB receive worker."""
import os
import subprocess
import sys


class USBRecovery:
    def __init__(self, root):
        self.script = root / 'usb_audio_fix.py'
        self.enabled = os.environ.pop('GR2_USB_RECOVERY', '') == '1'
        self.worker = None
        self.next_check = 0
        self.retry = 1

    def tick(self, now):
        if not self.enabled or now < self.next_check:
            return
        self.next_check = now + .25
        if self.worker is not None:
            code = self.worker.poll()
            if code is None:
                if now - self.started >= 10:
                    self.retry = 1
                return
            self.worker = None
            self.failed(now, f'exited with status {code}')
            return
        try:
            self.worker = subprocess.Popen(
                [sys.executable, '-I', str(self.script), '--until-pid', str(os.getpid())],
                stdin=subprocess.DEVNULL, close_fds=True)
            self.started = now
        except OSError as error:
            self.failed(now, str(error))

    def failed(self, now, reason):
        print(f'gr2-launcher: USB recovery {reason}, retry in {self.retry}s',
              file=sys.stderr, flush=True)
        self.next_check = now + self.retry
        self.retry = min(30, 2 * self.retry)

    def close(self):
        if self.worker is not None:
            self.worker.terminate()
            try:
                self.worker.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                self.worker.kill()
                self.worker.wait(timeout=.5)
            self.worker = None
