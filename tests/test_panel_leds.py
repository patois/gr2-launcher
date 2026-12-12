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
