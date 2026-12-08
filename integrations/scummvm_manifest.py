#!/usr/bin/env python3
"""Generate one ScummVM app manifest; never enumerate games or read its INI."""
import argparse
import json
from pathlib import Path


def manifest(directory):
    directory=directory.resolve()
    data=Path((directory/'data-dir').read_text().strip())
    runtime=directory/'current'
    if not data.is_absolute() or not (runtime/'bin/scummvm').is_file():
        raise ValueError('ScummVM install/data-dir is missing')
    return dict(id='scummvm',name='ScummVM',description='Adventure games',
                command=[str(runtime/'bin/scummvm'),'--config='+str(data/'config/scummvm.ini'),
                         '--savepath='+str(data/'saves'),'--extrapath='+str(runtime/'share/scummvm'),
                         '--fullscreen','--joystick=0','--output-rate=48000','--output-channels=2'],
                cwd='.',env=dict(LD_LIBRARY_PATH=str(runtime/'lib'),ALSA_CARD='audioinjectorpi',
                                SDL_AUDIODRIVER='alsa',SDL_VIDEODRIVER='kmsdrm',SDL_RENDER_DRIVER='software',
                                XDG_CONFIG_HOME=str(data/'config'),XDG_CACHE_HOME=str(data/'cache'),
                                XDG_DATA_HOME=str(data)),controls='mouse',volume='alsa',boot_compatible=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('installation',type=Path)
    args=parser.parse_args()
    print(json.dumps(manifest(args.installation),indent=2))
