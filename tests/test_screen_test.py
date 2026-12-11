"""Screen-pattern navigation, pure fields and touch feedback."""
import unittest
from gr2launcher.screen_test import PATTERNS, SOLIDS, ScreenTest
from gr2launcher.ui import Menu


class Display:
    def __init__(self):self.calls=[]
    def clear(self,*args):self.calls.append(('clear',)+args)
    def rect(self,*args):self.calls.append(('rect',)+args)
    def text(self,*args):self.calls.append(('text',)+args)


class ScreenTestTests(unittest.TestCase):
    def test_solid_patterns_cover_every_pixel_without_overlay(self):
        screen=ScreenTest()
        for index,color in SOLIDS.items():
            screen.index=index;display=Display();screen.draw(display)
            self.assertEqual(display.calls,[('clear',color)])

    def test_navigation_wraps_and_back_works_on_every_pattern(self):
        screen=ScreenTest();screen.step(-1)
        self.assertEqual(screen.index,len(PATTERNS)-1)
        screen.step();self.assertEqual(screen.index,0)
        for index in range(len(PATTERNS)):
            screen.index=index
            self.assertEqual(screen.tap(900,50),dict(type='screen-test',enabled=False))
            self.assertEqual(screen.index,index)
        screen.index=0
        screen.tap(500,300);self.assertEqual(screen.index,1)
        screen.tap(100,300);self.assertEqual(screen.index,0)

    def test_touch_pattern_tracks_drag_without_advancing(self):
        screen=ScreenTest();screen.index=8
        screen.contact('down',100,200)
        for x in range(300):screen.contact('move',x,300)
        self.assertIsNone(screen.contact('up',400,350))
        self.assertEqual(screen.position,(400,350));self.assertEqual(len(screen.trail),160)
        self.assertEqual(screen.index,8)
        screen.contact('move',900,500);self.assertEqual(screen.position,(400,350))
        screen.contact('down',900,550);screen.contact('cancel',900,550)
        screen.contact('up',900,550);self.assertEqual(screen.index,8)
        screen.contact('down',900,550);screen.contact('up',900,550)
        self.assertEqual(screen.index,0);self.assertFalse(screen.trail)
        self.assertIsNone(screen.position)

    def test_bars_grayscale_and_grid_draw_expected_patterns(self):
        screen=ScreenTest();display=Display();screen.draw(display)
        bands=[call for call in display.calls if call[0]=='rect' and call[3:5]==(128,600)]
        self.assertEqual(len(bands),8)
        screen.index=6;display=Display();screen.draw(display)
        shades=[call[-1] for call in display.calls if call[0]=='rect' and call[3:5]==(64,600)]
        self.assertEqual(shades[0],(0,0,0));self.assertEqual(shades[-1],(255,255,255))
        self.assertEqual(len(shades),16)
        screen.index=7;display=Display();screen.draw(display)
        self.assertIn(('rect',0,0,1024,600,(255,255,255),True),display.calls)

    def test_tools_entry_and_panel_controls_do_not_select_an_app(self):
        menu=Menu([dict(id='demo',name='Demo',source='Test')],8);menu.tools=True
        self.assertEqual(menu.tap(300,300),dict(type='screen-test',enabled=True))
        self.assertIsNone(menu.deadline)
        menu.screen=ScreenTest()
        menu.panel(('button','PLAY',True));self.assertEqual(menu.screen.index,0)
        menu.panel(('button','PLAY',False));self.assertEqual(menu.screen.index,1)
        menu.panel(('turn','OP',-1));self.assertEqual(menu.screen.index,0)
        self.assertEqual(menu.selected,'stock')
        menu.screen.index=8;menu.rotation=180
        menu.contact('down',1023-123,599-321)
        menu.contact('up',1023-123,599-321)
        self.assertEqual(menu.screen.position,(123,321))
        menu.contact('down',1023-900,599-50)
        self.assertEqual(menu.contact('up',1023-900,599-50),dict(type='screen-test',enabled=False))


    def test_ui_screen_test_returns_to_tools_without_launching_an_app(self):
        import itertools,json,socket
        from unittest.mock import patch
        from gr2launcher.ui import run
        class Frames(Display):
            def __init__(self):
                super().__init__();self.frames=[];self.closed=False
                self.inputs=iter([
                    [('key',ord('t'),True)],
                    [('touch','down',300,300)],
                    [('touch','up',300,300)],
                    [('key',13,True)],
                    [('key',27,True)],
                    [('key',27,True)],
                    [('quit',)],
                ])
            def events(self):return next(self.inputs)
            def present(self):self.frames.append(self.calls);self.calls=[]
            def close(self):self.closed=True
        display=Frames();a,b=socket.socketpair()
        try:
            with patch('gr2launcher.ui.SDL',return_value=display), \
                 patch('gr2launcher.ui.time.monotonic',side_effect=itertools.count(100,.1)), \
                 patch('gr2launcher.ui.time.sleep'):
                self.assertEqual(run(fd=a.detach()),0)
            data=b''
            while True:
                chunk=b.recv(65536)
                if not chunk:break
                data+=chunk
            messages=[json.loads(line) for line in data.splitlines()]
            self.assertEqual([msg for msg in messages if msg['type']=='tools'],
                             [dict(type='tools',enabled=True),dict(type='tools',enabled=False)])
            self.assertEqual([msg for msg in messages if msg['type']=='choose'],[dict(type='choose',id='stock')])
            self.assertFalse(any(msg['type']=='screen-test' for msg in messages))
            self.assertIn([('clear',(0,0,0))],display.frames)
            self.assertTrue(display.closed)
        finally:a.close();b.close()


if __name__=='__main__':unittest.main()
