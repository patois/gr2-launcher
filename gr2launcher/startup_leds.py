"""Nonblocking startup sweep using the existing panel PWM configuration."""
import math

from .brightness import Brightness

# Panel position, not output-bit order: top row, then the lower controls.
STARTUP_LEDS=('WIN','FIL','MIX','ENV','MOD','EFX','PEQ','MAC',
              'OP_PUSH','SHIFT','REC','PLAY','PRESET','SETTINGS')


class StartupLEDs:
    seconds_per_led=.08
    duration=len(STARTUP_LEDS)*seconds_per_led

    def __init__(self,reader,panel,now,lights=None):
        self.reader=reader;self.panel=panel;self.started=now
        self.path=None;self.saved=None;self.index=None;self.cleared_at=None;self.ready_after=0
        self.next_frame=now;self.done=False
        try:
            path,maximum=(lights or Brightness()).target('led_brightness')
            saved=int(path.read_text())
            if not 0<=saved<=maximum:raise ValueError('Invalid LED brightness')
            self.path=path;self.saved=saved
            path.write_text('0')
        except (OSError,ValueError):
            self.close()

    def tick(self,now):
        if self.done:return
        if self.cleared_at is not None:
            # Two completed samples guarantee the clear word was transmitted,
            # even if a transfer was already in flight when clear was requested.
            if self.panel.samples>=self.cleared_at+2:self.close()
            return
        if now<self.next_frame:return
        self.next_frame=now+1/240
        elapsed=max(0.,now-self.started)
        try:
            if elapsed>=self.duration:
                self.path.write_text('0');self.reader.clear_leds()
                self.cleared_at=self.panel.samples
                return
            index=min(len(STARTUP_LEDS)-1,int(elapsed/self.seconds_per_led))
            if index!=self.index:
                self.path.write_text('0')
                self.reader.set_leds({name:i==index for i,name in enumerate(STARTUP_LEDS)})
                self.index=index
                self.ready_after=self.panel.samples+2
                return
            if self.panel.samples<self.ready_after:return
            phase=elapsed/self.seconds_per_led-index
            level=math.sin(math.pi*phase)**2
            self.path.write_text(str(round(self.saved*level)))
        except (OSError,ValueError):
            self.reader.clear_leds();self.cleared_at=self.panel.samples

    def close(self,flush=False):
        """Cancel/restore; flush only after the panel sampling thread is stopped."""
        if self.done:return
        self.reader.clear_leds()
        try:
            if flush:self.reader.read()
        finally:
            if self.path is not None:self.path.write_text(str(self.saved))
            self.done=True
