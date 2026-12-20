"""Sequential eased LED fades after each launcher screen is presented."""
import math

# Panel position, not output-bit order: top row, then the lower controls.
STARTUP_LEDS=('WIN','FIL','MIX','ENV','MOD','EFX','PEQ','MAC',
              'OP_PUSH','SHIFT','REC','PLAY','PRESET','SETTINGS')


class StartupLEDs:
    fade_seconds=.25
    hold_seconds=.12
    seconds_per_led=2*fade_seconds+hold_seconds
    spacing=seconds_per_led
    duration=(len(STARTUP_LEDS)-1)*spacing+seconds_per_led

    def __init__(self,reader,panel,now):
        self.reader=reader;self.panel=panel;self.started=now
        self.cleared_at=None;self.done=False
        self.reader.set_led_envelope(self.levels_at)

    def levels_at(self,now):
        elapsed=now-self.started
        if elapsed<=0 or elapsed>=self.duration:return {}
        index=int(elapsed/self.spacing)
        phase=elapsed-index*self.spacing
        if phase<=0:return {}
        # Raised-cosine edges meet black and the full-brightness hold with
        # zero slope. Only one lamp is active; the next starts after fade-out.
        if phase<self.fade_seconds:
            level=math.sin(math.pi/2*phase/self.fade_seconds)**2
        elif phase<self.fade_seconds+self.hold_seconds:
            level=1.
        else:
            remaining=self.seconds_per_led-phase
            level=math.sin(math.pi/2*remaining/self.fade_seconds)**2
        return {STARTUP_LEDS[index]:level}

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
