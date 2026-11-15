# SPDX-License-Identifier: GPL-2.0-only
"""Read-only PCI, Wi-Fi PHY and Bluetooth transport inventory for this laptop."""
import argparse
import datetime
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def command(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=15)
        return {'exit_code': result.returncode, 'stdout': result.stdout.strip(),
                'stderr': result.stderr.strip()}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'unavailable': type(error).__name__}


def inventory():
    pci = {}
    for label, identity in [('wifi', '0000:02:00.0'), ('bluetooth', '0000:02:00.1')]:
        path = Path('/sys/bus/pci/devices') / identity
        fields = {name: (path / name).read_text().strip()
                  for name in ('vendor', 'device', 'class', 'subsystem_vendor', 'subsystem_device', 'enable')
                  if (path / name).exists()}
        fields['driver'] = (path / 'driver').resolve().name if (path / 'driver').exists() else None
        status = path / 'power/runtime_status'
        fields['runtime_status'] = status.read_text().strip() if status.exists() else None
        fields['pci_id'] = identity
        pci[label] = fields
    phys = []
    for path in sorted(Path('/sys/class/ieee80211').glob('phy*')):
        module = path.resolve() / 'device/driver/module'
        phys.append({'phy': path.name, 'driver_module': module.resolve().name if module.exists() else None,
                     'capabilities': command('iw', 'phy', path.name, 'info')})
    bluetooth = Path('/sys/class/bluetooth')
    return {
        'observed_at': datetime.datetime.now().astimezone().isoformat(), 'read_only': True,
        'kernel': command('uname', '-r').get('stdout'), 'pci': pci,
        'hci_controllers': [path.name for path in bluetooth.glob('hci*')] if bluetooth.exists() else [],
        'phys': phys, 'rfkill': command('rfkill', 'list'),
        'usb_wifi_identity': command('lsusb', '-d', '2357:011e'),
        'internal_adapter_state': command('nmcli', '-g', 'GENERAL.STATE,GENERAL.NM-MANAGED', 'device', 'show', 'wlo1'),
        'bluetooth_module': command('modinfo', 'bluetooth'), 'rtbth_module': command('modinfo', 'rtbth'),
        'capture_helper_loaded': Path('/sys/module/rt3290_capture').exists(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'hardware/streams-baseline.json')
    args = parser.parse_args()
    result = inventory()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(f"Recorded {len(result['phys'])} Wi-Fi PHYs and {len(result['hci_controllers'])} HCI controllers.")
    print('No radio configuration or driver state was changed.')


if __name__ == '__main__':
    main()
