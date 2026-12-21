#!/usr/bin/env python3
"""Build and verify a standalone launcher bundle. No installation side effects."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT=Path(__file__).resolve().parent


def build():
    subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-v'],cwd=ROOT,check=True)
    names=['LICENSE','launch.sh','launcher.py','config.json','README.txt','APP_FORMAT.txt','ENCODER_RESPONSE.md']
    names+=['integrations/scummvm_manifest.py']
    names+=sorted(str(p.relative_to(ROOT)) for p in (ROOT/'gr2launcher').glob('*.py'))
    files={name:(ROOT/name).read_bytes() for name in names}
    files['SHA256SUMS.json']=(json.dumps({n:hashlib.sha256(d).hexdigest() for n,d in files.items()},
                                       indent=2,sort_keys=True)+'\n').encode()
    output=ROOT/'dist/gr2-launcher.tar';output.parent.mkdir(exist_ok=True)
    temporary=output.with_suffix('.tmp')
    try:
        with tarfile.open(temporary,'w',format=tarfile.PAX_FORMAT) as archive:
            for name,data in sorted(files.items()):
                info=tarfile.TarInfo('gr2-launcher/'+name);info.size=len(data)
                info.mode=0o755 if name in ('launch.sh','launcher.py') else 0o644
                archive.addfile(info,io.BytesIO(data))
        with tarfile.open(temporary) as archive:
            for name,data in files.items():
                if archive.extractfile('gr2-launcher/'+name).read()!=data:raise RuntimeError('Bundle verification failed')
        temporary.replace(output)
    finally:temporary.unlink(missing_ok=True)
    digest=hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.tar.sha256').write_text(digest+'  '+output.name+'\n')
    print(str(output)+'\nSHA256 '+digest)


if __name__=='__main__':build()
