"""Synthetic envelope and panel transport checks; no device access."""
from types import SimpleNamespace
import unittest
from gr2launcher.hardware import LED_BITS,PanelLEDs
from gr2launcher.startup_leds import STARTUP_LEDS,StartupLEDs
from gr2launcher.ui import Menu


class Reader:
    def __init__(self):self.leds=PanelLEDs();self.sent=[]
    def clear_leds(self):self.leds.clear()
    def set_led_levels(self,values):self.leds.set_levels(values)
    def read(self):self.sent.append(self.leds.wire());return (1<<64)-1


class Tests(unittest.TestCase):
    def setUp(self):
        self.reader=Reader();self.panel=SimpleNamespace(samples=0)
        self.animation=StartupLEDs(self.reader,self.panel,10.)
    def tick(self,elapsed):
        self.panel.samples+=10;self.animation.tick(10.+elapsed)
    def levels(self):return self.reader.leds.fade[0]

    def test_all_lamps_peak_in_panel_order_and_total_duration_stays_a_burst(self):
        self.assertEqual(set(STARTUP_LEDS),set(LED_BITS))
        self.assertEqual(len(set(STARTUP_LEDS)),len(LED_BITS))
        self.assertAlmostEqual(self.animation.duration,1.125)
        for index,name in enumerate(STARTUP_LEDS):
            self.tick(index*self.animation.spacing+self.animation.seconds_per_led/2)
            self.assertAlmostEqual(self.levels()[name],1.)
            self.assertTrue(all(level<1e-20 for key,level in self.levels().items() if key!=name))

    def test_next_lamp_rises_while_previous_falls_without_a_dark_gap(self):
        a=self.animation
        for index in range(len(STARTUP_LEDS)-1):
            samples=[]
            for fraction in (.6,.75,.9):
                self.tick(index*a.spacing+a.seconds_per_led*fraction)
                levels=self.levels();previous=levels[STARTUP_LEDS[index]];following=levels[STARTUP_LEDS[index+1]]
                self.assertAlmostEqual(previous+following,1.)
                self.assertGreater(previous,0);self.assertGreater(following,0)
                samples.append((previous,following))
            self.assertGreater(samples[0][0],samples[-1][0])
            self.assertLess(samples[0][1],samples[-1][1])

    def test_leading_and_trailing_edges_fade_to_black(self):
        self.tick(0);self.assertEqual(self.levels(),{})
        self.tick(self.animation.seconds_per_led/4)
        self.assertAlmostEqual(self.levels()['WIN'],.5)
        self.tick(self.animation.duration-self.animation.seconds_per_led/4)
        self.assertEqual(set(self.levels()),{'SETTINGS'})
        self.assertAlmostEqual(self.levels()['SETTINGS'],.5)

    def test_overlap_is_encoded_as_independent_average_lamp_intensity(self):
        self.tick(self.animation.seconds_per_led*.75)
        words=[(~int.from_bytes(self.reader.leds.wire(),'big'))&((1<<64)-1) for _ in range(2000)]
        for name in ('WIN','FIL'):
            self.assertAlmostEqual(sum(bool(word&(1<<LED_BITS[name])) for word in words)/len(words),.5,delta=.001)
        self.assertTrue(all(word&~((1<<LED_BITS['WIN'])|(1<<LED_BITS['FIL']))==0 for word in words))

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

    def test_countdown_delay_and_cancellation(self):
        menu=Menu();menu.set_countdown(8,10,StartupLEDs.duration)
        self.assertAlmostEqual(menu.countdown_starts,11.125);self.assertAlmostEqual(menu.deadline,19.125)
        menu.interact();self.assertIsNone(menu.deadline)
        menu.set_countdown(0,10,StartupLEDs.duration);self.assertIsNone(menu.deadline)
        menu.set_countdown(8,50);self.assertEqual(menu.deadline,58)
