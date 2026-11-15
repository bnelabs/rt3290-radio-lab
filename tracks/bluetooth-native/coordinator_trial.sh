#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Future coordinator experiment only. This first research pass runs the plan path.
set -euo pipefail
track_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ ${1:-} != --execute ]]; then
    cat <<'PLAN'
PLAN ONLY: no device access, module loads or HCI socket opens.
Coordinator invocation after scheduling and review:
  sudo bash tracks/bluetooth-native/coordinator_trial.sh --execute \
    /absolute/path/to/build-reproduced.json trial-name
Holds the shared hardware lock across preflight, temporary load, four local HCI
queries, cleanup and final inventory. Uses the original pinned loimu helper.
No discovery, pairing or advertising test is included. Read COORDINATOR.md first.
An optional final --observe-asic performs one reviewed version-register READ32
through a duplicate of the original helper's already-open descriptor.
PLAN
    exit 0
fi
[[ $EUID == 0 ]] || { echo 'Need root, build report path and a new trial name' >&2; exit 2; }
observe_asic=0
if [[ $# == 4 && $4 == --observe-asic ]]; then
    observe_asic=1
elif [[ $# != 3 ]]; then
    echo 'Need build report, new trial name and optional --observe-asic' >&2; exit 2
fi
[[ $3 =~ ^[A-Za-z0-9_-]+$ ]] || { echo 'Invalid trial name' >&2; exit 2; }
[[ $(uname -r) == 6.8.0-149-generic ]] || { echo 'Kernel changed; rebuild and review' >&2; exit 2; }
build_report=$2
# This validates hashes without executing the helper or the module.
module_path=$(python3 - "$track_dir" "$build_report" <<'PY'
import hashlib,json,sys
from pathlib import Path
track, report = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
assert report['exit_code'] == 0 and report['compat'] is True
assert report['revision'] == 'dea896a66a21c713d4a0b77a0ebc45a891234f21'
module = (Path(report['build_directory']) / 'rtbth.ko').resolve()
assert module.is_relative_to(track / '.cache')
assert hashlib.sha256(module.read_bytes()).hexdigest() == report['module_sha256']
helper = track / '.cache/loimu/tools/rtbt'
pin = next(s for s in json.loads((track / 'sources.json').read_text())['driver_sources'] if s['id'] == 'loimu')
assert hashlib.sha256(helper.read_bytes()).hexdigest() == pin['files_sha256']['tools/rtbt']
print(module)
PY
)
repo_dir=$(cd -- "$track_dir/../.." && pwd)
git_common=$(git -c safe.directory="$repo_dir" -C "$repo_dir" rev-parse --path-format=absolute --git-common-dir)
exec 9>"$git_common/rt3290-hardware.lock"
flock -n 9 || { echo 'Shared hardware is busy' >&2; exit 2; }
mkdir -p "$track_dir/runs"
trial_dir="$track_dir/runs/$3"
mkdir -m 700 "$trial_dir"  # Never overwrite an earlier trial.
cp -- "$build_report" "$trial_dir/build.json"
python3 - "$track_dir" "$trial_dir" "$observe_asic" <<'PY_META'
import hashlib,json,sys,subprocess
from pathlib import Path
track, trial = map(Path, sys.argv[1:3])
files=['coordinator_trial.sh','query_controller.py','hci_features.py','preflight.py','observe_asic.py','sources.json','compat-6.8.0-149.patch','.cache/loimu/tools/rtbt']
sha={f:hashlib.sha256((track/f).read_bytes()).hexdigest() for f in files}
revision=subprocess.check_output(['git','-c','safe.directory='+str(track.parent.parent),'-C',str(track),'rev-parse','HEAD'],text=True).strip()
(trial/'provenance.json').write_text(json.dumps({'tool_commit':revision,'files_sha256':sha,'scope':'one temporary load and local queries', 'single_asic_read_requested':sys.argv[3]=='1'},indent=2)+'\n')
PY_META
python3 "$track_dir/preflight.py" --output "$trial_dir/before.json"
python3 - "$trial_dir/before.json" <<'PY'
import json,sys
p=json.load(open(sys.argv[1]))
assert not p['modules']['rtbth'] and not p['modules']['bluetooth']
assert not p['modules']['rt3290_capture'] and not p['hci_controllers']
assert not p['rtbth_node_exists']
bt=next(x for x in p['pci'] if x['device']=='0x3298')
assert bt['bdf']=='0000:02:00.1' and bt['driver'] is None and bt['enable']=='0'
assert p['internal_wifi_state']['stdout']=='30 (disconnected)\nyes'
assert ':wifi:connected' in p['network_devices']['stdout']
assert p['secure_boot'].get('stdout') == 'SecureBoot disabled'
PY
helper_pid= monitor_pid= hci= node_created=0 core_attempted=0 module_attempted=0
helper_stuck=0 monitor_stuck=0
service_was_active=0
ecdh_was_loaded=0; [[ -d /sys/module/ecdh_generic ]] && ecdh_was_loaded=1
ecc_was_loaded=0; [[ -d /sys/module/ecc ]] && ecc_was_loaded=1
cleanup() {
    status=$?
    trap - EXIT INT TERM
    set +e
    if [[ -n $hci && -e /sys/class/bluetooth/$hci ]]; then timeout -k 2 8 hciconfig "$hci" down; fi
    if [[ -n $helper_pid ]] && kill -0 "$helper_pid" 2>/dev/null; then
        kill -INT "$helper_pid"
        for attempt in {1..30}; do kill -0 "$helper_pid" 2>/dev/null || break; sleep 0.1; done
        if kill -0 "$helper_pid" 2>/dev/null; then kill -TERM "$helper_pid"; fi
        for attempt in {1..20}; do kill -0 "$helper_pid" 2>/dev/null || break; sleep 0.1; done
        if kill -0 "$helper_pid" 2>/dev/null; then
            echo 'Helper did not exit. Stop here for manual recovery; do not force-unload.' >&2
            status=1
            helper_stuck=1
        fi
    fi
    if [[ $helper_stuck == 0 && $module_attempted == 1 && -d /sys/module/rtbth ]]; then timeout -k 2 10 rmmod rtbth || status=1; fi
    if [[ $node_created == 1 && ! -d /sys/module/rtbth ]]; then rm -- /dev/rtbth; fi
    if [[ -n $monitor_pid ]] && kill -0 "$monitor_pid" 2>/dev/null; then
        kill -INT "$monitor_pid" 2>/dev/null
        for attempt in {1..20}; do kill -0 "$monitor_pid" 2>/dev/null || break; sleep 0.1; done
        if kill -0 "$monitor_pid" 2>/dev/null; then
            echo 'Monitor did not exit; preserve the core for manual recovery' >&2
            monitor_stuck=1
            status=1
        fi
    fi
    if [[ $helper_stuck == 0 && $monitor_stuck == 0 && ! -d /sys/module/rtbth && $core_attempted == 1 && -d /sys/module/bluetooth ]]; then timeout -k 2 10 rmmod bluetooth || status=1; fi
    if [[ ! -d /sys/module/bluetooth && $ecdh_was_loaded == 0 && -d /sys/module/ecdh_generic ]]; then timeout -k 2 5 rmmod ecdh_generic || status=1; fi
    if [[ ! -d /sys/module/ecdh_generic && $ecc_was_loaded == 0 && -d /sys/module/ecc ]]; then timeout -k 2 5 rmmod ecc || status=1; fi
    if [[ $service_was_active == 1 ]]; then systemctl start bluetooth.service || status=1; fi
    dmesg --color=never | tail -n 200 >"$trial_dir/kernel-tail.txt"
    python3 "$track_dir/preflight.py" --output "$trial_dir/after.json" || status=1
    python3 - "$trial_dir" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); before=json.loads((p/'before.json').read_text()); after=json.loads((p/'after.json').read_text())
checks={k: before[k]==after[k] for k in ('pci','hci_controllers','rfkill','modules','internal_wifi_state','network_devices','rtbth_node_exists','bluetooth_service_active')}
(p/'recovery.json').write_text(json.dumps({'checks':checks,'recovered':all(checks.values())},indent=2)+'\n')
assert all(checks.values()), 'Final state differs; keep other hardware experiments stopped and inspect after.json'
PY
    [[ $? == 0 ]] || status=1
    echo "Trial logs: $trial_dir; status=$status"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Service was inactive in the recorded baseline. Stop it only if it became active.
if systemctl is-active --quiet bluetooth.service; then
    service_was_active=1
    systemctl stop bluetooth.service
fi
# Refuse a conflicting fixed character-device major before any driver mutation.
if awk '$1 == 192 {found=1} END {exit !found}' /proc/devices; then
    echo 'Character major 192 is already allocated' >&2; exit 2
fi
core_attempted=1
modprobe bluetooth
btmon -w "$trial_dir/hci.btsnoop" >"$trial_dir/btmon.txt" 2>&1 &
monitor_pid=$!
module_attempted=1
insmod "$module_path"
awk '$1 == 192 && $2 == "rtbth_us_char" {found=1} END {exit !found}' /proc/devices
mknod -m 600 /dev/rtbth c 192 0
node_created=1
"$track_dir/.cache/loimu/tools/rtbt" >"$trial_dir/rtbt.log" 2>&1 &
helper_pid=$!
for attempt in {1..50}; do
    for path in /sys/class/bluetooth/hci*; do
        [[ -e $path ]] || continue
        [[ $(readlink -f "$path/device") == */0000:02:00.1 ]] || continue
        hci=${path##*/}
    done
    [[ -n $hci ]] && break
    kill -0 "$helper_pid" 2>/dev/null || { echo 'Helper exited' >&2; exit 1; }
    sleep 0.1
done
[[ -n $hci ]] || { echo 'No matching HCI controller appeared' >&2; exit 1; }
# Only unblock the newly created Bluetooth rfkill entry, leaving WLAN unchanged.
for path in /sys/class/rfkill/rfkill*; do
    [[ $(cat "$path/type") == bluetooth ]] || continue
    [[ $(cat "$path/hard") == 0 ]] || { echo 'Bluetooth hard-blocked' >&2; exit 1; }
    rfkill unblock "${path##*rfkill}"
done
timeout -k 2 8 hciconfig "$hci" up
if [[ $observe_asic == 1 ]]; then
    python3 "$track_dir/observe_asic.py" --execute --helper-pid "$helper_pid" \
        --lock-fd 9 --output "$trial_dir/asic-register.json"
fi
python3 "$track_dir/query_controller.py" --execute --controller "$hci" --output "$trial_dir/queries.json"
# EXIT trap performs recovery and verifies the disconnected internal NIC and USB link.
