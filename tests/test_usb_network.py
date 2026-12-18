"""Synthetic configfs/command fixtures. No physical or network access."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from gr2launcher.usb_network import USBInterface,USBNetwork
from gr2launcher.ui import Menu


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.gadgets=self.root/'gadgets';self.gadgets.mkdir();self.udcs=self.root/'udcs';self.udcs.mkdir();(self.udcs/'controller').mkdir()
        self.settings=self.root/'stock.json';self.settings.write_text(json.dumps(dict(usbc_mode='AudioMidiFiles')))
        self.address=True;self.ssh=True;self.calls=[];self.writes=[]
        self.interface=USBInterface(self.gadgets,self.udcs,self.settings,self.command)
        self.mkdir=Path.mkdir;self.rmdir=Path.rmdir;self.write=Path.write_text
        # Configfs creates containers/attributes with kernel-managed lifetimes.
        def mkdir(path,*args,**kwargs):
            result=self.mkdir(path,*args,**kwargs)
            if path.parent==self.gadgets:
                for name in ('functions','configs','strings'):self.mkdir(path/name)
                self.write(path/'UDC','')
            elif path.parent.name=='configs':self.mkdir(path/'strings')
            elif path.name.startswith('ncm.') and path.parent.name=='functions':self.write(path/'ifname','usb0')
            return result
        def rmdir(path):
            if path.is_relative_to(self.gadgets):
                for item in path.iterdir():
                    if item.is_file() and not item.is_symlink():item.unlink()
                for name in ('functions','configs','strings'):
                    item=path/name
                    if item.is_dir() and not list(item.iterdir()):self.rmdir(item)
            return self.rmdir(path)
        def write(path,data,*args,**kwargs):
            self.writes.append((str(path.relative_to(self.root)),data));return self.write(path,data,*args,**kwargs)
        self.addCleanup(patch.stopall)
        patch.object(Path,'mkdir',mkdir).start();patch.object(Path,'rmdir',rmdir).start();patch.object(Path,'write_text',write).start()

    def command(self,args,**kwargs):
        self.calls.append(args);out='';code=0
        if args[:2]==['systemctl','is-active']:code=0 if self.ssh else 3
        elif args[:2]==['systemctl','start']:self.ssh=True
        elif args[:2]==['ip','-j']:
            out=json.dumps([dict(flags=['UP'],addr_info=[dict(family='inet',scope='global',local='10.55.0.1')] if self.address else [])])
        elif args[:2]==['nmcli','-g']:code=10
        elif 'disconnect' in args:self.address=False
        elif 'up' in args:self.address=True
        return SimpleNamespace(returncode=code,stdout=out,stderr='')

    def existing(self,network=True):
        gadget=self.gadgets/'usb-gadgets';gadget.mkdir();config=gadget/'configs/c.1';config.mkdir()
        (gadget/'UDC').write_text('controller')
        audio=gadget/'functions/uac2.usb0';audio.mkdir();(audio/'p_chmask').write_text('1023');(config/audio.name).symlink_to(audio)
        midi=gadget/'functions/midi.usb0';midi.mkdir();(midi/'id').write_text('MIDI');(config/midi.name).symlink_to(midi)
        if network:
            function=gadget/'functions/ncm.usb0';function.mkdir();(config/function.name).symlink_to(function)
        self.calls.clear();self.writes.clear();return gadget

    def test_existing_healthy_connection_is_read_only_even_if_stock_settings_missing(self):
        gadget=self.existing();self.settings.unlink()
        reply=self.interface.set_enabled(True)
        self.assertTrue(reply['enabled']);self.assertFalse(self.writes)
        self.assertTrue(all(call[0]=='ip' or call[:2]==['systemctl','is-active'] for call in self.calls))
        self.assertEqual((gadget/'UDC').read_text(),'controller')

    def test_disable_disconnects_only_network_and_preserves_ssh_audio_midi_and_binding(self):
        gadget=self.existing();reply=self.interface.set_enabled(False)
        self.assertFalse(reply['network']);self.assertTrue(reply['ssh']);self.assertFalse(self.writes)
        self.assertEqual((gadget/'UDC').read_text(),'controller')
        self.assertTrue((gadget/'configs/c.1/uac2.usb0').is_symlink());self.assertTrue((gadget/'configs/c.1/midi.usb0').is_symlink())
        changes=[call for call in self.calls if call[0] not in ('ip','systemctl')]
        self.assertEqual(changes,[['nmcli','--wait','5','device','disconnect','usb0']])
        self.calls.clear();self.interface.set_enabled(False)
        self.assertFalse(any('disconnect' in call for call in self.calls))

    def test_ssh_stopped_does_not_make_enable_rebuild_a_working_network(self):
        self.existing();self.ssh=False
        self.assertTrue(self.interface.set_enabled(True)['enabled']);self.assertFalse(self.writes)
        self.assertIn(['systemctl','start','ssh.service'],self.calls)
        self.assertFalse(any(call[0]=='nmcli' for call in self.calls))

    def test_ssh_is_started_even_if_network_activation_must_wait_for_a_host(self):
        self.existing();self.address=False;self.ssh=False
        original=self.command
        def runner(args,**kwargs):
            if 'up' in args:
                self.calls.append(args)
                return SimpleNamespace(returncode=4,stdout='',stderr='No carrier')
            return original(args,**kwargs)
        self.interface.run=runner
        with self.assertRaises(OSError):self.interface.set_enabled(True)
        self.assertTrue(self.ssh);self.assertFalse(self.writes)
        start=self.calls.index(['systemctl','start','ssh.service'])
        activate=next(index for index,args in enumerate(self.calls) if 'up' in args)
        self.assertLess(start,activate)

    def test_add_network_rebinds_original_controller_and_keeps_audio_midi_attributes(self):
        gadget=self.existing(network=False);self.address=False
        self.assertTrue(self.interface.set_enabled(True)['enabled'])
        self.assertEqual([data for path,data in self.writes if path.endswith('/UDC')],['\n','controller'])
        self.assertEqual((gadget/'functions/uac2.usb0/p_chmask').read_text(),'1023')
        self.assertEqual((gadget/'functions/midi.usb0/id').read_text(),'MIDI')
        adds=[call for call in self.calls if call[:3]==['nmcli','connection','add']]
        self.assertEqual(len(adds),1);self.assertEqual(adds[0][3:5],['save','no'])
        self.assertTrue((gadget/'configs/c.1/ncm.usb0').is_symlink())

    def test_failed_add_restores_binding_and_removes_only_new_function(self):
        gadget=self.existing(network=False)
        with patch.object(self.interface,'function',side_effect=OSError('Add failed')):
            with self.assertRaisesRegex(OSError,'Add failed'):self.interface.add_network(gadget)
        self.assertEqual((gadget/'UDC').read_text(),'controller')
        self.assertTrue((gadget/'configs/c.1/uac2.usb0').is_symlink())
        self.assertFalse((gadget/'functions/ncm.usb0').exists())

    def test_missing_network_does_not_rebind_unknown_usb_functions(self):
        gadget=self.existing(network=False)
        (gadget/'functions/custom.usb0').mkdir();self.writes.clear()
        with self.assertRaisesRegex(OSError,'Unrecognized USB functions'):self.interface.add_network(gadget)
        self.assertFalse(self.writes);self.assertEqual((gadget/'UDC').read_text(),'controller')

    def test_cold_create_uses_saved_audio_midi_mode_and_runtime_network_profile(self):
        self.address=False
        reply=self.interface.set_enabled(True);self.assertTrue(reply['enabled'])
        gadget=self.gadgets/'usb-gadgets'
        self.assertEqual({p.name for p in (gadget/'configs/c.1').iterdir() if p.is_symlink()}, {'ncm.usb0','uac2.usb0','midi.usb0'})
        self.assertEqual((gadget/'functions/uac2.usb0/c_chmask').read_text(),'255')
        self.assertEqual((gadget/'functions/uac2.usb0/p_chmask').read_text(),'1023')
        self.assertEqual((gadget/'UDC').read_text(),'controller')
        self.assertTrue(all(path.startswith('gadgets/') for path,data in self.writes))

    def test_audio_only_mode_adds_network_without_inventing_midi(self):
        self.settings.write_text(json.dumps(dict(usbc_mode='AudioOnly')));self.address=False
        self.interface.set_enabled(True)
        self.assertFalse((self.gadgets/'usb-gadgets/functions/midi.usb0').exists())

    def test_unknown_saved_mode_and_multiple_gadgets_never_get_reconfigured(self):
        for mode in ('unknown',None,[],{},True):
            self.settings.write_text(json.dumps(dict(usbc_mode=mode)));self.writes.clear()
            with self.assertRaises(OSError):self.interface.set_enabled(True)
            self.assertFalse(list(self.gadgets.iterdir()));self.assertFalse(self.writes)
        self.existing();(self.gadgets/'other').mkdir();self.writes.clear()
        with self.assertRaises(OSError):self.interface.set_enabled(True)
        self.assertFalse(self.writes)

    def test_compatible_existing_profile_is_reused_without_changing_or_adding_it(self):
        self.existing();self.address=False
        original=self.command
        def runner(args,**kwargs):
            if args[:2]==['nmcli','-g']:
                self.calls.append(args)
                return SimpleNamespace(returncode=0,stdout='saved-uuid\nusb0\nshared\n10.55.0.1/24\n',stderr='')
            return original(args,**kwargs)
        self.interface.run=runner
        self.assertTrue(self.interface.set_enabled(True)['enabled'])
        self.assertIn(['nmcli','--wait','5','connection','up','uuid','saved-uuid','ifname','usb0'],self.calls)
        self.assertFalse(any('add' in call or 'modify' in call or 'delete' in call for call in self.calls))


class ControllerTests(unittest.TestCase):
    def test_live_external_state_and_startup_preference_are_independent(self):
        class Interface:
            enabled=True
            calls=[]
            def inspect(self):return dict(enabled=self.enabled,network=self.enabled,ssh=True,addresses=[],interface='usb0',bound=True)
            def set_enabled(self,value):self.calls.append(value);self.enabled=value;return self.inspect()
        with TemporaryDirectory() as directory:
            root=Path(directory);interface=Interface();controller=USBNetwork(root,interface)
            try:
                controller.tick(0);controller.future.result();controller.tick(1)
                self.assertTrue(controller.snapshot()['enabled']);self.assertFalse(controller.startup);self.assertFalse(interface.calls)
                interface.enabled=False;controller.tick(3);controller.future.result();controller.tick(4)
                self.assertFalse(controller.snapshot()['enabled'])
                controller.request(dict(action='startup',enabled=True));self.assertTrue(controller.startup)
                self.assertFalse(interface.calls)
            finally:controller.close()
            again=USBNetwork(root,interface)
            try:
                self.assertTrue(again.busy);again.tick(0);again.future.result();again.tick(1)
                self.assertEqual(interface.calls,[True]);self.assertTrue(again.snapshot()['enabled'])
                again.request(dict(action='set',enabled=False));again.tick(2);again.future.result();again.tick(3)
                again.tick(5);again.future.result();again.tick(6)
                self.assertEqual(interface.calls,[True,False]);self.assertFalse(again.snapshot()['enabled'])
                self.assertTrue(again.startup)
            finally:again.close()

    def test_transient_error_clears_only_after_actual_requested_state_recovers(self):
        class Interface:
            enabled=False
            def inspect(self):return dict(enabled=self.enabled,network=self.enabled,ssh=True)
            def set_enabled(self,value):raise OSError('Activation not ready')
        with TemporaryDirectory() as directory:
            interface=Interface();controller=USBNetwork(Path(directory),interface)
            try:
                controller.request(dict(action='set',enabled=True));controller.tick(0)
                with self.assertRaises(OSError):controller.future.result()
                controller.tick(1);self.assertTrue(controller.error)
                controller.tick(3);controller.future.result();controller.tick(4)
                self.assertFalse(controller.state['enabled']);self.assertTrue(controller.error)
                interface.enabled=True;controller.tick(6);controller.future.result();controller.tick(7)
                self.assertTrue(controller.state['enabled']);self.assertFalse(controller.error)
            finally:controller.close()

    def test_failed_preference_write_does_not_claim_success(self):
        with TemporaryDirectory() as directory:
            controller=USBNetwork(Path(directory))
            try:
                with patch('gr2launcher.usb_network.os.replace',side_effect=OSError('Read only')):
                    controller.request(dict(action='startup',enabled=True))
                self.assertFalse(controller.startup);self.assertTrue(controller.error)
            finally:controller.close()

    def test_unknown_busy_and_external_states_do_not_get_optimistically_toggled(self):
        menu=Menu();menu.tools=True;menu.network_page=True
        self.assertIsNone(menu.tap(500,200))
        menu.usb.update(enabled=True,network=True,ssh=True)
        self.assertEqual(menu.tap(500,200),dict(type='usb-network',action='set',enabled=False))
        self.assertTrue(menu.usb['enabled'])
        menu.usb['busy']=True;self.assertIsNone(menu.tap(500,200))
        self.assertEqual(menu.tap(500,320),dict(type='usb-network',action='startup',enabled=True))
        menu.panel(('turn','OP',-1));self.assertEqual(menu.network_row,0)
        self.assertEqual(menu.panel(('button','PRESET',False)),dict(type='usb-close'))

    def test_ui_waits_for_owner_after_usb_request_before_starting_an_app(self):
        import itertools,socket
        from gr2launcher.ui import run
        from test_screen_test import Display
        a,b=socket.socketpair();received=[]
        status=dict(type='usb-network',enabled=True,startup=False,busy=False,network=True,ssh=True,addresses=['10.55.0.1'],error='')
        b.sendall((json.dumps(status)+'\n').encode())
        class Frames(Display):
            count=0
            def events(self):
                self.count+=1
                if self.count==1:return [('key',ord('t'),True)]
                if self.count==2:return [('tap',800,535)]
                if self.count==3:return [('tap',500,200),('key',27,True),('key',27,True),('key',13,True)]
                if self.count==4:
                    data=b.recv(65536);received.extend(json.loads(line) for line in data.splitlines())
                    assert not any(message['type']=='choose' for message in received)
                    b.sendall((json.dumps(dict(status,enabled=False,network=False))+'\n').encode());return []
                return [('quit',)]
            def present(self):pass
            def close(self):pass
        display=Frames()
        try:
            with patch('gr2launcher.ui.SDL',return_value=display),patch('gr2launcher.ui.time.monotonic',side_effect=itertools.count(100,.1)),patch('gr2launcher.ui.time.sleep'):
                self.assertEqual(run(fd=a.detach()),0)
            received.extend(json.loads(line) for line in b.recv(65536).splitlines())
            self.assertGreaterEqual(display.count,5)
            self.assertEqual([m for m in received if m['type']=='usb-network'],[dict(type='usb-network',action='set',enabled=False)])
            self.assertEqual([m for m in received if m['type']=='choose'],[dict(type='choose',id='stock')])
        finally:a.close();b.close()
