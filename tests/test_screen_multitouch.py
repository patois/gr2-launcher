"""Independent contacts on the display diagnostic, including input loss."""
import unittest
from unittest.mock import patch
from gr2launcher.screen_test import ScreenTest
from gr2launcher.touch import Contacts, MultiContacts, Touch, EVENT
from gr2launcher.ui import Menu
class Display:
    def __init__(self):self.calls=[]
    def clear(self,*args):self.calls.append(('clear',)+args)
    def rect(self,*args):self.calls.append(('rect',)+args)
    def text(self,*args):self.calls.append(('text',)+args)


class ScreenMultitouchTests(unittest.TestCase):
    def screen(self):
        screen=ScreenTest(5);screen.index=8
        return screen

    def test_five_fingers_move_and_release_independently(self):
        screen=self.screen()
        for identity in range(5):screen.multi_contact('down',identity,100+identity*150,200)
        self.assertEqual(len(screen.contacts),5);self.assertEqual(screen.peak,5)
        self.assertEqual({c['number'] for c in screen.contacts.values()},set(range(5)))
        screen.multi_contact('move',2,500,350)
        self.assertEqual(screen.contacts[2]['position'],(500,350))
        self.assertEqual(screen.contacts[1]['position'],(250,200))
        screen.multi_contact('up',0,100,200)
        screen.multi_contact('move',4,900,400)
        self.assertEqual(len(screen.contacts),4)
        self.assertEqual(screen.contacts[4]['position'],(900,400))
        screen.multi_contact('down',99,200,300)
        self.assertEqual(screen.contacts[99]['number'],0)
        self.assertEqual(screen.peak,5)

    def test_trails_are_bounded_and_cancel_removes_markers(self):
        screen=self.screen();screen.multi_contact('down',1,100,200)
        for x in range(400):screen.multi_contact('move',1,x,300)
        self.assertEqual(len(screen.contacts[1]['trail']),80)
        screen.multi_contact('cancel',1,399,300)
        self.assertFalse(screen.contacts)
        screen.multi_contact('move',1,400,300);self.assertFalse(screen.contacts)

    def test_multifinger_navigation_gesture_cannot_change_pattern(self):
        screen=self.screen()
        screen.multi_contact('down',10,900,50);screen.contact('down',900,50)
        screen.multi_contact('down',20,500,300)
        screen.multi_contact('up',10,900,50)
        self.assertIsNone(screen.contact('up',900,50))
        screen.multi_contact('up',20,500,300)
        screen.multi_contact('down',30,900,50);screen.contact('down',900,50)
        self.assertEqual(screen.multi_contact('up',30,900,50),dict(type='screen-test',enabled=False))
        self.assertIsNone(screen.contact('up',900,50))

    def test_capacity_counter_and_all_finger_coordinates_are_drawn(self):
        screen=self.screen()
        for identity in range(5):screen.multi_contact('down',identity,100+identity*150,200)
        display=Display();screen.draw(display)
        text=[call[1] for call in display.calls if call[0]=='text']
        self.assertIn('TOUCHES 5 / 5   PEAK 5',text)
        for number in range(1,6):self.assertIn('FINGER '+str(number),text)
        screen.step();self.assertFalse(screen.contacts);self.assertEqual(screen.peak,0)

    def test_five_contact_frames_feed_the_screen_and_cancel_on_dropped_input(self):
        mapper=MultiContacts(True,[(0,1023),(0,599)],0);screen=self.screen()
        for slot in range(5):
            for code,value in ((47,slot),(57,slot+100),(53,slot*150+100),(54,300)):
                mapper.feed(3,code,value)
        for event in mapper.feed(0,0,0):screen.multi_contact(*event)
        self.assertEqual(len(screen.contacts),5)
        for event in mapper.feed(0,3,0):screen.multi_contact(*event)
        self.assertFalse(screen.contacts)

    def test_poll_preserves_contact_cancellations_across_resync(self):
        touch=Touch.__new__(Touch);touch.clock_offset=0
        touch.fd=9;touch.buffer=b'';touch.contact_events=[]
        touch.mapper=Contacts(True,[(0,1023),(0,599)],0)
        touch.multi_mapper=MultiContacts(True,[(0,1023),(0,599)],0)
        touch.multi_mapper.active={0:(17,(123,234)),1:(18,(345,456))}
        packets=EVENT.pack(0,0,0,3,0)+EVENT.pack(0,0,0,0,0)
        def resync():touch.contact_events=[]
        with patch('gr2launcher.touch.os.read',return_value=packets),patch.object(touch,'resync',side_effect=resync):
            touch.poll()
        self.assertEqual(touch.poll_contacts(),[('cancel',17,123,234),('cancel',18,345,456)])

    def test_legacy_navigation_stream_does_not_duplicate_contact_markers(self):
        screen=self.screen();screen.multi_contact('down',1,100,200)
        screen.contact('down',100,200);screen.contact('move',120,220)
        self.assertEqual(len(screen.contacts),1)
        self.assertIsNone(screen.position);self.assertFalse(screen.trail)
        screen.multi_contact('up',1,120,220);screen.contact('up',120,220)
        self.assertFalse(screen.contacts)


    def test_ui_routes_five_contacts_from_the_supervisor(self):
        import itertools,json,socket
        from gr2launcher.ui import run
        a,b=socket.socketpair()
        class Frames(Display):
            def __init__(self):super().__init__();self.frames=[];self.stage=0
            def events(self):
                stage=self.stage;self.stage+=1
                events={0:[('key',ord('t'),True)],1:[('touch','down',300,300)],
                        2:[('touch','up',300,300)],3:[('key',1073741904,True)],
                        6:[('key',27,True)],7:[('key',27,True)],8:[('quit',)]}
                if stage==4:
                    for i in range(5):
                        message=dict(type='touch_contact',event=['down',i,100+i*150,300])
                        b.sendall((json.dumps(message)+'\n').encode())
                return events.get(stage,[])
            def present(self):self.frames.append(self.calls);self.calls=[]
            def close(self):pass
        display=Frames()
        b.sendall((json.dumps(dict(type='config',countdown_seconds=0,touch_rotation=0,contact_capacity=5))+'\n').encode())
        try:
            with patch('gr2launcher.ui.SDL',return_value=display), \
                 patch('gr2launcher.ui.time.monotonic',side_effect=itertools.count(100,.1)), \
                 patch('gr2launcher.ui.time.sleep'):
                self.assertEqual(run(fd=a.detach()),0)
            self.assertTrue(any(('text','TOUCHES 5 / 5   PEAK 5',320,560,2,(71,210,197)) in frame for frame in display.frames))
        finally:a.close();b.close()


if __name__=='__main__':unittest.main()
