#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify ignored primary-source copies; --fetch explicitly enables networking."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

TRACK = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    sources = json.loads((TRACK / 'sources.json').read_text())['sources']
    for item in sources:
        target = TRACK / '.sources' / item['local_name']
        if not target.exists() and args.fetch:
            data = urllib.request.urlopen(item['url'], timeout=30).read()
        else:
            data = target.read_bytes()
        if len(data) != item['bytes'] or hashlib.sha256(data).hexdigest() != item['sha256']:
            raise SystemExit('Source changed or incomplete: ' + item['id'])
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
        print('Verified ' + item['id'] + ' ' + item['sha256'])


if __name__ == '__main__':
    main()
