# SPDX-License-Identifier: GPL-2.0-only
"""Explicit network preparation for optional independent offline cross-checks."""
import hashlib
import json
from pathlib import Path
import urllib.request

TRACK = Path(__file__).resolve().parent


def main():
    cache = TRACK / '.cache'
    cache.mkdir(exist_ok=True)
    for source in json.loads((TRACK / 'references.json').read_text())['sources']:
        path = cache / source['cache_name']
        data = path.read_bytes() if path.exists() else urllib.request.urlopen(source['download_url'], timeout=40).read()
        if hashlib.sha256(data).hexdigest() != source['sha256']:
            raise SystemExit(f"Reference hash mismatch: {source['cache_name']}")
        if not path.exists():
            path.write_bytes(data)
        print(f"Verified {source['cache_name']}: {source['sha256']}")


if __name__ == '__main__':
    main()
