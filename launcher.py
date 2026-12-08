#!/usr/bin/env python3
"""GR-2 launcher entry. --list/--check do not open display or panel hardware."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT/'config.json')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--preview', action='store_true')
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--demo-app', action='store_true')
    parser.add_argument('--ui-fd', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.preview or args.demo_app or args.ui_fd is not None:
        from gr2launcher.ui import run
        fd=args.ui_fd
        if args.demo_app and os.environ.get('GR2_LAUNCHER_INPUT_FD'):
            fd=int(os.environ['GR2_LAUNCHER_INPUT_FD'])
        return run(fd, args.preview, args.snapshot, args.demo_app)
    from gr2launcher.discovery import load_config, discover, storage_roots
    config = load_config(args.config)
    if args.check:
        print(json.dumps(config, indent=2))
        return 0
    if args.list:
        apps, errors = discover(storage_roots(config))
        print(json.dumps({'apps': [a.public() for a in apps], 'warnings': errors}, indent=2))
        return 0
    from gr2launcher.supervisor import run
    return run(config, ROOT)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print('gr2-launcher: ' + str(error), file=sys.stderr, flush=True)
        raise SystemExit(1)
