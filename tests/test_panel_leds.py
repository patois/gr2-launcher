import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gr2launcher.hardware import PanelLEDs,LED_BITS

class Tests(unittest.TestCase):
    def test_group_updates_preserve_other_lamps_and_big_endian_polarity(self):
        leds=PanelLEDs();self.assertEqual(leds.wire(),b'\xff'*8)
        leds.update({'WIN':True});self.assertEqual(leds.wire(),bytes.fromhex('fffffffffffffeff'))
        leds.update({'SETTINGS':True,'PLAY':True,'REC':True})
        other=leds.word&~0x700
        for name in ('FIL','MIX','WIN'):
            leds.update({key:key==name for key in ('WIN','FIL','MIX')})
            self.assertEqual(leds.word&0x700,1<<LED_BITS[name])
            self.assertEqual(leds.word&~0x700,other)
        leds.update({'UNKNOWN':True,'PLAY':1});self.assertEqual(leds.word&~0x700,other)
        leds.clear();self.assertEqual(leds.wire(),b'\xff'*8)

    def test_fractional_intensity_survives_frequent_envelope_updates(self):
        leds=PanelLEDs();count=0
        for _ in range(4000):
            leds.set_levels({'WIN':.125})
            count+=bool((~int.from_bytes(leds.wire(),'big'))&(1<<LED_BITS['WIN']))
        self.assertEqual(count,500)

    def test_normal_updates_and_clear_cancel_fades_without_leaking_lamps(self):
        leds=PanelLEDs();leds.set_levels({'WIN':1.,'FIL':1.})
        self.assertNotEqual(leds.wire(),b'\xff'*8)
        leds.update({'PLAY':True})
        self.assertEqual((~int.from_bytes(leds.wire(),'big'))&((1<<64)-1),1<<LED_BITS['PLAY'])
        leds.set_levels({'WIN':1.});leds.clear();self.assertEqual(leds.wire(),b'\xff'*8)

    def test_invalid_fade_requests_are_rejected_before_changing_lamps(self):
        leds=PanelLEDs();leds.update({'PLAY':True});before=leds.wire()
        for values in ({'UNKNOWN':.5},{'WIN':True},{'WIN':float('nan')},{'WIN':-1},{'WIN':1.1},None):
            with self.assertRaises(ValueError):leds.set_levels(values)
            self.assertEqual(leds.wire(),before)
