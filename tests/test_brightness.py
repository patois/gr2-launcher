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

    def saver(self,dim='OFF',since=20):
        self.lights.clock=lambda:20.;self.lights.wake_at=10.
        return self.lights.saver_request(dict(id=9,active=True,dim_leds=dim,idle_since=since))
    def test_saver_preserves_logical_brightness_and_restores_exact_raw_levels(self):
        result=self.saver(dim='OFF');self.assertTrue(result['active']);self.assertIsNone(result['error'])
        self.assertEqual((self.screen/'brightness').read_text(),'71');self.assertEqual((self.pwm/'duty_cycle').read_text(),'0')
        before=self.files();query=self.lights.request(dict(values={}))
        self.assertEqual(self.files(),before);self.assertEqual(query['values']['screen_brightness'],71/255)
        self.assertEqual(query['values']['led_brightness'],.062745)
        self.lights.activity(21.)
        self.assertFalse(self.lights.saver_saved);self.assertEqual((self.screen/'brightness').read_text(),'71')
        self.assertEqual((self.pwm/'duty_cycle').read_text(),'62745')
        stale=self.lights.saver_request(dict(active=True,dim_leds='OFF',idle_since=20.))
        self.assertFalse(stale['active']);self.assertIn('superseded',stale['error'])
    def test_led_profiles_are_relative_and_never_change_pwm_configuration(self):
        for mode,expected in (('DISABLED',62745),('OFF',0),('LOW INTENSITY',15686),('MEDIUM INTENSITY',31372)):
            with self.subTest(mode=mode):
                self.saver(dim=mode)
                self.assertEqual((self.screen/'brightness').read_text(),'71')
                self.assertEqual(int((self.pwm/'duty_cycle').read_text()),expected)
                self.lights.restore_saver();self.assertEqual((self.pwm/'duty_cycle').read_text(),'62745')
        self.assertEqual((self.pwm/'period').read_text(),'1000000');self.assertEqual((self.pwm/'enable').read_text(),'1')
        self.assertEqual((self.pwm/'polarity').read_text(),'inversed')
    def test_lease_expiry_and_cumulative_analog_motion_restore_without_app_cooperation(self):
        self.saver(dim='OFF');self.lights.tick(22.99);self.assertTrue(self.lights.saver_saved)
        self.lights.tick(23.);self.assertFalse(self.lights.saver_saved)
        self.saver();self.lights.analog((2,1000));self.lights.analog((2,1100));self.lights.analog((2,1255))
        self.assertTrue(self.lights.saver_saved)
        self.lights.analog((2,1256));self.assertFalse(self.lights.saver_saved)
    def test_saver_preflight_failure_and_malformed_requests_do_not_touch_outputs(self):
        (self.pwm/'polarity').write_text('normal');before=self.files()
        result=self.saver(dim='OFF');self.assertFalse(result['active']);self.assertTrue(result['error'])
        self.assertEqual(before,self.files())
        for fields in (dict(active=1),dict(active=True,idle_since=float('nan')),dict(active=True,idle_since=20,dim_leds='bad'),dict(active=True,idle_since=20,display_off=True)):
            with self.assertRaises(ValueError):self.lights.saver_request(fields)
            self.assertEqual(before,self.files())
    def test_persistent_edits_during_saver_change_the_restore_target_without_lighting_display(self):
        self.saver(dim='LOW INTENSITY')
        reply=self.lights.request(dict(values=dict(screen_brightness=.8,led_brightness=.8)))
        self.assertFalse(reply['errors']);self.assertEqual(reply['values']['screen_brightness'],.8)
        self.assertEqual((self.screen/'brightness').read_text(),'204');self.assertEqual((self.pwm/'duty_cycle').read_text(),'200000')
        self.lights.restore_saver();self.assertEqual((self.screen/'brightness').read_text(),'204')
        self.assertEqual((self.pwm/'duty_cycle').read_text(),'800000')
    def test_apply_error_restores_leds_without_touching_backlight(self):
        from unittest.mock import patch
        write=Path.write_text
        def fail(path,data,*args,**kwargs):
            if path==self.pwm/'duty_cycle' and data=='0':raise OSError('Write interrupted')
            return write(path,data,*args,**kwargs)
        with patch.object(Path,'write_text',fail):reply=self.saver(dim='OFF')
        self.assertFalse(reply['active']);self.assertEqual(reply['error'],'Write interrupted')
        self.assertEqual((self.screen/'brightness').read_text(),'71');self.assertEqual((self.pwm/'duty_cycle').read_text(),'62745')

    def test_failed_restoration_is_retained_and_retried_after_the_fault_clears(self):
        from unittest.mock import patch
        self.saver();write=Path.write_text
        def fail(path,data,*args,**kwargs):
            if path==self.pwm/'duty_cycle' and data!='0':raise OSError('Temporary write fault')
            return write(path,data,*args,**kwargs)
        with patch.object(Path,'write_text',fail):
            self.lights.activity(21.);self.assertTrue(self.lights.saver_saved)
            result=self.lights.request(dict(values={}))
            self.assertEqual(result['values']['led_brightness'],.062745)
        self.lights.tick(21.3)
        self.assertFalse(self.lights.saver_saved);self.assertEqual((self.screen/'brightness').read_text(),'71')
