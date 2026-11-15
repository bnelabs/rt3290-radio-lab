# Native Bluetooth first pass — 2026-11-15

A transport can be built for the installed `6.8.0-149-generic` kernel after a
one-line compatibility patch. **No module or helper was loaded, no HCI command
was sent, and native Bluetooth or BLE operation remains unverified.**

## Read-only observation

[Preflight evidence](evidence/preflight-before.json) records:

- `0000:02:00.1`, `1814:3298`, class `0x0d1100`, subsystem `103c:18ec`;
  unbound, PCI enable count `0`, sysfs PCI revision `0x00`.
- No HCI controller, loaded Bluetooth core, installed `rtbth`, or `/dev/rtbth`.
- Internal `1814:3290` remains bound to `rt2800pci`; `wlo1` is disconnected and
  managed. The USB Wi-Fi connection is active. Neither interface was changed.
- BlueZ package `5.72-0ubuntu5.8`, installed headers `6.8.0-149.149`, Secure Boot
  disabled. Header release and symbol-table hashes are recorded.

The PCI revision byte is not the ASIC-version word read by `rtbt`; no such
register was read during this pass. Controller version, LE feature set, radio
sample clock and on-air performance are unknown, represented by `null`.

## Pinned driver and fork comparison

The prior loimu pin is still its remote `master` head on this inspection date.
The fork sample came from GitHub's public forks API ordered by recent activity;
it is a bounded comparison, not an exhaustive certification of all forks.
[Sources and per-file SHA-256 values](sources.json) preserve exact revisions.

| Source | Inspected revision | Difference from loimu | Unmodified build |
| --- | --- | --- | --- |
| [loimu](https://github.com/loimu/rtbth-dkms/tree/dea896a66a21c713d4a0b77a0ebc45a891234f21) | `dea896a66a21c713d4a0b77a0ebc45a891234f21` | Prior pin; driver reports 3.9.8 | Fails |
| [joquers](https://github.com/joquers/rtbth-dkms/tree/8205c174eb3c29d5cff185431430e6f1ebd558a8) | `8205c174eb3c29d5cff185431430e6f1ebd558a8` | README, DKMS config, systemd unit, tmpfiles config | Fails |
| [florescu-theodor-n4h](https://github.com/florescu-theodor-n4h/rtbth-dkms/tree/ccdb20ef878d5514d300308252c447ae119715f9) | `ccdb20ef878d5514d300308252c447ae119715f9` | Installer, Makefile, Debian DKMS config, **helper binary** | Fails |
| [umbertozappi](https://github.com/umbertozappi/rtbth-dkms/tree/dea896a66a21c713d4a0b77a0ebc45a891234f21) | `dea896a66a21c713d4a0b77a0ebc45a891234f21` | Same commit despite newer repository activity | Fails |

Every tracked `.c` and `.h` is byte-identical across these four pins. Repository
activity and service packaging do not resolve the target-header mismatch.
The upstream README states that the driver has no official MediaTek support and
that support was discontinued; these forks do not change that evidence.

## Offline build result

All four unmodified sources fail at `rtbth_core_bluez.c:320` with missing
`struct hci_dev.dev_type` and `HCI_PRIMARY`. The guard assumes removal only from
Linux 6.10, while the installed Ubuntu 6.8 headers already lack both. These are
observed compiler/header facts, not an inference from the numeric kernel version.

[compat-6.8.0-149.patch](compat-6.8.0-149.patch) removes that assignment for this
specific target. The modern HCI API no longer needs this assignment; no hardware logic or
capabilities are added. The patched loimu tree links a module
and completes MODPOST against the installed headers. It has:

- version `3.9.8`, alias `pci:v00001814d00003298sv*sd*bc*sc*i*`;
- dependency `bluetooth`, vermagic `6.8.0-149-generic SMP preempt mod_unload modversions`;
- no signature, installation, DKMS registration, module load or runtime test.

[Initial build metadata](evidence/build-initial.json), the four `*-build.log`
files, [patched build](evidence/build-compat.json), and
[clean reproduction](evidence/build-reproduced.json) record commands, return
codes, logs and binary hashes. Rebuilding at another path can change debug
information and the module hash. The clean reproduction's module SHA-256 is
`89b81bd95398dd03eeb23334af675c21ca7a31b1289329da269d12a8556eecb2`.
Numerous vendor-code warnings remain, including missing prototypes, pointer/type
casts and ignored FIFO return values. A successful build establishes compilation,
not runtime correctness. One build-tool development attempt skipped patching
because Git inherited the enclosing repository; its failure is preserved in
`evidence/build-script-first-attempt.*`. The final builder initializes an isolated
Git repository before applying the patch and its fresh build passed.

## Userspace helper and firmware

The [module packaging hook](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/tools/ralink-bt.conf)
creates character device major 192/minor 0 and starts `/usr/bin/rtbt` after module
load. Bypassing the hook with `insmod` therefore requires an explicit temporary
node and helper process. The driver name in PCI sysfs is `rtbt`, while the module
name is `rtbth` and `/proc/devices` names the character driver `rtbth_us_char`.

`rtbt` is a supplied, non-stripped x86-64 ELF executable of 1,205,586 bytes. Static
ELF inspection finds interpreter `/lib64/ld-linux-x86-64.so.2` and `libc.so.6` as
its sole `DT_NEEDED` library. The code contains controller/link-layer work as well
as a firmware loader; it is more than a firmware-copying launcher. Its source is
not supplied in these trees. The helper was never executed, including by `ldd`.
[Static audit evidence](evidence/source-audit.json) contains hashes, ELF metadata
and selected symbol disassembly.

The standalone `tools/rt3298_new.bin` is 40,955 bytes, SHA-256
`a1fab24d6f7563e5752c4db14e3d1d5e4e595a914d74ae4df2bd6c5b270fe8fb`.
The [upgrader](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/tools/upgrade-firmware.sh)
replaces bytes at helper file offset `0xf4320`. The ELF `FirmwareImage` symbol at
virtual address `0x6f4320` has size **40,958**, and `BthLoadFirmware` uses length
`0x9ffe` (40,958). The documentation's 40,955-byte replacement span and loader
length must not be conflated. No image was changed or installed in this pass.

| Helper pin | Full helper SHA-256 | Embedded version string |
| --- | --- | --- |
| loimu, joquers, umbertozappi | `3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b` | 3298LE, Feb 02 2012, 14:54:49 |
| florescu-theodor-n4h | `ffb56e6f3950ec0368e4d4bf492cf7f6964c12fe9054d4671b49530c7be7a706` | 3298LE, Apr 16 2014, 21:48:11 |

The latter helper's first 40,955 firmware bytes exactly equal `rt3298_new.bin`.
The other three contain the older image. Both variants retain the final three
bytes of the 40,958-byte symbol. This is a substantive firmware difference hidden
among installer changes. The proposed coordinator trial deliberately uses the
original loimu helper, keeping firmware selection explicit. The repository's
4 KiB Wi-Fi firmware is unrelated to this helper's Bluetooth firmware dependency.
No third-party source tree, executable, firmware image or `.ko` is committed.

## Actual HCI transport and query path

Pinned driver sources establish this path:

1. [PCI probe](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_pci.c#L99)
   enables the `1814:3298` function, maps its BAR, sets bus mastering and prepares
   DMA and the userspace character interface. It allocates HCI state but leaves
   `rtbt_hps_iface_attach` under `#if 0` in the probe.
2. [Opening `/dev/rtbth`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_us.c#L687)
   requires `CAP_SYS_ADMIN`, enforces one opener, and registers HCI through
   `rtbt_hps_iface_attach` / `hci_register_dev`. Closing detaches it. A module
   appearing in `lsmod` alone is therefore insufficient.
3. [HCI send](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_bluez.c#L60)
   routes command packets to `hps_ops->hci_cmd`, which is
   `rtbth_bz_hci_send`. It enqueues `cc cc`, a four-byte length, and command bytes,
   then raises `BZ_HCI_EVENT` for the helper. `RTBTH_IOCBZREAD` drains the FIFO.
4. The helper handles the HCI command. `RTBTH_IOCBZWRITE` returns its event to
   `_rtbt_hci_dev_receive` / `rtbt_hci_dev_receive` / `hci_recv_frame`. The driver
   also forwards device events to userspace. This is a PCI/private-character
   transport, not an ordinary `btusb` or UART attachment.

The installed header defines the following legacy opcodes. These match
[BlueZ 5.72](https://github.com/bluez/bluez/blob/770ad5614e7e8074133e6f563495ce4822f63fe4/monitor/packet.c#L9453)
and [Bluetooth Core 6.0, Vol 4 Part E, sections 7.4.1–7.4.3 and 7.8.3](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host-controller-interface/host-controller-interface-functional-specification.html).
No command parameters are needed; successful replies arrive in Command Complete
events with status byte zero.

| Query | Opcode (OGF/OCF) | Successful return parameters | Supported_Commands index |
| --- | --- | --- | --- |
| Read Local Version Information | `0x1001` (`04/0001`) | status + 8 bytes: HCI version/revision, LMP version, manufacturer, subversion | octet 14 bit 3 |
| Read Local Supported Commands | `0x1002` (`04/0002`) | status + 64 bytes | no assigned bit; octet 14 bit 4 is reserved |
| Read Local Supported Features | `0x1003` (`04/0003`) | status + 8 bytes; octet 4 bit 6 indicates LE controller support | octet 14 bit 5 |
| LE Read Local Supported Features | `0x2003` (`08/0003`) | status + 8 bytes LE features | octet 25 bit 2 |

Octet and bit indices above are zero-based, and fields use HCI little-endian
encoding. Legacy LE scan parameters and enable are command-bitmap octet 26 bits 2
and 3. HCI version alone cannot establish support for every optional feature.
The `0x1002` bitmap entry was corrected during the coordinator's live follow-up
against Core 6.0 Vol 4 Part E section 6.27. A successful response is separate
evidence; its reserved bitmap position must not be interpreted as unsupported.

[Upstream Linux v6.8 initialization](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/net/bluetooth/hci_sync.c#L3243)
reads local version/features and supported commands, then runs LE initialization
only when the LMP LE capability bit is set. Its
[event handlers](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/net/bluetooth/hci_event.c#L1275)
store successful feature responses. This upstream tag is a reference for the
query flow; it is not the exact Ubuntu backported kernel source.

The pinned helper adds a crucial limit. Its named HCI handlers call
`BTCFG_ReadLocalVersionInformation`, `BTCFG_ReadLocalSupportedCommands`,
`BTCFG_ReadLocalSupportedFeatures` and `LECFG_ReadLocalSupportedFeatures`. Static
disassembly shows those functions filling responses from helper state.
`BTCFG_Initialise` selects Core 2.1 or Core 4.0 command/feature tables according to
a flag at adapter offset `0x2ec6d`; `LECFG_Initialise` sets LE feature byte 0 to 1
on its enabled path. `BthInitializeAsic` clears that flag in branches comparing
an ASIC-version word with high half `0x3290` and low half at most `0x10`, and sets
it in the other branch. This is static control-flow evidence. Mapping that word
to the current device and taking the enabled path were **not observed**. The
PCI configuration revision `0x00` cannot be substituted for that ASIC word.
The later coordinator follow-up found that `BT_Initialise` subsequently clears
the flag unconditionally, overriding this earlier branch; see [LIVE_QUERY.md](LIVE_QUERY.md).

Consequently, live queries would establish what the running helper/controller
combination exposes. They are not independent proof that the radio receives BLE.
A successful known-beacon advertising test remains necessary. Native HCI exposes
packet reports rather than calibrated raw I/Q or general spectrum access.

## Reproduction and checks

All commands below run from the repository root and stay in this track's paths.
No system packages or drivers are installed. Existing cached source permits the
build and static audit without networking; `--fetch` is an explicit download step.

```bash
python3 tracks/bluetooth-native/preflight.py --output tracks/bluetooth-native/.cache/preflight.json
python3 tracks/bluetooth-native/build_offline.py --fetch --compat
python3 tracks/bluetooth-native/audit_sources.py --output tracks/bluetooth-native/.cache/source-audit.json
python3 -m unittest discover -s tracks/bluetooth-native/tests -v
python3 tracks/bluetooth-native/query_controller.py
bash -n tracks/bluetooth-native/coordinator_trial.sh
bash tracks/bluetooth-native/coordinator_trial.sh
python3 tools/verify_evidence.py
```

The audit requires all four cached driver repositories at the pinned revisions;
fetch each with `build_offline.py --source <id> --fetch` first if absent. Unpatched
builds are expected to fail on these target headers. The builder creates a fresh
ignored build directory on each invocation; it never runs a third-party install
script. The query utility's default is a plan; `--execute` is reserved for the
coordinator under the shared hardware lock.

Twelve focused tests cover exact event framing and lengths, byte ordering, command
bitmap mapping, failed/absent/contradictory LE evidence, conflicting responses,
read-only sysfs inventory, and matching the requested opcode despite unrelated
HCI events. All inputs are synthetic. No recorded RF corpus was used and there
is no new live reception evidence. [Verification results](evidence/verification.json)
record the checks and before/after state comparison.

## Next gate

[COORDINATOR.md](COORDINATOR.md) and the plan-only-by-default
[trial script](coordinator_trial.sh) specify a single temporary-load/local-query
trial, bounded cleanup, artifact hashes, state verification and manual recovery
limits. A later separate controlled passive-advertising trial is described there.
Neither procedure was executed in the first pass. Leave the shared evidence manifest unchanged
until the coordinator reviews and integrates these results.

## Coordinator live follow-up

The subsequent [local-query trial](LIVE_QUERY.md) temporarily registered `hci0`
and obtained three successful local-information replies. The original helper
exposed the Bluetooth 2.1 profile and rejected the LE feature read. Recovery
checks matched the original state. This is a local HCI result, not an on-air
connection or a verdict on the silicon's LE capability. The first-pass records
above remain historical offline evidence at commit `d0978b0`.
