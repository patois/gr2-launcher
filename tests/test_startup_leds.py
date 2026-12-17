"""Synthetic panel/PWM checks; no device access or timing/visual claims."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gr2launcher.brightness import Brightness
from gr2launcher.hardware import LED_BITS,PanelLEDs
from gr2launcher.startup_leds import STARTUP_LEDS,StartupLEDs
from gr2launcher.ui import Menu


class Reader:
    def __init__(self):self.leds=PanelLEDs();self.sent=[]
    def clear_leds(self):self.leds.clear()
    def set_leds(self,values):self.leds.update(values)
    def read(self):self.sent.append(self.leds.word);return (1<<64)-1


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.pwm=root/'pwm/pwmchip0/pwm0';self.pwm.mkdir(parents=True)
        for name,value in dict(period='1000000',polarity='inversed',enable='1',duty_cycle='70588').items():
            (self.pwm/name).write_text(value)
        self.duty=self.pwm/'duty_cycle';self.lights=Brightness(root)
        self.reader=Reader();self.panel=SimpleNamespace(samples=0)
        self.animation=StartupLEDs(self.reader,self.panel,10.,self.lights)

    def tick(self,elapsed):
        self.panel.samples+=10
        self.animation.tick(10.+elapsed)

    def test_every_lamp_in_spatial_order_with_smooth_pulses_then_all_off(self):
        self.assertEqual(set(STARTUP_LEDS),set(LED_BITS))
        self.assertEqual(len(set(STARTUP_LEDS)),len(STARTUP_LEDS))
        for index,name in enumerate(STARTUP_LEDS):
            start=index*self.animation.seconds_per_led+.001
            self.tick(start)
            self.assertEqual(self.reader.leds.word,1<<LED_BITS[name])
            self.assertEqual(self.duty.read_text(),'0')
            levels=[]
            for offset in (.01,.02,.04,.06,.07):
                self.tick(index*self.animation.seconds_per_led+offset);levels.append(int(self.duty.read_text()))
            self.assertLess(levels[0],levels[1]);self.assertLess(levels[1],levels[2])
            self.assertEqual(levels[2],70588)
            self.assertGreater(levels[2],levels[3]);self.assertGreater(levels[3],levels[4])
        self.tick(self.animation.duration+.01)
        self.assertEqual(self.reader.leds.word,0);self.assertEqual(self.duty.read_text(),'0')
        self.tick(self.animation.duration+.03)
        self.assertTrue(self.animation.done);self.assertEqual(self.duty.read_text(),'70588')
        self.assertEqual(self.reader.leds.wire(),b'\xff'*8)

    def test_ramp_and_restore_wait_for_panel_transmission(self):
        self.animation.tick(10.)
        self.animation.tick(10.04)
        self.assertEqual(self.duty.read_text(),'0')
        self.panel.samples=2;self.animation.tick(10.05)
        self.assertGreater(int(self.duty.read_text()),0)
        self.animation.tick(30.)
        self.animation.tick(31.)
        self.assertEqual(self.duty.read_text(),'0')
        self.panel.samples+=2;self.animation.tick(32.)
        self.assertEqual(self.duty.read_text(),'70588')

    def test_early_cancel_flushes_off_before_restoring_exact_brightness(self):
        self.tick(0);self.tick(.02)
        before=self.duty.read_text()
        original=self.reader.read
        def read():
            self.assertEqual(self.duty.read_text(),before)
            self.assertEqual(self.reader.leds.word,0)
            return original()
        self.reader.read=read
        self.animation.close(flush=True)
        self.assertEqual(self.reader.sent,[0]);self.assertEqual(self.duty.read_text(),'70588')
        self.assertTrue(self.animation.done)
        self.animation.tick(40.);self.assertEqual(self.reader.leds.word,0)

    def test_no_pwm_reconfiguration_and_zero_saved_brightness_stays_zero(self):
        self.animation.close()
        self.duty.write_text('0')
        self.animation=StartupLEDs(self.reader,self.panel,10.,self.lights)
        self.tick(0);self.tick(.04);self.animation.close(flush=True)
        self.assertEqual(self.duty.read_text(),'0')
        for name,value in dict(period='1000000',polarity='inversed',enable='1').items():
            self.assertEqual((self.pwm/name).read_text(),value)

    def test_unsupported_pwm_skips_without_changing_brightness(self):
        self.animation.close();(self.pwm/'polarity').write_text('normal')
        animation=StartupLEDs(self.reader,self.panel,10.,self.lights)
        self.assertTrue(animation.done);animation.tick(10.4)
        self.assertEqual(self.duty.read_text(),'70588');self.assertEqual(self.reader.leds.word,0)

    def test_write_fault_clears_and_restores_after_samples_resume(self):
        self.tick(0)
        original=Path.write_text
        def fail(path,data,*args,**kwargs):
            if path==self.duty:raise OSError('fixture write fault')
            return original(path,data,*args,**kwargs)
        with patch.object(Path,'write_text',fail):self.tick(.04)
        self.assertEqual(self.reader.leds.word,0)
        self.tick(.05)
        self.assertTrue(self.animation.done);self.assertEqual(self.duty.read_text(),'70588')

    def test_read_failure_still_attempts_brightness_restoration(self):
        self.tick(0);self.tick(.04)
        with patch.object(self.reader,'read',side_effect=OSError('fixture SPI fault')):
            with self.assertRaises(OSError):self.animation.close(flush=True)
        self.assertEqual(self.reader.leds.word,0);self.assertEqual(self.duty.read_text(),'70588')

    def test_countdown_delay_and_cancellation(self):
        menu=Menu();menu.set_countdown(8,10,StartupLEDs.duration)
        self.assertAlmostEqual(menu.countdown_starts,11.12)
        self.assertAlmostEqual(menu.deadline,19.12)
        menu.interact();self.assertIsNone(menu.deadline)
        menu.set_countdown(0,10,StartupLEDs.duration);self.assertIsNone(menu.deadline)
        menu.set_countdown(8,50);self.assertEqual(menu.deadline,58)
