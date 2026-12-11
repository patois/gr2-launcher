"""App lifecycle and safe-eject behavior using disposable storage trees."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from gr2launcher.discovery import discover, read_manifest
from gr2launcher.file_manager import FileManager
from gr2launcher.file_browser import FileBrowser
from gr2launcher.ui import Menu


class FileManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.internal=self.base/'internal/apps';self.usb=self.base/'usb/apps'
        for path in (self.internal,self.usb):path.mkdir(parents=True)
        self.manager=FileManager({},self.base/'launcher')
        self.addCleanup(self.manager.executor.shutdown)
        self.mounts=[(self.internal.parent,'8:0','1'),(self.usb.parent,'8:1','2')]
        self.addCleanup(patch.stopall)
        patch('gr2launcher.file_manager.storage_roots',return_value=[(self.internal,'Internal',0),(self.usb,'USB',1)]).start()
        patch('gr2launcher.file_manager.mounts',side_effect=lambda:list(self.mounts)).start()
        patch('gr2launcher.file_manager.os.sync').start()
        self.app=self.usb/'demo';self.app.mkdir()
        (self.app/'run').write_text('#!/bin/sh\nexit 0\n');(self.app/'run').chmod(0o755)
        (self.app/'save.dat').write_bytes(b'precious save\0data')
        (self.app/'gr2-app.json').write_text(json.dumps(dict(id='demo',name='Demo',command=['run'],boot_compatible=True)))

    def request(self,action,**kw):
        return dict(action=action,root=str(self.usb),folder='demo',target=str(self.internal),**kw)

    def test_install_move_and_uninstall_keep_all_app_data(self):
        self.manager.perform(self.request('install'))
        copied=self.internal/'demo'
        self.assertEqual((copied/'save.dat').read_bytes(),(self.app/'save.dat').read_bytes())
        self.assertTrue(self.app.exists());self.assertEqual(read_manifest(copied,'Internal').id,'demo')
        self.manager.perform(self.request('uninstall'))
        self.assertFalse(self.app.exists());self.assertTrue(copied.exists())
        self.manager.perform(dict(action='move',root=str(self.internal),folder='demo',target=str(self.usb)))
        self.assertFalse(copied.exists());self.assertEqual((self.app/'save.dat').read_bytes(),b'precious save\0data')
        self.manager.perform(self.request('move'))
        self.assertFalse(self.app.exists());self.assertTrue(copied.exists())

    def test_copy_failure_leaves_source_and_no_published_app(self):
        with patch('gr2launcher.file_manager.shutil.copytree',side_effect=OSError('full')):
            with self.assertRaises(OSError):self.manager.perform(self.request('move'))
        self.assertTrue((self.app/'save.dat').is_file());self.assertEqual(list(self.internal.iterdir()),[])

    def test_mount_change_during_copy_preserves_source(self):
        with patch('gr2launcher.file_manager.os.sync',side_effect=lambda:self.mounts.pop() if len(self.mounts)>1 else None):
            with self.assertRaisesRegex(ValueError,'Storage changed'):self.manager.perform(self.request('move'))
        self.assertTrue(self.app.exists());self.assertEqual(list(self.internal.iterdir()),[])

    def test_conflicts_and_duplicate_ids_do_not_overwrite(self):
        self.manager.perform(self.request('install'))
        with self.assertRaisesRegex(ValueError,'already exists'):self.manager.perform(self.request('move'))
        (self.internal/'demo').rename(self.internal/'renamed')
        with self.assertRaisesRegex(ValueError,'app ID'):self.manager.perform(self.request('install'))
        self.assertTrue(self.app.exists())

    def test_invalid_paths_and_external_links_are_refused(self):
        for folder in ('..','../launcher','/etc',''):
            msg=self.request('uninstall');msg['folder']=folder
            with self.assertRaises(ValueError):self.manager.perform(msg)
        (self.app/'outside').symlink_to(self.base)
        with self.assertRaisesRegex(ValueError,'outside'):self.manager.perform(self.request('move'))
        self.assertTrue(self.app.exists())

    def test_relative_links_survive_and_manifest_paths_relocate(self):
        (self.app/'current').symlink_to('run')
        manifest=self.app/'gr2-app.json';data=json.loads(manifest.read_text())
        data.update(command=[str(self.app/'current'),str(self.app/'save.dat'),'--config='+str(self.app/'save.dat')],cwd=str(self.app),env={'DATA':str(self.app/'save.dat')})
        manifest.write_text(json.dumps(data))
        self.manager.perform(self.request('move'))
        copied=self.internal/'demo';app=read_manifest(copied,'Internal')
        self.assertEqual(app.command[0],str(copied/'run'))
        self.assertEqual(app.command[1],str(copied/'save.dat'));self.assertEqual(app.env['DATA'],app.command[1])
        self.assertEqual(app.command[2],'--config='+str(copied/'save.dat'))

    def test_browser_lists_both_copies_and_invalid_apps(self):
        self.manager.perform(self.request('install'));(self.usb/'broken').mkdir()
        volumes=self.manager.catalog()
        self.assertEqual([len(v['entries']) for v in volumes],[1,2])
        self.assertTrue(volumes[1]['entries'][0]['error'])
        hidden=self.internal/'.install-draft';hidden.mkdir()
        (hidden/'gr2-app.json').write_text((self.app/'gr2-app.json').read_text());(hidden/'run').write_text('');(hidden/'run').chmod(0o755)
        apps,_=discover([(self.internal,'Internal',0)])
        self.assertEqual([a.directory.name for a in apps],['demo'])

    def usb_patch(self):
        return patch('gr2launcher.file_manager.usb_device',side_effect=lambda n:Path('/usb/device') if n in ('8:1','8:2') else None)

    def test_eject_unmounts_all_partitions_before_success(self):
        extra=(self.base/'second','8:2','3');self.mounts.append(extra)
        def unmount(argv,**kwargs):
            self.assertEqual(argv[:2],['umount','--'])
            self.mounts[:]=[entry for entry in self.mounts if str(entry[0])!=argv[2]]
            return Mock(returncode=0)
        with self.usb_patch(),patch('gr2launcher.file_manager.subprocess.run',side_effect=unmount) as run:
            self.assertIn('Safe to remove',self.manager.perform(self.request('eject')))
            self.assertEqual(run.call_count,2)
        self.assertEqual(self.mounts,[(self.internal.parent,'8:0','1')])

    def test_eject_busy_and_running_launcher_are_not_safe_to_remove(self):
        with self.usb_patch(),patch('gr2launcher.file_manager.subprocess.run',return_value=Mock(returncode=1)) as run:
            with self.assertRaisesRegex(ValueError,'busy'):self.manager.perform(self.request('eject'))
            self.manager.launcher=self.usb.parent/'gr2-launcher'
            with self.assertRaisesRegex(ValueError,'Launcher is running'):self.manager.perform(self.request('eject'))
            self.assertEqual(run.call_count,1)
        with self.assertRaisesRegex(ValueError,'Only USB'):self.manager.perform(dict(action='eject',root=str(self.internal)))

    def test_mounted_subtree_cannot_be_removed(self):
        self.mounts.append((self.app/'data','8:2','3'))
        with self.assertRaisesRegex(ValueError,'mounted filesystem'):self.manager.perform(self.request('uninstall'))
        self.assertTrue(self.app.exists())

    def test_tools_browser_requires_confirmation_and_preserves_selection(self):
        menu=Menu(countdown=8);menu.tools=True
        self.assertEqual(menu.tap(100,535),dict(type='files-open'))
        menu.files=FileBrowser();menu.files.update(dict(volumes=self.manager.catalog()))
        menu.files.tap(100,120) # USB
        menu.files.index=0
        self.assertIsNone(menu.tap(250,540)) # install
        self.assertEqual(menu.files.pending['action'],'install')
        menu.tap(650,540);self.assertIsNone(menu.files.pending)
        menu.tap(450,540);request=menu.tap(850,540)
        self.assertEqual(request['action'],'move');self.assertTrue(menu.files.busy)
        self.assertIsNone(menu.tap(900,50));self.assertIsNone(menu.deadline)
        self.manager.perform(request)
        menu.files.update(dict(volumes=self.manager.catalog(),status='Moved demo'))
        self.assertFalse(menu.files.busy);self.assertEqual(menu.files.entries(),[])
        self.assertEqual(menu.tap(900,50),dict(type='files-close'))
        self.assertEqual(menu.selected,'stock')

    def test_ui_runtime_sends_confirmed_file_request_without_launching(self):
        import itertools
        import socket
        from gr2launcher.ui import run
        volumes=self.manager.catalog();a,b=socket.socketpair()
        class Frames:
            def __init__(self):self.frame=0;self.texts=[]
            def events(self):
                self.frame+=1
                events={1:[('key',ord('t'),True)],2:[('tap',100,535)],
                        4:[('tap',100,120)],5:[('tap',250,540)],6:[('tap',850,540)],
                        7:[('key',27,True)],10:[('tap',900,50)],11:[('key',27,True)],12:[('quit',)]}
                if self.frame==3:b.sendall(json.dumps(dict(type='files',volumes=volumes,busy=False)).encode()+b'\n')
                if self.frame==8:b.sendall(json.dumps(dict(type='files',volumes=volumes,busy=False,status='Installed demo')).encode()+b'\n')
                return events.get(self.frame,[])
            def clear(self,*args):pass
            def rect(self,*args):pass
            def text(self,text,*args):self.texts.append(text)
            def present(self):pass
            def close(self):pass
        display=Frames()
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
            self.assertEqual([m for m in messages if m['type']=='files'],[
                dict(type='files',action='list'),dict(type='files',**self.request('install'))])
            self.assertEqual([m for m in messages if m['type']=='choose'],[dict(type='choose',id='stock')])
            self.assertIn('CONFIRM INSTALL',display.texts)
            self.assertIn('Installed demo',display.texts)
        finally:a.close();b.close()

    def test_worker_stays_busy_until_result_is_delivered(self):
        import threading
        entered=threading.Event();release=threading.Event()
        def operation(_):entered.set();release.wait(2);return 'Finished'
        with patch.object(self.manager,'perform',side_effect=operation):
            try:
                self.manager.start(self.request('install'))
                self.assertTrue(entered.wait(1));self.assertTrue(self.manager.busy)
                self.assertIsNone(self.manager.poll())
                with self.assertRaisesRegex(ValueError,'already in progress'):self.manager.start(self.request('eject'))
            finally:release.set()
            self.manager.future.result(timeout=2)
            self.assertEqual(self.manager.poll(),'Finished');self.assertFalse(self.manager.busy)

    def test_changed_copy_is_never_used_for_a_move(self):
        original=self.manager.fingerprint
        calls=[0]
        def fingerprints(path):
            calls[0]+=1
            result=original(path)
            if calls[0]==2:result['save.dat']=('file','different')
            return result
        with patch.object(self.manager,'fingerprint',side_effect=fingerprints):
            with self.assertRaisesRegex(ValueError,'verification failed'):self.manager.perform(self.request('move'))
        self.assertTrue(self.app.exists());self.assertEqual(list(self.internal.iterdir()),[])

    def test_noexec_storage_can_be_browsed_copied_and_restored(self):
        import os
        access=os.access
        def can_execute(path,mode):
            if str(path).startswith(str(self.usb)):return False
            return access(path,mode)
        with patch('gr2launcher.discovery.os.access',side_effect=can_execute):
            with self.assertRaisesRegex(ValueError,'not executable'):read_manifest(self.app,'USB')
            volumes=self.manager.catalog()
            self.assertEqual(volumes[1]['entries'][0]['error'],'')
            self.manager.perform(self.request('move'))
            copied=self.internal/'demo'
            self.assertEqual(read_manifest(copied,'Internal').id,'demo')
            self.manager.perform(dict(action='move',root=str(self.internal),folder='demo',target=str(self.usb)))
            self.assertFalse(copied.exists());self.assertTrue(self.app.exists())
            self.manager.perform(self.request('install'))
            self.assertEqual((copied/'save.dat').read_bytes(),b'precious save\0data')
            self.assertFalse(discover([(self.usb,'USB',1)])[0])

    def test_noexec_warning_keeps_copy_actions_available(self):
        import os
        with patch('gr2launcher.file_manager.os.statvfs',return_value=Mock(f_flag=getattr(os,'ST_NOEXEC',8))):
            volumes=self.manager.catalog()
        self.assertIn('noexec',volumes[1]['warning'])
        browser=FileBrowser();browser.update(dict(volumes=volumes));browser.volume=1
        browser.tap(250,540)
        self.assertEqual(browser.pending['action'],'install')


if __name__=='__main__':unittest.main()
