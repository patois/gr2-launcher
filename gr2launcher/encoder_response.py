"""Shared encoder response, API 2. Canonical source: gr2-launcher.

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

API_VERSION = 2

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

    def gain(self, name, delta, fine=False, timestamp=None):
        if fine:
            self.history.pop(name, None)
            return 1.0
        if not delta:
            return 1.0
        now = (float(timestamp) if type(timestamp) in (int, float) and math.isfinite(timestamp)
               else self.clock())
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


class MidiCCResponse:
    """Normalized encoder travel at MIDI's 7-bit resolution, retaining fractions."""
    def __init__(self, clock=time.monotonic):
        self.acceleration = Acceleration(clock)
        self.values = {number: 64.0 for number in range(128)}

    def reset(self):
        self.acceleration.history.clear()

    def adjust(self, name, controller, delta, fine=False, timestamp=None):
        gain = self.acceleration.gain(name, delta, fine, timestamp)
        step = CONTINUOUS_STEP * (FINE_SCALE if fine else 1.0)
        self.values[controller] = max(0.0, min(127.0,
            self.values[controller] + delta * step * 127.0 * gain))
        return round(self.values[controller])


STEP_API_VERSION = 2


class StepResponse:
    """Fine increments with optional speed response and no dropped detents.

    Quantized motion emits each legal intermediate value through values().
    Continuous motion emits one value per actual hardware detent. adjust() is
    the convenience form for integrations accepting a final absolute target.
    Existing adapters remain unaccelerated unless they opt in explicitly.
    """
    def __init__(self, clock=time.monotonic, accelerated=False, fast_travel=.02):
        if not math.isfinite(fast_travel) or not 0 < fast_travel <= 1:
            raise ValueError('Invalid accelerated travel')
        self.history = {}
        self.acceleration = Acceleration(clock)
        self.accelerated = accelerated
        self.fast_travel = fast_travel

    def reset(self, name=None):
        if name is None:
            self.history.clear()
            self.acceleration.history.clear()
        else:
            self.history.pop(name, None)
            self.acceleration.history.pop(name, None)

    def values(self, name, value, delta, step, low, high, fine=False,
               quantized=False, timestamp=None):
        if (type(delta) is not int or not all(math.isfinite(x) for x in (value,step,low,high))
                or step <= 0 or high <= low):
            raise ValueError('Invalid native encoder step or range')
        value = max(low, min(high, float(value)))
        signature = (step, low, high, bool(quantized), bool(fine))
        previous = self.history.get(name)
        compatible = (previous and previous[1] == signature and
                      math.isclose(previous[0],value,rel_tol=0,abs_tol=max(step*1e-6,1e-12)))
        if previous and not compatible:
            self.reset(name)
        gain = 1.0
        if self.accelerated:
            speed = self.acceleration.gain(name,delta,fine,timestamp)
            # Keep each parameter's slow fine increment. Fast turns approach
            # the same fraction of its range, using the canonical speed curve.
            maximum = max(1.0,(high-low)*self.fast_travel/step)
            gain = 1 + (maximum-1)*(speed-1)/3
        motion = delta * (FINE_SCALE if fine else 1.0) * gain
        fraction = 0.0
        if quantized:
            if compatible and (not delta or previous[3] == (1 if delta>0 else -1)):
                motion += previous[2]
            count = math.trunc(motion)
            fraction = motion-count
            increment = step if count >= 0 else -step
        else:
            count = delta
            increment = (FINE_SCALE if fine else 1.0)*gain*step*(1 if delta>=0 else -1)
        result = value
        emitted = []
        for _ in range(abs(count)):
            target = max(low,min(high,result+increment))
            if target == result:
                fraction = 0.0
                break
            result = target
            emitted.append(result)
        if (result == low and motion < 0) or (result == high and motion > 0):fraction = 0.0
        self.history[name] = (result,signature,fraction,1 if delta>0 else -1 if delta<0 else 0)
        return tuple(emitted)

    def adjust(self, name, value, delta, step, low, high, fine=False,
               quantized=False, timestamp=None):
        emitted = self.values(name,value,delta,step,low,high,fine,quantized,timestamp)
        return emitted[-1] if emitted else max(low,min(high,float(value)))
