"""Read-only Linux system statistics for the Tools overview."""
import os
from pathlib import Path
import platform
from .discovery import storage_roots


class SystemInfo:
    def __init__(self,proc=Path('/proc')):
        self.proc=proc;self.previous=None;self.values={};self.next_sample=0

    def read(self,name):return (self.proc/name).read_text()

    def sample(self,now):
        if now<self.next_sample:return False
        if now-self.next_sample>2:self.previous=None
        self.next_sample=now+1
        values={'kernel':platform.release(),'cpu':None,'ram':None,'uptime':None,'storage':[]}
        try:
            # guest/guest_nice are already included in user/nice; omit them.
            fields=list(map(int,self.read('stat').splitlines()[0].split()[1:9]))
            total=sum(fields);idle=fields[3]+fields[4]
            if self.previous:
                elapsed=total-self.previous[0];rest=idle-self.previous[1]
                if elapsed>0:values['cpu']=max(0,min(100,100*(elapsed-rest)/elapsed))
            self.previous=(total,idle)
        except (OSError,ValueError,IndexError):self.previous=None
        try:
            memory={line.split(':',1)[0]:int(line.split()[1])*1024
                    for line in self.read('meminfo').splitlines() if ':' in line}
            total=memory['MemTotal'];available=memory['MemAvailable']
            if total>0:values['ram']=(max(0,min(total,total-available)),total)
        except (OSError,ValueError,KeyError,IndexError):pass
        try:values['uptime']=max(0,int(float(self.read('uptime').split()[0])))
        except (OSError,ValueError,IndexError,OverflowError):pass
        try:
            # Use mounted volumes only; never report the root filesystem as internal storage.
            for root,label,_ in storage_roots({'extra_app_roots':[]}):
                try:
                    stat=os.statvfs(root.parent)
                    total=stat.f_blocks*stat.f_frsize;free=stat.f_bavail*stat.f_frsize
                    if total>0:values['storage'].append((label,free,total))
                except OSError:pass
        except OSError:pass
        self.values=values
        return True


def size(value):
    if value>=1024**3:return f'{value/1024**3:.1f} GiB'
    return f'{value/1024**2:.0f} MiB'
