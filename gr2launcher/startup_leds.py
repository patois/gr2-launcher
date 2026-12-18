"""One short overlapping LED burst after each launcher screen is presented."""
import math

# Panel position, not output-bit order: top row, then the lower controls.
STARTUP_LEDS=('WIN','FIL','MIX','ENV','MOD','EFX','PEQ','MAC',
              'OP_PUSH','SHIFT','REC','PLAY','PRESET','SETTINGS')


class StartupLEDs:
    seconds_per_led=.12
    spacing=seconds_per_led/3
    duration=(len(STARTUP_LEDS)-1)*spacing+seconds_per_led

    def __init__(self,reader,panel,now):
        self.reader=reader;self.panel=panel;self.started=now
        self.cleared_at=None;self.done=False
        self.reader.set_led_envelope(self.levels_at)

    def levels_at(self,now):
        elapsed=now-self.started;levels={}
        for index,name in enumerate(STARTUP_LEDS):
            phase=(elapsed-index*self.spacing)/self.seconds_per_led
            if 0<phase<1:levels[name]=math.sin(math.pi*phase)**2
        return levels

    def tick(self,now):
        if self.done:return
        if self.cleared_at is not None:
            # Two completed samples cover a transfer already in flight at clear.
            if self.panel.samples>=self.cleared_at+2:self.done=True
            return
        elapsed=max(0.,now-self.started)
        if elapsed>=self.duration:
            self.reader.clear_leds();self.cleared_at=self.panel.samples
            return

    def close(self,flush=False):
        """Flush only after the panel sampling thread is stopped."""
        if self.done:return
        self.reader.clear_leds()
        if flush:self.reader.read()
        self.done=True
