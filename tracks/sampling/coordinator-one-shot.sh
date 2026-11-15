#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# FUTURE COORDINATOR USE ONLY. Not run by the offline sampling first pass.
set -euo pipefail
if [[ $# != 3 || $1 != --execute-approved-reference ]]; then
    echo 'Usage (live hardware): coordinator-one-shot.sh --execute-approved-reference BUNDLE LABEL' >&2
    exit 2
fi
sampling_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
sampling_track="$sampling_root/tracks/sampling"
sampling_bundle=$(realpath -- "$2")
sampling_label=$3
if [[ $EUID != 0 || ! $sampling_label =~ ^[A-Za-z0-9_-]+$ ||
      $sampling_bundle != "$sampling_track/.cache/reference-"* ||
      ! -f $sampling_bundle/preparation.json ]]; then
    echo 'Requires root, a prepared track-local bundle, and a simple unique label.' >&2
    exit 2
fi
sampling_common=$(git -c safe.directory="$sampling_root" -C "$sampling_root" rev-parse --path-format=absolute --git-common-dir)
# The coordinator's interactive parent shell owns FD 9. It retains the lock
# even when this one-shot exits with a failure requiring manual recovery.
if [[ ! -e /proc/$$/fd/9 || $(readlink -f /proc/$$/fd/9) != "$sampling_common/rt3290-hardware.lock" ]]; then
    echo 'Coordinator must open the shared hardware lock on inherited FD 9; see EXPERIMENT.md.' >&2
    exit 2
fi
flock -n 9 || { echo 'The coordinator hardware lock is held.' >&2; exit 1; }
sampling_context="$sampling_bundle/coordinator-$sampling_label"
if [[ -e $sampling_context.before.json ]]; then
    echo 'Label already used; do not overwrite or retry automatically.' >&2
    exit 1
fi

sampling_inventory() {
    python3 - "$1" <<'PY'
import json,subprocess,sys
from pathlib import Path
def run(*args):
    return subprocess.check_output(args,text=True,timeout=10).strip()
routes=json.loads(run('ip','-j','route','get','1.1.1.1'))
iface=routes[0]['dev']
usb_path=str((Path('/sys/class/net')/iface/'device').resolve())
assert '/usb' in usb_path, 'Active default route must use the USB adapter'
assert (Path('/sys/class/net')/iface/'operstate').read_text().strip() == 'up'
state=run('nmcli','-g','GENERAL.STATE','device','show','wlo1')
assert state.startswith('30 '), 'Internal NIC must be disconnected'
managed=run('nmcli','-g','GENERAL.NM-MANAGED','device','show','wlo1')
assert managed == 'yes', 'Internal NIC management was not restored'
driver=Path('/sys/bus/pci/devices/0000:02:00.0/driver').resolve().name
assert driver == 'rt2800pci', 'Stock internal driver must be bound'
assert not Path('/sys/module/rt3290_capture').exists(), 'Capture helper remains loaded'
record={'usb_interface':iface,'usb_sysfs_path':usb_path,
        'usb_addresses':json.loads(run('ip','-j','address','show','dev',iface)),
        'internal_state':state,'internal_managed':managed,'internal_driver':driver,
        'capture_helper_loaded':False}
Path(sys.argv[1]).write_text(json.dumps(record,indent=2)+'\n')
PY
}

sampling_inventory "$sampling_context.before.json"
# Existing supervisor supplies BTF validation, native quiesce and finally/rebind.
# Native precision only; external reference source is configured by the coordinator.
set +e
python3 "$sampling_bundle/locked-capture/supervise_capture.py" --channel 6 --adc-bits 0 >"$sampling_context.capture.log" 2>&1
sampling_status=$?
sampling_inventory "$sampling_context.after.json"
sampling_inventory_status=$?
set -e
if [[ $sampling_status != 0 || $sampling_inventory_status != 0 ]]; then
    echo 'Capture or recovery verification failed. Stop; use EXPERIMENT.md recovery before any next trial.' >&2
    exit 1
fi
python3 - "$sampling_context.before.json" "$sampling_context.after.json" <<'PY'
import json,sys
a,b=(json.load(open(p)) for p in sys.argv[1:])
assert a['usb_interface']==b['usb_interface'] and a['usb_sysfs_path']==b['usb_sysfs_path']
before={(x['family'],x['local']) for r in a['usb_addresses'] for x in r['addr_info']}
after={(x['family'],x['local']) for r in b['usb_addresses'] for x in r['addr_info']}
assert before <= after, 'An active USB address disappeared'
PY
# The parent's FD 9 retains the lock through any required manual recovery too.
echo "Completed one capture. Evidence remains under $sampling_bundle; label=$sampling_label"
