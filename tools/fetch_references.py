# SPDX-License-Identifier: GPL-2.0-only
"""Download optional source references and enforce their recorded hashes."""
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
references = json.loads((ROOT / 'references.json').read_text())
destination = ROOT / 'references'
destination.mkdir(exist_ok=True)
for reference in references['files']:
    data = urlopen(reference['url'], timeout=30).read()
    if hashlib.sha256(data).hexdigest() != reference['sha256']:
        raise SystemExit(f"Reference hash mismatch: {reference['name']}; file not saved.")
    (destination / reference['name']).write_bytes(data)
    print(reference['name'])
