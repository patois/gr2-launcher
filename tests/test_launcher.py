import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from gr2launcher.discovery import DEFAULTS, discover, load_config, read_manifest, storage_roots
from gr2launcher.hardware import Decoder, Quadrature
from gr2launcher.ui import Menu
from gr2launcher.supervisor import Channel, child_environment
from gr2launcher.bridge import Bridge
from gr2launcher.touch import Contacts, transform

IDLE=(1<<64)-1


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def app(self,root,name='demo',**updates):
        directory=root/name;directory.mkdir(parents=True,exist_ok=True)
        data=dict(id=name,name=name,command=['/bin/sh','app.sh'],boot_compatible=True)
        data.update(updates)
        (directory/'gr2-app.json').write_text(json.dumps(data))
        return directory
    def test_dynamic_add_remove_and_usb_priority(self):
        internal=self.root/'internal';usb=self.root/'usb'
        self.app(internal);self.app(usb,name='demo',description='USB copy')
        roots=[(internal,'Internal',0),(usb,'USB',1)]
        apps,errors=discover(roots)
        self.assertFalse(errors);self.assertEqual(apps[0].source,'USB')
        (usb/'demo/gr2-app.json').unlink()
        self.assertEqual(discover(roots)[0][0].source,'Internal')
        self.app(usb,name='game',kind='game')
        self.assertEqual(len(discover(roots)[0]),2)
    def test_reject_unsafe_and_incomplete_entries(self):
        for updates in ({'id':'stock'},{'boot_compatible':False},{'command':'sh app.sh'},
                        {'command':['../outside']},{'cwd':'../../'},
                        {'env':{'BAD-NAME':'x'}},{'controls':'unknown'},{'unknown':1}):
            with self.subTest(updates=updates):
                directory=self.app(self.root,**updates)
                with self.assertRaises((ValueError,OSError)):read_manifest(directory,'Test')
    def test_symlink_directory_and_manifest_escape(self):
        outside=self.app(self.root/'outside')
        root=self.root/'apps';root.mkdir()
        (root/'link').symlink_to(outside,target_is_directory=True)
        self.assertEqual(discover([(root,'USB',1)]),([],[]))
        app=root/'app';app.mkdir();(app/'gr2-app.json').symlink_to(outside/'gr2-app.json')
        self.assertEqual(len(discover([(root,'USB',1)])[1]),1)
    def test_bad_manifest_does_not_hide_good(self):
        self.app(self.root,'good');bad=self.app(self.root,'bad')
        (bad/'gr2-app.json').write_text('{')
        apps,errors=discover([(self.root,'Test',0)])
        self.assertEqual([a.id for a in apps],['good']);self.assertEqual(len(errors),1)
    def test_native_analog_feed_requires_event_channel(self):
        directory=self.app(self.root,input_analog=True)
        with self.assertRaises(ValueError):read_manifest(directory,'Test')
        directory=self.app(self.root,input_events=True,input_analog=True,controls='none')
        app=read_manifest(directory,'Test')
        self.assertTrue(app.input_events);self.assertTrue(app.input_analog)
    def test_volume_profiles_preserve_legacy_native_apps(self):
        directory=self.app(self.root)
        self.assertEqual(read_manifest(directory,'Test').volume,'alsa')
        directory=self.app(self.root,input_events=True,input_analog=True)
        self.assertEqual(read_manifest(directory,'Test').volume,'app')
        directory=self.app(self.root,volume='native')
        with self.assertRaises(ValueError):read_manifest(directory,'Test')
        directory=self.app(self.root,input_events=True,input_analog=True,volume='native')
        self.assertEqual(read_manifest(directory,'Test').volume,'native')
        directory=self.app(self.root,volume='unsupported')
        with self.assertRaises(ValueError):read_manifest(directory,'Test')
    def test_config_heuristics_and_bounds(self):
        path=self.root/'config.json'
        self.assertEqual(load_config(path),DEFAULTS)
        for data in ({'countdown_seconds':-1},{'platform':'guess'},{'extra_app_roots':['relative']},
                     {'recovery_seconds':float('nan')},{'future_option':1}):
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):load_config(path)
    def test_actual_mount_and_usb_topology_required(self):
        sys=self.root/'sys';sys.mkdir()
        device=self.root/'devices/platform/usb1/1-1/block/sda/sda1';device.mkdir(parents=True)
        (sys/'8:1').symlink_to(device)
        mountinfo=self.root/'mountinfo'
        mountinfo.write_text('1 0 179:3 / /media/internal rw - btrfs /dev/mmcblk0p3 rw\n'
                            '2 0 8:1 / /media/USB\\040STICK rw - vfat /dev/sda1 rw\n'
                            '3 0 8:9 / /media/not-usb rw - ext4 /dev/sdb1 rw\n')
        roots=storage_roots(DEFAULTS,mountinfo,sys)
        self.assertEqual([(str(r[0]),r[1]) for r in roots],
                         [('/media/internal/apps','Internal'),('/media/USB STICK/apps','USB')])
    def test_scummvm_subdirectories_are_not_scanned(self):
        app=self.root/'scummvm';(app/'current/bin').mkdir(parents=True)
        (app/'.scummvm-gr2').touch();(app/'current/bin/scummvm').touch()
        data=self.root/'data';(data/'config').mkdir(parents=True);(data/'games/monkey').mkdir(parents=True)
        (app/'data-dir').write_text(str(data))
        (data/'config/scummvm.ini').write_text('[scummvm]\n[monkey]\npath=monkey\ndescription=Monkey Island\n')
        apps,errors=discover([(self.root,'USB',1)])
        self.assertFalse(errors);self.assertEqual(apps,[])
        self.app(self.root,'scummvm',command=['/bin/sh','launch.sh'])
        apps,errors=discover([(self.root,'USB',1)])
        self.assertFalse(errors);self.assertEqual([a.id for a in apps],['scummvm'])


class InputTests(unittest.TestCase):
    def test_touch_scaling_rotation(self):
        self.assertEqual(transform(0,0,0),(0,0));self.assertEqual(transform(1,1,0),(1023,599))
        self.assertEqual(transform(0,0,180),(1023,599))
        self.assertEqual(transform(0,0,90),(0,599))
    def test_touch_contact_owner_and_release_position(self):
        touch=Contacts(True,[(0,1023),(0,599)],0)
        for code,value in [(47,0),(57,1),(53,123),(54,321)]:touch.feed(3,code,value)
        self.assertEqual(touch.feed(0,0,0),[('down',123,321)])
        for code,value in [(47,1),(57,2),(53,800),(54,500)]:touch.feed(3,code,value)
        self.assertFalse(touch.feed(0,0,0))
        touch.feed(3,47,0);touch.feed(3,57,-1)
        self.assertEqual(touch.feed(0,0,0),[('up',123,321)])
        self.assertFalse(touch.feed(0,0,0))  # Second finger cannot steal ownership.
        touch.feed(3,47,1);touch.feed(3,57,-1);touch.feed(0,0,0)
        self.assertFalse(touch.blocked)
    def test_touch_dropped_frame_cancels(self):
        touch=Contacts(False,[(0,1023),(0,599)],0)
        touch.feed(3,0,10);touch.feed(3,1,20);touch.feed(1,330,1)
        self.assertEqual(touch.feed(0,0,0),[('down',10,20)])
        self.assertEqual(touch.feed(0,3,0),[('cancel',10,20)])
    def test_quadrature_complete_steps_and_invalid_jumps(self):
        q=Quadrature(0,4)
        self.assertEqual([q.update(i) for i in [1,3,2,0]],[0,0,0,1])
        self.assertEqual([q.update(i) for i in [2,3,1,0]],[0,0,0,-1])
        self.assertEqual(q.update(3),0);self.assertEqual(q.accumulated,0)
    def test_debounce_and_startup_held_buttons(self):
        d=Decoder(IDLE^4,0)
        self.assertFalse(d.poll(IDLE,1));self.assertFalse(d.poll(IDLE,1.02))
        self.assertFalse(d.poll(IDLE^4,2))
        self.assertIn(('button','PLAY',True),d.poll(IDLE^4,2.02))
        self.assertFalse(d.poll(IDLE,3));self.assertIn(('button','PLAY',False),d.poll(IDLE,3.02))
    def test_recovery_requires_hold_and_suppresses_button_releases(self):
        d=Decoder(IDLE,0,3)
        d.poll(IDLE^6,1);d.poll(IDLE^6,1.02)
        self.assertFalse(d.poll(IDLE^6,3.9))
        self.assertEqual(d.poll(IDLE^6,4.1),[('recovery','launcher',None)])
        self.assertFalse(d.poll(IDLE^6,5))
        d.poll(IDLE,6);self.assertFalse(d.poll(IDLE,6.02))
    def test_shift_selects_stock_and_restarts_hold_timer(self):
        d=Decoder(IDLE,0,3)
        d.poll(IDLE^6,1);d.poll(IDLE^6,1.02)
        d.poll(IDLE^22,3);d.poll(IDLE^22,3.02)
        self.assertNotIn(('recovery','stock',None),d.poll(IDLE^22,4.1))
        self.assertEqual(d.poll(IDLE^22,6.1),[('recovery','stock',None)])
    def test_second_recovery_after_release(self):
        d=Decoder(IDLE,0,1)
        d.poll(IDLE^6,1);d.poll(IDLE^6,1.02);d.poll(IDLE^6,2.1)
        d.poll(IDLE,3);d.poll(IDLE,3.02)
        d.poll(IDLE^22,4);d.poll(IDLE^22,4.02)
        self.assertIn(('recovery','stock',None),d.poll(IDLE^22,5.1))
    def test_startup_held_combo_does_not_trigger_recovery(self):
        d=Decoder(IDLE^6,0,1)
        self.assertFalse(d.poll(IDLE^6,10))


class MenuTests(unittest.TestCase):
    def test_tools_separate_from_app_catalog(self):
        m=Menu([]);self.assertFalse(m.apps);self.assertIn('tools',m.ids())
        self.assertEqual(m.tap(900,50),'tools')
        m.tools=True;m.panel(('turn','RIGHT8',-1));m.panel(('button','SHIFT',True))
        self.assertEqual(m.turns['RIGHT8'],-1);self.assertTrue(m.buttons['SHIFT'])
        self.assertEqual(m.tap(900,50),'back')
    def test_countdown_cancel_selection_refresh_and_pages(self):
        apps=[dict(id=str(i),name='App '+str(i),source='Test') for i in range(10)]
        m=Menu(apps,8);self.assertIsNotNone(m.deadline)
        m.move(1);self.assertIsNone(m.deadline);self.assertEqual(m.selected,'0')
        m.tap(940,480);self.assertEqual(m.selected,'4')
        self.assertEqual([a['id'] for a,_ in m.cards()],['4','5','6','7'])
        m.update(apps[5:]);self.assertEqual(m.selected,'stock')
    def test_touch_select_then_start(self):
        m=Menu([dict(id='app',name='App',source='Test')])
        self.assertIsNone(m.tap(80,260));self.assertEqual(m.selected,'app')
        self.assertEqual(m.tap(900,540),'app')
        self.assertIsNone(m.tap(60,140));self.assertEqual(m.tap(60,140),'stock')


class FakeDevice:
    def __init__(self,mouse=False):self.events=[];self.closed=False;self.x,self.y=512,300
    def emit(self,events):self.events+=events
    def close(self):self.closed=True


class BridgeTests(unittest.TestCase):
    @patch('gr2launcher.bridge.Device',FakeDevice)
    def test_shared_keys_not_released_by_other_buttons(self):
        bridge=Bridge('keyboard');device=bridge.keyboard
        bridge.hold('A','ENTER',True);bridge.hold('B','ENTER',True)
        bridge.hold('A','ENTER',False)
        self.assertEqual(device.events,[(1,28,1)])
        bridge.close();self.assertEqual(device.events[-1],(1,28,0));self.assertTrue(device.closed)
    @patch('gr2launcher.bridge.Device',FakeDevice)
    def test_mouse_combo_and_deferred_recovery_keys(self):
        bridge=Bridge('mouse');keyboard,mouse=bridge.keyboard,bridge.mouse
        bridge.event(('button','PLAY',True));self.assertFalse(keyboard.events)
        bridge.event(('button','SETTINGS',True));bridge.event(('button','SETTINGS',False))
        self.assertEqual(keyboard.events,[(1,29,1),(1,63,1),(1,63,0),(1,29,0)])
        bridge.event(('button','OP_PUSH',True));self.assertEqual(mouse.events[-1],(1,272,1))
        bridge.close();self.assertEqual(mouse.events[-1],(1,272,0))


class ProtocolTests(unittest.TestCase):
    def test_fragmented_messages_and_eof(self):
        a,b=socket.socketpair();channel=Channel(a)
        try:
            b.sendall(b'{"type":"pi');self.assertEqual(channel.poll(),[])
            b.sendall(b'ng"}\n');self.assertEqual(channel.poll(),[{'type':'ping'}])
            channel.send({'type':'shutdown'});channel.poll()
            self.assertEqual(json.loads(b.recv(1024)),{'type':'shutdown'})
            b.close()
            with self.assertRaises(RuntimeError):channel.poll()
        finally:a.close();b.close()
    def test_app_never_inherits_boot_protocol(self):
        with patch.dict(os.environ,GR2_BOOT_STATUS_FD='9',GR2_BOOT_PROTOCOL='1'):
            self.assertNotIn('GR2_BOOT_STATUS_FD',child_environment({'GR2_BOOT_STATUS_FD':'10'}))


if __name__=='__main__':unittest.main()
