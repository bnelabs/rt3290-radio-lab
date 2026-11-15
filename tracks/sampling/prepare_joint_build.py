#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a pinned, isolated Bluetooth stop-readback candidate; never install/load."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PIN = 'dea896a66a21c713d4a0b77a0ebc45a891234f21'
COMPAT_REVISION = 'b3a84f5a63c80574913f3fb9b4aa65efcad77c56'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--driver-source', type=Path, default=HERE / '.cache/phase2/rtbth-dkms')
    parser.add_argument('--build', action='store_true', help='Compile against installed 6.8.0-149-generic headers')
    args = parser.parse_args()
    revision = subprocess.check_output(['git', '-C', str(args.driver_source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != PIN:
        parser.error('Driver checkout must be at the pinned loimu revision')
    cache = HERE / '.cache'
    cache.mkdir(exist_ok=True)
    bundle = Path(tempfile.mkdtemp(prefix='joint-stop-', dir=cache))
    raw = subprocess.check_output(['git', '-C', str(args.driver_source), 'archive', PIN])
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        archive.extractall(bundle, filter='data')
    compatibility = subprocess.check_output(['git', '-C', str(ROOT), 'show',
        COMPAT_REVISION + ':tracks/bluetooth-native/compat-6.8.0-149.patch'])
    readback = (HERE / 'bt-stop-force-read.patch').read_bytes()
    before = {name: sha(bundle / name) for name in ('rtbth_core_us.c', 'rtbth_core_bluez.c')}
    for patch in (compatibility, readback):
        subprocess.run(['patch', '--batch', '--forward', '-p1', '-d', str(bundle)], input=patch,
                       check=True, capture_output=True)
    report = {'schema': 'rt3290-joint-stop-module-build-v1', 'revision': PIN, 'compat': True,
              'build_directory': str(bundle), 'build_requested': args.build, 'exit_code': None,
              'stop_readback_patch_sha256': hashlib.sha256(readback).hexdigest(),
              'compat_patch_revision': COMPAT_REVISION,
              'compat_patch_sha256': hashlib.sha256(compatibility).hexdigest(),
              'before_source_sha256': before,
              'after_source_sha256': {name: sha(bundle / name) for name in before},
              'fixed_force_read_offsets': ['0x300', '0x3c0'], 'register_write_paths_changed': False,
              'module_installed_or_loaded': False, 'native_helper_executed': False,
              'hardware_stop_verified': False}
    if args.build:
        completed = subprocess.run(['make', '-C', '/lib/modules/6.8.0-149-generic/build',
                                   'M=' + str(bundle), 'modules'], capture_output=True, text=True)
        log = bundle / 'build.log'
        log.write_text(completed.stdout + completed.stderr)
        report.update(exit_code=completed.returncode, build_log_sha256=sha(log))
        if completed.returncode == 0:
            report['module_sha256'] = sha(bundle / 'rtbth.ko')
    (bundle / 'joint-build.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 1 if args.build and report['exit_code'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
