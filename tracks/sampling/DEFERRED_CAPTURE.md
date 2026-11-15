# Deferred v5: prepare idle, capture once, stop Bluetooth, then restore Wi-Fi

This replaces the unbound/channel-4 proposal in commit `abb31bb`. Wi-Fi `.0`
stays bound to `rt2800pci`. The coordinator creates and brings up `rt3290lab`
on **stock channel 6 (2437 MHz)** while Bluetooth is idle. Loading v5 then performs
the existing network-core stop, native suspend, DMA blockade and receiver wake
**before Bluetooth starts**. DTM uses RF index **17 (2436 MHz)**, length 0,
pattern 0: the same nominal -1 MHz offset without a new tuning contract.

The implementation is concrete and builds offline. The live adapter has not
been executed by this research stream. The root coordinator reviews/pins these
artifacts before its first live OFF lifecycle. Existing phase-three documents
and verification JSON remain historical evidence for `abb31bb`, not the current
execution contract. No hardware inventory, helper execution, module load or RF
transmission was performed during v5 development.

## Files and offline checks

- [rt3290_capture_v5.c](rt3290_capture_v5.c): preparation in module init; explicit
  sysfs trigger; debugfs reads contain data only; unload does not touch hardware.
- [deferred-v5.patch](deferred-v5.patch): exact diff against pinned ADC v4.
  The builder applies it to an isolated copy, renames the resulting C file and
  verifies that it is byte-identical to the reviewed v5 source before compiling.
- [deferred_trigger.h](deferred_trigger.h): the actual capture transaction used
  both by the kernel helper and the C host fault harness.
- [joint_coordinator.py](joint_coordinator.py): plan-default single-owner state
  engine, inert backend and explicit live entry point.
- [joint_live.py](joint_live.py): pinned native bridge, retained existing control
  FD, one child trigger, bounded process supervision, recovery and observations.
- [v5-verification.json](v5-verification.json): test/build/source/bundle hashes.

```bash
# All offline. No helper execution, installation or loading.
python3 tracks/sampling/prepare_v5_build.py --build > tracks/sampling/.cache/v5-build.json
# Take the "bundle" path from that report. Seal AFTER source review is finished.
python3 tracks/sampling/prepare_v5_build.py --seal-runtime /absolute/path/to/bundle
env OPENBLAS_NUM_THREADS=1 tracks/sampling/.venv/bin/python -m unittest discover -s tracks/sampling/tests -v
python3 tools/verify_evidence.py
python3 tracks/sampling/joint_coordinator.py
python3 tracks/sampling/joint_coordinator.py --simulate --control-off
python3 tracks/sampling/joint_coordinator.py --simulate
python3 tracks/sampling/joint_coordinator.py --simulate --stuck-capture
```

The bundle contains v5, the fixed forced-readback Bluetooth candidate, the
original helper and the production process-local bridge from
`fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a`. No GDB is used. The compatibility
and forced-read patches are applied to pinned loimu revision
`dea896a66a21c713d4a0b77a0ebc45a891234f21`.

Final runtime sealing pins the current coordinator, live adapter and build
utilities without changing the already-built modules. Live launch rejects any
changed runtime or capture source, bundle file, module or production bridge
input. The root coordinator records the sealed `bundle.json` hash and git
commit. A later source change requires resealing and review; a capture C/header
change requires a new build. Compiler-name mismatch and unavailable-vmlinux/BTF
limitations are recorded; a build is not a hardware test.

## Kernel contract

`capture_init` validates `.0`, exact BTF layout, the active sole monitor, driver
flags and stock channel-six RF8/RF9/RF11 (`f3`, `07`, divider bits `2`). It pins
the driver's module and PCI device, closes the monitor through `dev_close`,
calls native suspend, leaves PCI bus mastering cleared, wakes only the receive
hardware, verifies unchanged tuning and prepares PBF. No RF synth, calibration,
ADC-precision, flash, EEPROM, efuse or transmit programming is added.

Preparation failure leaves the module loaded in `LAB_FAILED` with its error
status, retaining diagnostics and ownership. It performs no PHY/RF/PBF restore
or driver resume. The coordinator detects that state and never starts Bluetooth;
it unloads v5 and explicitly rebinds stock Wi-Fi while Bluetooth is still idle.
Failures allocating the debugfs/sysfs resources happen before preparation.

An explicit root/CAP_SYS_RAWIO write of **bytes `31 0a`** to
`/sys/kernel/rt3290_capture_v5/trigger` consumes the sole attempt before hardware
validation. Opening/reading `/sys/kernel/debug/rt3290_capture_v5/snapshot` never
captures. The child payload is tested by actually executing its exact code
against an ordinary temporary file. A second trigger, a failed first trigger or
a non-ready state cannot retry.

The trigger rechecks the bound driver/data identity and cleared PCI master bit
under `.0`'s device lock. The shared C core rejects unexpected DMA activity,
IRQ mask or MAC RX/TX enables. Its write allowlist contains only MAC RX-only,
CAP mode/trigger/stop, DMA-disable and IRQ-mask-zero. It polls capture and stop
separately, each with a nominal 100 ms polling timeout. Every started path turns
MAC RX/TX off and requests CAP stop; stop failure marks the transaction failed.
It never restores PBF, RF, clock, PHY, original DMA/IRQ enables or stock state.
The host harness exercises the actual C core's success/timeout/state combinations
under UBSan and rejects any write outside that allowlist.

Snapshot version 5 retains the 48-word header and two 32768-byte regions. Words
32/33/34 contain consumed attempts, final state and positive errno. `before` is
stale memory read during idle preparation, **not an OFF capture**. Each separate
OFF/ON lifecycle's `after.bin` is its actual requested capture. Flags 10/12
retain capture-completed/stop-verified meaning. RF tuning words are preparation
observations, not a measurement of tuning during Bluetooth operation.

Unload drains sysfs callbacks, removes debugfs and releases references/memory.
It contains **zero MMIO or driver callbacks**. In-flight trigger callbacks pin
the module; open snapshot readers also pin it. Root never uses forced unload.
No global `disable_irq`, parent/slot reset or new shared-line disable is added.
Native suspend removes its own shared IRQ registration while Bluetooth is idle.
Trigger holds neither RTNL nor the wiphy lock across the Bluetooth phase.

## One owner; OFF first, then a separate ON lifecycle

The already-root parent coordinator holds the common Git hardware lock on
inherited **FD9** throughout setup, recovery and any manual recovery. This tool
does not open, replace or unlock it. Preserve FD9 in child launches, including
the bridge; do not nest either historical supervisor. A new sudo session that
closes FD9 is not an inherited-lock invocation.

After the existing AP experiment has fully recovered, create a new output
parent under this track. From that root coordinator, using the reviewed sealed
bundle, execute **only the OFF command first**:

```bash
python3 tracks/sampling/joint_coordinator.py --execute --control-off \
  --bundle /absolute/path/to/reviewed/bundle --output /absolute/path/to/new-off-run
```

Inspect raw logs, complete recovery, the fresh post-helper-exit EN=0 read and the
OFF capture. Only a successful recovered live OFF report from the **same sealed
bundle** permits the separately invoked ON lifecycle:

```bash
python3 tracks/sampling/joint_coordinator.py --execute \
  --off-evidence /absolute/path/to/new-off-run/result.json \
  --bundle /absolute/path/to/reviewed/bundle --output /absolute/path/to/new-on-run
```

There is one module load and one trigger in each lifecycle. Neither command
automatically launches the other, retries a capture or overwrites a run folder.
An inert report cannot satisfy the ON prerequisite.

Both modes perform full native bridge initialization with a measured idle epoch.
The adapter waits for the original sealed executable and exactly one existing
character-device FD, then retains a duplicate **before HCI up**, so a later
initialization rejection can still use the stop-readback path. No device reopen
is used. Readiness polling does not repeatedly initialize hardware.

ON arms the scheduled 50 ms watchdog before fixed H4 `01 1e 20 03 11 00 00`.
OFF omits DTM start. The trigger runs in a separate process so the parent can
stop Bluetooth during a delayed kernel capture. The child checks the absolute
scheduled deadline immediately before writing; an expired window aborts without
opening the trigger, extending the window or retrying. Command completion and
process scheduling can consume that window. Root must inspect actual timing;
the scheduled deadline is **not an established hard RF-duration bound**.

## Recovery order, including every failure path

1. Attempt Test End (`01 1f 20 00`), cancel/join the watchdog, and request HCI down.
   Closing a raw socket alone does not run the controller close callback.
2. Confirm the identified helper has exited. SIGINT, then bounded SIGTERM are
   allowed; SIGKILL and forced module removal are absent.
3. Through the retained FD, freshly force-read ASIC `0x300` and BT_FUN_CTRL
   `0x3c0`. Require ASIC `0x32900015`, reject invalid/all-ones values, and require
   bit0 EN clear. A helper-exit failure skips proof entirely; a late helper
   mutation is observed by this **post-exit** read. Close the retained FD afterward.
4. Confirm the capture child and all timed-out kernel-operation workers actually
   returned. A timeout does not kill a kernel task or establish completion.
5. Remove Bluetooth helper/core modules normally, then unload v5, then explicitly
   unbind/rebind `.0` and restore NetworkManager ownership. This is the first
   stock PHY initialization after Bluetooth setup.
6. Verify both PCI functions, physical network-device paths/USB identity,
   addresses/routes, module/service/controller states and rfkill flags against
   the baseline. Retain raw rfkill names; compare type, physical parent and
   soft/hard flags, allowing only the ephemeral WLAN `phyN` suffix to change.
   A USB parent/identity or block-state change is a failure. Preserve timed
   network-event logs; equal endpoint snapshots alone do not prove continuity.

| Failure | Result |
| --- | --- |
| v5 prepare fails | No Bluetooth startup; unload/rebind while BT idle |
| DTM start/trigger/interrupt error | Independent stop/down/exit/proof still attempted before v5 unload |
| Test End status/error | HCI down and fresh forced read still required; callback status is weak |
| Helper exit failure or EN1/invalid read | No accepted stop proof; no v5 unload or Wi-Fi resume |
| Trigger or kernel command worker still active | Keep modules and suspended Wi-Fi; parent retains lock |
| BT-module removal fails | v5 remains loaded; no stock resume |
| v5 unload or rebind fails | Record failure; no forced teardown or automatic retry |

The original HCI close path runs `BthShutdown -> BthDisableBtFunc`. The fixed
readback patch is needed because ordinary READ32 fabricates `ffffffff` after
cached EN clears. ASIC and EN readback validate the fixed register operation;
PCI enable counts are not proof. RF_EN bit2 is deliberately preserved by the
driver, so EN0 is not a measured RF-silence claim. Helper exit and ordinary
module removal contain no source path that reenables BT after the proof.

`success` means the requested capture and operational recovery passed. It does
not mean DTM RF emission or timing was established. Analyze each real OFF/ON
`after.bin` offline using `analyze_bt_reference.py analyze PATH --kind dtm
--length 0 --payload-type 0`. Require exact DTM sync `0x71764129`, header `00 00`
and CRC octets `1d b5 38`; the 80-bit reference is unwhitened. Inspect the OFF
control and preserve all rate/order aliases. Empty packets give weak timing
discrimination; CRC does not select a unique word clock, full-buffer chronology,
independent absolute clock or analog coupling path.
