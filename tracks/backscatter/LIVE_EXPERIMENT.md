# Coordinator handoff: known-message reception

**Prepared, not executed.** This first pass permits offline work only. The commands
below are for the coordinator's subsequent shared-hardware session. They create
a temporary monitor and tune the internal NIC. `capture_existing.py` defaults to
a dry run and cannot perform that setup itself.

## Equipment and frame contract

Use the RT3290 as a passive packet receiver. Keep the USB Wi-Fi connection in
its existing managed role. Required external equipment is:

- A known-good 802.11b reference emitter for the active commissioning control.
- An actual backscatter tag/baseband implementation and a separate CW exciter
  compatible with that tag, for the Passive Wi-Fi path. A tag simulator that
  actively radiates Wi-Fi is a separate control.
- A tag implementation that can load the PSDUs below, and an independent log of
  the sequence/nonce sent, tag enable state, and exciter enable state. No such
  board, tag firmware, or exciter has been supplied or tested in this pass.

Program the external source/tag from `frames_hex` in the generated plan. These
are complete MAC PSDUs **including FCS**, with no radiotap or PLCP bytes. If a
board adds FCS automatically, provide all but the final four bytes and verify
its FCS matches. Each PPDU must add a correct 802.11b long preamble, PLCP header,
scrambling, 11 Mchip/s spreading, and 1 Mbps DBPSK modulation. The provided
Python code creates MAC bytes, not a PHY waveform or FPGA implementation.

The receiver's channel label is 6 / 2437 MHz / HT20. Send sequences 0–15 once,
at an assumed period of 100 ms, after capture starts. Each PSDU is 83 bytes and
the PPDU model is 856 µs. Broadcast address and Duration=0 avoid a unicast ACK
exchange. The source/BSSID is the laboratory MAC `02:00:00:32:90:01`.

Select an exciter/tag frequency-translation configuration documented to produce
the target Wi-Fi channel. Log the measured carrier, translated sideband, and
tag clock separately from commanded labels. This pass supplies no measured RF
settings. The 1 Mbps baseline needs a sufficiently long CW window: it does not
fit the 248 µs BLE-advertising tone. An Interscatter trial would need a different
validated tag/exciter configuration, short preamble at 5.5 or 11 Mbps, and measured
startup/synchronization margin. Do not silently substitute it for this baseline.

## Prepare a fresh trial, offline

From this worktree's repository root:

```bash
python3 - <<'PY'
from pathlib import Path
import secrets
import sys
sys.path.insert(0, 'tracks/backscatter')
from experiment import make_plan, save
save(Path('tracks/backscatter/scratch/trial-plan.json'),
     make_plan(nonce_hex=secrets.token_hex(16)))
PY
python3 tracks/backscatter/capture_existing.py
```

The fixed nonce in `results/known-message.json` is for synthetic verification
only. Use a fresh plan for each positive trial and a different nonce for the
active emitter control. Record the plan SHA256 and external tag log hash with
each capture. A matching nonce is a correlation aid, not authentication.

## Lock and preconditions

In one coordinator-controlled interactive root shell, from the worktree root,
acquire the common lock before any interface changes. Keep this shell and FD 9
open through every control, recovery, and final state check:

```bash
rtbs_common=$(git rev-parse --path-format=absolute --git-common-dir)
exec 9> "$rtbs_common/rt3290-hardware.lock"
flock -n 9
```

Stop if the lock cannot be acquired. Do not run a second hardware workflow in
another shell. Set `RTBS_UPLINK` to the existing USB Wi-Fi interface identified by
the coordinator's read-only inventory; do not guess its name. All setup commands
below depend on the preceding checks succeeding.

```bash
: "${RTBS_UPLINK:?Set the existing USB Wi-Fi uplink interface name}"
test "$(cat /sys/class/net/wlo1/device/vendor)" = 0x1814
test "$(cat /sys/class/net/wlo1/device/device)" = 0x3290
test "$(basename "$(readlink -f /sys/class/net/wlo1/device/driver)")" = rt2800pci
test "$(nmcli -g GENERAL.STATE device show wlo1 | cut -d ' ' -f 1)" = 30
test "$(nmcli -g GENERAL.MANAGED device show wlo1)" = yes
test "$(nmcli -g GENERAL.STATE device show "$RTBS_UPLINK" | cut -d ' ' -f 1)" = 100
ip -j route show default > tracks/backscatter/scratch/default-route-before.json
ip -j link show wlo1 > tracks/backscatter/scratch/internal-link-before.json
iw dev
```

Verify the default route uses that USB interface, the RT3290 has no other active
interface, and `rtbsmon` does not already exist. Stop if the internal NIC is
associated or needed for connectivity. The software baseline used `wlo1`; if
that identity changed, adapt and review this procedure before any mutation.

## Set up once and capture bounded controls

Record the initial state files above before setup. Create a **passive** monitor:
do not add the `active` monitor flag. The recorder validates driver identity,
monitor type and channel/width; passive flag provenance comes from this creation
command, since `iw dev info` alone does not prove that flag configuration.

```bash
rtbs_phy=$(basename "$(readlink -f /sys/class/net/wlo1/phy80211)")
nmcli device set wlo1 managed no
ip link set wlo1 down
iw phy "$rtbs_phy" interface add rtbsmon type monitor flags otherbss fcsfail
ip link set rtbsmon up
iw dev rtbsmon set channel 6 HT20
iw dev rtbsmon info
python3 tracks/backscatter/capture_existing.py --execute --lock-fd 9 \
  --interface rtbsmon --seconds 20 \
  --output tracks/backscatter/scratch/tag-enabled.pcap
```

Trigger the external 16-frame sequence while the 20-second capture is running.
The recorder only retains packets with the laboratory source MAC, stops at 4096
retained records or its deadline, and never sends packets. Its PCAP timestamps
are host wall-clock times. Kernel drop counts and absolute RF timing remain
unknown. A source-address collision is possible; the nonce and content validator
must still run. Output creation is exclusive: use a new filename for each trial.

Use this same bounded command with distinct output names for these conditions.
Leave the shared lock held across the entire sequence:

1. External emitters and tag disabled: no current-run message expected.
2. External active reference emitter only: send a fresh control plan; validate
   ordinary RT3290 packet reception and FCS availability. This is active RF
   commissioning, and does not establish backscatter.
3. Exciter enabled, tag RF switching disabled, reference emitter disabled:
   no current-run message expected.
4. Exciter and external tag enabled, reference emitter still disabled:
   send the new tag plan and save the external sequence/state log.
5. Disable tag RF switching again, retaining the same exciter configuration:
   no current-run message expected.

Run at one documented, fixed geometry first. Do not infer a range or link budget
from a published paper. Repeat positive/control trials with fresh nonces only
under the coordinator's explicit experiment plan; there is no retry loop here.

## Validate before making a reception claim

For a capture that retains FCS bytes, use the strict default:

```bash
python3 tracks/backscatter/experiment.py check \
  --capture tracks/backscatter/scratch/tag-enabled.pcap \
  --plan tracks/backscatter/scratch/trial-plan.json \
  --output tracks/backscatter/scratch/tag-enabled-check.json
```

Inspect `rejected_or_duplicate` and the capture's radiotap flags during the active
control. The upstream driver reference does not advertise `RX_INCLUDES_FCS`.
If the installed path strips FCS, explicitly select the weaker, separately
reported evidence policy:

```bash
python3 tracks/backscatter/experiment.py check --allow-stripped-fcs \
  --capture tracks/backscatter/scratch/tag-enabled.pcap \
  --plan tracks/backscatter/scratch/trial-plan.json \
  --output tracks/backscatter/scratch/tag-enabled-driver-status-check.json
```

This still requires application CRC32 and exact framing, nonce, content,
sequence, addresses, b rate and channel label. It rejects a reported bad FCS.
Report `accepted_driver_status_only_count` separately from
`accepted_recomputed_fcs_count`; obtain an independent FCS-retaining receiver
capture if independent Wi-Fi FCS verification is required. Never append a
computed FCS to an RX capture to manufacture that evidence.

The CLI exits 0 only when all planned unique sequences were validated; missing
sequences yield exit 2 after writing the report. A zero-signal negative control
therefore normally exits 2. Report the actual unique count and the external
transmitted count, rather than treating the software exit code as a BER result.

Commissioning success is all 16 known-message sequences in the positive trial,
valid integrity evidence stated by its actual policy, and zero current-run
messages in both tag-disabled controls. External logs must establish that the
active reference emitter stayed disabled during the tag trial. Packet integrity
alone does not establish that backscatter caused the packets. Do not use these
counts for sensitivity, chip calibration, or a generalized range claim.

## Recovery and state verification, still holding FD 9

Perform this cleanup after success, timeout, capture interruption, or a setup
failure. Delete `rtbsmon` only if this session created it. If setup failed before
creation, skip the deletion and restore only changes already made.

```bash
iw dev rtbsmon del
nmcli device set wlo1 managed yes
nmcli device disconnect wlo1
python3 - <<'PY'
import json
import subprocess
from pathlib import Path
before = json.loads(Path('tracks/backscatter/scratch/internal-link-before.json').read_text())[0]
state = 'up' if 'UP' in before['flags'] else 'down'
subprocess.run(['ip', 'link', 'set', 'wlo1', state], check=True)
PY
test "$(nmcli -g GENERAL.STATE device show wlo1 | cut -d ' ' -f 1)" = 30
test "$(nmcli -g GENERAL.MANAGED device show wlo1)" = yes
test "$(nmcli -g GENERAL.STATE device show "$RTBS_UPLINK" | cut -d ' ' -f 1)" = 100
ip -j route show default > tracks/backscatter/scratch/default-route-after.json
ip -j link show wlo1 > tracks/backscatter/scratch/internal-link-after.json
iw dev
```

Verify the monitor is absent, the internal NIC is disconnected with its original
administrative up/down state, and the default route still uses the same USB
interface. The internal idle channel may have changed; record that fact rather
than claim all hardware state is byte-identical. Shut down the external exciter
and tag using their own documented controls. Save the final state, results,
input hashes and external logs under `scratch/` for coordinator review.

If any verification fails, keep FD 9 open and resolve the temporary interface/NM
state manually in this shell. Stop the trial; do not reload drivers or escalate
to register/firmware/EEPROM writes. Release the lock only after recovery and
state verification have completed:

```bash
exec 9>&-
```

No persistent boot configuration, system installation, firmware replacement,
or Bluetooth discovery is part of this procedure.
