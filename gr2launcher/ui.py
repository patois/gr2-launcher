"""Display-only child. Never opens SPI/GPIO or starts applications."""
import json
import math
import os
import select
import socket
import time
from .graphics import SDL
from .screen_test import ScreenTest
from .file_browser import FileBrowser
from .system_info import SystemInfo, size
from .hardware import BUTTON_BITS, ENCODER_BITS

CYAN=(71,210,197)
MUTED=(143,160,174)
ORANGE=(246,174,88)
TOOLS=(('INPUT CHECK','Buttons, encoders and faders','input-open'),
       ('SCREEN CHECK','Display patterns and touch','screen-test'),
       ('APP FILE MANAGER','Browse and manage app files','files-open'),
       ('USB NETWORK / SSH','Live connection and startup check','usb-open'))


class Menu:
    def __init__(self,apps=(),countdown=0):
        self.apps=[];self.selected='stock';self.page_override=None;self.update(apps)
        self.preference_error=''
        self.arrange=False;self.arrange_original=None;self.arrange_page=0;self.drag=None;self.pointer=None
        self.contact_start=None;self.star_contact=None;self.edge=None;self.edge_at=0
        self.countdown_starts=time.monotonic()
        self.deadline=self.countdown_starts+countdown if countdown else None
        self.rotation=0;self.warning_count=0
        self.input_check=False;self.tool_index=0;self.op_sign=-1;self.system=SystemInfo()
        self.network_page=False;self.network_row=0
        self.usb=dict(enabled=None,startup=False,busy=False,network=False,ssh=None,addresses=[],error='')
        self.files=None;self.tools=False;self.screen=None;self.contact_capacity=1;self.buttons={};self.turns={};self.analog={};self.last_input=''

    def set_countdown(self,seconds,now,delay=0):
        self.countdown_starts=now+delay
        self.deadline=self.countdown_starts+seconds if seconds else None

    def interact(self):self.deadline=None

    def update(self,apps):
        self.apps=sorted(apps,key=lambda app:not app.get('favourite',False))
        if self.selected not in self.ids():self.selected='stock'
        if self.page_override is not None:
            self.page_override=min(self.page_override,max(0,(len(self.apps)-1)//4))
            if self.selected not in ('stock','tools') and max(0,self.ids().index(self.selected)-1)//4!=self.page_override:
                self.selected=self.apps[self.page_override*4]['id']
        if hasattr(self,'arrange_page'):
            self.arrange_page=min(self.arrange_page,max(0,(len(self.apps)-1)//4))
            if self.drag and self.drag not in self.ids():self.cancel_drag()

    def ids(self):return ['stock']+[a['id'] for a in self.apps]+['tools']

    def move(self,delta):
        self.interact();self.page_override=None;ids=self.ids()
        self.selected=ids[(ids.index(self.selected)+delta)%len(ids)]
        if self.arrange:self.cancel_drag();self.arrange_page=max(0,self.ids().index(self.selected)-1)//4

    def coordinates(self,x,y):
        if self.rotation==180:x,y=1023-x,599-y
        elif self.rotation==90:x,y=int(y*1024/600),int((1024-x)*600/1024)
        elif self.rotation==270:x,y=int((600-y)*1024/600),int(x*600/1024)
        return x,y

    def tap(self,x,y):
        self.interact();x,y=self.coordinates(x,y)
        if self.tools:
            if self.network_page:
                if 806<=x<=992 and 20<=y<=90:return dict(type='usb-close')
                for row,y0 in enumerate((150,282)):
                    if 32<=x<=992 and y0<=y<y0+108:
                        self.network_row=row;return self.network_toggle()
                return None
            if self.files:return self.files.tap(x,y)
            if self.screen:return self.screen.tap(x,y)
            if self.input_check:
                if 806<=x<=992 and 20<=y<=90:return dict(type='input-close')
                self.last_input='TOUCH '+str(x)+', '+str(y)
                return None
            if 806<=x<=992 and 20<=y<=90:return 'back'
            if 632<=x<=992 and 516<=y<=559:
                self.tool_index=3;return self.open_tool()
            for i in range(3):
                if 32<=x<608 and 110+i*130<=y<228+i*130:
                    self.tool_index=i;return self.open_tool()
            return None
        if 806<=x<=992 and 20<=y<=90:return 'tools'
        if 610<=x<790 and 518<=y<=574:
            return dict(type='arrange-cancel') if self.arrange else 'arrange'
        if self.arrange and 806<=x<=992 and 518<=y<=574:return 'arrange'
        if 32<=x<=992 and 106<=y<=207:
            if self.selected=='stock' and not self.arrange:return 'stock'
            self.selected='stock';self.page_override=None
        if 806<=x<=992 and 518<=y<=574:return self.selected
        for app,box in self.cards():
            a,b,w,h=box
            if a<=x<a+w and b<=y<b+h:
                if x>=a+w-60 and y<b+60:return self.favourite(app['id'])
                if self.selected==app['id'] and not self.arrange:return self.selected
                self.selected=app['id'];self.page_override=None;break
        if self.apps and 465<=y<=500:
            direction=-1 if 32<=x<130 else 1 if 890<=x<=992 else 0
            if direction:
                page=self.page()
                page=(page+direction)%math.ceil(len(self.apps)/4)
                self.selected=self.apps[page*4]['id']
                self.arrange_page=page;self.page_override=None

    def favourite(self,identity=None):
        identity=self.selected if identity is None else identity
        if identity in {app['id'] for app in self.apps}:
            self.interact();self.page_override=self.page()
            return dict(type='favourite',id=identity)

    def page(self):
        if self.arrange:return self.arrange_page
        if self.page_override is not None:return self.page_override
        index=0 if self.selected=='tools' else self.ids().index(self.selected)
        return max(0,index-1)//4

    def cards(self):
        for offset,app in enumerate(self.apps[self.page()*4:self.page()*4+4]):
            yield app,(32+(offset%2)*488,229+(offset//2)*115,472,99)

    def cancel_drag(self):
        self.drag=None;self.pointer=None;self.edge=None;self.contact_start=None;self.star_contact=None

    def toggle_arrange(self):
        self.interact();self.cancel_drag()
        self.arrange_page=self.page()
        if not self.arrange:self.arrange_original=[dict(app) for app in self.apps]
        self.arrange=not self.arrange
        if not self.arrange and self.apps:
            self.page_override=self.arrange_page
            self.selected=self.apps[self.arrange_page*4]['id']

    def drop_target(self,x,y):
        source=next((app for app in self.apps if app['id']==self.drag),None)
        for app,(a,b,w,h) in self.cards():
            if a<=x<a+w and b<=y<b+h and source and app['id']!=self.drag:
                if bool(app.get('favourite'))==bool(source.get('favourite')):
                    return dict(type='reorder',id=self.drag,target=app['id'],after=self.ids().index(self.drag)<self.ids().index(app['id']))

    def contact(self,kind,x,y,now=None):
        now=time.monotonic() if now is None else now
        if self.tools and self.screen:
            self.interact();return self.screen.contact(kind,*self.coordinates(x,y))
        if kind=='cancel':self.cancel_drag();return None
        if kind=='down':
            self.cancel_drag();self.interact();self.contact_start=(x,y)
            if not self.tools:
                px,py=self.coordinates(x,y)
                for app,(a,b,w,h) in self.cards():
                    if a+w-60<=px<a+w and b<=py<b+60:
                        self.star_contact=app['id'];self.page_override=self.page();break
            if self.arrange and not self.tools:
                px,py=self.coordinates(x,y)
                for app,(a,b,w,h) in self.cards():
                    if a<=px<a+w and b<=py<b+h and not (px>=a+w-60 and py<b+60):
                        self.drag=app['id'];self.pointer=(px,py);break
        elif kind=='move' and self.drag:
            self.pointer=self.coordinates(x,y)
            px,py=self.pointer
            edge=(-1 if px<48 or (px<130 and 465<=py<=500) else
                  1 if px>976 or (px>890 and 465<=py<=500) else None)
            if edge!=self.edge:self.edge=edge;self.edge_at=now+.7
        elif kind=='up':
            if self.drag:
                result=self.drop_target(*self.coordinates(x,y));self.cancel_drag()
                return result
            start=self.contact_start;star=self.star_contact
            self.contact_start=None;self.star_contact=None
            if start and abs(x-start[0])+abs(y-start[1])<40:
                if star:return self.favourite(star)
                return self.tap(x,y)

    def tick(self,now):
        if self.drag and self.edge and now>=self.edge_at:
            page=max(0,min(self.arrange_page+self.edge,max(0,(len(self.apps)-1)//4)))
            self.edge_at=now+.7
            if page!=self.arrange_page:self.arrange_page=page;return True
        return False

    def draw(self,sdl):
        if self.tools:return self.draw_tools(sdl)
        sdl.clear()
        sdl.text('GR-2',32,27,5,CYAN)
        sdl.text('APPLICATION LAUNCHER',220,36,3)
        if not self.arrange:sdl.text('CHOOSE WHAT TO PLAY',32,78,2,MUTED)
        sdl.rect(806,24,186,55,(28,55,59) if self.selected=='tools' else (25,34,45))
        sdl.text('TOOLS',843,42,3,CYAN)
        selected=self.selected=='stock'
        sdl.rect(32,106,960,101,(45,38,31) if selected else (26,31,39))
        sdl.rect(32,106,6,101,ORANGE)
        if selected:sdl.rect(32,106,960,101,ORANGE,True)
        sdl.text('ORIGINAL SYNTH',55,124,4,ORANGE)
        sdl.text('CONTINUE TO THE GR-2',56,169,2,MUTED)
        if self.deadline and time.monotonic()>=self.countdown_starts:
            remain=max(0,math.ceil(self.deadline-time.monotonic()))
            sdl.text('STARTING IN '+str(remain)+'S',752,151,2,ORANGE)
        else:sdl.text('URSENGINE',854,151,2,MUTED)
        for app,(x,y,w,h) in self.cards():
            selected=self.selected==app['id']
            sdl.rect(x,y,w,h,(28,55,59) if selected else (25,34,45))
            if selected:sdl.rect(x,y,w,h,CYAN,True)
            sdl.text(app['name'],x+17,y+17,3,CYAN if selected else (226,233,238),21)
            sdl.star(x+w-31,y+31,18,ORANGE if app.get('favourite') else MUTED,bool(app.get('favourite')))
            if self.arrange:
                sdl.rect(x+w-45,y+66,28,2,MUTED);sdl.rect(x+w-45,y+73,28,2,MUTED)
                if app['id']==self.drag:sdl.rect(x,y,w,h,ORANGE,True)
            sdl.text(app.get('description',''),x+17,y+53,2,MUTED,31)
            sdl.text(app['source']+' / '+app.get('kind','app'),x+17,y+78,1,MUTED,65)
        if not self.apps:
            sdl.text('NO APPLICATIONS FOUND',54,260,3)
            sdl.text('ADD GR2-APP.JSON ENTRIES UNDER APPS/',54,306,2,MUTED)
            sdl.text('ON INTERNAL STORAGE OR A MOUNTED USB DRIVE',54,337,2,MUTED)
        pages=max(1,math.ceil(len(self.apps)/4))
        page=self.page()+1
        sdl.text('< PREV',32,479,2,MUTED)
        sdl.text(str(len(self.apps))+' ENTRIES  /  PAGE '+str(page)+' OF '+str(pages),315,479,2,MUTED)
        sdl.text('NEXT >',920,479,2,MUTED)
        sdl.rect(32,509,960,1,(51,65,78))
        sdl.text('DRAG CARDS TO REORDER' if self.arrange else 'OP: SELECT   PUSH / PLAY: START',32,529,2)
        sdl.text('CONFIRM SAVES / CANCEL DISCARDS' if self.arrange else 'HOLD PLAY+PRESET: MENU   ADD SHIFT: SYNTH',32,558,2,MUTED)
        sdl.rect(806,518,186,56,CYAN)
        sdl.text('CONFIRM' if self.arrange else 'START >',834,538,3,(14,20,28))
        sdl.rect(610,518,176,56,(25,34,45));sdl.text('CANCEL' if self.arrange else 'ARRANGE',630,540,2,CYAN)
        if self.drag and self.pointer:
            target=self.drop_target(*self.pointer)
            if target:
                for app,(x,y,w,h) in self.cards():
                    if app['id']==target['target']:
                        sdl.rect(x,y,w,h,ORANGE,True);sdl.rect(x+2,y+2,w-4,h-4,ORANGE,True)
            sdl.text('MOVE WITHIN FAVOURITES OR OTHER APPS',32,78,2,ORANGE)
            px,py=self.pointer;gx=max(32,min(762,px-115));gy=max(106,min(440,py-55))
            sdl.rect(gx,gy,230,38,(45,38,31));sdl.rect(gx,gy,230,38,ORANGE,True)
            app=next(app for app in self.apps if app['id']==self.drag)
            sdl.text(app['name'],gx+12,gy+12,2,ORANGE,17)
        elif self.arrange:sdl.text('DROP ON A CARD TO TAKE ITS POSITION',32,78,2,CYAN)
        if self.preference_error:sdl.text(self.preference_error,32,590,1,ORANGE)
        elif self.warning_count:sdl.text(str(self.warning_count)+' APP WARNINGS IN LOG',32,590,1,ORANGE)

    def open_tool(self):
        action=dict(type=TOOLS[self.tool_index][2])
        if action['type']=='screen-test':action['enabled']=True
        return action

    def network_toggle(self):
        if self.network_row==1:
            return dict(type='usb-network',action='startup',enabled=not self.usb['startup'])
        if not self.usb['busy'] and type(self.usb['enabled']) is bool:
            return dict(type='usb-network',action='set',enabled=not self.usb['enabled'])

    def tool_move(self,delta):
        self.interact();self.tool_index=(self.tool_index+delta)%len(TOOLS)

    def panel(self,event):
        kind,name,value=event
        self.last_input=str(name)+' '+str(value)
        if self.network_page:
            self.interact()
            if kind=='turn' and name=='OP':self.network_row=(self.network_row+value*self.op_sign)%2
            elif kind=='button' and not value:
                if name in ('PLAY','OP_PUSH'):return self.network_toggle()
                if name=='PRESET':return dict(type='usb-close')
            return None
        if self.files:
            if kind=='turn' and name=='OP':event=(kind,name,value*self.op_sign)
            return self.files.panel(event)
        if not self.tools:return None
        self.interact()
        if not self.screen and not self.input_check:
            if kind=='turn' and name=='OP':self.tool_move(value*self.op_sign)
            elif kind=='button' and not value:
                if name in ('PLAY','OP_PUSH'):return self.open_tool()
                if name=='PRESET':return 'back'
        if self.screen:
            if kind=='button' and name=='PRESET' and not value:return dict(type='screen-test',enabled=False)
            if kind=='turn' and name=='OP':self.screen.step(value)
            elif kind=='button' and name in ('PLAY','OP_PUSH') and not value:self.screen.step()
        if kind=='button':self.buttons[name]=value
        elif kind=='turn':self.turns[name]=self.turns.get(name,0)+value

    def draw_tools(self,sdl):
        if self.network_page:return self.draw_network(sdl)
        if self.files:return self.files.draw(sdl)
        if self.screen:return self.screen.draw(sdl)
        if not self.input_check:return self.draw_overview(sdl)
        sdl.clear();sdl.text('INPUT CHECK',32,32,4,CYAN)
        sdl.rect(806,24,186,55,(25,34,45));sdl.text('< TOOLS',824,42,3,CYAN)
        sdl.text('BUTTONS',32,100,2,MUTED)
        for i,name in enumerate(BUTTON_BITS):
            x=32+(i%7)*139;y=130+(i//7)*53
            pressed=self.buttons.get(name,False)
            sdl.rect(x,y,128,42,CYAN if pressed else (25,34,45))
            sdl.text(name.replace('OP_PUSH','OP PUSH'),x+8,y+15,2,(14,20,28) if pressed else (226,233,238),9)
        sdl.text('ENCODERS: CUMULATIVE STEPS',32,247,2,MUTED)
        for i,name in enumerate(ENCODER_BITS):
            x=32+(i%7)*139;y=275+(i//7)*58
            sdl.rect(x,y,128,49,(25,34,45));sdl.text(name,x+8,y+8,2,MUTED)
            sdl.text(str(self.turns.get(name,0)),x+8,y+30,2,CYAN)
        labels=['ANALOG 0','ANALOG 1','FADER','PHONES','MASTER']
        for i,name in enumerate(labels):
            x=32+i*195;raw=self.analog.get(str(i))
            sdl.text(name,x,420,2,MUTED)
            sdl.rect(x,449,175,15,(25,34,45))
            if raw is not None:sdl.rect(x,449,round(175*raw/65535),15,CYAN)
            sdl.text(str(raw) if raw is not None else 'WAITING',x,480,2)
        sdl.text(self.last_input,32,529,2,ORANGE,70)
        sdl.text('PLAY+PRESET: APPS   SHIFT+PLAY+PRESET: ORIGINAL SYNTH',32,568,2,MUTED)


    def draw_overview(self,sdl):
        sdl.clear();sdl.text('TOOLS',32,32,5,CYAN)
        sdl.text('CHECK YOUR INSTRUMENT / MANAGE YOUR APPS',32,78,2,MUTED)
        sdl.rect(806,24,186,55,(25,34,45));sdl.text('< APPS',830,42,3,CYAN)
        for i,(title,description,_) in enumerate(TOOLS[:3]):
            y=110+i*130;selected=i==self.tool_index
            sdl.rect(32,y,576,118,(28,55,59) if selected else (25,34,45))
            if selected:
                sdl.rect(32,y,576,118,CYAN,True);sdl.rect(32,y,5,118,CYAN)
            sdl.text('0'+str(i+1),52,y+18,2,CYAN if selected else MUTED)
            sdl.text(title,94,y+24,3,CYAN if selected else (226,233,238))
            sdl.text(description,94,y+72,2,MUTED)
            sdl.text('>',568,y+45,3,CYAN)
        sdl.rect(632,110,360,378,(25,34,45))
        sdl.text('SYSTEM',652,128,3,CYAN)
        info=self.system.values
        cpu=info.get('cpu');ram=info.get('ram')
        def bar(y,fraction):
            sdl.rect(652,y,320,7,(51,65,78))
            if fraction is not None:sdl.rect(652,y,round(320*max(0,min(1,fraction))),7,CYAN)
        sdl.text('CPU',652,166,2,MUTED)
        sdl.text(f'{cpu:.0f}% BUSY' if cpu is not None else 'SAMPLING',760,166,2,CYAN)
        bar(190,None if cpu is None else cpu/100)
        sdl.text('RAM',652,210,2,MUTED)
        sdl.text(f'{ram[0]/ram[1]*100:.0f}% USED' if ram else 'UNAVAILABLE',760,210,2,CYAN)
        sdl.text(size(ram[0])+' / '+size(ram[1]) if ram else '--',652,233,2,MUTED)
        bar(257,None if ram is None else ram[0]/ram[1])
        uptime=info.get('uptime')
        clock=(str(uptime//3600)+'H '+str(uptime//60%60)+'M') if uptime is not None else '--'
        sdl.text('UPTIME  '+clock,652,281,2,MUTED)
        sdl.text('KERNEL  '+info.get('kernel','--'),652,307,2,MUTED,26)
        sdl.rect(652,333,320,1,(51,65,78));sdl.text('STORAGE',652,349,2,CYAN)
        volumes=info.get('storage',[])
        for i,label in enumerate(('Internal','USB')):
            entries=[(free,total) for source,free,total in volumes if source==label]
            y=378+i*49
            if entries:
                free=sum(v[0] for v in entries);total=sum(v[1] for v in entries)
                text=label.upper()+'  '+size(free)+' FREE'
                bar(y+25,1-free/total)
            else:text=label.upper()+'  NOT MOUNTED'
            sdl.text(text,652,y,2,MUTED)
        sdl.rect(32,509,960,1,(51,65,78))
        selected=self.tool_index==3
        sdl.rect(632,516,360,43,(28,55,59) if selected else (25,34,45))
        if selected:sdl.rect(632,516,360,43,CYAN,True)
        sdl.text('USB NETWORK / SSH >',650,531,2,CYAN)
        sdl.text('OP: SELECT   PUSH / PLAY: OPEN',32,532,2)
        sdl.text('PLAY+PRESET: APPS   SHIFT+PLAY+PRESET: ORIGINAL SYNTH',32,568,2,MUTED)

    def draw_network(self,sdl):
        sdl.clear();sdl.text('USB NETWORK / SSH',32,32,3,CYAN)
        sdl.rect(806,24,186,55,(25,34,45));sdl.text('< TOOLS',824,42,3,CYAN)
        sdl.text('CURRENT DEVICE STATE / SAVED STARTUP PREFERENCE',32,100,2,MUTED)
        enabled=self.usb['enabled'];busy=self.usb['busy']
        states=('WORKING' if busy else ('UNAVAILABLE' if self.usb.get('error') else 'CHECKING') if enabled is None else 'ON' if enabled else 'OFF',
                'ON' if self.usb['startup'] else 'OFF')
        for row,(y,label,detail) in enumerate(((150,'USB NETWORK / SSH','Connect or disconnect USB networking now.'),
                                              (282,'CHECK AT LAUNCHER START','Ensure USB networking and SSH are on at each launch.'))):
            selected=self.network_row==row
            sdl.rect(32,y,960,108,(28,55,59) if selected else (25,34,45))
            if selected:sdl.rect(32,y,960,108,CYAN,True)
            sdl.text(label,52,y+20,2,CYAN)
            sdl.text(detail,52,y+66,2,MUTED)
            sdl.text(states[row],824,y+24,2,ORANGE if busy and row==0 else CYAN)
        address=', '.join(self.usb.get('addresses',[])) or 'NO USB IP ADDRESS'
        sdl.text(address,32,415,2,CYAN,77)
        ssh=self.usb.get('ssh')
        sdl.text('SSH SERVICE: '+('UNKNOWN' if ssh is None else 'RUNNING' if ssh else 'STOPPED'),32,448,2,MUTED)
        sdl.text('OFF keeps USB audio/MIDI and SSH on other interfaces.',32,481,2,MUTED)
        sdl.text('Adding a missing network function reconnects USB audio/MIDI.',32,514,2,MUTED)
        sdl.text(self.usb.get('error') or 'OP: SELECT   PUSH / PLAY: TOGGLE   PRESET: TOOLS',32,564,2,ORANGE if self.usb.get('error') else MUTED,78)


def run(fd=None,preview=False,snapshot=None,demo=False):
    os.environ.setdefault('SDL_VIDEO_DOUBLE_BUFFER','1')
    os.environ.setdefault('SDL_RENDER_VSYNC','1')
    os.environ['SDL_TOUCH_MOUSE_EVENTS']='0'
    os.environ['SDL_MOUSE_TOUCH_EVENTS']='0'
    connection=socket.socket(fileno=fd) if fd is not None else None
    if connection:connection.setblocking(False)
    menu=Menu()
    if preview:
        menu.update([{'id':str(i),'name':name,'description':desc,'source':source,'kind':'app'}
                     for i,(name,desc,source) in enumerate([
                         ('Example app','Ready to launch','USB'),('Your application','Ready to launch','Internal')])])
    buffer=b'';last_ping=0;ready=False;dirty=True;next_frame=0;last_count=-1
    last_deadline=object()
    note='PRESS KEYS OR TOUCH THE SCREEN';key_note='';touch_note=''
    sdl=SDL()
    def send(message):
        if connection:connection.sendall(json.dumps(message).encode()+b'\n')
    def choose(identity):
        if identity=='arrange':
            action='commit' if menu.arrange else 'begin'
            if not menu.arrange:menu.toggle_arrange()
            if connection:send(dict(type='arrange',action=action))
            elif action=='commit':menu.toggle_arrange()
            return None
        if isinstance(identity,dict):
            if identity['type']=='usb-network' and identity.get('action')=='set':
                # Mark the request pending immediately, before the owner can
                # reply. Keep the actual ON/OFF value until hardware readback.
                if menu.usb['busy']:return None
                menu.usb=dict(menu.usb,busy=True)
            if identity['type'] in ('usb-open','usb-close'):
                menu.network_page=identity['type']=='usb-open';menu.interact();menu.cancel_drag();return None
            if identity['type'] in ('input-open','input-close'):
                menu.input_check=identity['type']=='input-open';menu.interact();menu.cancel_drag();return None
            if identity['type']=='files-open':
                menu.files=FileBrowser();menu.interact()
                send(dict(type='files',action='list'));return None
            if identity['type']=='files-close':
                menu.files=None;return None
            if identity['type']=='arrange-cancel':
                menu.cancel_drag()
                if connection:send(dict(type='arrange',action='cancel'))
                else:
                    menu.update(menu.arrange_original or []);menu.toggle_arrange()
                return None
            if identity['type']=='screen-test':
                menu.screen=ScreenTest(menu.contact_capacity) if identity['enabled'] else None
                menu.interact();menu.cancel_drag();return None
            if connection:send(identity)
            else:
                if identity['type']=='favourite':
                    for app in menu.apps:
                        if app['id']==identity['id']:app['favourite']=not app.get('favourite',False)
                elif identity['type']=='reorder':
                    app=next(app for app in menu.apps if app['id']==identity['id'])
                    menu.apps.remove(app)
                    index=next(i for i,other in enumerate(menu.apps) if other['id']==identity['target'])
                    menu.apps.insert(index+int(identity['after']),app)
                menu.update(menu.apps)
            return None
        if identity in ('tools','back'):
            if menu.files and menu.files.busy:return None
            menu.files=None
            menu.network_page=False
            menu.tools=identity=='tools';menu.screen=None;menu.input_check=False;menu.interact();menu.cancel_drag();menu.arrange=False
            send({'type':'tools','enabled':menu.tools})
            return None
        if menu.arrange or (menu.files and menu.files.busy) or menu.usb['busy']:return None
        if connection:send({'type':'choose','id':identity})
        return 0
    try:
        while True:
            now=time.monotonic()
            if connection and select.select([connection],[],[],0)[0]:
                data=connection.recv(65536)
                if not data:return 0
                buffer+=data
                if len(buffer)>1048576:raise RuntimeError('UI message exceeds limit')
                while b'\n' in buffer:
                    line,buffer=buffer.split(b'\n',1);msg=json.loads(line)
                    kind=msg['type'];dirty=True
                    if kind=='shutdown':return 0
                    if kind=='apps':menu.update(msg['apps']);menu.warning_count=msg.get('warnings',0)
                    elif kind=='files':
                        if menu.files:menu.files.update(msg)
                    elif kind=='preferences':menu.preference_error=msg['error']
                    elif kind=='usb-network':menu.usb=msg
                    elif kind=='arrange':
                        if menu.arrange and not msg['enabled']:menu.toggle_arrange()
                    elif kind=='config':
                        menu.rotation=msg['touch_rotation']
                        menu.op_sign=msg.get('op_sign',-1)
                        menu.contact_capacity=msg.get('contact_capacity',1)
                        menu.set_countdown(msg['countdown_seconds'],now,msg.get('countdown_delay_seconds',0))
                    elif kind=='move' and not menu.tools:menu.move(msg['delta'])
                    elif kind=='activate' and not menu.tools:
                        if choose(menu.selected) is not None:return 0
                    elif kind=='stock':
                        if not (menu.files and menu.files.busy):
                            menu.arrange=False;return choose('stock')
                    elif kind=='back':choose('back')
                    elif kind=='interact':menu.interact()
                    elif kind=='tap':
                        result=menu.tap(msg['x'],msg['y'])
                        if result is not None and choose(result) is not None:return 0
                    elif kind=='panel' and menu.tools:
                        action=menu.panel(msg['event'])
                        if action:choose(action)
                    elif kind=='analog':menu.analog=msg['values']
                    elif kind=='panel' and demo:
                        event,name,value=msg['event']
                        note=str(name)+' '+('DOWN' if value else 'UP') if event=='button' else str(name)+' '+str(value)
                    elif kind=='touch_contact' and menu.tools and menu.screen:
                        event,identity,x,y=msg['event']
                        result=menu.screen.multi_contact(event,identity,*menu.coordinates(x,y))
                        if result is not None and choose(result) is not None:return 0
                    elif kind=='touch' and not demo:
                        result=menu.contact(*msg['event'])
                        if result is not None and choose(result) is not None:return 0
                    elif kind=='touch' and demo:
                        event,x,y=msg['event'];touch_note='TOUCH '+event+' '+str(x)+', '+str(y)
            for event in sdl.events():
                dirty=True
                if event[0]=='quit':
                    if not (menu.files and menu.files.busy):
                        menu.arrange=False;return choose('stock')
                if event[0]=='key':
                    _,key,down=event
                    if down:
                        menu.interact();key_note='MAPPED KEY '+str(key)
                        if menu.network_page and key==27:choose(dict(type='usb-close'))
                        elif menu.network_page and key in (1073741905,1073741903,1073741906,1073741904):menu.network_row=1-menu.network_row
                        elif menu.network_page and key in (13,32):
                            action=menu.network_toggle()
                            if action:choose(action)
                        elif menu.files and key==27:
                            action=menu.files.panel(('button','PRESET',False))
                            if action:choose(action)
                        elif menu.files and key in (1073741905,1073741903):menu.files.step(1)
                        elif menu.files and key in (1073741906,1073741904):menu.files.step(-1)
                        elif menu.screen and key in (1073741905,1073741903,13,32):menu.screen.step()
                        elif menu.screen and key in (1073741906,1073741904):menu.screen.step(-1)
                        elif menu.screen and key==27:choose(dict(type='screen-test',enabled=False))
                        elif menu.tools and not menu.screen and not menu.input_check and not menu.files and key in (1073741905,1073741903):menu.tool_move(1)
                        elif menu.tools and not menu.screen and not menu.input_check and not menu.files and key in (1073741906,1073741904):menu.tool_move(-1)
                        elif menu.tools and not menu.screen and not menu.input_check and not menu.files and key in (13,32):choose(menu.open_tool())
                        elif menu.input_check and key==27:choose(dict(type='input-close'))
                        elif key in (1073741905,1073741903) and not menu.tools:menu.move(1)
                        elif key in (1073741906,1073741904) and not menu.tools:menu.move(-1)
                        elif key in (13,32) and not demo and not menu.tools:
                            if choose(menu.selected) is not None:return 0
                        elif key==ord('r') and not demo and not menu.tools:choose('arrange')
                        elif key==ord('f') and not demo and not menu.tools:
                            action=menu.favourite()
                            if action:choose(action)
                        elif key==ord('t') and not demo:choose('tools')
                        elif key==27:
                            action=dict(type='arrange-cancel') if menu.arrange else 'back' if menu.tools else 'stock'
                            if choose(action) is not None:return 0
                elif event[0]=='touch':
                    _,kind,x,y=event
                    if demo:
                        if kind=='up' and 710<=x<=990 and 470<=y<=570:return 0
                    else:
                        result=menu.contact(kind,x,y)
                        if result is not None and choose(result) is not None:return 0
                elif event[0]=='tap':
                    _,x,y=event;touch_note='TOUCH '+str(x)+', '+str(y)
                    if demo:
                        if 710<=x<=990 and 470<=y<=570:return 0
                    else:
                        result=menu.tap(x,y)
                        if result is not None and choose(result) is not None:return 0
            if menu.tools and not (menu.input_check or menu.screen or menu.files) and menu.system.sample(now):dirty=True
            if menu.tick(now):dirty=True
            count=math.ceil(menu.deadline-now) if menu.deadline else -1
            if count!=last_count:dirty=True;last_count=count
            if menu.deadline and now>=menu.deadline and not menu.usb['busy']:return choose('stock')
            if (dirty and now>=next_frame) or not ready:
                if demo:
                    sdl.clear();sdl.text('INPUT CHECK',40,45,5,CYAN)
                    sdl.text('THIS IS AN APPLICATION RUNNING UNDER THE LAUNCHER',40,130,2)
                    sdl.text(note,40,230,3,ORANGE)
                    sdl.text(key_note,40,280,2,MUTED)
                    sdl.text(touch_note,40,315,2,CYAN)
                    sdl.text('HOLD PLAY+PRESET: MENU   ADD SHIFT: SYNTH',40,360,2,MUTED)
                    sdl.rect(710,470,280,100,CYAN);sdl.text('QUIT TO SYNTH',735,510,3,(14,20,28))
                else:menu.draw(sdl)
                if snapshot:sdl.snapshot(snapshot);return 0
                sdl.present();dirty=False;next_frame=now+1/30
                if not ready:send({'type':'ready'});ready=True
            if ready and menu.deadline!=last_deadline:
                send(dict(type='countdown',deadline=menu.deadline))
                last_deadline=menu.deadline
            if now-last_ping>=1:send({'type':'ping'});last_ping=now
            time.sleep(.005)
    finally:
        sdl.close()
        if connection:connection.close()
