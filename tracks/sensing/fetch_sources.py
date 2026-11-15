#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Download pinned public references into ignored track cache and verify hashes."""
import hashlib
import json
from pathlib import Path
import urllib.request

TRACK = Path(__file__).resolve().parent


def main():
    cache = TRACK / '.cache'
    cache.mkdir(exist_ok=True)
    for row in json.loads((TRACK / 'sources.json').read_text())['files']:
        target = cache / row['cache_name']
        data = target.read_bytes() if target.exists() else urllib.request.urlopen(row['url'], timeout=45).read()
        if len(data) != row['bytes'] or hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('Source bytes changed: ' + row['id'])
        if not target.exists():
            target.write_bytes(data)
        print(row['id'] + ': SHA-256 verified')


if __name__ == '__main__':
    main()
