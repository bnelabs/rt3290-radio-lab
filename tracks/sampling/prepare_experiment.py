# SPDX-License-Identifier: GPL-2.0-only
"""Prepare an isolated copy of the existing one-shot helper; never load it.

The coordinator can use the printed path in EXPERIMENT.md after arranging a
known external reference. All copies and optional build products are ignored.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE_FILES = ('snapshot_format.py', 'locked-capture/rt3290_capture.c',
                'locked-capture/Makefile', 'locked-capture/offsets.h',
                'locked-capture/btf-offsets.json', 'locked-capture/supervise_capture.py')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true', help='Offline build against installed kernel headers')
    args = parser.parse_args()
    cache = HERE / '.cache'
    cache.mkdir(exist_ok=True)
    bundle = Path(tempfile.mkdtemp(prefix='reference-', dir=cache))
    sources = {}
    for name in SOURCE_FILES:
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
        sources[name] = hashlib.sha256(target.read_bytes()).hexdigest()
    record = {'bundle': str(bundle), 'source_sha256': sources,
              'loaded_or_installed': False, 'built': False}
    if args.build:
        result = subprocess.run(['make', '-C', str(bundle / 'locked-capture')],
                                capture_output=True, text=True)
        (bundle / 'build.log').write_text(result.stdout + result.stderr)
        record['build_returncode'] = result.returncode
        record['built'] = result.returncode == 0
        module = bundle / 'locked-capture/rt3290_capture.ko'
        if result.returncode == 0:
            record['module_sha256'] = hashlib.sha256(module.read_bytes()).hexdigest()
    (bundle / 'preparation.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))
    if args.build and not record['built']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
