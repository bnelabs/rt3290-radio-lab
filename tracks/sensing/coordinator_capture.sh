#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# FUTURE COORDINATOR EXPERIMENT. Not executed in the first pass.
# Requires a separate idle third Wi-Fi phy; never reconfigures the active USB NIC.
set -euo pipefail
if [[ $# != 4 ]]; then
    echo "usage: $0 SPARE_PHY PROTECTED_USB_INTERFACE INTERNAL_INTERFACE OUTPUT.pcapng" >&2
    exit 2
fi
spare_phy=$1
protected_if=$2
internal_if=$3
capture_output=$4
[[ $spare_phy =~ ^phy[0-9]+$ && $protected_if =~ ^[a-zA-Z0-9_.:-]{1,15}$ && $internal_if =~ ^[a-zA-Z0-9_.:-]{1,15}$ ]] || exit 2
for tool in iw ip dumpcap flock python3 git sed; do command -v "$tool" >/dev/null; done
track_root=$(cd -- "$(dirname -- "$0")" && pwd)
repo_root=$(cd -- "$track_root/../.." && pwd)
cd -- "$repo_root"
common_dir=$(git rev-parse --path-format=absolute --git-common-dir)
exec 9>"$common_dir/rt3290-hardware.lock"
flock -n 9 || { echo 'Shared hardware lock is held; refusing capture' >&2; exit 1; }
# Resolve and validate every existing interface under the same lock.
protected_phy=$(basename "$(readlink -f "/sys/class/net/$protected_if/phy80211")")
internal_phy=$(basename "$(readlink -f "/sys/class/net/$internal_if/phy80211")")
[[ $spare_phy != "$protected_phy" && $spare_phy != "$internal_phy" ]] || { echo 'Use a separate third adapter' >&2; exit 1; }
[[ -d /sys/class/ieee80211/$spare_phy ]] || exit 1
[[ $(cat "/sys/class/net/$protected_if/operstate") == up ]] || exit 1
[[ $(cat "/sys/class/net/$internal_if/operstate") == down ]] || exit 1
[[ $(iw dev "$internal_if" link) == 'Not connected.' ]] || exit 1
[[ $(iw dev "$protected_if" info) == *'type managed'* ]] || exit 1
protected_link=$(iw dev "$protected_if" link | sed -n -e '/^Connected to /p' -e '/^[[:space:]]*freq: /p')
[[ $protected_link == *'freq: 5200'* ]] || { echo 'Plan expects the protected link on primary 5200 MHz' >&2; exit 1; }
# Refuse a spare phy with ANY interface; coordinator must establish that it is idle.
for phy_link in /sys/class/net/*/phy80211; do
    [[ $(basename "$(readlink -f "$phy_link")") != "$spare_phy" ]] || { echo 'Spare phy already has an interface' >&2; exit 1; }
done
[[ ! -e /sys/class/net/sensingmon && ! -e $capture_output ]] || exit 1
mkdir -p -- "$(dirname -- "$capture_output")"
cleanup() {
    capture_status=$?
    trap - EXIT
    set +e
    iw dev sensingmon del
    cleanup_status=$?
    python3 "$track_root/measure.py" observe --interface "$protected_if" --radio-label usb-protected > "$capture_output.usb-after.jsonl"
    usb_status=$?
    python3 "$track_root/measure.py" observe --interface "$internal_if" --radio-label internal-rt3290 > "$capture_output.internal-after.jsonl"
    internal_status=$?
    python3 - "$capture_output" <<'PYVERIFY'
import json,sys
from pathlib import Path
for radio in ('usb', 'internal'):
    stem=sys.argv[1]+'.'+radio
    before=json.loads(Path(stem+'-before.jsonl').read_text())
    after=json.loads(Path(stem+'-after.jsonl').read_text())
    for key in ('info', 'driver', 'device_path', 'operstate'):
        if before[key] != after[key]:
            raise SystemExit('Original radio state changed: '+radio+'/'+key)
PYVERIFY
    snapshot_status=$?
    final_link=$(iw dev "$protected_if" link | sed -n -e '/^Connected to /p' -e '/^[[:space:]]*freq: /p')
    final_internal=$(iw dev "$internal_if" link)
    if [[ $cleanup_status != 0 || $usb_status != 0 || $internal_status != 0 || $snapshot_status != 0 || $final_link != "$protected_link" || $final_internal != 'Not connected.' ]]; then
        echo 'Recovery/state verification failed: stop and inspect; do not retry automatically' >&2
        exit 1
    fi
    exit "$capture_status"
}
python3 "$track_root/measure.py" observe --interface "$protected_if" --radio-label usb-protected > "$capture_output.usb-before.jsonl"
python3 "$track_root/measure.py" observe --interface "$internal_if" --radio-label internal-rt3290 > "$capture_output.internal-before.jsonl"
# Trap starts before creation, including setup failures. No module changes or NM writes.
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
iw phy "$spare_phy" interface add sensingmon type monitor
ip link set sensingmon up
# This is the PRIMARY 5200 MHz / 80 MHz channel, center 5210 MHz.
iw dev sensingmon set freq 5200 80 5210
dumpcap -i sensingmon -a duration:30 -w "$capture_output"
# EXIT cleanup deletes only the temporary monitor and verifies both original links.
