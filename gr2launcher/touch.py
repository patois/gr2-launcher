"""Exclusive evdev touchscreen reader, independent of vendor SDL touch support."""
import fcntl
import os
from pathlib import Path
import struct
import time

EVENT=struct.Struct('@llHHi')


def transform_precise(x,y,rotation):
    if rotation==90:x,y=y,1-x
    elif rotation==180:x,y=1-x,1-y
    elif rotation==270:x,y=1-y,x
    return max(0,min(1,x))*1023,max(0,min(1,y))*599


def transform(x,y,rotation):
    return tuple(round(v) for v in transform_precise(x,y,rotation))


class Contacts:
    """One contact owns a gesture; additional fingers never steal it."""
    def __init__(self,mt,ranges,rotation):
        self.mt,self.ranges,self.rotation=mt,ranges,rotation
        self.slots={};self.slot=0;self.owner=None;self.blocked=False
        self.position=(512,300);self.dropped=False

    def point(self,contact):
        return transform(*[(contact[key]-low)/(high-low)
                           for key,(low,high) in zip(('x','y'),self.ranges)],self.rotation)

    @property
    def quantum(self):
        """One source count in display coordinates, with rotation applied.

        This describes the encoded grid, not the sensor's physical accuracy.
        """
        spans=[high-low for low,high in self.ranges]
        if self.rotation in (90,270):spans.reverse()
        return 1023/spans[0],599/spans[1]

    def precise_point(self,contact):
        return transform_precise(*[(contact[key]-low)/(high-low)
                                   for key,(low,high) in zip(('x','y'),self.ranges)],self.rotation)

    def feed(self,kind,code,value):
        if kind==0 and code==3:
            self.dropped=True;self.blocked=True;self.slots={};self.owner=None
            return [('cancel',*self.position)]
        if self.dropped:
            if kind==0 and code==0:self.dropped=False
            return []
        if kind==3 and code==47:
            if not 0<=value<256:raise ValueError('Invalid touchscreen slot')
            self.slot=value
        slot=self.slots.setdefault(self.slot if self.mt else 0,{'id':-1,'x':None,'y':None})
        if kind==3:
            if code==57 and self.mt:slot['id']=value
            elif code==(53 if self.mt else 0):slot['x']=value
            elif code==(54 if self.mt else 1):slot['y']=value
        elif kind==1 and code==330 and not self.mt:slot['id']=0 if value else -1
        if kind!=0 or code!=0:return []
        contacts={i:c for i,c in self.slots.items() if c['id']>=0}
        if self.blocked:
            if not contacts:self.blocked=False
            return []
        if self.owner is not None:
            if self.owner not in contacts:
                self.owner=None;self.blocked=bool(contacts)
                return [('up',*self.position)]
            contact=contacts[self.owner]
            if contact['x'] is not None and contact['y'] is not None:
                position=self.point(contact)
                if position!=self.position:
                    self.position=position;return [('move',*position)]
        elif contacts:
            owner=min(contacts);contact=contacts[owner]
            if contact['x'] is not None and contact['y'] is not None:
                self.owner=owner;self.position=self.point(contact)
                return [('down',*self.position)]
        return []



class MultiContacts(Contacts):
    """Independent tracking IDs for diagnostics and opt-in application feeds."""
    def __init__(self, mt, ranges, rotation):
        super().__init__(mt, ranges, rotation)
        self.active = {}; self.precise_active = {}; self.precise_events = []

    def feed(self, kind, code, value):
        self.precise_events = []
        if kind == 0 and code == 3:
            events = [('cancel', ident, *point) for ident, point in self.active.values()]
            self.precise_events = [point for ident, point in self.precise_active.values()]
            self.precise_active = {}
            self.active = {}; self.slots = {}; self.blocked = True; self.dropped = True
            return events
        if self.dropped:
            if kind == 0 and code == 0: self.dropped = False
            return []
        if kind == 3 and code == 47:
            if not 0 <= value < 256: raise ValueError('Invalid touchscreen slot')
            self.slot = value
        slot = self.slots.setdefault(self.slot if self.mt else 0, dict(id=-1, x=None, y=None))
        if kind == 3:
            if code == 57 and self.mt:
                slot['id'] = value
            elif code == (53 if self.mt else 0): slot['x'] = value
            elif code == (54 if self.mt else 1): slot['y'] = value
        elif kind == 1 and code == 330 and not self.mt: slot['id'] = 0 if value else -1
        if kind != 0 or code != 0: return []
        contacts = {i: c for i, c in self.slots.items() if c['id'] >= 0}
        if self.blocked:
            if not contacts: self.blocked = False
            return []
        current = {i: (c['id'], self.point(c)) for i, c in contacts.items()
                   if c['x'] is not None and c['y'] is not None}
        precise = {i: (c['id'], self.precise_point(c)) for i,c in contacts.items()
                   if c['x'] is not None and c['y'] is not None}
        events = []
        for i, (ident, point) in self.active.items():
            if i not in current or current[i][0] != ident:
                events.append(('up', ident, *point)); self.precise_events.append(self.precise_active[i][1])
        for i, (ident, point) in current.items():
            old = self.active.get(i)
            if old is None or old[0] != ident:
                events.append(('down', ident, *point)); self.precise_events.append(precise[i][1])
            elif old[1] != point:
                events.append(('move', ident, *point)); self.precise_events.append(precise[i][1])
        self.active = current; self.precise_active = precise
        return events


def abs_info(fd,code):
    data=bytearray(24);fcntl.ioctl(fd,0x80184540+code,data,True)
    return struct.unpack('=6i',data)


class Touch:
    def __init__(self,rotation=0,device='auto'):
        self.fd=None;self.grabbed=False;self.capacity=0;self.mapper=None;self.multi_mapper=None;self.contact_events=[];self.contact_timed=[];self.contact_precise=[];self.buffer=b'';self.clock_offset=0
        candidates=[]
        if device=='off':return
        for path in sorted(Path('/sys/class/input').glob('event*')):
            if device!='auto' and path.name!=Path(device).name:continue
            base=path/'device'
            def mask(name):
                value=0
                for word in (base/name).read_text().split():value=(value<<64)|int(word,16)
                return value
            axes=mask('capabilities/abs');keys=mask('capabilities/key')
            mt=all(axes&(1<<c) for c in (47,53,54,57))
            single=all(axes&(1<<c) for c in (0,1)) and bool(keys&(1<<330))
            if mask('properties')&2 and (mt or single):candidates.append((path.name,mt))
        if len(candidates)>1:raise RuntimeError('Multiple physical touchscreens; refusing to guess')
        if not candidates:
            if device!='auto':raise RuntimeError('Selected touchscreen is unavailable: '+device)
            return
        name,mt=candidates[0]
        try:
            self.fd=os.open('/dev/input/'+name,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
            try:
                fcntl.ioctl(self.fd,0x400445a0,struct.pack('=i',time.CLOCK_MONOTONIC))
            except OSError:
                self.clock_offset=time.monotonic()-time.time()
            ranges=[abs_info(self.fd,c)[1:3] for c in ((53,54) if mt else (0,1))]
            if any(high<=low for low,high in ranges):raise ValueError('Invalid touch axis ranges')
            fcntl.ioctl(self.fd,0x40044590,1);self.grabbed=True
            self.mapper=Contacts(mt,ranges,rotation)
            self.multi_mapper=MultiContacts(mt,ranges,rotation)
            self.resync()
            print('gr2-launcher: touchscreen '+name+' '+str(ranges),flush=True)
        except BaseException:self.close();raise

    def resync(self):
        mapper=self.mapper
        mapper.owner=None;mapper.slots={};mapper.blocked=True
        if mapper.mt:
            info=abs_info(self.fd,47);count=info[2]+1
            if not 1<=count<=256:raise ValueError('Invalid touch slot count')
            self.capacity=count
            mapper.slot=info[0];values={}
            for code in (57,53,54):
                data=bytearray(struct.pack('=i',code)+bytes(4*count))
                fcntl.ioctl(self.fd,(2<<30)|(len(data)<<16)|(ord('E')<<8)|0x0a,data,True)
                values[code]=struct.unpack('='+str(count)+'i',data[4:])
            mapper.slots={i:dict(id=values[57][i],x=values[53][i],y=values[54][i]) for i in range(count)}
        else:
            self.capacity=1
            data=bytearray(96);fcntl.ioctl(self.fd,(2<<30)|(len(data)<<16)|(ord('E')<<8)|0x18,data,True)
            mapper.slots={0:dict(id=0 if data[330//8]&(1<<(330%8)) else -1,
                                 x=abs_info(self.fd,0)[0],y=abs_info(self.fd,1)[0])}
        mapper.blocked=any(c['id']>=0 for c in mapper.slots.values())
        self.reset_contacts()

    def reset_contacts(self):
        if self.multi_mapper is None: return
        self.multi_mapper.slots = {i: dict(c) for i, c in self.mapper.slots.items()}
        self.multi_mapper.slot = self.mapper.slot
        self.multi_mapper.blocked = any(c['id'] >= 0 for c in self.mapper.slots.values())
        self.multi_mapper.active = {}; self.multi_mapper.precise_active = {}; self.multi_mapper.precise_events = []
        self.contact_events = []
        self.contact_timed = []; self.contact_precise = []

    def poll_contacts(self):
        events, self.contact_events = self.contact_events, []
        self.contact_timed = []; self.contact_precise = []
        return events

    def poll_timed_contacts(self):
        """Contact frames with source timestamps in monotonic seconds."""
        events, self.contact_timed = self.contact_timed, []
        self.contact_events = []; self.contact_precise = []
        return events

    @property
    def contact_quantum(self):
        return self.multi_mapper.quantum if self.multi_mapper is not None else None

    def poll_precise_contacts(self):
        """Source-timed frames plus unrounded display coordinates, per contact."""
        events, self.contact_precise = self.contact_precise, []
        self.contact_events = []; self.contact_timed = []
        return events

    def poll(self):
        self.contact_events = []
        self.contact_timed = []; self.contact_precise = []
        if self.fd is None:return []
        result=[]
        # Bound each poll so floods cannot starve the hardware recovery chord.
        try:data=os.read(self.fd,EVENT.size*128)
        except BlockingIOError:return []
        if not data:raise RuntimeError('Touchscreen disconnected')
        self.buffer+=data
        while len(self.buffer)>=EVENT.size:
            seconds,microseconds,kind,code,value=EVENT.unpack(self.buffer[:EVENT.size]);self.buffer=self.buffer[EVENT.size:]
            result+=self.mapper.feed(kind,code,value)
            contacts=self.multi_mapper.feed(kind,code,value)
            self.contact_events+=contacts
            stamp=seconds+microseconds/1e6+self.clock_offset
            self.contact_timed.extend((event,stamp) for event in contacts)
            self.contact_precise.extend((event,stamp,point) for event,point in zip(contacts,self.multi_mapper.precise_events))
            if kind==0 and code==0 and getattr(self,'resync_pending',False):
                pending=self.contact_events;timed=self.contact_timed;precise=self.contact_precise
                self.resync();self.contact_events=pending;self.contact_timed=timed;self.contact_precise=precise;self.resync_pending=False
            if kind==0 and code==3:self.resync_pending=True
        return result

    def close(self):
        if self.fd is not None:
            try:
                if self.grabbed:fcntl.ioctl(self.fd,0x40044590,0)
            finally:os.close(self.fd);self.fd=None
