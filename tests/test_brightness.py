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

class ColdStartTests(unittest.TestCase):
    """Model sysfs export lifetime; this is not physical boot evidence."""
    setUp=Tests.setUp
    files=Tests.files

    def cold(self,level=.065):
        import json
        import shutil
        from unittest.mock import patch
        shutil.rmtree(self.pwm)
        self.chip=self.pwm.parent
        (self.chip/'device/of_node').mkdir(parents=True)
        (self.chip/'device/of_node/compatible').write_bytes(b'brcm,bcm2835-pwm\0')
        for name,value in (('npwm','2'),('export',''),('unexport','')):(self.chip/name).write_text(value)
        self.settings=self.root/'system.json';self.settings.write_text(json.dumps(dict(led_brightness=level)))
        self.writes=[];write=Path.write_text
        def sysfs(path,data,*args,**kwargs):
            self.writes.append((path.name,data))
            result=write(path,data,*args,**kwargs)
            if path==self.chip/'export':
                self.pwm.mkdir()
                for name,value in (('period','0'),('duty_cycle','0'),('polarity','normal'),('enable','0')):write(self.pwm/name,value)
            elif path==self.chip/'unexport':shutil.rmtree(self.pwm)
            return result
        self.addCleanup(patch.stopall)
        patch.object(Path,'write_text',sysfs).start()

    def initialize(self):
        from gr2launcher.brightness import initialize_led_pwm
        return initialize_led_pwm(self.root,self.settings,sleep=lambda _:None)

    def test_cold_boot_initializes_before_query_and_app_saved_restore(self):
        self.cold();before_screen=(self.screen/'brightness').read_bytes()
        failed=self.lights.request(dict(values={}))
        self.assertIn('led_brightness',failed['errors']);self.assertFalse(self.writes)
        self.assertEqual(self.initialize(),62745)
        self.assertEqual(self.writes,[('export','0'),('period','1000000'),('duty_cycle','62745'),('polarity','inversed'),('enable','1')])
        before=self.files();reply=self.lights.request(dict(values={}))
        self.assertFalse(reply['errors']);self.assertEqual(reply['values']['led_brightness'],.062745)
        self.assertEqual(before,self.files())
        restored=self.lights.request(dict(values=dict(led_brightness=.8)))
        self.assertFalse(restored['errors']);self.assertEqual(restored['values']['led_brightness'],.8)
        self.assertEqual((self.screen/'brightness').read_bytes(),before_screen)
        # A new kernel export lifetime must work again without running the synth.
        (self.chip/'unexport').write_text('0');self.assertEqual(self.initialize(),62745)
        self.assertFalse(self.lights.request(dict(values={}))['errors'])

    def test_warm_start_preserves_existing_level_without_reading_stock_settings(self):
        from gr2launcher.brightness import initialize_led_pwm
        before=self.files()
        self.assertIsNone(initialize_led_pwm(self.root,self.root/'missing-settings'))
        self.assertEqual(before,self.files())
        (self.pwm/'polarity').write_text('normal');before=self.files()
        self.assertIsNone(initialize_led_pwm(self.root,self.root/'missing-settings'))
        self.assertEqual(before,self.files());self.assertIn('led_brightness',self.lights.request({})['errors'])

    def test_invalid_or_missing_saved_level_never_exports_or_invents_a_default(self):
        import json
        self.cold()
        for value in (None,True,0,-1,1.1,'0.5',float('nan')):
            self.settings.write_text(json.dumps(dict(led_brightness=value)));self.writes.clear()
            with self.assertRaises(ValueError):self.initialize()
            self.assertFalse(self.writes);self.assertFalse(self.pwm.exists())
        self.settings.unlink()
        with self.assertRaises(OSError):self.initialize()
        self.assertFalse(self.writes)

    def test_unknown_controller_is_never_exported(self):
        self.cold();(self.chip/'device/of_node/compatible').write_bytes(b'unknown-pwm\0')
        with self.assertRaises(OSError):self.initialize()
        self.assertFalse(self.writes)

    def test_partial_initialization_is_unexported_and_can_retry(self):
        from unittest.mock import patch
        self.cold();write=Path.write_text
        def fail(path,data,*args,**kwargs):
            if path==self.pwm/'polarity':raise OSError('Temporary startup fault')
            return write(path,data,*args,**kwargs)
        with patch.object(Path,'write_text',fail):
            with self.assertRaisesRegex(OSError,'Temporary startup fault'):self.initialize()
        self.assertFalse(self.pwm.exists());self.assertEqual(self.writes[-1],('unexport','0'))
        self.assertEqual(self.initialize(),62745)

    def test_export_of_retained_live_hardware_preserves_its_duty(self):
        from unittest.mock import patch
        self.cold();write=Path.write_text
        def retained(path,data,*args,**kwargs):
            result=write(path,data,*args,**kwargs)
            if path==self.chip/'export':
                for name,value in (('period','1000000'),('duty_cycle','70588'),('polarity','inversed'),('enable','1')):
                    (self.pwm/name).write_text(value)
                self.writes.clear()
            return result
        with patch.object(Path,'write_text',retained):self.assertEqual(self.initialize(),70588)
        self.assertFalse(self.writes)
        self.assertEqual(self.lights.request({})['values']['led_brightness'],.070588)

    def test_startup_fault_recovers_in_background_without_a_brightness_write_request(self):
        from unittest.mock import patch
        now=[10.];self.lights.clock=lambda:now[0]
        with patch('gr2launcher.brightness.initialize_led_pwm',side_effect=[OSError('Controller not ready'),62745]) as prepare:
            with self.assertRaisesRegex(OSError,'not ready'):self.lights.start_led_pwm()
            self.lights.request({});self.assertEqual(prepare.call_count,1)
            self.lights.tick(11.9);self.assertEqual(prepare.call_count,1)
            now[0]=12.;self.lights.tick(12.)
            self.assertEqual(prepare.call_count,2);self.assertIsNone(self.lights.pwm_retry_at)
            self.lights.tick(14.);self.assertEqual(prepare.call_count,2)
