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
The archived --preserve-asic-and-le candidate is disabled after its failed trial.
Alternative --import-asic-state explicitly imports measured ASIC state into the
original helper before capability setup, then checks it after initialization.
Alternative --passive-ble adds one ten-second passive listen after that procedure.
Alternative --bthome-beacon publishes three bounded nonconnectable telemetry updates.
Alternative --bridge-utility /absolute/path/to/tracks/bluetooth-bridge replaces
debugger import with the pinned process-local bridge, then tests RX and telemetry.
Alternative --bridge-listener BRIDGE_DIR CONSOLE_DIR tests an LE ATT listener.
Alternative --bridge-console-check BRIDGE_DIR CONSOLE_DIR checks the service for 15 seconds.
Alternative --bridge-console BRIDGE_DIR CONSOLE_DIR offers a bounded text service.
PLAN
    exit 0
fi
[[ $EUID == 0 ]] || { echo 'Need root, build report path and a new trial name' >&2; exit 2; }
observe_asic=0
preserve_state=0
import_state=0
passive_ble=0
bthome_beacon=0
use_bridge=0
bridge_dir=
use_console=0
listen_preflight=0
console_check=0
console_dir=
if [[ $# == 4 && $4 == --observe-asic ]]; then
    observe_asic=1
elif [[ $# == 4 && $4 == --preserve-asic-and-le ]]; then
    echo 'Archived candidate: event3 bypasses helper ASIC initialization; see CANDIDATE_TRIAL.md' >&2
    exit 2
elif [[ $# == 4 && $4 == --import-asic-state ]]; then
    observe_asic=1
    preserve_state=1
    import_state=1
elif [[ $# == 4 && $4 == --passive-ble ]]; then
    observe_asic=1
    preserve_state=1
    import_state=1
    passive_ble=1
elif [[ $# == 4 && $4 == --bthome-beacon ]]; then
    observe_asic=1
    preserve_state=1
    import_state=1
    bthome_beacon=1
elif [[ $# == 5 && $4 == --bridge-utility || $# == 6 && ( $4 == --bridge-console || $4 == --bridge-listener || $4 == --bridge-console-check ) ]]; then
    observe_asic=1
    preserve_state=1
    import_state=1
    if [[ $4 == --bridge-utility ]]; then
        passive_ble=1
        bthome_beacon=1
    else
        use_console=1
        [[ $4 != --bridge-listener ]] || listen_preflight=1
        [[ $4 != --bridge-console-check ]] || console_check=1
        console_dir=$(realpath -- "$6")
        python3 - "$console_dir" <<'PY_CONSOLE_PIN'
import subprocess,sys
from pathlib import Path
p=Path(sys.argv[1]);repo=p.parent.parent
revision=subprocess.check_output(['git','-c','safe.directory='+str(repo),'-C',str(p),'rev-parse','HEAD'],text=True).strip()
assert revision=='5f1bf3a1d39e06fe720d71378c268c72b5b6c6c3', 'Console revision requires coordinator review'
subprocess.run(['git','-c','safe.directory='+str(repo),'-C',str(repo),'diff','--quiet','HEAD','--','tracks/bluetooth-console'],check=True)
PY_CONSOLE_PIN
    fi
    use_bridge=1
    bridge_dir=$(realpath -- "$5")
    python3 - "$bridge_dir" <<'PY_BRIDGE'
import hashlib,json,subprocess,sys
from pathlib import Path
p=Path(sys.argv[1]);repo=p.parent.parent
revision=subprocess.check_output(['git','-c','safe.directory='+str(repo),'-C',str(p),'rev-parse','HEAD'],text=True).strip()
assert revision=='fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a'
subprocess.run(['git','-c','safe.directory='+str(repo),'-C',str(repo),'diff','--quiet','HEAD','--','tracks/bluetooth-bridge'],check=True)
assert hashlib.sha256((p/'.cache/bridge.so').read_bytes()).hexdigest()=='a0aa3a243f668531fc575997f9087488291b621f6577f2d19dbd48544eb72c6b'
PY_BRIDGE
elif [[ $# != 3 ]]; then
    echo 'Need build report, new trial name and one reviewed optional mode' >&2; exit 2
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
helper_path="$track_dir/.cache/loimu/tools/rtbt"
if [[ $preserve_state == 1 && $import_state == 0 ]]; then
    helper_path="$track_dir/.cache/rtbt-keep-asic-and-le"
    python3 - "$track_dir" "$helper_path" <<'PY_CANDIDATE'
import hashlib,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from helper_candidate import build_image,CANDIDATE_SHA256
original=(Path(sys.argv[1])/'.cache/loimu/tools/rtbt').read_bytes()
assert Path(sys.argv[2]).read_bytes()==build_image(original)
assert hashlib.sha256(Path(sys.argv[2]).read_bytes()).hexdigest()==CANDIDATE_SHA256
PY_CANDIDATE
    command -v gdb >/dev/null
fi
[[ $preserve_state == 0 || $use_bridge == 1 ]] || command -v gdb >/dev/null
repo_dir=$(cd -- "$track_dir/../.." && pwd)
git_common=$(git -c safe.directory="$repo_dir" -C "$repo_dir" rev-parse --path-format=absolute --git-common-dir)
exec 9>"$git_common/rt3290-hardware.lock"
flock -n 9 || { echo 'Shared hardware is busy' >&2; exit 2; }
mkdir -p "$track_dir/runs"
trial_dir="$track_dir/runs/$3"
mkdir -m 700 "$trial_dir"  # Never overwrite an earlier trial.
cp -- "$build_report" "$trial_dir/build.json"
python3 - "$track_dir" "$trial_dir" "$observe_asic" "$preserve_state" "$import_state" "$passive_ble" "$bthome_beacon" "$use_bridge" "$bridge_dir" "$use_console" "$console_dir" "$listen_preflight" "$console_check" <<'PY_META'
import hashlib,json,sys,subprocess
from pathlib import Path
track, trial = map(Path, sys.argv[1:3])
files=['coordinator_trial.sh','query_controller.py','hci_features.py','preflight.py','observe_asic.py','sources.json','compat-6.8.0-149.patch','.cache/loimu/tools/rtbt']
if sys.argv[6]=='1':
    files += ['passive_ble.py']
if sys.argv[7]=='1':
    files += ['bthome_beacon.py']
if sys.argv[4]=='1':
    files += ['helper_candidate.py','trace_helper.py']
    if sys.argv[5]=='1':
        files += ['trace_import.py']
    else:
        files += ['.cache/rtbt-keep-asic-and-le','.cache/candidate-preparation.json']
sha={f:hashlib.sha256((track/f).read_bytes()).hexdigest() for f in files}
revision=subprocess.check_output(['git','-c','safe.directory='+str(track.parent.parent),'-C',str(track),'rev-parse','HEAD'],text=True).strip()
(trial/'provenance.json').write_text(json.dumps({'tool_commit':revision,'files_sha256':sha,'scope':'one temporary load and one selected capability experiment', 'asic_reads_requested':2 if sys.argv[5]=='1' else int(sys.argv[3]),'state_preserving_candidate':sys.argv[4]=='1' and sys.argv[5]=='0','measured_state_import':sys.argv[5]=='1','passive_ble_listen_requested':sys.argv[6]=='1','bthome_beacon_requested':sys.argv[7]=='1','raw_HCI_trace_contains_third_party_broadcasts':sys.argv[6]=='1'},indent=2)+'\n')
if sys.argv[8]=='1':
    bridge=Path(sys.argv[9])
    data=json.loads((trial/'provenance.json').read_text())
    data['debugger_used']=False
    data['bridge_source_commit']='fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a'
    data['bridge_files_sha256']={f:hashlib.sha256((bridge/f).read_bytes()).hexdigest() for f in ['launch.py','report.py','build.py','preload.c','policy.h','.cache/bridge.so','.cache/bridge.json']}
    (trial/'provenance.json').write_text(json.dumps(data,indent=2)+'\n')
if sys.argv[10]=='1':
    console=Path(sys.argv[11]);data=json.loads((trial/'provenance.json').read_text())
    data['console_source_commit']=subprocess.check_output(['git','-c','safe.directory='+str(console.parent.parent),'-C',str(console),'rev-parse','HEAD'],text=True).strip()
    data['console_files_sha256']={f:hashlib.sha256((console/f).read_bytes()).hexdigest() for f in ['server.py','att.py','linux_bt.py']}
    data['console_listen_preflight_only']=sys.argv[12]=='1'
    data['console_short_service_check']=sys.argv[13]=='1'
    data['files_sha256']['kernel_le.py']=hashlib.sha256((track/'kernel_le.py').read_bytes()).hexdigest()
    (trial/'provenance.json').write_text(json.dumps(data,indent=2)+'\n')
if sys.argv[4]=='1' and sys.argv[5]=='0':
    (trial/'candidate-preparation.json').write_bytes((track/'.cache/candidate-preparation.json').read_bytes())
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
debugger_pid=
helper_stuck=0 monitor_stuck=0
service_was_active=0
ecdh_was_loaded=0; [[ -d /sys/module/ecdh_generic ]] && ecdh_was_loaded=1
ecc_was_loaded=0; [[ -d /sys/module/ecc ]] && ecc_was_loaded=1
cleanup() {
    status=$?
    trap - EXIT INT TERM
    set +e
    if [[ -n $debugger_pid ]] && kill -0 "$debugger_pid" 2>/dev/null; then
        kill -INT "$debugger_pid"
        for attempt in {1..20}; do kill -0 "$debugger_pid" 2>/dev/null || break; sleep 0.1; done
        if kill -0 "$debugger_pid" 2>/dev/null; then kill -TERM "$debugger_pid"; fi
        for attempt in {1..20}; do kill -0 "$debugger_pid" 2>/dev/null || break; sleep 0.1; done
        if kill -0 "$debugger_pid" 2>/dev/null; then
            echo 'Debugger did not exit; preserve the module for manual recovery' >&2
            helper_stuck=1
            status=1
        else
            wait "$debugger_pid" 2>/dev/null
        fi
    fi
    # Recover a completed identity handoff even when startup exited before parsing it.
    if [[ $preserve_state == 1 && -z $helper_pid && -f $trial_dir/helper-identity.json ]]; then
        helper_pid=$(python3 - "$track_dir" "$trial_dir/helper-identity.json" "$import_state" <<'PY_RECOVER_PID'
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from trace_helper import process_start
from helper_candidate import CANDIDATE_SHA256,ORIGINAL_SHA256
p=json.load(open(sys.argv[2]))
pid=p['helper_pid']
try:
    assert isinstance(pid,int) and pid>0
    assert process_start(pid)==p['process_start_ticks']
    assert hashlib.sha256((Path('/proc')/str(pid)/'exe').read_bytes()).hexdigest()==(ORIGINAL_SHA256 if sys.argv[3]=='1' else CANDIDATE_SHA256)
except (OSError,AssertionError):
    pass
else:
    print(pid)
PY_RECOVER_PID
)
    fi
    # A detached debugger child can briefly be a zombie awaiting adoption/reaping.
    helper_running() {
        [[ -n $helper_pid && -r /proc/$helper_pid/stat ]] || return 1
        [[ $(awk '{print $3}' "/proc/$helper_pid/stat") != Z ]] || return 1
        kill -0 "$helper_pid" 2>/dev/null
    }
    if [[ -n $hci && -e /sys/class/bluetooth/$hci ]]; then timeout -k 2 8 hciconfig "$hci" down; fi
    if helper_running; then
        kill -INT "$helper_pid"
        for attempt in {1..30}; do helper_running || break; sleep 0.1; done
        if helper_running; then kill -TERM "$helper_pid"; fi
        for attempt in {1..20}; do helper_running || break; sleep 0.1; done
        if helper_running; then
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
if [[ $use_bridge == 1 ]]; then
    python3 "$bridge_dir/launch.py" --execute --helper "$helper_path" \
        --build-report "$build_report" --log "$trial_dir/bridge.jsonl" \
        >"$trial_dir/rtbt.log" 2>&1 &
    helper_pid=$!
elif [[ $preserve_state == 1 ]]; then
    debugger_script="$track_dir/trace_helper.py"
    [[ $import_state == 0 ]] || debugger_script="$track_dir/trace_import.py"
    RTBT_TRACE_TRIAL="$trial_dir" gdb -nx -nh --batch \
        -iex 'set auto-load safe-path /nonexistent' \
        -iex 'set auto-load python-scripts off' -iex 'set debuginfod enabled off' \
        -ex "source $debugger_script" --args "$helper_path" \
        >"$trial_dir/rtbt.log" 2>&1 &
    debugger_pid=$!
    for attempt in {1..100}; do
        [[ -f $trial_dir/helper-identity.json ]] && break
        kill -0 "$debugger_pid" 2>/dev/null || { echo 'Debugger exited before identifying helper' >&2; exit 1; }
        sleep 0.1
    done
    helper_pid=$(python3 - "$trial_dir/helper-identity.json" <<'PY_PID'
import json,sys
p=json.load(open(sys.argv[1]))['helper_pid']
assert isinstance(p,int) and p>0
print(p)
PY_PID
)
else
    "$helper_path" >"$trial_dir/rtbt.log" 2>&1 &
    helper_pid=$!
fi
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
if [[ $use_bridge == 1 ]]; then
    python3 "$bridge_dir/report.py" "$trial_dir/bridge.jsonl" --output "$trial_dir/helper-state.json"
    python3 - "$trial_dir/helper-state.json" "$trial_dir/helper-identity.json" "$helper_pid" <<'PY_BRIDGE_ID'
import json,sys
from pathlib import Path
p=json.load(open(sys.argv[1]));assert p['state_import_verified'] and p['helper_pid']==int(sys.argv[3]) and p['debugger_used'] is False
Path(sys.argv[2]).write_text(json.dumps({k:p[k] for k in ['helper_pid','process_start_ticks','helper_sha256']},indent=2)+'\n')
PY_BRIDGE_ID
elif [[ $preserve_state == 1 ]]; then
    for attempt in {1..50}; do
        kill -0 "$debugger_pid" 2>/dev/null || break
        sleep 0.1
    done
    ! kill -0 "$debugger_pid" 2>/dev/null || { echo 'Debugger did not finish observations' >&2; exit 1; }
    wait "$debugger_pid"
    debugger_pid=
    python3 - "$trial_dir/helper-state.json" <<'PY_STATE'
import json,sys
p=json.load(open(sys.argv[1]))
assert (p.get('state_preserved') or p.get('state_import_verified')) and p.get('detached') and 'error' not in p
assert len(p['observations'])==2
PY_STATE
fi
if [[ $observe_asic == 1 ]]; then
    observer_args=()
    if [[ $preserve_state == 1 && $import_state == 0 ]]; then observer_args+=(--state-preserving-helper); fi
    python3 "$track_dir/observe_asic.py" --execute --helper-pid "$helper_pid" \
        --lock-fd 9 --output "$trial_dir/asic-register.json" "${observer_args[@]}"
fi
if [[ $preserve_state == 1 ]]; then
    python3 - "$track_dir" "$trial_dir" "$import_state" <<'PY_COMPARE'
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from trace_helper import process_start
from helper_candidate import CANDIDATE_SHA256,ORIGINAL_SHA256
trial=Path(sys.argv[2])
identity=json.loads((trial/'helper-identity.json').read_text())
state=json.loads((trial/'helper-state.json').read_text())
asic=json.loads((trial/'asic-register.json').read_text())
assert asic['asic_version_register_word']==state['observations'][0]['asic_word']=='0x32900015'
assert identity['helper_pid']==asic['helper_pid']==state['helper_pid']
assert process_start(identity['helper_pid'])==identity['process_start_ticks']
assert hashlib.sha256((Path('/proc')/str(identity['helper_pid'])/'exe').read_bytes()).hexdigest()==(ORIGINAL_SHA256 if sys.argv[3]=='1' else CANDIDATE_SHA256)
PY_COMPARE
fi
python3 "$track_dir/query_controller.py" --execute --controller "$hci" --output "$trial_dir/queries.json"
if [[ $passive_ble == 1 ]]; then
    python3 "$track_dir/passive_ble.py" --execute --controller "$hci" \
        --queries "$trial_dir/queries.json" --state "$trial_dir/helper-state.json" \
        --output "$trial_dir/passive-summary.json" --lock-fd 9
fi
if [[ $bthome_beacon == 1 ]]; then
    python3 "$track_dir/bthome_beacon.py" --execute --controller "$hci" \
        --queries "$trial_dir/queries.json" --state "$trial_dir/helper-state.json" \
        --output "$trial_dir/beacon-summary.json" --lock-fd 9
fi
if [[ $use_console == 1 ]]; then
    # Kernel LE policy is distinct from the helper's reported LE capabilities.
    # Read it first; set LE only if absent, on this temporary controller only.
    python3 - "$console_dir" "$hci" "$trial_dir" "$track_dir" <<'PY_KERNEL_LE'
import json,subprocess,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from linux_bt import NativeABI,read_mgmt_info,sockaddr_hci
sys.path.insert(0,sys.argv[4])
from kernel_le import set_le_once
index=int(sys.argv[2][3:]);trial=Path(sys.argv[3]);abi=NativeABI()
def info():
    value=read_mgmt_info(index,abi)
    return dict(public_address=':'.join(f'{b:02X}' for b in value['address'][::-1]),supported_settings=value['supported_settings'],current_settings=value['current_settings'])
before=info();(trial/'kernel-le-before-private.json').write_text(json.dumps(before,indent=2)+'\n')
assert before['supported_settings'] & (1<<9) and before['current_settings'] & 1
changed=not bool(before['current_settings'] & (1<<9))
if changed:
    result=set_le_once(index,abi,sockaddr_hci)
    (trial/'kernel-le-enable-private.json').write_text(json.dumps(result,indent=2)+'\n')
after=info();assert after['current_settings'] & ((1<<9)|1)==((1<<9)|1)
assert after['public_address']==before['public_address']
(trial/'kernel-le-summary.json').write_text(json.dumps(dict(before_settings=hex(before['current_settings']),after_settings=hex(after['current_settings']),temporary_SetLE_requested=changed,LE_enabled=True,restoration='Temporary controller and module teardown'),indent=2)+'\n')
(trial/'console-public-address-private.txt').write_text(after['public_address']+'\n')
PY_KERNEL_LE
    console_args=()
    if [[ $listen_preflight == 1 ]]; then console_args+=(--listen-preflight --seconds 10); fi
    if [[ $console_check == 1 ]]; then console_args+=(--seconds 15);
    elif [[ $listen_preflight == 0 ]]; then console_args+=(--seconds 600); fi
    python3 "$console_dir/server.py" --execute --controller "$hci" \
        --address "$(cat "$trial_dir/console-public-address-private.txt")" \
        --queries "$trial_dir/queries.json" --state "$trial_dir/helper-state.json" \
        --journal "$trial_dir/console-journal-private.jsonl" \
        --summary "$trial_dir/console-summary.json" "${console_args[@]}"
fi
# EXIT trap performs recovery and verifies the disconnected internal NIC and USB link.
