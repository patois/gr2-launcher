"""Bounded manifest discovery. Reading a manifest never executes its command."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re


DEFAULTS = {'platform': 'hardware', 'countdown_seconds': 8, 'scan_seconds': 2,
            'recovery_seconds': 3, 'op_sign': -1, 'touch_rotation': 0,
            'extra_app_roots': [], 'touch_device': 'auto'}


def load_config(path):
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict) or set(data)-DEFAULTS.keys():
        raise ValueError('Unknown launcher configuration fields')
    data = dict(DEFAULTS, **data)
    if data['platform'] != 'hardware':
        raise ValueError('platform must be hardware')
    device=data['touch_device']
    if not isinstance(device,str) or (device not in ('auto','off') and not re.fullmatch(r'/dev/input/event[0-9]+',device)):
        raise ValueError('touch_device must be auto, off or an explicit event device')
    for key, low, high in [('countdown_seconds', 0, 60), ('scan_seconds', .5, 30),
                           ('recovery_seconds', 1, 10)]:
        if type(data[key]) not in (int, float) or not low <= data[key] <= high:
            raise ValueError('Invalid '+key)
    if data['op_sign'] not in (-1, 1) or data['touch_rotation'] not in (0, 90, 180, 270):
        raise ValueError('Invalid input orientation')
    if not isinstance(data['extra_app_roots'], list) or not all(
            isinstance(p, str) and Path(p).is_absolute() for p in data['extra_app_roots']):
        raise ValueError('extra_app_roots must contain absolute paths')
    return data


def within(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def unescape(value):
    return re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), value)


def storage_roots(config, mountinfo=Path('/proc/self/mountinfo'), sysblock=Path('/sys/dev/block')):
    roots = []
    for line in mountinfo.read_text().splitlines():
        left, _, right = line.partition(' - ')
        a, b = left.split(), right.split()
        if len(a) < 6 or len(b) < 2:
            continue
        point = Path(unescape(a[4]))
        if point == Path('/media/internal') and b[1].startswith('/dev/'):
            roots.append((point/'apps', 'Internal', 0))
        elif within(point, Path('/media')) and not within(point, Path('/media/internal')):
            try:
                device = (sysblock/a[2]).resolve(strict=True)
                if any(re.fullmatch(r'usb\d+', p.name) for p in (device, *device.parents)):
                    roots.append((point/'apps', 'USB', 1))
            except OSError:
                pass
    roots += [(Path(p), 'Custom', 0) for p in config['extra_app_roots']]
    return sorted(set(roots), key=lambda r: (r[2], str(r[0])))


@dataclass
class App:
    id: str
    name: str
    description: str
    source: str
    directory: Path
    command: list
    env: dict
    cwd: Path
    controls: str = 'keyboard'
    kind: str = 'app'
    input_events: bool = False
    input_analog: bool = False
    volume: str = 'none'
    input_multitouch: bool = False

    def public(self):
        return dict(id=self.id, name=self.name, description=self.description,
                    source=self.source, controls=self.controls, kind=self.kind)


def strings(values, limit=64):
    return isinstance(values, list) and 0 < len(values) <= limit and all(
        isinstance(v, str) and len(v) <= 4096 and '\0' not in v for v in values)


def read_manifest(directory, source, require_executable=True):
    file = directory/'gr2-app.json'
    if file.stat().st_size > 32768 or not within(file.resolve(), directory.resolve()):
        raise ValueError('Manifest too large or outside app directory')
    data = json.loads(file.read_text())
    allowed = {'id','name','description','command','env','cwd','controls','kind','boot_compatible','input_events','input_analog','volume','input_multitouch'}
    if not isinstance(data, dict) or set(data)-allowed:
        raise ValueError('Unknown manifest fields')
    identity = data.get('id', '')
    if not isinstance(identity, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}', identity) or identity in ('stock','tools','back'):
        raise ValueError('Invalid/reserved application id')
    name = data.get('name')
    description = data.get('description', '')
    if not isinstance(name, str) or not name.strip() or len(name)>80 or not isinstance(description,str) or len(description)>160:
        raise ValueError('Invalid name or description')
    if data.get('boot_compatible') is not True:
        raise ValueError('App must explicitly declare boot_compatible: true')
    command = data.get('command')
    if not strings(command):
        raise ValueError('command must be an argument list, never a shell expression')
    command = list(command)
    executable = Path(command[0])
    if not executable.is_absolute():
        executable = (directory/executable).resolve()
        if not within(executable, directory.resolve()):
            raise ValueError('Executable escapes app directory')
    if not executable.is_file() or (require_executable and not os.access(executable, os.X_OK)):
        raise ValueError('Application executable missing or not executable')
    command[0] = str(executable)
    cwd = data.get('cwd', '.')
    if not isinstance(cwd,str):raise ValueError('cwd must be a relative directory')
    cwd = (directory/cwd).resolve()
    if not within(cwd, directory.resolve()) or not cwd.is_dir():
        raise ValueError('Working directory escapes app directory or is missing')
    env = data.get('env', {})
    if not isinstance(env,dict) or len(env)>64 or not all(
            isinstance(k,str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',k)
            and isinstance(v,str) and '\0' not in v and len(v)<4096 for k,v in env.items()):
        raise ValueError('Invalid application environment')
    controls, kind = data.get('controls','keyboard'), data.get('kind','app')
    if controls not in ('keyboard','mouse','none') or kind not in ('app','game'):
        raise ValueError('Invalid controls or kind')
    input_events=data.get('input_events',False)
    if type(input_events) is not bool:raise ValueError('input_events must be boolean')
    input_analog=data.get('input_analog',False)
    if type(input_analog) is not bool or (input_analog and not input_events):
        raise ValueError('input_analog requires input_events: true')
    input_multitouch=data.get('input_multitouch',False)
    if type(input_multitouch) is not bool or (input_multitouch and not input_events):
        raise ValueError('input_multitouch requires input_events: true')
    volume=data.get('volume','app' if input_analog else 'alsa')
    if volume not in ('alsa','native','app','none') or (volume=='native' and not input_analog):
        raise ValueError('Invalid volume profile; native requires input_analog')
    return App(identity,name,description,source,directory,command,env,cwd,controls,kind,input_events,input_analog,volume,input_multitouch)


def discover(roots):
    chosen, errors = {}, []
    for root, source, priority in roots:
        try:
            if not root.is_dir():continue
            for directory in sorted(root.iterdir(),key=str)[:512]:
                if directory.name.startswith('.') or not directory.is_dir() or not within(directory.resolve(),root.resolve()):continue
                try:
                    apps = ([read_manifest(directory,source)] if (directory/'gr2-app.json').is_file()
                            else [])
                    for app in apps:
                        old=chosen.get(app.id)
                        if old is None or priority>old[0]:chosen[app.id]=(priority,app)
                except (OSError,ValueError) as error:
                    errors.append(directory.name+': '+str(error))
        except OSError as error:errors.append(str(root)+': '+str(error))
    return sorted((entry[1] for entry in chosen.values()),key=lambda a:(a.kind,a.name.casefold(),a.id)),errors
