"""Saved order and gesture tests independent of physical input devices."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gr2launcher.discovery import App
from gr2launcher.favourites import Favourites
from gr2launcher.ui import Menu


class SavedOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'favourites.json'
        self.apps=[App(str(i),'App '+str(i),'','Test',self.path.parent,
                       ['/bin/true'],{},self.path.parent) for i in range(6)]

    def ids(self,prefs,apps=None):
        return [app['id'] for app in prefs.catalog(self.apps if apps is None else apps)]

    def test_legacy_favourites_migrate_and_order_survives_reload(self):
        self.path.write_text('["4", "5"]')
        prefs=Favourites(self.path)
        self.assertTrue(prefs.move('5','4',False,self.apps))
        self.assertEqual(self.ids(Favourites(self.path)),['5','4','0','1','2','3'])
        prefs.toggle('4')
        self.assertEqual(Favourites(self.path).ids,{'5'})
        self.assertEqual(self.ids(Favourites(self.path)),['5','4','0','1','2','3'])

    def test_before_after_unplug_replug_and_new_apps(self):
        prefs=Favourites(self.path)
        self.assertTrue(prefs.move('5','0',False,self.apps))
        self.assertTrue(prefs.move('2','3',True,self.apps))
        self.assertEqual(self.ids(prefs),['5','0','1','3','2','4'])
        prefs=Favourites(self.path)
        self.assertEqual(self.ids(prefs,self.apps[:5]),['0','1','3','2','4'])
        self.assertEqual(self.ids(prefs),['5','0','1','3','2','4'])
        new=App('new','A New App','','USB',self.path.parent,['/bin/true'],{},self.path.parent)
        self.assertEqual(self.ids(prefs,[new]+self.apps),['5','0','1','3','2','4','new'])

    def test_missing_apps_are_retained_when_another_move_is_saved(self):
        prefs=Favourites(self.path);prefs.move('5','0',False,self.apps)
        prefs.move('2','1',False,self.apps[:5])
        self.assertEqual(self.ids(Favourites(self.path)),['5','0','2','1','3','4'])

    def test_failed_save_and_invalid_cross_group_drop_do_not_change_order(self):
        prefs=Favourites(self.path);prefs.toggle('0')
        before=self.path.read_bytes()
        for identity,target,after in [('0','1',False),('unknown','1',False),('2','2',False),('2','1',1)]:
            self.assertFalse(prefs.move(identity,target,after,self.apps))
        self.assertEqual(self.path.read_bytes(),before)
        with patch('gr2launcher.favourites.os.replace',side_effect=OSError('read only')):
            self.assertFalse(prefs.move('2','1',False,self.apps))
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(prefs.order,[])
        self.assertIn('SAVE',prefs.error)

    def test_malformed_new_schema_does_not_apply_partial_preferences(self):
        for data in ({'favourites':['0'],'order':['../bad']},
                     {'favourites':['0'],'order':'0'}, {'favourites':['0']},
                     {'favourites':[],'order':[],'other':True}):
            self.path.write_text(json.dumps(data));prefs=Favourites(self.path)
            self.assertFalse(prefs.ids);self.assertFalse(prefs.order)
            self.assertIn('READ',prefs.error)


class ArrangeGestureTests(unittest.TestCase):
    def menu(self):
        return Menu([dict(id=str(i),name='App '+str(i),source='Test') for i in range(10)])

    def test_enter_drop_and_exit(self):
        menu=self.menu()
        self.assertEqual(menu.tap(690,540),'arrange')
        menu.toggle_arrange();self.assertTrue(menu.arrange)
        self.assertIsNone(menu.contact('down',90,260))
        self.assertEqual(menu.drag,'0')
        menu.contact('move',600,310)
        self.assertEqual(menu.contact('up',600,310),dict(type='reorder',id='0',target='1',after=True))
        self.assertIsNone(menu.drag)
        self.assertEqual(menu.tap(900,540),'arrange')
        menu.toggle_arrange();self.assertFalse(menu.arrange)

    def test_grip_below_star_starts_a_drag(self):
        menu=self.menu();menu.toggle_arrange()
        menu.contact('down',470,305)
        self.assertEqual(menu.drag,'0')
        self.assertEqual(menu.contact('up',600,245),dict(type='reorder',id='0',target='1',after=True))

    def test_edge_hold_advances_pages_without_wrapping(self):
        menu=self.menu();menu.toggle_arrange()
        menu.contact('down',90,260,0)
        menu.contact('move',990,300,1)
        self.assertFalse(menu.tick(1.69));self.assertTrue(menu.tick(1.71))
        self.assertEqual(menu.page(),1);self.assertEqual(menu.drag,'0')
        self.assertTrue(menu.tick(2.42));self.assertEqual(menu.page(),2)
        self.assertFalse(menu.tick(3.2));self.assertEqual(menu.page(),2)
        menu.contact('move',20,300,4);self.assertTrue(menu.tick(4.71))
        self.assertEqual(menu.page(),1)
        self.assertEqual(menu.contact('up',80,240),dict(type='reorder',id='0',target='4',after=True))

    def test_cancel_outside_and_cross_group_drops(self):
        menu=self.menu();menu.apps[1]['favourite']=True;menu.toggle_arrange()
        menu.contact('down',90,260)
        self.assertIsNone(menu.contact('up',600,250))
        menu.contact('down',90,260);self.assertIsNone(menu.contact('up',500,100))
        menu.contact('down',90,260);menu.contact('cancel',0,0)
        self.assertIsNone(menu.contact('up',600,310));self.assertIsNone(menu.drag)

    def test_star_tap_and_refresh_while_dragging(self):
        menu=self.menu();menu.toggle_arrange()
        menu.contact('down',470,250);self.assertIsNone(menu.drag)
        self.assertEqual(menu.contact('up',470,250),dict(type='favourite',id='0'))
        menu.contact('down',90,260);menu.update(menu.apps[1:])
        self.assertIsNone(menu.drag)
        self.assertIsNone(menu.contact('up',600,310))

    def test_normal_touch_selects_then_launches_and_slide_does_not_launch(self):
        menu=self.menu()
        menu.contact('down',80,260);self.assertIsNone(menu.contact('up',80,260))
        self.assertEqual(menu.selected,'0')
        menu.contact('down',80,260);self.assertEqual(menu.contact('up',80,260),'0')
        menu.contact('down',80,260);self.assertIsNone(menu.contact('up',180,260))
        menu.rotation=180
        menu.contact('down',1023-80,599-260)
        self.assertEqual(menu.contact('up',1023-80,599-260),'0')


    def test_first_slot_accepts_the_upper_middle_and_lower_part_of_card(self):
        for y in (240,278,318):
            menu=self.menu();menu.toggle_arrange()
            menu.contact('down',600,365)
            self.assertEqual(menu.contact('up',80,y),dict(type='reorder',id='3',target='0',after=False))

    def test_cancel_button_returns_an_explicit_action(self):
        menu=self.menu();menu.toggle_arrange()
        self.assertEqual(menu.tap(690,540),dict(type='arrange-cancel'))


class UIRuntimeTests(unittest.TestCase):
    def test_drag_protocol_persistence_and_no_launch_during_arrange(self):
        import os
        import select
        import socket
        import subprocess
        import sys
        import time
        from gr2launcher.graphics import ctypes_path
        try:ctypes_path()
        except RuntimeError as error:self.skipTest(str(error))
        root=Path(__file__).resolve().parents[1]
        a,b=socket.socketpair()
        process=subprocess.Popen([sys.executable,'-I',str(root/'launcher.py'),'--ui-fd',str(b.fileno())],
                                 pass_fds=(b.fileno(),),env=dict(os.environ,SDL_VIDEODRIVER='dummy'),
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        b.close();buffer=b''
        def send(message):a.sendall((json.dumps(message)+'\n').encode())
        def receive(kind):
            nonlocal buffer
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                while b'\n' in buffer:
                    line,buffer=buffer.split(b'\n',1);msg=json.loads(line)
                    self.assertNotEqual(msg['type'],'choose','App launched while arranging')
                    if msg['type']==kind:return msg
                if select.select([a],[],[],.1)[0]:
                    data=a.recv(65536)
                    self.assertTrue(data,'UI exited before responding')
                    buffer+=data
            self.fail('UI did not respond with '+kind)
        def touch(kind,x,y):send(dict(type='touch',event=[kind,x,y]))
        try:
            with tempfile.TemporaryDirectory() as name:
                prefs=Favourites(Path(name)/'favourites.json')
                apps=[App(str(i),'App '+str(i),'','Test',Path(name),['/bin/true'],{},Path(name)) for i in range(6)]
                send(dict(type='config',countdown_seconds=0,touch_rotation=0))
                send(dict(type='apps',apps=prefs.catalog(apps)))
                receive('ready')
                touch('down',690,540);touch('up',690,540)
                self.assertEqual(receive('arrange'),dict(type='arrange',action='begin'))
                draft=prefs.draft()
                send(dict(type='arrange',enabled=True))
                send(dict(type='activate'))
                touch('down',80,260);touch('move',990,300)
                # Wait for the next UI heartbeat after the edge dwell.
                receive('ping');time.sleep(.8)
                touch('move',80,245);touch('up',80,245)
                action=receive('reorder')
                self.assertEqual(action,dict(type='reorder',id='0',target='4',after=True))
                self.assertTrue(draft.move(action['id'],action['target'],action['after'],apps))
                self.assertFalse(prefs.path.exists())
                self.assertEqual([app['id'] for app in draft.catalog(apps)],['1','2','3','4','0','5'])
                send(dict(type='apps',apps=draft.catalog(apps)))
                # Star in Arrange emits only a preference request.
                touch('down',470,250);touch('up',470,250)
                self.assertEqual(receive('favourite'),dict(type='favourite',id='0'))
                draft.toggle('0');send(dict(type='apps',apps=draft.catalog(apps)))
                touch('down',900,540);touch('up',900,540)
                self.assertEqual(receive('arrange'),dict(type='arrange',action='commit'))
                self.assertTrue(prefs.save(draft.ids,draft.order))
                send(dict(type='arrange',enabled=False));send(dict(type='apps',apps=prefs.catalog(apps)))
                self.assertEqual(Favourites(prefs.path).ids,{'0'})
                # A second Arrange session can be cancelled without saving changes.
                saved=prefs.path.read_bytes()
                touch('down',690,540);touch('up',690,540)
                self.assertEqual(receive('arrange'),dict(type='arrange',action='begin'))
                send(dict(type='arrange',enabled=True))
                touch('down',690,540);touch('up',690,540)
                self.assertEqual(receive('arrange'),dict(type='arrange',action='cancel'))
                send(dict(type='arrange',enabled=False));send(dict(type='apps',apps=prefs.catalog(apps)))
                self.assertEqual(prefs.path.read_bytes(),saved)
                self.assertIsNone(process.poll())
        finally:
            if process.poll() is None:
                try:send(dict(type='shutdown'))
                except OSError:pass
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill();process.wait()
            a.close();process.stdout.close();process.stderr.close()


if __name__=='__main__':unittest.main()
