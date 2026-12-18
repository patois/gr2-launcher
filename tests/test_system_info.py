"""System counters and navigation across the Tools overview and subpages."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from gr2launcher.system_info import SystemInfo
from gr2launcher.ui import Menu


class SystemInfoTests(unittest.TestCase):
    def test_cpu_delta_memory_and_refresh_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            proc=Path(directory)
            (proc/'stat').write_text('cpu  100 0 100 700 100 0 0 0 50 0\n')
            (proc/'meminfo').write_text('MemTotal: 2048 kB\nMemAvailable: 1536 kB\nMemFree: 128 kB\n')
            (proc/'uptime').write_text('3661.25 9000\n')
            info=SystemInfo(proc)
            with patch('gr2launcher.system_info.storage_roots',return_value=[]):
                self.assertTrue(info.sample(10));self.assertIsNone(info.values['cpu'])
                self.assertEqual(info.values['ram'],(512*1024,2048*1024))
                self.assertEqual(info.values['uptime'],3661)
                (proc/'stat').write_text('cpu  110 0 110 750 130 0 0 0 60 0\n')
                self.assertFalse(info.sample(10.5))
                self.assertTrue(info.sample(11));self.assertEqual(info.values['cpu'],20)
                info.sample(20);self.assertIsNone(info.values['cpu'])
                (proc/'stat').write_text('cpu 0 0 0 0 0 0 0 0\n')
                info.sample(21);self.assertIsNone(info.values['cpu'])

    def test_missing_counters_and_unmounted_storage_are_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            info=SystemInfo(Path(directory))
            with patch('gr2launcher.system_info.storage_roots',side_effect=OSError):info.sample(1)
            for key in ('cpu','ram','uptime'):self.assertIsNone(info.values[key])
            self.assertEqual(info.values['storage'],[])

    def test_storage_uses_mounted_volume_not_apps_directory(self):
        from types import SimpleNamespace
        info=SystemInfo(Path('/nonexistent'))
        with patch('gr2launcher.system_info.storage_roots',return_value=[(Path('/media/disk/apps'),'USB',1)]), \
             patch('gr2launcher.system_info.os.statvfs',return_value=SimpleNamespace(f_blocks=100,f_bavail=40,f_frsize=1024)) as stat:
            info.sample(1)
        stat.assert_called_once_with(Path('/media/disk'))
        self.assertEqual(info.values['storage'],[('USB',40960,102400)])


class ToolsNavigationTests(unittest.TestCase):
    def test_touch_op_selection_and_activation_leave_apps_alone(self):
        menu=Menu(countdown=8);menu.tools=True
        for y,action in ((150,dict(type='input-open')),(280,dict(type='screen-test',enabled=True)),(410,dict(type='files-open'))):
            self.assertEqual(menu.tap(300,y),action)
        self.assertIsNone(menu.deadline);self.assertEqual(menu.selected,'stock')
        menu.op_sign=-1
        menu.panel(('turn','OP',-1));self.assertEqual(menu.tool_index,3)
        self.assertEqual(menu.panel(('button','OP_PUSH',False)),dict(type='usb-open'))
        menu.panel(('turn','OP',-1));self.assertEqual(menu.tool_index,0)
        self.assertIsNone(menu.panel(('button','PLAY',True)))
        self.assertEqual(menu.panel(('button','PLAY',False)),dict(type='input-open'))
        menu.op_sign=1;menu.panel(('turn','OP',1))
        self.assertEqual(menu.panel(('button','OP_PUSH',False)),dict(type='screen-test',enabled=True))

    def test_file_browser_op_direction_matches_overview(self):
        from gr2launcher.file_browser import FileBrowser
        menu=Menu();menu.tools=True;menu.files=FileBrowser()
        menu.files.volumes=[dict(entries=[dict(folder=str(i)) for i in range(3)])]
        menu.op_sign=-1
        menu.panel(('turn','OP',-1));self.assertEqual(menu.files.index,1)
        menu.panel(('turn','OP',1));self.assertEqual(menu.files.index,0)
        menu.op_sign=1
        menu.panel(('turn','OP',1));self.assertEqual(menu.files.index,1)
        menu.panel(('turn','OP',-1));self.assertEqual(menu.files.index,0)
        menu.panel(('button','PLAY',False));self.assertEqual(menu.files.index,0)
        self.assertEqual(menu.panel(('button','PRESET',False)),dict(type='files-close'))

    def test_input_check_keeps_panel_controls_diagnostic(self):
        menu=Menu();menu.tools=True;menu.input_check=True
        menu.panel(('turn','OP',3))
        self.assertEqual(menu.tool_index,0);self.assertEqual(menu.turns['OP'],3)
        self.assertIsNone(menu.panel(('button','PRESET',False)))
        self.assertEqual(menu.tap(900,50),dict(type='input-close'))
        self.assertIsNone(menu.tap(300,300));self.assertIn('TOUCH',menu.last_input)

    def test_ui_keyboard_opens_input_returns_to_overview_then_apps(self):
        import itertools,json,socket
        from gr2launcher.ui import run
        from test_screen_test import Display
        class Frames(Display):
            def __init__(self):
                super().__init__();self.frames=[]
                self.inputs=iter([
                    [('key',ord('t'),True)], [('key',13,True)],
                    [('key',27,True)], [('key',27,True)], [('quit',)]])
            def events(self):return next(self.inputs)
            def present(self):self.frames.append(self.calls);self.calls=[]
            def close(self):pass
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
            self.assertEqual([msg for msg in messages if msg['type']=='choose'],[dict(type='choose',id='stock')])
            self.assertEqual([msg for msg in messages if msg['type']=='tools'],
                             [dict(type='tools',enabled=True),dict(type='tools',enabled=False)])
            titles=[[call[1] for call in frame if call[0]=='text'] for frame in display.frames]
            self.assertIn('TOOLS',titles[0]);self.assertIn('BUTTONS',titles[1])
            self.assertIn('TOOLS',titles[2]);self.assertIn('APPLICATION LAUNCHER',titles[3])
        finally:a.close();b.close()
