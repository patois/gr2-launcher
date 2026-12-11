"""Touch browser for app storage; filesystem operations belong to the supervisor."""


class FileBrowser:
    def __init__(self):
        self.volumes=[];self.volume=0;self.target=0;self.index=0
        self.status='';self.busy=False;self.pending=None

    def update(self,message):
        self.volumes=message.get('volumes',[])
        self.volume=min(self.volume,max(0,len(self.volumes)-1))
        self.target=min(self.target,max(0,len(self.targets())-1))
        self.index=min(self.index,max(0,len(self.entries())-1))
        self.busy=message.get('busy',False);self.status=message.get('status',self.status)
        self.pending=None

    def current(self):return self.volumes[self.volume] if self.volumes else None
    def entries(self):return self.current()['entries'] if self.current() else []
    def targets(self):return [v for i,v in enumerate(self.volumes) if i!=self.volume]

    def step(self,delta):
        if not self.busy and not self.pending and self.entries():
            self.index=(self.index+delta)%len(self.entries())

    def tap(self,x,y):
        if self.busy:return None
        if self.pending:
            if 806<=x<=992 and 518<=y<=574:
                request=self.pending;self.pending=None;self.busy=True;self.status='Working...'
                return request
            if 610<=x<=786 and 518<=y<=574:self.pending=None
            return None
        if 806<=x<=992 and 24<=y<=79:return dict(type='files-close')
        if 32<=x<=490 and 100<=y<=150 and self.volumes:
            self.volume=(self.volume+1)%len(self.volumes);self.index=0;self.target=0
        elif 510<=x<=992 and 100<=y<=150 and self.targets():self.target=(self.target+1)%len(self.targets())
        elif 32<=x<=992 and 164<=y<444:
            index=(self.index//5)*5+(y-164)//56
            if index<len(self.entries()):self.index=index
        elif 455<=y<=500:
            if x<220:self.step(-5)
            elif x>806:self.step(5)
        elif 518<=y<=574:
            if x<210:return dict(type='files',action='list')
            volume=self.current()
            if not volume:return None
            action=('eject' if x>=806 else 'uninstall' if x>=610 else 'move' if x>=410 else 'install')
            if action=='eject' and volume['source']!='USB':
                self.status='Select a USB volume under BROWSE to eject it.';return None
            if action!='eject' and not self.entries():return None
            request=dict(type='files',action=action,root=volume['root'])
            if action!='eject':request['folder']=self.entries()[self.index]['folder']
            if action in ('install','move'):
                if not self.targets():
                    self.status='Mount another storage volume to copy apps.';return None
                if self.entries()[self.index]['error']:
                    self.status='App manifest is invalid; repair it before copying.';return None
                request['target']=self.targets()[self.target]['root']
            self.pending=request

    def panel(self,event):
        kind,name,value=event
        if kind=='turn' and name=='OP':self.step(value)
        elif kind=='button' and not value and name=='PRESET':
            if self.pending:self.pending=None
            elif not self.busy:return dict(type='files-close')
        # Confirmation is deliberately an explicit on-screen action.

    def draw(self,sdl):
        cyan=(71,210,197);muted=(143,160,174);orange=(246,174,88);bg=(25,34,45)
        sdl.clear();sdl.text('APP FILE MANAGER',32,32,4,cyan)
        sdl.rect(806,24,186,55,bg);sdl.text('< TOOLS',820,42,3,cyan)
        volume=self.current();targets=self.targets()
        for x,label in [(32,'BROWSE: '+(str(self.volume+1)+' '+volume['source'] if volume else 'NO STORAGE')),
                        (510,'TO: '+(str(self.target+1)+' '+targets[self.target]['source'] if targets else 'NO DESTINATION'))]:
            sdl.rect(x,100,458 if x==32 else 482,50,bg);sdl.text(label,x+12,116,2,cyan,36)
        if self.pending:
            action=self.pending['action']
            sdl.text('CONFIRM '+action.upper(),32,180,4,orange)
            sdl.text(self.pending.get('folder',volume['root']),32,240,2,muted,76)
            if action=='uninstall':
                sdl.text('DELETE THIS APP AND ALL DATA INSIDE ITS FOLDER?',32,310,2,orange)
            elif action=='eject':sdl.text('UNMOUNT ALL PARTITIONS ON THIS USB DEVICE?',32,310,2,orange)
            else:
                sdl.text('DESTINATION: '+self.pending['target'],32,300,2,muted,76)
                sdl.text('COPY APP AND ITS DATA'+(' THEN REMOVE SOURCE?' if action=='move' else '?'),32,350,2,orange)
            sdl.rect(610,518,176,56,bg);sdl.text('CANCEL',630,540,2,cyan)
            sdl.rect(806,518,186,56,cyan);sdl.text('CONFIRM',824,540,3,(14,20,28))
        else:
            for i,entry in enumerate(self.entries()[(self.index//5)*5:(self.index//5)*5+5]):
                y=164+i*56;selected=(self.index%5)==i
                sdl.rect(32,y,960,50,(28,55,59) if selected else bg)
                if selected:sdl.rect(32,y,960,50,cyan,True)
                sdl.text(entry['name'],44,y+8,2,cyan if selected else muted,55)
                sdl.text(entry['error'] or entry['folder'],44,y+32,1,orange if entry['error'] else muted,120)
            if not self.entries():sdl.text('NO APP DIRECTORIES ON THIS VOLUME',32,210,2,muted)
            sdl.text('< PREV',32,474,2,muted);sdl.text('NEXT >',900,474,2,muted)
            sdl.text((volume['root'] if volume else 'INSERT USB STORAGE')+'  '+str(len(self.entries()))+' APPS',200,474,1,muted,95)
            for x,label in [(32,'REFRESH'),(220,'INSTALL'),(420,'MOVE'),(620,'UNINSTALL'),(820,'EJECT USB')]:
                sdl.rect(x-4,518,176,56,bg);sdl.text(label,x+5,540,2,cyan)
        sdl.text(self.status or (volume.get('error','') or volume.get('warning','') if volume else ''),32,590,1,orange,155)
