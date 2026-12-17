"""One short overlapping LED burst after each launcher screen is presented."""
import math

# Panel position, not output-bit order: top row, then the lower controls.
STARTUP_LEDS=('WIN','FIL','MIX','ENV','MOD','EFX','PEQ','MAC',
              'OP_PUSH','SHIFT','REC','PLAY','PRESET','SETTINGS')


class StartupLEDs:
    seconds_per_led=.15
    spacing=seconds_per_led/2
    duration=(len(STARTUP_LEDS)-1)*spacing+seconds_per_led

    def __init__(self,reader,panel,now):
        self.reader=reader;self.panel=panel;self.started=now
        self.cleared_at=None;self.next_frame=now;self.done=False

    def tick(self,now):
        if self.done:return
        if self.cleared_at is not None:
            # Two completed samples cover a transfer already in flight at clear.
            if self.panel.samples>=self.cleared_at+2:self.done=True
            return
        if now<self.next_frame:return
        self.next_frame=now+1/240
        elapsed=max(0.,now-self.started)
        if elapsed>=self.duration:
            self.reader.clear_leds();self.cleared_at=self.panel.samples
            return
        levels={}
        for index,name in enumerate(STARTUP_LEDS):
            phase=(elapsed-index*self.spacing)/self.seconds_per_led
            if 0<phase<1:levels[name]=math.sin(math.pi*phase)**2
        self.reader.set_led_levels(levels)

    def close(self,flush=False):
        """Flush only after the panel sampling thread is stopped."""
        if self.done:return
        self.reader.clear_leds()
        if flush:self.reader.read()
        self.done=True
