# Coordinator procedure: one temporary transport trial

**Prepared, never executed in this first pass.** The live steps belong to the
coordinator. Read [REPORT.md](REPORT.md), the supplied helper's static audit, and
[coordinator_trial.sh](coordinator_trial.sh) before scheduling. The compiled
vendor driver and opaque userspace helper were not runtime-tested in that
offline pass.

The subsequent coordinator execution is now recorded in [LIVE_QUERY.md](LIVE_QUERY.md).
It obtained local HCI replies, rejected the LE read, and recovered the baseline.
The separate passive-advertising procedure below remains unexecuted.

## Reviewable artifact

The clean successful build is described by
[evidence/build-reproduced.json](evidence/build-reproduced.json). It records the
module SHA-256, source pin and compatibility patch hash. Its ignored local build
directory contains `rtbth.ko`. On another worktree or machine, rebuild the pinned
source locally and use that new successful build report. Do not copy a module
built for another kernel. No installation, DKMS, udev, modprobe, boot or service
configuration change is needed.

The intended helper is `.cache/loimu/tools/rtbt` with SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`.
The newer-image fork is a different experiment and is not substituted. Starting
this helper initializes hardware and uploads its existing embedded firmware; it
is not a read-only action. No firmware-upgrade tool is part of this procedure.

## Optional single ASIC-version observation

The coordinator can append `--observe-asic` to the original-helper invocation.
After normal HCI bring-up, `observe_asic.py` duplicates the helper's existing
`/dev/rtbth` file description with `pidfd_getfd` and issues only READ32 ioctl
`0xc0046b02` for offset `0x300`. It does not reopen the device, write a register,
alter the helper, or enable LE. The duplicate is closed before ordinary cleanup.
An error stops the trial through the same recovery trap.

Pinned `rt3298_iomap.h` defines this as `ASIC_VER_CSR`: high 16 bits are family,
low 16 bits are revision. The source's LE threshold is `0x0011`; this is a
source-defined eligibility rule, not a proof of BLE operation. Invalid words
`0`, `0xffffffff`, and unknown families are rejected and retained in the output.
The observer validates root/x86-64, the common lock descriptor, PCI/driver identity,
the original helper hash and character device before reading. It emits
`asic-register.json` in the unique trial directory. Its default path prints a
plan; unit tests use synthetic words and mocked descriptors.

## Preconditions and invocation

The operator should have local recovery access and finish or stop all other
radio experiments before this single trial. Source, helper, script and module
must match the reviewed hashes. The script enforces the recorded kernel, a
successful patched loimu build, no existing HCI controller, no loaded Bluetooth
core/rtbth/capture helper, no existing `/dev/rtbth`, an unbound Bluetooth PCI
function with enable count zero, a disconnected/managed internal NIC, a connected
Wi-Fi interface, disabled Secure Boot and an unused character major 192. Any
failed precondition stops before loading a driver.

From the repository root, these commands are plan and syntax checks only:

```bash
bash -n tracks/bluetooth-native/coordinator_trial.sh
bash tracks/bluetooth-native/coordinator_trial.sh
python3 tracks/bluetooth-native/query_controller.py
```

Only in the scheduled coordinator session, after review:

```bash
sudo bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  "$(realpath tracks/bluetooth-native/evidence/build-reproduced.json)" local-query-001
```

The script creates a new `tracks/bluetooth-native/runs/local-query-001/` and never
overwrites a previous run. It takes a nonblocking exclusive `flock` on
`<absolute git-common-dir>/rt3290-hardware.lock`, preserving it across setup,
queries, cleanup and final state checks. Do not start another experiment merely
because a failed process released its lock; first resolve failed recovery.

## What execution does

1. Validate helper/module hashes and kernel. Record before-state, build report,
   tool commit and file hashes. The tracked first-pass evidence is not changed.
2. If the Bluetooth service became active since the baseline, stop it and
   remember to restore it. Preserve both Wi-Fi interfaces and their drivers.
3. Temporarily load the stock `bluetooth` core, start `btmon`, and `insmod` the
   reviewed local `.ko`. This may bind `0000:02:00.1`, enable DMA and initialize
   hardware. Inspecting/building the module did not establish its runtime safety.
4. Verify major 192 belongs to `rtbth_us_char`, create `/dev/rtbth` mode 0600 and
   start only the reviewed helper, keeping its PID and log. Wait at most five
   seconds for a controller parented by `0000:02:00.1`. Its index need not be 0.
5. Unblock only a newly created Bluetooth rfkill entry, and bring up that HCI
   device under a userspace timeout. Standard HCI initialization can send
   additional local configuration commands; this stage is a hardware mutation.
6. `query_controller.py --execute` sends **only** four local information reads:
   `0x1001`, `0x1002`, `0x1003`, `0x2003`. It allows four seconds per matching
   reply, skips unrelated events/opcodes, and stops on a transport error rather
   than retrying. It performs no inquiry, scan, advertising or pairing.
7. The EXIT/INT/TERM handler runs cleanup and final verification. A kernel
   deadlock, power loss, SIGKILL or uninterruptible driver path can defeat a
   userspace timeout or trap. No claim of guaranteed automatic recovery is made.

The three useful outcomes are: no HCI transport, working local HCI with no LE
exposed, or internally consistent LE HCI evidence. Preserve errors and unknown
values. A command-complete status error, truncated reply, missing LMP LE bit,
missing command-bitmap bit or timeout must not be converted into BLE success.
A zero LE optional-feature mask by itself does not mean LE is absent.

`hcitool cmd` is not used for the automated reads: BlueZ 5.72's `cmd_cmd` displays
the first received event rather than matching the requested opcode. The supplied
Python query tool matches it. Its `queries.json` stores exact H4 event bytes,
statuses, transport errors, decoded fields, controller parent and timestamp.
`hci.btsnoop`, `btmon.txt`, `rtbt.log`, `kernel-tail.txt`, `build.json` and
`provenance.json` supply independent transport/debug context. Neither a btsnoop
file nor the text after an `hcitool` event header is an H4 event file: do not feed
those directly into the offline decoder. Use the `events` array from
`queries.json` with:

```bash
python3 tracks/bluetooth-native/hci_features.py \
  tracks/bluetooth-native/runs/local-query-001/queries.json \
  --output tracks/bluetooth-native/runs/local-query-001/decoded.json
btmon -r tracks/bluetooth-native/runs/local-query-001/hci.btsnoop
```

## Recovery and stop conditions

The trap lowers the trial HCI device if present, sends SIGINT to the exact helper
PID and waits briefly, then uses SIGTERM only for that process if needed. It does
not use a global `pkill`, forced module removal or repeated load attempts. If the
helper remains alive, module removal is skipped and manual recovery is required.
Otherwise it removes `rtbth`, removes the device node only after module removal,
stops the monitor and removes the newly loaded Bluetooth core and unused crypto
dependencies when they were absent before. A previously active Bluetooth service
is restored. Existing WLAN configuration is never changed by the script.

`after.json` and `recovery.json` compare PCI driver/enable state, HCI devices,
rfkill, tracked modules, internal NIC management/disconnection, connected network
devices, temporary node and service state. Recovery passes only when these match
`before.json`. The required final state here is: Bluetooth PCI function unbound
with enable count 0; no trial HCI/helper/module/node; `wlo1` disconnected and
managed under `rt2800pci`; USB network connection preserved. Archive all failed
trial evidence rather than overwriting it.

If cleanup fails, keep other streams stopped. Inspect the recorded process PIDs,
`/sys/module/rtbth`, `/sys/bus/pci/devices/0000:02:00.1/driver`, `after.json` and
kernel log locally. Resolve a surviving helper before ordinary `rmmod rtbth`;
never use `rmmod -f`. The driver's shared global state and teardown paths were
not runtime-validated. If an unload, HCI close or kernel task is stuck, stop
retrying. A controlled local reboot may be the remaining recovery path and
requires the coordinator's decision; the script does not reboot automatically.
If the internal Wi-Fi driver was disturbed, use the repository's coordinator
stock-driver recovery workflow and verify its disconnected/managed state. Do
not reset, unload or reconfigure the USB Wi-Fi driver providing connectivity.

## Separate next gate: controlled passive LE advertisements

Only after a recovered local-query trial exposes LE consistently should the
coordinator schedule a new, separately reviewed trial with the same lock and
recovery envelope. Require LMP feature octet 4 bit 6, command octet 25 bit 2, a
successful `0x2003` response, and legacy scan-command bits 26/2 and 26/3. Keep the
Bluetooth service stopped and BR/EDR inquiry/page scans disabled.

Use an owned advertiser with a documented address, known payload and changing
sequence number. Capture `btmon` before enabling the scan. With the controller
up, an explicit legacy passive scan is:

```bash
# Future coordinator extension inside the locked trial, before its EXIT cleanup.
# hci is selected by PCI parent; timeout status 124 is expected at the time limit.
timeout --signal=INT --kill-after=2 15 hcitool -i "$hci" lescan --passive --duplicates
```

[BlueZ's pinned implementation](https://github.com/bluez/bluez/blob/770ad5614e7e8074133e6f563495ce4822f63fe4/tools/hcitool.c#L2499)
sets scan type `0x00` for `--passive`; its default scan type is active. Confirm
in the saved HCI trace that LE Set Scan Parameters used type 0 and that LE Set
Scan Enable was followed by disable during cleanup. If the utility is killed
before disabling scanning, explicitly issue LE Set Scan Enable with bytes
`00 00`, then close the controller and perform normal cleanup. Do not substitute
`bluetoothctl scan on` for this controlled passive path.

Require correctly framed LE Advertising Report events containing the known
address and payload, sequence progression and beacon-on/beacon-off controls.
The HCI report omits the on-air CRC, so it is controller-reported decoding rather
than an independently validated raw RF CRC. Record that limit and the helper
hash; software-generated HCI capability replies alone do not satisfy this gate.
No passive scan or ordinary Bluetooth link was tested in this first pass.
