"""Export only this conversion's source and build recipes, without build outputs."""
import argparse,hashlib,io,json,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DIRECTORIES={'gr2launcher', 'tools', 'examples', 'integrations', 'tests'}
ROOTFILES={'LICENSE','build.py', 'config.json', 'launcher.py', 'README.txt', '.gitignore', 'launch.sh', 'APP_FORMAT.txt', 'VALIDATION.txt', 'ENCODER_RESPONSE.md'}
SUFFIXES={'.py','.sh','.h','.cpp','.c','.json','.txt','.md','.xml','.conf','.ini'}
def export(output):
 if output.exists():raise ValueError('Output already exists: '+str(output))
 files=[]
 for path in sorted(ROOT.rglob('*')):
  parts=path.relative_to(ROOT).parts
  if any(part in ('__pycache__','.git') for part in parts):continue
  selected=(len(parts)==1 and parts[0] in ROOTFILES) or (parts[0] in DIRECTORIES and path.suffix in SUFFIXES)
  if not selected or path.is_dir():continue
  if path.is_symlink():raise ValueError('Source export does not follow links: '+str(path))
  data=path.read_bytes()
  if b'\0' in data:raise ValueError('Binary file in source selection: '+str(path))
  files.append((path.relative_to(ROOT).as_posix(),data,path.stat().st_mode&0o755))
 hashes={name:hashlib.sha256(data).hexdigest() for name,data,_ in files}
 files.append(('SOURCE-SHA256.json',(json.dumps(hashes,indent=2,sort_keys=True)+'\n').encode(),0o644))
 output.parent.mkdir(parents=True,exist_ok=True)
 with output.open('xb') as stream,tarfile.open(fileobj=stream,mode='w:gz') as archive:
  for name,data,mode in files:
   info=tarfile.TarInfo(ROOT.name+'/'+name);info.size=len(data);info.mode=mode;archive.addfile(info,io.BytesIO(data))
 print(str(output)+': '+str(len(hashes))+' source files')
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);export(p.parse_args().output)
