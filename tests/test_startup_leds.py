"""Synthetic envelope and panel transport checks; no device access."""
from types import SimpleNamespace
import unittest
from gr2launcher.hardware import LED_BITS,PanelLEDs
from gr2launcher.startup_leds import STARTUP_LEDS,StartupLEDs
from gr2launcher.ui import Menu


class Reader:
    def __init__(self):self.leds=PanelLEDs();self.sent=[]
    def clear_leds(self):self.leds.clear()
    def set_led_envelope(self,envelope):self.leds.set_envelope(envelope)
    def read(self):self.sent.append(self.leds.wire());return (1<<64)-1


class Tests(unittest.TestCase):
    def setUp(self):
        self.reader=Reader();self.panel=SimpleNamespace(samples=0)
        self.animation=StartupLEDs(self.reader,self.panel,10.)
    def tick(self,elapsed):
        self.now=10.+elapsed;self.panel.samples+=10;self.animation.tick(self.now)
    def levels(self):return self.animation.levels_at(self.now)

    def test_all_lamps_fade_hold_and_extinguish_in_panel_order(self):
        self.assertEqual(STARTUP_LEDS,('WIN','FIL','MIX','ENV','MOD','EFX','PEQ','MAC'))
        self.assertEqual(len(set(STARTUP_LEDS)),8)
        a=self.animation
        self.assertAlmostEqual(a.duration,8.)
        for index,name in enumerate(STARTUP_LEDS):
            start=index*a.spacing
            for phase in (a.fade_seconds,a.fade_seconds+a.hold_seconds/2,
                          a.fade_seconds+a.hold_seconds):
                self.tick(start+phase)
                self.assertEqual(set(self.levels()),{name})
                self.assertAlmostEqual(self.levels()[name],1.)
            self.tick(start+a.fade_seconds/2)
            self.assertAlmostEqual(self.levels()[name],.5)
            self.tick(start+a.seconds_per_led-a.fade_seconds/2)
            self.assertAlmostEqual(self.levels()[name],.5)

    def test_smooth_monotonic_edges_and_no_overlapping_lamps(self):
        a=self.animation
        for index,name in enumerate(STARTUP_LEDS):
            start=index*a.spacing
            rising=[];falling=[]
            for step in range(1,101):
                phase=a.fade_seconds*step/101
                self.tick(start+phase)
                self.assertEqual(set(self.levels()),{name})
                rising.append(self.levels()[name])
                self.tick(start+a.seconds_per_led-phase)
                self.assertEqual(set(self.levels()),{name})
                falling.append(self.levels()[name])
            self.assertEqual(rising,sorted(rising))
            self.assertEqual(falling,sorted(falling))
            self.assertLess(rising[0],.001)
            self.assertGreater(rising[-1],.999)
            for up,down in zip(rising,falling):self.assertAlmostEqual(up,down)
        # No jump in brightness or slope at either end of each eased edge.
        self.tick(a.fade_seconds*.001)
        self.assertLess(self.levels()['WIN'],.00001)
        self.tick(a.fade_seconds*.999)
        self.assertLess(1-self.levels()['WIN'],.00001)

    def test_leading_trailing_and_handoff_edges_are_black(self):
        a=self.animation
        for elapsed in (-1,0,a.duration,a.duration+1):
            self.tick(elapsed);self.assertEqual(self.levels(),{})
        epsilon=.000001
        for index in range(1,len(STARTUP_LEDS)):
            self.tick(index*a.spacing-epsilon)
            self.assertEqual(set(self.levels()),{STARTUP_LEDS[index-1]})
            self.assertLess(max(self.levels().values()),1e-9)
            self.tick(index*a.spacing+epsilon)
            self.assertEqual(set(self.levels()),{STARTUP_LEDS[index]})
            self.assertLess(max(self.levels().values()),1e-9)

    def test_full_brightness_hold_is_continuously_on_at_transport(self):
        from unittest.mock import patch
        a=self.animation
        with patch('gr2launcher.hardware.time.monotonic') as clock:
            for index,name in enumerate(STARTUP_LEDS):
                for step in range(100):
                    clock.return_value=10.+index*a.spacing+a.fade_seconds+a.hold_seconds*step/100
                    word=(~int.from_bytes(self.reader.leds.wire(),'big'))&((1<<64)-1)
                    self.assertEqual(word,1<<LED_BITS[name])

    def test_panel_samples_advance_envelope_even_when_supervisor_stalls(self):
        from unittest.mock import patch
        # No animation.tick calls: only SPI samples drive the sweep. Integrate
        # every lamp's complete pulse and verify it goes dark by itself.
        counts={name:0 for name in STARTUP_LEDS};rate=4000
        with patch('gr2launcher.hardware.time.monotonic') as clock:
            for sample in range(round((self.animation.duration+.1)*rate)):
                clock.return_value=10.+sample/rate
                word=(~int.from_bytes(self.reader.leds.wire(),'big'))&((1<<64)-1)
                for name in counts:counts[name]+=bool(word&(1<<LED_BITS[name]))
            self.assertEqual(self.reader.leds.wire(),b'\xff'*8)
        for count in counts.values():
            self.assertAlmostEqual(count,rate*(self.animation.fade_seconds+self.animation.hold_seconds),delta=1.01)

    def test_completion_waits_for_clear_transmission_then_remains_off(self):
        self.tick(.5);self.tick(self.animation.duration+.001)
        self.assertEqual(self.reader.leds.wire(),b'\xff'*8)
        self.assertFalse(self.animation.done)
        self.animation.tick(20.);self.assertFalse(self.animation.done)
        self.panel.samples+=2;self.animation.tick(21.);self.assertTrue(self.animation.done)
        self.animation.tick(22.);self.assertEqual(self.reader.leds.wire(),b'\xff'*8)

    def test_early_cancel_flushes_off_and_does_not_restart(self):
        self.tick(.1);self.animation.close(flush=True)
        self.assertTrue(self.animation.done);self.assertEqual(self.reader.sent,[b'\xff'*8])
        self.animation.tick(40.);self.assertEqual(self.reader.leds.wire(),b'\xff'*8)

    def test_envelopes_do_not_write_shared_brightness(self):
        from pathlib import Path
        from unittest.mock import patch
        with patch.object(Path,'write_text',side_effect=AssertionError('Unexpected brightness write')):
            for elapsed in (0.,.1,.5,1.,1.126,1.14):self.tick(elapsed)
            self.animation.close(flush=True)

    def test_countdown_starts_immediately_and_cancellation(self):
        menu=Menu();menu.set_countdown(8,10)
        self.assertAlmostEqual(menu.countdown_starts,10);self.assertAlmostEqual(menu.deadline,18)
        menu.interact();self.assertIsNone(menu.deadline)
        menu.set_countdown(0,10);self.assertIsNone(menu.deadline)
        menu.set_countdown(8,50);self.assertEqual(menu.deadline,58)

    def test_sequence_scales_to_configured_countdown(self):
        for duration in (.5,5.,12.):
            a=StartupLEDs(self.reader,self.panel,10.,duration=duration)
            self.assertEqual(a.duration,duration)
            for index,name in enumerate(STARTUP_LEDS):
                self.assertAlmostEqual(a.levels_at(10.+(index+.5)*duration/8)[name],1.)
            self.assertEqual(a.levels_at(10.+duration),{})
        for invalid in (0,-1,float('inf'),float('nan')):
            with self.assertRaises(ValueError):StartupLEDs(self.reader,self.panel,10.,duration=invalid)

    def test_ui_reports_presented_countdown_and_cancellation(self):
        import itertools,json,socket
        from unittest.mock import patch
        from gr2launcher.ui import run
        from test_screen_test import Display
        a,b=socket.socketpair()
        b.sendall((json.dumps(dict(type='config',countdown_seconds=8,touch_rotation=0))+'\n').encode())
        class Frames(Display):
            count=0
            def events(self):
                self.count+=1
                if self.count==2:return [('key',1073741903,True)]
                if self.count==3:return [('quit',)]
                return []
            def present(self):pass
            def close(self):pass
        try:
            with patch('gr2launcher.ui.SDL',return_value=Frames()),patch('gr2launcher.ui.time.monotonic',side_effect=itertools.count(100,.1)),patch('gr2launcher.ui.time.sleep'):
                self.assertEqual(run(fd=a.detach()),0)
            data=b''
            while True:
                chunk=b.recv(65536)
                if not chunk:break
                data+=chunk
            messages=[json.loads(line) for line in data.splitlines()]
            states=[m['deadline'] for m in messages if m['type']=='countdown']
            self.assertEqual(len(states),2)
            self.assertAlmostEqual(states[0],108.1)
            self.assertIsNone(states[1])
            self.assertLess(next(i for i,m in enumerate(messages) if m['type']=='ready'),next(i for i,m in enumerate(messages) if m['type']=='countdown'))
        finally:a.close();b.close()
