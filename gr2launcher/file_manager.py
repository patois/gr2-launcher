"""Manage complete app directories on mounted storage without executing app code."""
from concurrent.futures import ThreadPoolExecutor
import os
import json
import hashlib
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from .discovery import read_manifest, storage_roots, unescape, within


def mounts():
    result=[]
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        left,_,right=line.partition(' - ');a=left.split();b=right.split()
        if len(a)>=6 and len(b)>=2:
            result.append((Path(unescape(a[4])),a[2],a[0]))
    return result


def usb_device(number):
    device=(Path('/sys/dev/block')/number).resolve(strict=True)
    return next((p for p in (device,*device.parents)
                 if re.fullmatch(r'\d+-\d+(?:\.\d+)*',p.name)),None)


class FileManager:
    def __init__(self,config,launcher):
        self.config=config;self.launcher=launcher.resolve()
        self.executor=ThreadPoolExecutor(max_workers=1);self.future=None

    @property
    def busy(self):return self.future is not None

    def roots(self):
        return [(p,s) for p,s,_ in storage_roots(self.config) if s in ('USB','Internal')]

    def root(self,value):
        path=Path(value)
        if (path,'USB') not in self.roots() and (path,'Internal') not in self.roots():
            raise ValueError('Storage is no longer mounted')
        if path.is_symlink() or path.resolve()!=path:
            raise ValueError('Linked app storage cannot be managed')
        return path

    def token(self,root):
        return next((entry for entry in mounts() if entry[0]==root.parent),None)

    def catalog(self):
        volumes=[]
        for path,source in self.roots():
            entries=[];error='';warning=''
            try:
                self.root(str(path))
                if os.statvfs(path.parent).f_flag & getattr(os,'ST_NOEXEC',8):
                    warning='Storage is mounted noexec; apps can be copied but may not launch here'
                if path.exists():
                    for directory in sorted(path.iterdir())[:512]:
                        if directory.name.startswith('.') or directory.is_symlink() or not directory.is_dir():continue
                        try:
                            app=read_manifest(directory,source,require_executable=False)
                            entries.append(dict(folder=directory.name,name=app.name,id=app.id,error=''))
                        except (OSError,ValueError) as exc:
                            entries.append(dict(folder=directory.name,name=directory.name,id='',error=str(exc)))
            except (OSError,ValueError) as exc:error=str(exc)
            volumes.append(dict(root=str(path),source=source,entries=entries,error=error,warning=warning))
        return volumes

    def start(self,message):
        if self.busy:raise ValueError('An operation is already in progress')
        self.future=self.executor.submit(self.perform,dict(message))

    def poll(self):
        if not self.future or not self.future.done():return None
        future=self.future;self.future=None
        try:return future.result()
        except Exception as exc:return 'Failed: '+str(exc)

    def perform(self,message):
        action=message.get('action');root=self.root(message.get('root',''))
        before=self.token(root)
        if before is None:raise ValueError('Storage is no longer mounted')
        if action=='eject':return self.eject(root)
        folder=message.get('folder','')
        if not isinstance(folder,str) or folder in ('','.','..') or Path(folder).name!=folder or folder.startswith('.'):
            raise ValueError('Invalid app directory')
        source=root/folder
        if source.is_symlink() or not source.is_dir():raise ValueError('App directory is missing or linked')
        if any(within(point,source) for point,_,_ in mounts()):
            raise ValueError('App contains a mounted filesystem')
        if within(self.launcher,source):raise ValueError('Cannot remove the running launcher')
        if action=='uninstall':
            if self.token(root)!=before:raise ValueError('Storage changed')
            shutil.rmtree(source);os.sync()
            return 'Uninstalled '+folder
        if action not in ('install','move'):raise ValueError('Unknown file operation')
        read_manifest(source,'Storage',require_executable=False)
        target=self.root(message.get('target',''))
        if target==root:raise ValueError('Choose another storage volume')
        target_token=self.token(target)
        if target_token is None:raise ValueError('Destination is no longer mounted')
        target.mkdir(exist_ok=True)
        destination=target/folder
        if destination.exists() or destination.is_symlink():raise ValueError('Destination folder already exists')
        identity=read_manifest(source,'Storage',require_executable=False).id
        for child in target.iterdir():
            if (child/'gr2-app.json').is_file():
                try:other=read_manifest(child,'Storage',require_executable=False)
                except (OSError,ValueError):continue
                if other.id==identity:raise ValueError('This app ID is already installed on the destination')
        temporary=Path(tempfile.mkdtemp(prefix='.install-',dir=target))
        try:
            # Keep relative links used by ports; reject device files and links outside the app.
            for parent,dirs,files in os.walk(source,followlinks=False):
                for name in dirs+files:
                    item=Path(parent)/name;mode=item.lstat().st_mode
                    if stat.S_ISLNK(mode):
                        if os.path.isabs(os.readlink(item)) or not within(item.resolve(),source.resolve()):
                            raise ValueError('App contains a link outside its directory')
                    elif not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                        raise ValueError('App contains a special file')
            original=self.fingerprint(source)
            shutil.copytree(source,temporary,symlinks=True,dirs_exist_ok=True)
            if self.fingerprint(temporary)!=original or self.fingerprint(source)!=original:
                raise ValueError('App changed or copy verification failed; source retained')
            self.relocate(temporary,source,destination)
            read_manifest(temporary,'Storage',require_executable=False)
            # Flush before publishing, and before removing the source of a move.
            os.sync()
            if self.token(root)!=before or self.token(target)!=target_token:
                raise ValueError('Storage changed during copy')
            if destination.exists() or destination.is_symlink():raise ValueError('Destination folder already exists')
            temporary.rename(destination)
            os.sync()
            if action=='move':
                if self.token(root)!=before or self.token(target)!=target_token or self.fingerprint(source)!=original:
                    raise ValueError('Destination copied; source changed and has been retained')
                shutil.rmtree(source);os.sync()
            return ('Moved ' if action=='move' else 'Installed ')+folder
        finally:
            if temporary.exists():shutil.rmtree(temporary)

    @staticmethod
    def fingerprint(root):
        result={}
        for parent,dirs,files in os.walk(root,followlinks=False):
            for name in dirs+files:
                item=Path(parent)/name;key=str(item.relative_to(root))
                if item.is_symlink():result[key]=('link',os.readlink(item))
                elif item.is_dir():result[key]=('directory',)
                else:
                    digest=hashlib.sha256()
                    with item.open('rb') as stream:
                        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
                    result[key]=('file',digest.hexdigest())
        return result

    @staticmethod
    def relocate(temporary,source,destination):
        manifest=temporary/'gr2-app.json'
        data=json.loads(manifest.read_text())
        def path(value,relative=False):
            if not relative and value.startswith('-') and '=' in value:
                option,argument=value.split('=',1)
                return option+'='+path(argument)
            if value==str(source) or value.startswith(str(source)+'/'):
                suffix=Path(value).relative_to(source)
                return str(suffix) if relative else str(destination/suffix)
            return value
        data['command']=[path(value,i==0) for i,value in enumerate(data['command'])]
        if 'cwd' in data:data['cwd']=path(data['cwd'],True)
        if 'env' in data:data['env']={key:path(value) for key,value in data['env'].items()}
        manifest.write_text(json.dumps(data,indent=2)+'\n')

    def eject(self,root):
        if (root,'USB') not in self.roots():raise ValueError('Only USB storage can be ejected')
        entry=self.token(root)
        device=usb_device(entry[1]) if entry else None
        if device is None:raise ValueError('USB device is no longer present')
        siblings=[]
        for point,number,identity in mounts():
            try:same=usb_device(number)==device
            except OSError:same=False
            if same:siblings.append((point,number,identity))
        if any(within(self.launcher,point) for point,_,_ in siblings):
            raise ValueError('Launcher is running from this USB drive; start it from internal storage first')
        os.sync()
        for point,number,identity in sorted(siblings,key=lambda item:len(item[0].parts),reverse=True):
            if (point,number,identity) not in mounts():raise ValueError('USB mount changed; refresh and retry')
            result=subprocess.run(['umount','--',str(point)],cwd='/',stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
            if result.returncode:raise ValueError('USB is busy or could not be unmounted; close files and retry')
        for _,number,_ in mounts():
            try:
                if usb_device(number)==device:raise ValueError('USB still has mounted filesystems; retry eject')
            except OSError:pass
        return 'USB unmounted. Safe to remove.'
