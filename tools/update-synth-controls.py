"""Package/install source-only encoder updates against an existing verified port.

Native executables are retained byte-for-byte. Full source builds remain the
primary port workflow; this optional updater installs Python integration changes.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pack(source, output):
    source = source.resolve()
    plan = json.loads((source/'tools/encoder-update.json').read_text())
    if plan.get('format') != 1 or not re.fullmatch(r'[a-z0-9-]+', plan.get('app', '')):
        raise ValueError('Invalid source update descriptor')
    files = {}
    for name, info in plan['files'].items():
        if not re.fullmatch(r'[a-zA-Z0-9_]+\.py', name):
            raise ValueError('Only Python control sources may be updated')
        path = (source/info['source']).resolve()
        if not path.is_relative_to(source) or path.is_symlink():
            raise ValueError('Source path escapes the port')
        data = path.read_bytes()
        compile(data, name, 'exec')
        files['files/'+name] = data
        info['sha256'] = digest(data)
    files['update.json'] = (json.dumps(plan, sort_keys=True, indent=2)+'\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as archive:
        for name, data in files.items():
            item = tarfile.TarInfo(name); item.size = len(data); item.mode = 0o644
            archive.addfile(item, io.BytesIO(data))
    return plan['app']


def read_update(path):
    files = {}; total = 0
    with tarfile.open(path) as archive:
        for member in archive:
            if (not member.isfile() or member.name in files or member.size < 0 or
                    (member.name != 'update.json' and not re.fullmatch(r'files/[a-zA-Z0-9_]+\.py', member.name))):
                raise ValueError('Unsafe source update member')
            total += member.size
            if total > 1024*1024 or len(files) >= 16:
                raise ValueError('Oversized source update')
            files[member.name] = archive.extractfile(member).read()
    plan = json.loads(files.get('update.json', b'{}'))
    if plan.get('format') != 1 or not isinstance(plan.get('files'), dict) or not plan['files']:
        raise ValueError('Invalid source update')
    if set(files) != {'update.json'} | {'files/'+name for name in plan['files']}:
        raise ValueError('Source update manifest mismatch')
    for name, info in plan['files'].items():
        if not re.fullmatch(r'[a-zA-Z0-9_]+\.py', name):
            raise ValueError('Invalid target path')
        if digest(files['files/'+name]) != info['sha256']:
            raise ValueError('Corrupt source update')
        src = PurePosixPath(info['source'])
        if src.is_absolute() or '..' in src.parts:
            raise ValueError('Invalid corresponding source path')
        compile(files['files/'+name], name, 'exec')
    return plan, files


def install(update, prefix):
    plan, files = read_update(update)
    prefix = prefix.resolve()
    if not (prefix/'current').is_symlink():
        raise ValueError('An installed port with a current release is required')
    current = (prefix/'current').resolve()
    if current.parent != (prefix/'releases').resolve():
        raise ValueError('Current release escapes its installation')
    for env in Path('/proc').glob('[0-9]*/environ'):
        try:
            if ('GR2_APP_ROOT='+str(prefix)).encode() in env.read_bytes().split(b'\0'):
                raise ValueError('Close the application before updating controls')
        except OSError:
            pass
    old = json.loads((current/'bundle.json').read_text())
    base = dict(old); identity = base.pop('identity')
    if old.get('format') != 1 or old.get('app') != plan['app'] or digest(json.dumps(base, sort_keys=True).encode()) != identity:
        raise ValueError('Wrong application or corrupt installed manifest')
    for name, expected in old['files'].items():
        part = PurePosixPath(name)
        path = current/name
        if part.is_absolute() or '..' in part.parts or path.is_symlink() or not path.resolve().is_relative_to(current):
            raise ValueError('Unsafe installed file path')
        if file_hash(path) != expected:
            raise ValueError('Installed file was modified: '+name)
    for name, info in plan['files'].items():
        actual = old['files'].get(name)
        previous = info['previous_sha256']
        allowed = previous if isinstance(previous, list) else [previous]
        if actual not in allowed + [info['sha256']]:
            raise ValueError('Unrecognized control revision: '+name)
    replacements = {name: files['files/'+name] for name in plan['files']}
    if any('source/'+info['source'] in old['files'] for info in plan['files'].values()):
        replacements.update({'source/'+info['source']: files['files/'+name] for name, info in plan['files'].items()})
    updated = dict(base); updated['files'] = dict(old['files'])
    updated['files'].update({name: digest(data) for name, data in replacements.items()})
    identity = digest(json.dumps(updated, sort_keys=True).encode()); updated['identity'] = identity
    release = prefix/'releases'/identity
    if not release.exists():
        stage = Path(tempfile.mkdtemp(prefix='.encoder-', dir=prefix/'releases'))
        try:
            for name in old['files']:
                target = stage/name; target.parent.mkdir(parents=True, exist_ok=True)
                if name not in replacements:
                    os.link(current/name, target)
            for name, data in replacements.items():
                target = stage/name; target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data); target.chmod(0o644)
            (stage/'bundle.json').write_text(json.dumps(updated, sort_keys=True, indent=2)+'\n')
            stage.rename(release)
        finally:
            if stage.exists(): shutil.rmtree(stage)
    if json.loads((release/'bundle.json').read_text()) != updated:
        raise ValueError('Updated release manifest mismatch')
    for name, expected in updated['files'].items():
        if file_hash(release/name) != expected:
            raise ValueError('Updated release verification failed: '+name)
    link = prefix/'.encoder-current'
    try:
        link.symlink_to('releases/'+identity)
        os.replace(link, prefix/'current')
    finally:
        link.unlink(missing_ok=True)
    return identity


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('pack'); p.add_argument('source', type=Path); p.add_argument('output', type=Path)
    p = commands.add_parser('install'); p.add_argument('update', type=Path); p.add_argument('prefix', type=Path)
    args = parser.parse_args()
    print(pack(args.source, args.output) if args.command == 'pack' else install(args.update, args.prefix))
