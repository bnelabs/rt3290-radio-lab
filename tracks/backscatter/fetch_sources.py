# SPDX-License-Identifier: MIT
"""Optionally fetch pinned primary references into an ignored, track-local cache.

Not needed for offline experiments or tests. No system installation or hardware.
"""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true', help='check cache without using network')
    args = parser.parse_args()
    for source in json.loads((HERE / 'sources.json').read_text())['sources']:
        if not source.get('cache_file'):
            continue
        target = HERE / '.cache' / source['cache_file']
        if target.exists():
            data = target.read_bytes()
        elif args.verify_only:
            parser.exit(2, f'missing: {target}\n')
        else:
            request = urllib.request.Request(source['url'], headers={'User-Agent': 'rt3290-radio-lab/1.0'})
            data = urllib.request.urlopen(request, timeout=60).read()
        digest = hashlib.sha256(data).hexdigest()
        if digest != source['sha256']:
            parser.exit(2, f'hash mismatch for {source["id"]}: {digest}\n')
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print(source['id'], digest)


if __name__ == '__main__':
    main()
