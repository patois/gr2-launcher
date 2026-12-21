"""Hardware owner and app lifecycle. Returning lets vendor runrs continue."""
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from .bridge import Bridge
from .discovery import discover, storage_roots
from .favourites import Favourites
from .file_manager import FileManager
from .hardware import Reader, PanelADC
from .panel_input import PanelInput
from .touch import Touch
from .volume import SessionVolume
from .brightness import Brightness
from .startup_leds import StartupLEDs
from .usb_network import USBNetwork
from .usb_recovery import USBRecovery


class Channel:
    def __init__(self,sock):
        self.sock=sock;self.sock.setblocking(False)
        self.incoming=b'';self.outgoing=b''

    def send(self,message):
        if message.get('type')=='panel' and message.get('event') and message['event'][0]=='turn' and 'timestamp' not in message:
            message=dict(message,timestamp=time.monotonic())
        self.outgoing+=json.dumps(message,separators=(',',':')).encode()+b'\n'
        if len(self.outgoing)>1048576:raise RuntimeError('UI output queue exceeded limit')

    def poll(self):
        if self.outgoing:
            try:
                sent=self.sock.send(self.outgoing);self.outgoing=self.outgoing[sent:]
            except BlockingIOError:pass
            except ConnectionError as error:raise RuntimeError('Menu connection closed') from error
        try:data=self.sock.recv(65536)
        except BlockingIOError:return []
        except ConnectionError as error:raise RuntimeError('Menu connection closed') from error
        if not data:raise RuntimeError('Menu connection closed')
        self.incoming+=data
        if len(self.incoming)>65536:raise RuntimeError('Invalid menu message size')
        result=[]
        while b'\n' in self.incoming:
            line,self.incoming=self.incoming.split(b'\n',1)
            msg=json.loads(line)
            if not isinstance(msg,dict):raise RuntimeError('Invalid menu message')
            result.append(msg)
        return result


def session_members(worker=None):
    """Only our dedicated process group, excluding this hardware-owning parent."""
    pgid=os.getpgrp()
    if pgid!=os.getpid():raise RuntimeError('Launcher does not own its process group')
    # Exempt only the exact, still-owned Popen child between menu/app sessions.
    # An exited worker is reaped by tick or final cleanup.
    keep=worker.pid if worker is not None and worker.poll() is None else None
    result=[]
    for path in Path('/proc').glob('[0-9]*/stat'):
        try:
            pid=int(path.parent.name)
            fields=path.read_text().rsplit(')',1)[1].split()
            if pid not in (os.getpid(),keep) and int(fields[2])==pgid:result.append(pid)
        except (OSError,ValueError,IndexError):pass
    return result


def signal_members(sig,worker):
    for pid in session_members(worker):
        try:os.kill(pid,sig)
        except ProcessLookupError:pass


def cleanup_children(children,grace=.7,worker=None):
    signal_members(signal.SIGTERM,worker)
    end=time.monotonic()+grace
    while time.monotonic()<end:
        for child in children:child.poll()
        if not session_members(worker):return
        time.sleep(.02)
    signal_members(signal.SIGKILL,worker)
    for child in children:
        try:child.wait(timeout=.2)
        except subprocess.TimeoutExpired:pass


def child_environment(extra=None):
    env=dict(os.environ)
    if extra:env.update(extra)
    # Neither UI nor application receives the boot status descriptor or API.
    for key in list(env):
        if key.startswith('GR2_BOOT_'):env.pop(key)
    env.pop('GR2_LAUNCHER_INPUT_FD',None)
    env.pop('GR2_LAUNCHER_PHONES_OWNER',None)
    env.update(SDL_VIDEO_DOUBLE_BUFFER='1',SDL_RENDER_VSYNC='1',
               SDL_TOUCH_MOUSE_EVENTS='1',SDL_MOUSE_TOUCH_EVENTS='0')
    return env


def run(config,root):
    if not sys.platform.startswith('linux'):
        raise RuntimeError('Hardware supervisor requires Linux; use --preview on this host')
    if os.getpgrp()!=os.getpid():os.setpgid(0,0)
    stop=[False]
    old_handlers={}
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
        old_handlers[sig]=signal.signal(sig,lambda *_:stop.__setitem__(0,True))
    children=[];reader=panel=bridge=channel=touch=adc=volume=lights=None;status=None
    startup=None
    recovery=USBRecovery(root)
    network=None
    try:
        value=os.environ.get('GR2_BOOT_STATUS_FD')
        if value is not None:
            if os.environ.get('GR2_BOOT_PROTOCOL')!='1':raise RuntimeError('Unknown boot interface')
            status=int(value);os.set_inheritable(status,False);os.set_blocking(status,False)
        reader=Reader(config['platform'])
        network=USBNetwork(root)
        lights=Brightness()
        if config['platform']=='hardware':
            try:
                raw=lights.start_led_pwm()
                if raw is not None:print('gr2-launcher: initialized panel LED PWM; duty='+str(raw),flush=True)
            except (OSError,ValueError) as error:
                print('gr2-launcher: panel LED startup: '+str(error),file=sys.stderr,flush=True)
        touch=Touch(config['touch_rotation'],config.get('touch_device','auto'))
        # Stop only a competing splash display, never our parent synth service.
        subprocess.run(['systemctl','stop','splashscreen.service'],stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2,check=False)
        favourites=Favourites(root/'favourites.json')
        files=FileManager(config,root)
        first_menu=True;boot_ready=False
        while not stop[0]:
            reader.clear_leds()
            # Ignore buttons still held across app/menu transitions.
            if panel:panel.close()
            panel=PanelInput(reader,config['recovery_seconds'])
            a,b=socket.socketpair()
            try:
                ui=subprocess.Popen([sys.executable,'-I',str(root/'launcher.py'),'--ui-fd',str(b.fileno())],
                                    cwd=root,env=child_environment(),pass_fds=(b.fileno(),),
                                    stdin=subprocess.DEVNULL)
                children.append(ui)
            finally:b.close()
            channel=Channel(a)
            last_network=None
            channel.send(dict(type='preferences',error=favourites.error))
            channel.send(dict(type='config',countdown_seconds=config['countdown_seconds'] if first_menu else 0,
                              countdown_delay_seconds=0,
                              touch_rotation=0,op_sign=config['op_sign'],contact_capacity=getattr(touch,'capacity',1)))
            started=last_ui=time.monotonic();last_ping=0;last_scan=0
            apps={};previous=None;ready=False;selection=None;tools=False;arrangement=None
            analog={};last_adc=last_analog=0
            while not stop[0]:
                now=time.monotonic()
                recovery.tick(now)
                network.tick(now)
                current_network=network.snapshot()
                if current_network!=last_network:
                    channel.send(current_network);last_network=current_network
                if lights:lights.tick(now)
                if startup:startup.tick(now)
                file_result=files.poll()
                if file_result is not None:
                    channel.send(dict(type='files',volumes=files.catalog(),busy=False,status=file_result))
                    last_scan=0
                if now-last_scan>=config['scan_seconds']:
                    discovered,warnings=discover(storage_roots(config))
                    # Bound menu size and IPC independently of removable media contents.
                    discovered=discovered[:512];apps={app.id:app for app in discovered}
                    public=(arrangement or favourites).catalog(discovered)
                    current=(public,warnings)
                    if current!=previous:
                        channel.send(dict(type='apps',apps=public,warnings=len(warnings)))
                        for warning in warnings:print('gr2-launcher: '+warning,file=sys.stderr,flush=True)
                        previous=current
                    last_scan=now
                for msg in channel.poll():
                    kind=msg.get('type')
                    if kind in ('ready','ping'):last_ui=now
                    if kind=='ready' and not ready:
                        if status is not None and not boot_ready:os.write(status,b'READY\n')
                        boot_ready=True
                        ready=True
                        print('gr2-launcher: menu ready; '+str(len(apps))+' entries',flush=True)
                    elif kind=='countdown' and ready:
                        # UI publishes its actual monotonic deadline after the
                        # first frame, and clears it on every cancellation path.
                        deadline=msg.get('deadline')
                        if deadline is None:
                            if startup:startup.close()
                        elif first_menu and startup is None and config['countdown_seconds']>0:
                            if type(deadline) not in (int,float) or not math.isfinite(deadline):
                                raise RuntimeError('Invalid countdown deadline')
                            if deadline>now:
                                duration=config['countdown_seconds']
                                startup=StartupLEDs(reader,panel,deadline-duration,duration=duration)
                    elif kind=='choose':
                        if not files.busy and not network.busy:selection=msg.get('id');break
                    elif kind=='usb-network' and tools:
                        try:network.request(msg)
                        except ValueError as error:network.error=str(error)
                        channel.send(network.snapshot())
                    elif kind=='arrange':
                        action=msg.get('action')
                        if action=='begin' and arrangement is None:arrangement=favourites.draft()
                        elif action=='commit' and arrangement is not None:
                            if favourites.save(arrangement.ids,arrangement.order):arrangement=None
                            else:arrangement.error=favourites.error
                        elif action=='cancel':arrangement=None
                        preferences=arrangement or favourites
                        channel.send(dict(type='arrange',enabled=arrangement is not None))
                        channel.send(dict(type='preferences',error=preferences.error))
                        channel.send(dict(type='apps',apps=preferences.catalog(apps.values()),warnings=len(warnings)))
                        previous=None
                    elif kind in ('favourite','reorder'):
                        identity=msg.get('id')
                        if isinstance(identity,str) and identity in apps:
                            preferences=arrangement or favourites
                            if kind=='favourite':preferences.toggle(identity)
                            elif isinstance(msg.get('target'),str):
                                preferences.move(identity,msg['target'],msg.get('after'),apps.values())
                            channel.send(dict(type='preferences',error=preferences.error))
                            channel.send(dict(type='apps',apps=preferences.catalog(apps.values()),warnings=len(warnings)))
                            previous=None
                    elif kind=='files' and tools:
                        if msg.get('action')=='list':
                            channel.send(dict(type='files',volumes=files.catalog(),busy=files.busy))
                        else:
                            try:
                                files.start(msg)
                                channel.send(dict(type='files',volumes=files.catalog(),busy=True,status='Working...'))
                            except ValueError as error:
                                channel.send(dict(type='files',volumes=files.catalog(),busy=files.busy,status=str(error)))
                    elif kind=='tools':
                        if arrangement is not None:
                            arrangement=None;previous=None;last_scan=0
                        tools=bool(msg.get('enabled'))
                        if tools and hasattr(touch,'reset_contacts'):touch.reset_contacts()
                        if tools and adc is None and config['platform']=='hardware':adc=PanelADC()
                        elif not tools and adc:adc.close();adc=None
                    elif kind not in ('ready','ping'):raise RuntimeError('Unexpected menu message')
                for event,source_stamp in panel.poll():
                    kind,name,value=event
                    if kind=='recovery':
                        if name=='stock' and not files.busy:selection='stock'
                        else:channel.send(dict(type='back'))
                    elif tools:channel.send(dict(type='panel',event=event,timestamp=source_stamp))
                    elif kind=='turn' and name=='OP':channel.send(dict(type='move',delta=value*config['op_sign']))
                    elif kind=='button':
                        channel.send(dict(type='interact'))
                        if not value:
                            if name in ('PLAY','OP_PUSH'):channel.send(dict(type='activate'))
                            elif name=='PRESET':selection='stock'
                pointer_events=touch.poll()
                if tools and hasattr(touch,'poll_contacts'):
                    for event,stamp,precise in touch.poll_precise_contacts():
                        if lights:lights.activity()
                        channel.send(dict(type='touch_contact',event=event,timestamp=stamp,precise=precise,quantum=getattr(touch,'contact_quantum',None)))
                for kind,x,y in pointer_events:
                    channel.send(dict(type='touch',event=(kind,x,y)))
                if adc and now-last_adc>=.005:
                    sample=adc.read();last_adc=now
                    if sample:analog[str(sample[0])]=sample[1]
                    if now-last_analog>=.1:
                        channel.send(dict(type='analog',values=analog));last_analog=now
                if selection is not None and not network.busy:break
                if ui.poll() is not None:raise RuntimeError('Menu exited before choosing an entry')
                if (not ready and now-started>10) or (ready and now-last_ui>3):
                    raise RuntimeError('Menu stopped responding')
                if ready and now-last_ping>=1:
                    if status is not None:os.write(status,b'PING\n')
                    last_ping=now
                time.sleep(.001)
            if startup:
                panel.close();panel=None
                startup.close(flush=True);startup=None
            # GUI exits after selection; ensure every display-owning child is gone
            # before starting a new display client.
            cleanup_children(children,.4,recovery.worker)
            channel.sock.close();channel=None
            if adc:adc.close();adc=None
            if stop[0] or selection in (None,'stock'):return 0
            # Re-read manifests and mount state rather than executing a stale entry.
            fresh,_=discover(storage_roots(config))
            app=next((entry for entry in fresh if entry.id==selection),None)
            if app is None:raise RuntimeError('Selected application was removed')
            bridge=Bridge(app.controls,config['op_sign'])
            shared_volume=app.volume in ('alsa','native') and config['platform']=='hardware'
            if app.input_analog or shared_volume:
                adc=PanelADC()
            if shared_volume:
                volume=SessionVolume(app.volume,adc)
            if lights and lights.saver_saved and not lights.restore_saver():raise RuntimeError('Cannot restore previous saver lighting')
            app_analog={};last_adc=last_analog=0
            # Give udev/libinput the new virtual input devices before SDL enumerates.
            subprocess.run(['udevadm','settle','--timeout=1'],stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=1.5,check=False)
            env=child_environment(app.env);fds=();app_socket=None
            env['GR2_ENCODER_RESPONSE_PATH']=str(root/'gr2launcher/encoder_response.py')
            if volume:env=volume.environment(env)
            if app.input_events:
                a,app_socket=socket.socketpair();channel=Channel(a)
                env['GR2_LAUNCHER_INPUT_FD']=str(app_socket.fileno());fds=(app_socket.fileno(),)
            try:
                application=subprocess.Popen(app.command,cwd=app.cwd,env=env,pass_fds=fds,
                                             stdin=subprocess.DEVNULL,close_fds=True)
            finally:
                if app_socket:app_socket.close()
            children.append(application)
            if getattr(app,'input_multitouch',False):touch.reset_contacts()
            print('gr2-launcher: running '+app.id,flush=True)
            if panel is None:panel=PanelInput(reader,config['recovery_seconds'])
            panel.discard_regular()
            forced_return=None
            while not stop[0] and forced_return is None and application.poll() is None:
                now=time.monotonic()
                recovery.tick(now)
                for event,source_stamp in panel.poll():
                    lights.activity()
                    if event[0]=='recovery':forced_return=event[1];break
                    if channel:channel.send(dict(type='panel',event=event,timestamp=source_stamp))
                    bridge.event(event)
                for event in touch.poll():
                    lights.activity()
                    bridge.pointer(event)
                    if channel and not getattr(app,'input_multitouch',False):channel.send(dict(type='touch',event=event))
                if channel and getattr(app,'input_multitouch',False):
                    for event,stamp,precise in touch.poll_precise_contacts():
                        if lights:lights.activity()
                        channel.send(dict(type='touch_contact',event=event,timestamp=stamp,precise=precise,quantum=getattr(touch,'contact_quantum',None)))
                if adc and now-last_adc>=.002:
                    sample=adc.read();last_adc=now
                    lights.analog(sample)
                    if volume:volume.sample(sample)
                    if sample:app_analog[str(sample[0])]=sample[1]
                    if channel and now-last_analog>=.01:
                        channel.send(dict(type='analog',values=app_analog));last_analog=now
                if channel:
                    try:
                        for msg in channel.poll():
                            if msg.get('type')=='leds':reader.set_leds(msg.get('values'))
                            elif msg.get('type')=='screen_saver':
                                try:channel.send(lights.saver_request(msg))
                                except ValueError as error:channel.send(dict(type='screen_saver',id=msg.get('id'),active=bool(lights.saver_saved),error=str(error)))
                            elif msg.get('type')=='brightness':
                                try:channel.send(lights.request(msg))
                                except ValueError:channel.send(dict(type='brightness',id=msg.get('id'),values={},errors={'request':'Invalid brightness request'}))
                    except (RuntimeError,ConnectionError):
                        lights.activity();channel.sock.close();channel=None
                lights.tick(now)
                bridge.tick(now)
                if volume:volume.tick(now)
                if now-last_ping>=1:
                    if status is not None:os.write(status,b'PING\n')
                    last_ping=now
                time.sleep(.001)
            lights.restore_saver()
            reader.clear_leds()
            result=application.returncode
            cleanup_children(children,worker=recovery.worker)
            if volume:volume.close();volume=None
            if adc:adc.close();adc=None
            if channel:channel.sock.close();channel=None
            bridge.close();bridge=None
            children.clear()
            if stop[0] or forced_return=='stock' or (forced_return is None and result!=0):return 0
            print('gr2-launcher: app ended; returning to menu',flush=True)
            first_menu=False

    finally:
        if network:network.close()
        if lights:lights.restore_saver()
        if 'files' in locals():files.executor.shutdown(wait=True)
        try:
            try:recovery.close()
            finally:cleanup_children(children)
        finally:
            try:
                try:
                    if volume:volume.close()
                finally:
                    if channel:channel.sock.close()
                    if bridge:bridge.close()
            finally:
                try:
                    try:
                        try:
                            if adc:adc.close()
                        finally:
                            if touch:touch.close()
                    finally:
                        try:
                            if panel:panel.close()
                        finally:
                            try:
                                if startup:startup.close(flush=True)
                            finally:
                                if reader:reader.close()
                finally:
                    if status is not None:os.close(status)
                    for sig,handler in old_handlers.items():signal.signal(sig,handler)
