#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Coordinator-only single ASIC-version READ32 through the original helper fd.

Default is a plan. No device is reopened and no register-write ioctl is used.
The original helper, module, common lock and recovered trial envelope are needed.
"""
import argparse
import ctypes
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import struct
import subprocess

from helper_candidate import CANDIDATE_SHA256

HERE = Path(__file__).resolve().parent
ORIGINAL_SHA256 = '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b'
PCI = Path('/sys/bus/pci/devices/0000:02:00.1')
REGISTER = 0x300
READ32 = 0xc0046b02
PIDFD_GETFD_X86_64 = 438


def interpret(value):
    if value in (0, 0xffffffff) or value >> 16 != 0x3290:
        raise ValueError(f'Invalid or unreviewed ASIC version: 0x{value:08x}')
    return {'asic_version_register_word': f'0x{value:08x}',
            'family': f'0x{value >> 16:04x}', 'revision': f'0x{value & 0xffff:04x}',
            'vendor_asic_gate_allows_le': (value & 0xffff) >= 0x11,
            'le_radio_functionality_verified': False}


def duplicate_descriptor(pidfd, targetfd):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    result = libc.syscall(ctypes.c_long(PIDFD_GETFD_X86_64), ctypes.c_int(pidfd),
                          ctypes.c_int(targetfd), ctypes.c_uint(0))
    if result < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return result


def read_version(fd):
    # x86-64 struct rtbth_pci32read: unsigned long address, u32 value, padding.
    request = bytearray(struct.pack('<QI4x', REGISTER, 0xffffffff))
    fcntl.ioctl(fd, READ32, request, True)
    address, value = struct.unpack('<QI4x', request)
    if address != REGISTER:
        raise ValueError('Unexpected ioctl address response')
    return value


def read_borrowed_version(pid, targetfd):
    pidfd = os.pidfd_open(pid)
    duplicate = None
    try:
        duplicate = duplicate_descriptor(pidfd, targetfd)
        info = os.fstat(duplicate)
        if not stat.S_ISCHR(info.st_mode) or (os.major(info.st_rdev), os.minor(info.st_rdev)) != (192, 0):
            raise ValueError('Duplicated descriptor is not the expected character device')
        return read_version(duplicate)
    finally:
        if duplicate is not None:
            os.close(duplicate)
        os.close(pidfd)


def observe(helper_pid, lock_fd, state_preserving=False):
    if os.geteuid() != 0 or platform.machine() != 'x86_64':
        raise ValueError('This reviewed ioctl ABI requires root on x86-64')
    repo = HERE.parent.parent
    common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(repo),
        '-C', str(repo), 'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
    expected, inherited = (common / 'rt3290-hardware.lock').stat(), os.fstat(lock_fd)
    if (expected.st_dev, expected.st_ino) != (inherited.st_dev, inherited.st_ino):
        raise ValueError('Inherited descriptor does not refer to the common hardware lock')
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if ((PCI / 'vendor').read_text().strip(), (PCI / 'device').read_text().strip()) != ('0x1814', '0x3298'):
        raise ValueError('PCI identity mismatch')
    if (PCI / 'driver').resolve().name != 'rtbt' or not Path('/sys/module/rtbth').exists():
        raise ValueError('Expected temporary rtbt driver is not bound')
    process = Path('/proc') / str(helper_pid)
    executable = process / 'exe'
    expected_sha = CANDIDATE_SHA256 if state_preserving else ORIGINAL_SHA256
    if hashlib.sha256(executable.read_bytes()).hexdigest() != expected_sha:
        raise ValueError('Helper is not the explicitly selected reviewed executable')
    descriptors = [int(p.name) for p in (process / 'fd').iterdir()
                   if p.resolve() == Path('/dev/rtbth')]
    if len(descriptors) != 1:
        raise ValueError('Expected exactly one existing /dev/rtbth descriptor')
    value = read_borrowed_version(helper_pid, descriptors[0])
    result = {'helper_pid': helper_pid, 'helper_descriptor': descriptors[0],
              'helper_sha256': expected_sha, 'raw_read32_value': f'0x{value:08x}'}
    try:
        result.update(interpret(value))
    except ValueError as error:
        result['error'] = str(error)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--helper-pid', type=int)
    parser.add_argument('--lock-fd', type=int)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--state-preserving-helper', action='store_true')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps({'execute': False, 'register_offset': hex(REGISTER),
                          'method': 'one READ32 via a duplicate of the existing helper descriptor',
                          'hardware_write_ioctl_used': False}))
        return
    if args.helper_pid is None or args.helper_pid <= 0 or args.lock_fd is None or args.output is None:
        parser.error('Execution requires helper PID, inherited lock descriptor and new output path')
    with args.output.open('x') as output:
        result = {'evidence_class': 'coordinated-live-single-register-read',
                  'observed_at': datetime.datetime.now().astimezone().isoformat(),
                  'register_offset': hex(REGISTER), 'ioctl': hex(READ32),
                  'device_reopened': False, 'register_write_ioctl_used': False,
                  'asic_gate_is_not_rf_verification': True}
        try:
            result.update(observe(args.helper_pid, args.lock_fd, args.state_preserving_helper))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            result['error'] = str(error)
        output.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if 'error' in result else 0)


if __name__ == '__main__':
    main()
