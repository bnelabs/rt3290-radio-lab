# SPDX-License-Identifier: MIT
"""Coordinator-only bounded capture on an ALREADY configured passive monitor.

Default is a dry run. Does not create interfaces, tune, load drivers, or transmit.
LIVE_EXPERIMENT.md owns setup/recovery under the inherited hardware lock.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import time

from experiment import HERE, SOURCE, radiotap, save, sha256


def capture_records(sock, stream, seconds, limit=4096):
    stream.write(struct.pack('<IHHIIII', 0xa1b2c3d4, 2, 4, 0, 0, 65535, 127))
    deadline, kept, inspected = time.monotonic() + seconds, 0, 0
    while time.monotonic() < deadline and kept < limit:
        if not select.select([sock], [], [], max(0, deadline - time.monotonic()))[0]:
            continue
        raw = sock.recv(65535)
        inspected += 1
        try:
            _, frame = radiotap(raw)
        except ValueError:
            continue
        if len(frame) < 24 or frame[10:16] != SOURCE:
            continue
        seconds_now, nanoseconds = divmod(time.time_ns(), 1000000000)
        stream.write(struct.pack('<IIII', seconds_now, nanoseconds // 1000, len(raw), len(raw)))
        stream.write(raw)
        kept += 1
    return {'inspected_records': inspected, 'kept_laboratory_source_records': kept,
            'record_limit_reached': kept == limit, 'pcap_timestamps': 'host wall clock; no RF timing calibration'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interface', default='rtbsmon')
    parser.add_argument('--output', type=Path, default=HERE / 'scratch' / 'trial.pcap')
    parser.add_argument('--seconds', type=float, default=20)
    parser.add_argument('--lock-fd', type=int, default=9)
    parser.add_argument('--execute', action='store_true', help='coordinator only; requires prior setup and inherited lock')
    args = parser.parse_args()
    if not args.execute:
        print('DRY RUN: no hardware access. See LIVE_EXPERIMENT.md for setup, lock, capture, and recovery.')
        return
    if not 0 < args.seconds <= 30:
        parser.error('capture must be bounded to 0 < seconds <= 30')
    if not args.output.resolve().is_relative_to(HERE / 'scratch'):
        parser.error('live output must be under tracks/backscatter/scratch/')
    root = HERE.parents[1]
    common = Path(subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--git-common-dir'], text=True).strip())
    if not common.is_absolute():
        common = root / common
    expected = (common / 'rt3290-hardware.lock').resolve()
    actual_stat, expected_stat = os.fstat(args.lock_fd), expected.stat()
    if (actual_stat.st_dev, actual_stat.st_ino) != (expected_stat.st_dev, expected_stat.st_ino):
        parser.error('inherited fd must reference this repository hardware lock')
    # Same inherited open-file description: lock stays with the parent shell
    # through setup, capture, recovery, and final verification.
    fcntl.flock(args.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    device = Path('/sys/class/net') / args.interface / 'phy80211' / 'device'
    if ((device / 'vendor').read_text().strip(), (device / 'device').read_text().strip()) != ('0x1814', '0x3290'):
        parser.error('monitor must belong to the internal RT3290')
    info = subprocess.check_output(['iw', 'dev', args.interface, 'info'], text=True)
    if ('\ttype monitor\n' not in info or 'channel 6 (2437 MHz)' not in info
            or 'width: 20 MHz' not in info):
        parser.error('requires an existing 20 MHz monitor on channel 6; no tuning is performed')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('xb') as stream, socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)) as sock:
        sock.bind((args.interface, 0))
        sock.setblocking(False)
        statistics = capture_records(sock, stream, args.seconds)
    save(args.output.with_suffix('.json'), {
        'origin': 'coordinator_capture_requires_external_trial_log',
        'capture_sha256': sha256(args.output.read_bytes()),
        'tool_sha256': sha256(Path(__file__).read_bytes()),
        'requested_seconds': args.seconds, 'frequency_label_mhz': 2437,
        'physical_frequency_measured': None, 'backscatter_causality_verified': None,
        'kernel_dropped_records': None,
        **statistics})
    print(json.dumps(statistics))


if __name__ == '__main__':
    main()
