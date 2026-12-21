"""Linux process-level tests: no display, GPIO, services or real app paths."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform.startswith('linux'),'Linux process-group integration')
class SessionTests(unittest.TestCase):
    def session(self,case):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            if case=='usb-worker':
                (root/'usb_audio_fix.py').write_text('''import os,sys,time
from pathlib import Path
assert sys.argv[1:]==['--until-pid',str(os.getppid())]
assert 'GR2_USB_RECOVERY' not in os.environ
with open('worker-pids','a') as f:print(os.getpid(),file=f)
time.sleep(30)
''')
            ui='''
import json, os, socket, sys, time
from pathlib import Path
s=socket.socket(fileno=int(sys.argv[-1]))
if os.environ['TEST_CASE']=='ui-crash':os._exit(7)
if os.environ['TEST_CASE']=='startup':
 if not Path('app-started').exists():
  time.sleep(.1)
  assert not Path('startup-started').exists(), 'LED animation preceded UI ready'
 else:assert Path('startup-started').read_text()=='x', 'Unexpected extra startup animation'
 Path('ready-sent').touch()
s.sendall(b'{"type":"ready"}\\n')
if os.environ['TEST_CASE']=='startup':
 deadline=None if Path('app-started').exists() else time.monotonic()+8
 s.sendall((json.dumps(dict(type='countdown',deadline=deadline))+'\\n').encode())
if os.environ['TEST_CASE']=='ui-stall':time.sleep(30)
buffer=b'';stage=0
while True:
 buffer+=s.recv(65536)
 while b'\\n' in buffer:
  line,buffer=buffer.split(b'\\n',1)
  msg=json.loads(line)
  if msg['type']=='config':
   with open('countdowns','a') as f:f.write(str(msg['countdown_seconds'])+'\\n')
  if msg['type']=='apps':
   if os.environ['TEST_CASE']=='startup':
    until=time.monotonic()+1
    while not Path('startup-started').exists() and time.monotonic()<until:time.sleep(.001)
    expected='x'
    until=time.monotonic()+1
    while Path('startup-started').read_text()!=expected and time.monotonic()<until:time.sleep(.001)
    assert Path('startup-started').read_text()==expected
   if os.environ['TEST_CASE'] in ('arrange-confirm','arrange-cancel') and not Path('app-started').exists():
    if stage==0:action=dict(type='arrange',action='begin')
    elif stage==1:action=dict(type='favourite',id='demo')
    elif stage==2:action=dict(type='favourite',id='extra')
    elif stage==3:action=dict(type='reorder',id='extra',target='demo',after=False)
    elif stage==4:
     assert not Path('favourites.json').exists(), 'Draft was saved before confirmation'
     assert [a['id'] for a in msg['apps']]==['extra','demo']
     action=dict(type='arrange',action='commit' if os.environ['TEST_CASE']=='arrange-confirm' else 'cancel')
    else:
     action=None
     assert [a['id'] for a in msg['apps']]==(['extra','demo'] if os.environ['TEST_CASE']=='arrange-confirm' else ['demo','extra'])
     assert all(a['favourite'] for a in msg['apps']) if os.environ['TEST_CASE']=='arrange-confirm' else not any(a['favourite'] for a in msg['apps'])
    if action:
     stage+=1;s.sendall((json.dumps(action)+'\\n').encode());continue
   if os.environ['TEST_CASE']=='arrange':
    saved=json.loads(Path('favourites.json').read_text()) if Path('favourites.json').exists() else {}
    favourites=saved.get('favourites',[])
    identity='demo' if 'demo' not in favourites else 'extra' if 'extra' not in favourites else None
    if identity:
     s.sendall((json.dumps(dict(type='favourite',id=identity))+'\\n').encode());continue
    if saved.get('order',[])!=['extra','demo']:
     s.sendall((json.dumps(dict(type='reorder',id='extra',target='demo',after=False))+'\\n').encode());continue
    assert [app['id'] for app in msg['apps']]==['extra','demo']
   if os.environ['TEST_CASE']=='usb-worker':
    assert 'GR2_USB_RECOVERY' not in os.environ
    until=time.monotonic()+2
    while not Path('worker-pids').exists() and time.monotonic()<until:time.sleep(.01)
    pids=Path('worker-pids').read_text().split()
    assert len(pids)==(2 if Path('app-started').exists() else 1)
    os.kill(int(pids[-1]),0)
   choice='stock' if Path('app-started').exists() else 'demo'
   s.sendall((json.dumps(dict(type='choose',id=choice))+'\\n').encode());sys.exit(0)
'''
            (root/'launcher.py').write_text(textwrap.dedent(ui))
            app='''
import os, signal, sys, time
from pathlib import Path
Path('app-started').touch()
if os.environ['TEST_CASE']=='usb-worker':
 assert 'GR2_USB_RECOVERY' not in os.environ
 pids=Path('worker-pids')
 pid=int(pids.read_text())
 os.kill(pid,signal.SIGKILL)
 until=time.monotonic()+4
 while len(pids.read_text().split())<2 and time.monotonic()<until:time.sleep(.02)
 assert len(pids.read_text().split())==2
 assert not Path('/proc/'+str(pid)).exists()

if os.environ['TEST_CASE']=='shared-volume':
 assert os.environ.get('GR2_TEST_VOLUME')=='ready'
 Path('volume-environment').touch()
if os.environ['TEST_CASE']=='brightness':
 import json,socket
 s=socket.socket(fileno=int(os.environ['GR2_LAUNCHER_INPUT_FD']))
 s.sendall(b'{"type":"brightness","id":7,"values":{"screen_brightness":0.6}}\\n')
 data=b''
 while b'\\n' not in data:data+=s.recv(65536)
 msg=json.loads(data.split(b'\\n')[0])
 assert msg['type']=='brightness' and msg['id']==7 and msg['values']['screen_brightness']==0.6
 Path('brightness-received').touch()
if os.environ['TEST_CASE'].startswith('saver-'):
 import json,socket
 s=socket.socket(fileno=int(os.environ['GR2_LAUNCHER_INPUT_FD']))
 s.sendall((json.dumps(dict(type='screen_saver',id=8,active=True,dim_leds='OFF',idle_since=time.monotonic()))+'\\n').encode())
 data=b''
 while b'\\n' not in data:data+=s.recv(65536)
 msg=json.loads(data.split(b'\\n')[0]);assert msg['type']=='screen_saver' and msg['active'] and not msg['error']
 assert Path('screen-brightness').read_text()=='71' and Path('led-brightness').read_text()=='0'
 Path('saver-applied').touch()
 if os.environ['TEST_CASE']=='saver-crash':os._exit(9)
 if os.environ['TEST_CASE']=='saver-disconnect':s.close();time.sleep(.4);assert Path('saver-restored').exists()
 if os.environ['TEST_CASE']=='saver-lease':time.sleep(3.3);assert Path('saver-restored').exists()
if os.environ['TEST_CASE']=='analog':
 import json,socket
 s=socket.socket(fileno=int(os.environ['GR2_LAUNCHER_INPUT_FD']))
 data=b''
 while b'\\n' not in data:data+=s.recv(65536)
 msg=json.loads(data.split(b'\\n')[0])
 assert msg['type']=='analog' and msg['values']
 Path('analog-received').touch()
if os.environ['TEST_CASE'] in ('recovery','recover-menu'):
 signal.signal(signal.SIGTERM,signal.SIG_IGN)
 while True:time.sleep(.1)
if os.environ['TEST_CASE']=='orphan':
 pid=os.fork()
 if pid==0:
  signal.signal(signal.SIGTERM,signal.SIG_IGN)
  Path('orphan-pid').write_text(str(os.getpid()))
  while True:time.sleep(.1)
 time.sleep(.1)
if os.environ['TEST_CASE']=='app-failure':sys.exit(9)
time.sleep(.1)
'''
            (root/'app.py').write_text(textwrap.dedent(app))
            harness='''
import json, os, sys, time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
from gr2launcher.discovery import App, DEFAULTS
from gr2launcher import supervisor as s
from gr2launcher.brightness import Brightness as HardwareBrightness
root=Path.cwd()
class Network:
 busy=False
 error=''
 def __init__(self,*args):pass
 def tick(self,*args):pass
 def snapshot(self):return dict(type='usb-network',enabled=False,startup=False,busy=False,network=False,ssh=False,addresses=[],error='')
 def request(self,*args):pass
 def close(self):pass
class Reader:
 def __init__(self,*args):self.created=time.monotonic()
 def read(self):
  held=os.environ['TEST_CASE'] in ('recovery','recover-menu') and (root/'app-started').exists()
  return ((1<<64)-1) ^ ((22 if os.environ['TEST_CASE']=='recovery' else 6) if held else 0)
 def clear_leds(self):pass
 def set_leds(self,values):pass
 def set_led_levels(self,values):pass
 def set_led_envelope(self,envelope):pass
 def close(self):(root/'reader-closed').touch()
class Brightness(HardwareBrightness):
 def __init__(self):
  super().__init__(root)
  (root/'screen-brightness').write_text('71');(root/'led-brightness').write_text('62745')
 def target(self,key):return (root/'screen-brightness',255) if key=='screen_brightness' else (root/'led-brightness',1000000)
 def restore_saver(self,now=None):
  had=bool(self.saver_saved);result=super().restore_saver(now)
  if had and result:(root/'saver-restored').touch()
  return result
class Bridge:
 def __init__(self,*args):pass
 def event(self,*args):pass
 def tick(self,*args):pass
 def close(self):(root/'bridge-closed').touch()
class Touch:
 def __init__(self,*args):pass
 def poll(self):return []
 def close(self):pass
class ADC:
 def __init__(self):self.channel=0
 def read(self):
  self.channel=(self.channel+1)%5
  return self.channel,12345
 def close(self):(root/'adc-closed').touch()
class Volume:
 def __init__(self,*args):(root/'volume-primed').touch()
 def environment(self,env):return dict(env,GR2_TEST_VOLUME='ready')
 def sample(self,*args):pass
 def tick(self,*args):pass
 def close(self):(root/'volume-closed').touch()
app=App('demo','Demo','','Test',root,[sys.executable,str(root/'app.py')],{},root)
if os.environ['TEST_CASE']=='analog':app.input_events=app.input_analog=True
if os.environ['TEST_CASE']=='brightness' or os.environ['TEST_CASE'].startswith('saver-'):app.input_events=True
if os.environ['TEST_CASE']=='shared-volume':app.volume='alsa'
apps=[app]
if os.environ['TEST_CASE'] in ('arrange','arrange-confirm','arrange-cancel'):apps.append(App('extra','Extra','','Test',root,[sys.executable,str(root/'app.py')],{},root))
class Startup:
 duration=.08
 def __init__(self,reader,panel,now,duration=8):
  assert duration==8
  assert (root/'ready-sent').exists(), 'Startup preceded ready'
  with (root/'startup-started').open('a') as file:file.write('x')
  self.done=False
 def tick(self,now):self.done=True
 def close(self,flush=False):self.done=True
if os.environ['TEST_CASE']=='startup':s.StartupLEDs=Startup
config=dict(DEFAULTS,platform='hardware',countdown_seconds=8,recovery_seconds=1)
r,w=os.pipe()
os.environ.update(GR2_BOOT_STATUS_FD=str(w),GR2_BOOT_PROTOCOL='1')
with patch.object(s,'USBNetwork',Network),patch.object(s,'Brightness',Brightness),patch.object(s,'Reader',Reader),patch.object(s,'Bridge',Bridge),patch.object(s,'Touch',Touch),patch.object(s,'PanelADC',ADC),patch.object(s,'SessionVolume',Volume),\
     patch.object(s,'storage_roots',lambda _:[]),patch.object(s,'discover',lambda _ :(apps,[])),\
     patch.object(s.subprocess,'run',lambda *a,**k:None):
 try:result=s.run(config,root)
 except RuntimeError as error:result=str(error)
print(json.dumps({'preferences':json.loads((root/'favourites.json').read_text()) if (root/'favourites.json').exists() else None,
                 'result':result,'reader_closed':(root/'reader-closed').exists(),
                 'bridge_closed':(root/'bridge-closed').exists(),
                 'adc_closed':(root/'adc-closed').exists(),
                 'analog_received':(root/'analog-received').exists(),
                 'saver_applied':(root/'saver-applied').exists(),
                 'saver_restored':(root/'saver-restored').exists(),
                 'screen_level':(root/'screen-brightness').read_text() if (root/'screen-brightness').exists() else None,
                 'led_level':(root/'led-brightness').read_text() if (root/'led-brightness').exists() else None,
                 'brightness_received':(root/'brightness-received').exists(),
                 'volume_closed':(root/'volume-closed').exists(),
                 'volume_environment':(root/'volume-environment').exists(),
                 'startup_calls':(root/'startup-started').read_text() if (root/'startup-started').exists() else '',
                 'countdowns':(root/'countdowns').read_text().splitlines() if (root/'countdowns').exists() else [],
                 'protocol':os.read(r,65536).decode().splitlines(),
                 'leftovers':s.session_members()}))
'''
            env=dict(os.environ,TEST_CASE=case)
            if case=='usb-worker':env['GR2_USB_RECOVERY']='1'
            result=subprocess.run([sys.executable,'-c',textwrap.dedent(harness),str(ROOT)],
                                  cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                  text=True,timeout=12,start_new_session=True)
            self.assertEqual(result.returncode,0,result.stderr)
            state=json.loads(result.stdout.splitlines()[-1])
            self.assertTrue(state['reader_closed'],state)
            # Orphans can be dead zombies awaiting init, but cannot remain live.
            for pid in state['leftovers']:
                path=Path('/proc')/str(pid)/'stat'
                if path.exists():self.assertEqual(path.read_text().rsplit(')',1)[1].split()[0],'Z')
            return state

    def test_usb_worker_survives_menu_cleanup_restarts_and_is_reaped(self):
        state=self.session('usb-worker')
        self.assertEqual(state['result'],0)
        self.assertEqual(state['countdowns'],['8','0'])
        self.assertEqual(state['leftovers'],[])

    def test_startup_follows_active_countdown_and_does_not_replay_on_return(self):
        state=self.session('startup')
        self.assertEqual(state['result'],0)
        self.assertEqual(state['startup_calls'],'x')
        self.assertEqual(state['countdowns'],['8','0'])

    def test_shared_volume_is_available_before_app_and_restored(self):
        state=self.session('shared-volume')
        self.assertEqual(state['result'],0)
        self.assertTrue(state['volume_environment']);self.assertTrue(state['volume_closed'])
        self.assertTrue(state['adc_closed'])

    def test_app_brightness_request_roundtrip_uses_the_hardware_owner(self):
        state=self.session('brightness')
        self.assertEqual(state['result'],0)
        self.assertTrue(state['brightness_received'])
        self.assertEqual(state['countdowns'],['8','0'])

    def test_native_analog_feed_and_restore(self):
        state=self.session('analog')
        self.assertEqual(state['result'],0)
        self.assertTrue(state['analog_received']);self.assertTrue(state['adc_closed'])
        self.assertEqual(state['countdowns'],['8','0'])

    def test_favourites_and_order_saved_before_app_return(self):
        state=self.session('arrange')
        self.assertEqual(state['result'],0)
        self.assertEqual(state['preferences'],dict(favourites=['demo','extra'],order=['extra','demo']))
        self.assertEqual(state['countdowns'],['8','0'])

    def test_arrange_confirm_saves_draft_after_app_return(self):
        state=self.session('arrange-confirm')
        self.assertEqual(state['result'],0)
        self.assertEqual(state['preferences'],dict(favourites=['demo','extra'],order=['extra','demo']))

    def test_arrange_cancel_discards_stars_and_order(self):
        state=self.session('arrange-cancel')
        self.assertEqual(state['result'],0)
        self.assertIsNone(state['preferences'])

    def test_normal_app_exit(self):
        state=self.session('normal');self.assertEqual(state['result'],0);self.assertTrue(state['bridge_closed'])
        self.assertEqual(state['countdowns'],['8','0']);self.assertEqual(state['protocol'].count('READY'),1)
    def test_nonzero_app_exit(self):
        state=self.session('app-failure');self.assertEqual(state['result'],0)
        self.assertEqual(state['countdowns'],['8'])
    def test_term_resistant_app_recovery(self):
        state=self.session('recovery');self.assertEqual(state['result'],0)
        self.assertEqual(state['countdowns'],['8'])
    def test_term_resistant_app_returns_to_menu(self):
        state=self.session('recover-menu');self.assertEqual(state['result'],0)
        self.assertEqual(state['countdowns'],['8','0'])
    def test_orphan_process_is_killed(self):self.assertEqual(self.session('orphan')['result'],0)
    def test_menu_crash_releases_hardware(self):self.assertIsInstance(self.session('ui-crash')['result'],str)
    def test_menu_stall_releases_hardware(self):self.assertIn('responding',self.session('ui-stall')['result'])


    def test_saver_lighting_restores_on_exit_crash_disconnect_and_lease_expiry(self):
        for case in ('saver-exit','saver-crash','saver-disconnect','saver-lease'):
            with self.subTest(case=case):
                state=self.session(case)
                self.assertEqual(state['result'],0)
                self.assertTrue(state['saver_applied']);self.assertTrue(state['saver_restored'])
                self.assertEqual(state['screen_level'],'71');self.assertEqual(state['led_level'],'62745')

if __name__=='__main__':unittest.main()
