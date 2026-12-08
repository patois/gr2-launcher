"""Session-owned uinput keyboard/mouse; no global mapping or ALSA changes."""
import fcntl
import os
import struct
import time

EVENT=struct.Struct('@llHHi')
KEYS={'ENTER':28,'ESCAPE':1,'UP':103,'DOWN':108,'LEFT':105,'RIGHT':106,
      'SPACE':57,'TAB':15,'BACKSPACE':14,'CTRL':29,'F5':63,'F7':65,
      'LEFT_CLICK':272,'RIGHT_CLICK':273}
BUTTONS={'PLAY':'ENTER','OP_PUSH':'ENTER','PRESET':'ESCAPE','PEQ':'UP','MAC':'DOWN',
         'EFX':'LEFT','MOD':'RIGHT','MIX':'SPACE','ENV':'TAB','WIN':'BACKSPACE',
         'SETTINGS':'F5','FIL':'F7'}


class Device:
    def __init__(self,mouse=False):
        self.fd=None
        self.mouse=mouse
        self.x,self.y=512,300
        self.created=False
        try:
            self.fd=os.open('/dev/uinput',os.O_WRONLY|os.O_CLOEXEC)
            fcntl.ioctl(self.fd,0x40045564,1)
            for code in ((272,273) if mouse else range(1,256)):
                fcntl.ioctl(self.fd,0x40045565,code)
            maximum=[0]*64
            if mouse:
                fcntl.ioctl(self.fd,0x40045564,3)
                for code in (0,1):fcntl.ioctl(self.fd,0x40045567,code)
                maximum[0],maximum[1]=1023,599
                fcntl.ioctl(self.fd,0x40045564,2);fcntl.ioctl(self.fd,0x40045566,8)
            name=b'GR-2 launcher mouse' if mouse else b'GR-2 launcher keyboard'
            descriptor=struct.pack('=80sHHHHI',name,3,0x1209,0x4753,1,0)
            self.write(descriptor+struct.pack('=256i',*(maximum+[0]*192)))
            fcntl.ioctl(self.fd,0x5501);self.created=True
        except BaseException:self.close();raise

    def write(self,data):
        if os.write(self.fd,data)!=len(data):raise OSError('Short uinput write')

    def emit(self,events):
        if self.mouse:
            # Keep both coordinates present for the SDL2 KMSDRM absolute-mouse
            # backend, even when only one axis changes (ScummVM reference).
            x,y=self.x,self.y
            events=[(3,0,x+1 if x<1023 else x-1),(3,1,y+1 if y<599 else y-1),
                    (3,0,x),(3,1,y)]+events
        self.write(b''.join(EVENT.pack(0,0,*e) for e in events+[(0,0,0)]))

    def close(self):
        if self.fd is not None:
            try:
                if self.created:fcntl.ioctl(self.fd,0x5502)
            finally:os.close(self.fd);self.fd=None


class Bridge:
    def __init__(self,mode,sign=-1):
        self.keyboard=self.mouse=None
        self.mode,self.sign=mode,sign
        self.held={};self.pulses={}
        try:
            if mode!='none':self.keyboard=Device()
            if mode!='none':self.mouse=Device(True)
        except BaseException:self.close();raise

    def hold(self,source,action,down):
        if self.keyboard is None:return
        actions={'MENU':('CTRL','F5'),'OSK':('CTRL','F7')}.get(action,(action,))
        for name in actions if down else reversed(actions):
            code=KEYS[name]
            owners=self.held.setdefault(code,set());before=bool(owners)
            if down:owners.add(source)
            else:owners.discard(source)
            if before!=bool(owners):
                (self.mouse if code>=272 else self.keyboard).emit([(1,code,int(bool(owners)))])

    def pulse(self,action):
        source='pulse:'+action
        self.hold(source,action,True);self.pulses[action]=time.monotonic()+.035

    def tick(self,now):
        for action,end in list(self.pulses.items()):
            if now>=end:self.hold('pulse:'+action,action,False);del self.pulses[action]

    def event(self,event):
        kind,name,value=event
        if self.mode=='none':return
        if kind=='turn':
            if self.mode=='mouse' and name in ('OP','TOP1','TOP2'):
                if name=='TOP2':self.mouse.emit([(2,8,value)])
                else:
                    if name=='OP':self.mouse.x=max(1,min(1023,self.mouse.x+value*self.sign*12))
                    else:self.mouse.y=max(0,min(599,self.mouse.y-value*12))
                    self.mouse.emit([])
            elif name=='OP':self.pulse('DOWN' if value*self.sign>0 else 'UP')
        elif kind=='button':
            # Defer the two recovery buttons until release, suppressing the
            # normal actions if their held combination is consumed.
            if name in ('PLAY','PRESET'):
                if not value:self.pulse(BUTTONS[name])
                return
            action=BUTTONS.get(name)
            if self.mode=='mouse':action={'OP_PUSH':'LEFT_CLICK','REC':'RIGHT_CLICK',
                                        'SETTINGS':'MENU','FIL':'OSK'}.get(name,action)
            if action:self.hold(name,action,value)

    def pointer(self,event):
        if self.mouse is None:return
        kind,x,y=event;self.mouse.x,self.mouse.y=x,y
        self.mouse.emit([])
        if kind=='down':self.hold('touch','LEFT_CLICK',True)
        elif kind in ('up','cancel'):self.hold('touch','LEFT_CLICK',False)

    def close(self):
        try:
            if self.keyboard:
                for code,owners in self.held.items():
                    if owners:(self.mouse if code>=272 else self.keyboard).emit([(1,code,0)])
        finally:
            try:
                if self.mouse:self.mouse.close();self.mouse=None
            finally:
                if self.keyboard:self.keyboard.close();self.keyboard=None
