import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gr2launcher.brightness import Brightness

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.screen=self.root/'backlight/display';(self.screen/'device').mkdir(parents=True)
        driver=self.root/'drivers/ws_touchscreen';driver.mkdir(parents=True)
        (self.screen/'device/driver').symlink_to(driver)
        self.pwm=self.root/'pwm/pwmchip0/pwm0';self.pwm.mkdir(parents=True)
        for path,value in ((self.screen/'brightness','71'),(self.screen/'max_brightness','255'),
                           (self.pwm/'period','1000000'),(self.pwm/'duty_cycle','62745'),
                           (self.pwm/'enable','1'),(self.pwm/'polarity','inversed')):path.write_text(value)
        self.lights=Brightness(self.root)
    def files(self):return {str(p.relative_to(self.root)):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
    def test_query_is_read_only_and_settings_never_disable_or_reconfigure_outputs(self):
        before=self.files();state=self.lights.request(dict(id=1))
        self.assertEqual(self.files(),before);self.assertEqual(state['values']['screen_brightness'],71/255)
        self.assertEqual(state['values']['led_brightness'],.062745)
        for value in (-100,100):
            result=self.lights.request(dict(id=2,values=dict(screen_brightness=value,led_brightness=value)))
            self.assertFalse(result['errors']);self.assertGreater(int((self.screen/'brightness').read_text()),0)
            self.assertGreater(int((self.pwm/'duty_cycle').read_text()),0)
            self.assertLessEqual(int((self.pwm/'duty_cycle').read_text()),1000000)
        self.assertEqual((self.screen/'brightness').read_text(),'255')
        self.assertEqual((self.pwm/'duty_cycle').read_text(),'1000000')
        for name in ('period','polarity','enable'):self.assertEqual((self.pwm/name).read_bytes(),before[str((self.pwm/name).relative_to(self.root))])
    def test_malformed_request_is_rejected_before_any_write(self):
        before=self.files()
        for key,value in (('led_brightness',math.nan),('screen_brightness',True),('unknown',.5)):
            with self.assertRaises(ValueError):self.lights.request(dict(values=dict(screen_brightness=.8,**{key:value}) if key!='screen_brightness' else {key:value}))
            self.assertEqual(self.files(),before)
    def test_unrecognized_pwm_is_reported_without_claiming_success_or_reconfiguring_it(self):
        (self.pwm/'polarity').write_text('normal');before=self.files()
        result=self.lights.request(dict(values=dict(led_brightness=.9)))
        self.assertIn('led_brightness',result['errors']);self.assertNotIn('led_brightness',result['values'])
        self.assertEqual(self.files(),before)
