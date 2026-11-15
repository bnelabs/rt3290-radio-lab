#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Prepared for a later coordinator-scheduled slot. Never run by offline tests.
set -euo pipefail
if [[ ${1:---plan} == --plan && $# -le 1 ]]; then
    cat <<'PLAN'
Coordinator slot: one 3-round, 0.5-second-dwell survey of channels 1,6,11.
Preconditions: shared hardware lock free; wlo1 managed and disconnected;
RT3290 bound to rt2800pci; no rt3290obs or capture helper; default IPv4 route
on connected rtw_8821au USB Wi-Fi. Record inventory/routes before and after.
Hold the common Git hardware lock through setup, survey, recovery and checks.
Recover only the owned monitor and wlo1; verify disconnected/managed final
state, stock driver, absent helper/monitor, and unchanged USB/default route.
No raw snapshot, module load, active scan, transmit command or package install.
Live execution is deliberately separate: coordinator-passive.sh --execute
PLAN
    exit 0
fi
if [[ $# -ne 1 || $1 != --execute ]]; then
    printf '%s\n' 'Use --plan (default) or coordinator-scheduled --execute.' >&2
    exit 2
fi
if [[ $EUID -ne 0 ]]; then
    printf '%s\n' 'Only the coordinator may run --execute as root in a scheduled slot.' >&2
    exit 2
fi
export LC_ALL=C
TRACK=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd -- "$TRACK/../.." && pwd)
COMMON=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)
exec 9>"$COMMON/rt3290-hardware.lock"
flock -n 9 || { printf '%s\n' 'Hardware lock is held; no experiment started.' >&2; exit 1; }
[[ $(cat /sys/class/net/wlo1/device/vendor) == 0x1814 ]]
[[ $(cat /sys/class/net/wlo1/device/device) == 0x3290 ]]
[[ $(basename -- "$(readlink -f /sys/class/net/wlo1/device/driver)") == rt2800pci ]]
[[ ! -e /sys/class/net/rt3290obs && ! -e /sys/module/rt3290_capture ]]
[[ $(nmcli -g GENERAL.STATE device show wlo1) == '30 '* ]]
[[ $(nmcli -g GENERAL.NM-MANAGED device show wlo1) == yes ]]
USBIF=$(python3 - <<'PY'
import json
from pathlib import Path
import subprocess
routes=json.loads(subprocess.check_output(['ip','-j','route','show','default'], text=True))
assert routes and all(r.get('dev') != 'wlo1' for r in routes), 'Internal/default route conflict'
choices=[]
for r in routes:
    dev=r.get('dev')
    if not dev:
        continue
    path=Path('/sys/class/net')/dev/'device'
    if (path/'driver/module').resolve().name == 'rtw_8821au' and 'usb' in str(path.resolve()):
        choices.append(dev)
assert choices, 'Expected active USB adapter on the default route'
print(sorted(set(choices))[0])
PY
)
[[ $(nmcli -g GENERAL.STATE device show "$USBIF") == '100 '* ]]
mkdir -p "$TRACK/live-runs"
RUN=$(mktemp -d "$TRACK/live-runs/passive-XXXXXXXX")
ip -j route show default > "$RUN/default-route-before.json"
python3 "$REPO/tools/inventory_radios.py" --output "$RUN/inventory-before.json"
printf '%s\n' "$USBIF" > "$RUN/usb-interface.txt"
# The trap is installed before the first mutation. FD 9 stays held through it.
recover_and_verify() {
    local acquisition_status=$? recovery_status=0
    trap - EXIT INT TERM
    set +e
    if [[ -e /sys/class/net/rt3290obs ]]; then
        iw dev rt3290obs del >> "$RUN/recovery.log" 2>&1 || recovery_status=1
    fi
    nmcli device set wlo1 managed yes >> "$RUN/recovery.log" 2>&1 || recovery_status=1
    if [[ $(nmcli -g GENERAL.STATE device show wlo1) != '30 '* ]]; then
        nmcli device disconnect wlo1 >> "$RUN/recovery.log" 2>&1 || recovery_status=1
    fi
    python3 "$REPO/tools/inventory_radios.py" --output "$RUN/inventory-after.json" >> "$RUN/recovery.log" 2>&1 || recovery_status=1
    ip -j route show default > "$RUN/default-route-after.json" || recovery_status=1
    [[ ! -e /sys/class/net/rt3290obs && ! -e /sys/module/rt3290_capture ]] || recovery_status=1
    [[ $(basename -- "$(readlink -f /sys/class/net/wlo1/device/driver)") == rt2800pci ]] || recovery_status=1
    [[ $(nmcli -g GENERAL.STATE device show wlo1) == '30 '* ]] || recovery_status=1
    [[ $(nmcli -g GENERAL.NM-MANAGED device show wlo1) == yes ]] || recovery_status=1
    [[ $(nmcli -g GENERAL.STATE device show "$USBIF") == '100 '* ]] || recovery_status=1
    cmp -s "$RUN/default-route-before.json" "$RUN/default-route-after.json" || recovery_status=1
    printf '{"acquisition_exit_code":%s,"recovery_checks_exit_code":%s}\n' "$acquisition_status" "$recovery_status" > "$RUN/execution.json"
    printf 'Coordinator evidence: %s\n' "$RUN"
    if (( recovery_status != 0 )); then
        printf '%s\n' 'Recovery/state check failed; keep coordination paused and inspect recovery.log. Do not retry.' >&2
        exit 1
    fi
    if (( acquisition_status != 0 )); then exit "$acquisition_status"; fi
    python3 "$TRACK/session_quality.py" "$RUN/survey.json" --output "$RUN/quality.json" || exit $?
    exit 0
}
trap recover_and_verify EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# One bounded passive acquisition, no capture-on-alert and no automatic retry.
timeout --signal=INT --kill-after=10s 45s python3 "$REPO/radio_observatory.py" survey \
    --channels 1,6,11 --rounds 3 --dwell 0.5 --output "$RUN/survey.json" \
    > "$RUN/acquisition.log" 2>&1
