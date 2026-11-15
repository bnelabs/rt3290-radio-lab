#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Coordinator-only bridge launcher. Default prints a plan; no helper is started."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess

from build import ORIGINAL_SHA256, fixture_marker

HERE = Path(__file__).resolve().parent
SEALS = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL


def sealed_image(name, data, mode=0o500):
    fd = os.memfd_create(name, os.MFD_ALLOW_SEALING)
    try:
        view = memoryview(data)
        while view:
            count = os.write(fd, view)
            if count <= 0:
                raise OSError('Short memfd write')
            view = view[count:]
        os.fchmod(fd, mode)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, SEALS)
        os.set_inheritable(fd, True)
        return fd
    except BaseException:
        os.close(fd)
        raise


def checked_inputs(helper, library, manifest, build_report):
    image, preload = helper.read_bytes(), library.read_bytes()
    if hashlib.sha256(image).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('Only the unmodified original helper is allowed')
    metadata = json.loads(manifest.read_text())
    if metadata.get('fixture_build') is not False or fixture_marker(preload) != 0:
        raise ValueError('Fixture libraries cannot be launched against hardware')
    if metadata['original_helper_sha256'] != ORIGINAL_SHA256 or hashlib.sha256(preload).hexdigest() != metadata['library_sha256']:
        raise ValueError('Preload manifest hash mismatch')
    report = json.loads(build_report.read_text())
    if report['exit_code'] != 0 or report['compat'] is not True or report['revision'] != 'dea896a66a21c713d4a0b77a0ebc45a891234f21':
        raise ValueError('Expected the reviewed successful compatibility build')
    module = Path(report['build_directory']) / 'rtbth.ko'
    if hashlib.sha256(module.read_bytes()).hexdigest() != report['module_sha256']:
        raise ValueError('Module build file hash mismatch')
    return image, preload, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--helper', type=Path)
    parser.add_argument('--library', type=Path, default=HERE / '.cache/bridge.so')
    parser.add_argument('--manifest', type=Path, default=HERE / '.cache/bridge.json')
    parser.add_argument('--build-report', type=Path)
    parser.add_argument('--log', type=Path)
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps(dict(execute=False, helper_started=False, adapter_field_bytes_imported=9,
                              trigger='event3 BTCFG configuration memset, before capability selection',
                              coordinator_owns_load_query_and_recovery=True)))
        return
    if args.helper is None or args.build_report is None or args.log is None:
        parser.error('Execution requires the reviewed helper, module build report and new private log')
    if os.geteuid() != 0 or platform.machine() != 'x86_64' or platform.release() != '6.8.0-149-generic':
        parser.error('This ABI is reviewed only for root on x86-64 kernel 6.8.0-149-generic')
    repo = HERE.parent.parent
    common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(repo), '-C', str(repo),
        'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
    lock_path = common / 'rt3290-hardware.lock'
    expected, inherited = lock_path.stat(), os.fstat(9)
    if (expected.st_dev, expected.st_ino) != (inherited.st_dev, inherited.st_ino):
        raise ValueError('FD 9 must be the inherited common hardware lock')
    fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    image, preload, metadata = checked_inputs(args.helper, args.library, args.manifest, args.build_report)
    executable_fd = sealed_image('rtbt-original-verified', image)
    library_fd = sealed_image('rtbt-bridge-verified', preload)
    log_fd = os.open(args.log, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    for fd in (9, log_fd):
        os.set_inheritable(fd, True)
    environment = {k: v for k, v in os.environ.items()
                   if not k.startswith(('LD_', 'RTBT_BRIDGE_', 'RTBT_FIXTURE_'))}
    environment.update(LD_PRELOAD=f'/proc/self/fd/{library_fd}',
                       RTBT_BRIDGE_IMAGE_FD=str(executable_fd), RTBT_BRIDGE_LOG_FD=str(log_fd),
                       RTBT_BRIDGE_LOCK_PATH=str(lock_path))
    provenance = dict(phase='launcher_verified_sealed_images', helper_sha256=ORIGINAL_SHA256,
                      preload_sha256=metadata['library_sha256'], module_build_file_sha256=json.loads(args.build_report.read_text())['module_sha256'],
                      fixture_build=False, process_local=True, helper_file_changed=False,
                      loaded_module_identity_remains_coordinator_responsibility=True)
    os.write(log_fd, (json.dumps(provenance) + '\n').encode())
    # Same PID becomes the helper; the coordinator's exact-PID cleanup still applies.
    os.execve(executable_fd, [str(args.helper.resolve())], environment)


if __name__ == '__main__':
    main()
