"""Sync the standalone fallback from the canonical shared response source."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--check', action='store_true')
parser.add_argument('ports', nargs='+', type=Path)
args = parser.parse_args()
source = (Path(__file__).resolve().parents[1]/'gr2launcher/encoder_response.py').read_bytes()
for port in args.ports:
    target = port/'target/encoder_response.py'
    if not (port/'target/panel.py').is_file():
        parser.error('Not a compatible port: '+str(port))
    if args.check:
        if not target.is_file() or target.read_bytes() != source:
            parser.exit(1, 'Encoder response differs: '+str(target)+'\n')
    else:
        target.write_bytes(source)
    print(str(target))
