"""Sync the standalone fallback from the canonical shared response source."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--check', action='store_true')
parser.add_argument('ports', nargs='+', type=Path)
args = parser.parse_args()
source = (Path(__file__).resolve().parents[1]/'gr2launcher/encoder_response.py').read_bytes()
for port in args.ports:
    directory = port/'target' if (port/'target').is_dir() else port/'app'
    target = directory/'encoder_response.py'
    if not any((directory/name).is_file() for name in ('panel.py','input.py','session.py')):
        parser.error('Not a compatible port: '+str(port))
    copies = [(source, target),
              ((Path(__file__).with_name('update-synth-controls.py')).read_bytes(),
               port/'tools/update-encoder-response.py')]
    for data, destination in copies:
        if args.check:
            if not destination.is_file() or destination.read_bytes() != data:
                parser.exit(1, 'Encoder response source differs: '+str(destination)+'\n')
        else:
            destination.write_bytes(data)
        print(str(destination))
