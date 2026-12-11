"""Shared encoder response, API 1. Canonical source: gr2-launcher.

Copyright (c) 2026 GR-2 launcher contributors
SPDX-License-Identifier: MIT

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:
The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.
THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
import math
import time

API_VERSION = 1

# Shared normalized travel per detent; integer/discrete controls stay app-owned.
CONTINUOUS_STEP = 0.02
PITCH_STEP = 0.005
TIMING_STEP = 0.01
FINE_SCALE = 0.5


class Acceleration:
    """Speed-based continuous gain; no queued motion or post-turn smoothing."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.history = {}

    def gain(self, name, delta, fine=False):
        if fine:
            self.history.pop(name, None)
            return 1.0
        if not delta:
            return 1.0
        now = self.clock()
        direction = 1 if delta > 0 else -1
        previous = self.history.get(name)
        rate = 0.0
        if previous:
            stamp, old_direction, old_rate = previous
            elapsed = now - stamp
            if 0 < elapsed <= 0.25 and direction == old_direction:
                instant = min(80.0, abs(delta) / max(elapsed, 0.005))
                # Build speed over 100 ms; slowing down restores precision now.
                alpha = -math.expm1(-elapsed / 0.10)
                rate = min(instant, old_rate + alpha * (instant - old_rate))
            elif elapsed <= 0 and direction == old_direction:
                rate = old_rate
        self.history[name] = (now, direction, rate)
        t = max(0.0, min(1.0, (rate - 6.0) / 34.0))
        return 1.0 + 3.0 * t * t * (3.0 - 2.0 * t)
