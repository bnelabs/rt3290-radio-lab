#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read host metadata only. No HCI sockets, device opens, loads or radio writes."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess

TRACK = Path(__file__).resolve().parent


def read_text(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return None


def link_name(path):
    return path.resolve().name if path.is_symlink() else None


def run(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=10,
                                env={**os.environ, 'LC_ALL': 'C'})
        return dict(exit_code=result.returncode, stdout=result.stdout.strip(),
                    stderr=result.stderr.strip())
    except (OSError, subprocess.TimeoutExpired) as error:
        return dict(unavailable=type(error).__name__)


def sysfs_inventory(sysfs=Path('/sys')):
    pci = []
    for path in sorted((sysfs / 'bus/pci/devices').glob('*')):
        vendor, device = read_text(path / 'vendor'), read_text(path / 'device')
        if vendor != '0x1814' or device not in ('0x3290', '0x3298'):
            continue
        pci.append(dict(bdf=path.name, **{
            key: read_text(path / key) for key in
            ('vendor', 'device', 'class', 'revision', 'enable', 'subsystem_vendor', 'subsystem_device')
        }, driver=link_name(path / 'driver'),
            runtime_status=read_text(path / 'power/runtime_status')))
    hci = [dict(name=p.name, device_path=str((p / 'device').resolve()),
                driver=link_name(p / 'device/driver'))
           for p in sorted((sysfs / 'class/bluetooth').glob('hci*'))]
    rfkill = [{key: read_text(p / key) for key in ('name', 'type', 'soft', 'hard')}
              for p in sorted((sysfs / 'class/rfkill').glob('rfkill*'))]
    return dict(pci=pci, hci_controllers=hci, rfkill=rfkill,
                modules={m: (sysfs / 'module' / m).exists()
                         for m in ('rtbth', 'bluetooth', 'rt2800pci', 'rt3290_capture')})


def inventory():
    kernel = platform.release()
    result = dict(observed_at=datetime.datetime.now().astimezone().isoformat(),
                  evidence_class='read-only-host-observation', read_only=True,
                  kernel=kernel, machine=platform.machine(), **sysfs_inventory())
    header = Path('/lib/modules') / kernel / 'build'
    result['headers'] = dict(path=str(header), present=header.is_dir())
    for rel in ('include/generated/utsrelease.h', 'Module.symvers'):
        p = header / rel
        result['headers'][rel + '_sha256'] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    result['rtbth_installed_metadata'] = run('modinfo', '-F', 'filename', 'rtbth')
    result['tools'] = {name: shutil.which(name) for name in
                       ('make', 'gcc', 'git', 'readelf', 'objdump', 'nm', 'modinfo',
                        'insmod', 'rmmod', 'btmon', 'hcitool', 'hciconfig', 'btmgmt', 'rfkill')}
    result['bluez_package'] = run('dpkg-query', '-W', '-f=${Version}', 'bluez')
    result['secure_boot'] = run('mokutil', '--sb-state')
    result['bluetooth_service_active'] = run('systemctl', 'is-active', 'bluetooth.service')
    result['network_devices'] = run('nmcli', '-t', '-f', 'DEVICE,TYPE,STATE', 'device', 'status')
    result['internal_wifi_state'] = run('nmcli', '-g', 'GENERAL.STATE,GENERAL.NM-MANAGED',
                                        'device', 'show', 'wlo1')
    result['rtbth_node_exists'] = Path('/dev/rtbth').exists()
    result['hci_version'] = None
    result['le_supported'] = None
    result['le_advertisement_reception'] = None
    result['live_hci_queries_performed'] = False
    result['limitations'] = ['Sysfs PCI revision is not the helper ASIC-version register.',
                             'A module build is not an HCI or RF test.',
                             'Hardware mutations require the coordinator lock and recovery plan.']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Write JSON here; default is stdout.')
    args = parser.parse_args()
    data = json.dumps(inventory(), indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data)
    else:
        print(data, end='')


if __name__ == '__main__':
    main()
