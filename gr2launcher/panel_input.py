# SPDX-License-Identifier: MIT
"""One panel owner samples independently of UI, ADC and mixer I/O."""
from collections import deque
import json
import os
from pathlib import Path
import threading
import time

from .hardware import Decoder


class PanelInput:
    def __init__(self, reader, recovery_seconds=3, *, interval=.00025,
                 maximum=8192, clock=time.monotonic):
        self.reader=reader;self.clock=clock;self.interval=interval;self.maximum=maximum
        self.decoder=Decoder(reader.read(),clock(),recovery_seconds)
        self.lock=threading.Lock();self.stopped=threading.Event();self.events=deque()
        self.accept_after=float('-inf');self.error=None;self.samples=0;self.maximum_gap=0.;self.last_stamp=None
        self.op_events=0;self.op_invalid=0;self.trace=deque(maxlen=256)
        path=os.environ.get('GR2_PANEL_DIAGNOSTICS_PATH')
        self.path=Path(path) if path else None;self.next_report=0
        self.thread=threading.Thread(target=self._sample,name='gr2-panel',daemon=True)
        self.thread.start()

    def _sample(self):
        try:
            while not self.stopped.is_set():
                wire=self.reader.read();stamp=self.clock()
                previous=self.decoder.encoders['OP'].previous
                events=self.decoder.poll(wire,stamp)
                phase=self.decoder.encoders['OP'].previous
                with self.lock:
                    gap=0 if self.last_stamp is None else stamp-self.last_stamp
                    self.maximum_gap=max(self.maximum_gap,gap);self.last_stamp=stamp;self.samples+=1
                    steps=sum(e[2] for e in events if e[:2]==('turn','OP'))
                    self.op_events+=sum(e[:2]==('turn','OP') for e in events)
                    invalid=previous!=phase and (previous,phase) not in self.decoder.encoders['OP'].DELTAS
                    self.op_invalid+=invalid
                    if self.path and previous!=phase:
                        self.trace.append((stamp,phase,self.decoder.encoders['OP'].accumulated,steps,bool(invalid),gap))
                    if len(self.events)+len(events)>self.maximum:
                        raise RuntimeError('Panel event queue exceeded limit')
                    self.events.extend((event,stamp) for event in events if stamp>=self.accept_after or event[0]=='recovery')
                self.stopped.wait(self.interval)
        except BaseException as error:
            with self.lock:self.error=error
            self.stopped.set()

    def snapshot(self):
        with self.lock:
            return dict(samples=self.samples,maximum_gap_seconds=self.maximum_gap,
                        operator_events=self.op_events,operator_invalid=self.op_invalid,
                        pending=len(self.events),operator_trace=list(self.trace))

    def poll(self):
        with self.lock:
            if self.error:raise RuntimeError('Panel sampling failed: '+str(self.error)) from self.error
            result=list(self.events);self.events.clear()
        if self.path and self.clock()>=self.next_report:
            self.next_report=self.clock()+1
            try:
                temporary=self.path.with_name(self.path.name+'.tmp')
                temporary.write_text(json.dumps(self.snapshot())+'\n');temporary.replace(self.path)
            except OSError:pass
        return result

    def discard_regular(self):
        # A new app must not inherit actions made while its display was absent.
        # Preserve a recovery already recognized by the hardware owner.
        with self.lock:
            self.accept_after=self.clock()
            self.events=deque(item for item in self.events if item[0][0]=='recovery')

    def close(self):
        self.stopped.set();self.thread.join()
