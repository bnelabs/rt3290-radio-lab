# LE transmit state after the nine-byte helper import

**The additional-zero-state hypothesis is too broad.** The original helper does
initialize RF selection, EEPROM access selection, calibration and LE power
indices on the event-3 path. Bypassing `BthInitializeAsic` does **not** bypass
`RF_Initialise_3290`. No additional field import or RF-register fix is justified
by this audit.

Two narrower discrepancies remain: the helper hardcodes EEPROM **format version
1** instead of using the kernel's stored version, and its private hardware-timer
flag is not among the nine imported bytes. The coordinator subsequently observed
helper format 1 and timer flag 0, as detailed below; neither is established as
the cause of an unobserved advertisement. A correctly
constructed payload, MCU start callback status zero and host active state do not
measure transmit power or demonstrate reception. The reported phone response
had uncertain overlap with the transmit window, so it is not a controlled RF
negative result.

The original dependency audit ran only offline source/disassembly checks and
synthetic models. It performed no helper execution, process inspection, HCI/device access, hardware
inventory, transmission, calibration write or firmware change.

## Pinned evidence and scope

The unchanged helper is `loimu/rtbth-dkms` revision
[`dea896a66a21c713d4a0b77a0ebc45a891234f21`](https://github.com/loimu/rtbth-dkms/tree/dea896a66a21c713d4a0b77a0ebc45a891234f21),
`tools/rtbt` SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`.
The source and binary are identical to the pristine cached inputs used by the
prior native audit. `native_tx_references.json` pins the supplied bridge commit
`fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a` and hashes existing published context
records. These records are context from the coordinator, not new measurements.
Private broadcast/console recordings were not opened.

`native_tx_audit.py` checks all 32 pinned input hashes, 21 function-byte hashes
with exact instruction sites, two initial ELF power tables and seven kernel
source anchors. `results/native-tx-audit.json` contains those checks and the
synthetic branch examples. Earlier result artifacts remain unchanged.

## Coordinator observation: bridge-tx-config-001

The coordinator ran the plan-default observer's explicit execute mode during its
existing locked native bridge-utility trial. This stream subsequently read only
the two exported files and copied them byte-for-byte into
[results/bridge-tx-config-001/](results/bridge-tx-config-001/).
[The additive aggregate](results/native-tx-observation.json) pins both file
hashes, observer commit `98b6bf737149237d8268da92638a00cdfcc5b830`, its matching
source hash, the original helper hash, and the unchanged static audit/model.
Both copies match the coordinator's public archive in
[`b3f2078222c75d3d88aba18ebe8d5bd57bdc1098`](https://github.com/bnelabs/rt3290-radio-lab/tree/b3f2078222c75d3d88aba18ebe8d5bd57bdc1098/tracks/bluetooth-native/evidence/bridge-tx-config-001).

| Field | Source prediction / original file | Observed process configuration |
| --- | --- | --- |
| RF version +0x28 | Initialized to 0xa0 | 0xa0 |
| Helper EEPROM format +0x29 | Hardcoded 1 | 1; physical EEPROM version remains unknown |
| EFUSE selection +0x2a | Derived from selector read | true; selector field only, no calibration-word/read-status observation |
| Scan/test, ADV, initiator indices +0x2eb40..42 | Initialized to 3/3/3 | 3/3/3 |
| Hardware-timer flag +0x2ec6e | Zero on the inspected event-3 path | 0; consistent with the implemented software fallback |
| Selected power table | Class depends on calibration; original class-1 bytes 04 0c 1c 2c 3c | Class 1, **02 0d 1e 2f 3f** |
| Index-3 table lookup | Original default code 0x2c | **0x2f (47)** for all three indices |

All five observed table bytes differ from the original ELF defaults and are
nonzero. This rules out an untouched default table or an all-zero table for
this snapshot. The values are consistent with the audited nonzero-format
class-1 override path; the observer did not read the underlying calibration
words or their return status. It does not establish the physical EEPROM format
or prove that the board's calibration was interpreted correctly.

The observer verified the pinned executable, process identity, bridge adapter,
memory mappings and inherited exclusive FD 9 lock, and required two matching
snapshots. The wrapper obtained the helper's already-held FD through
`pidfd_getfd`; it opened no new lock file. These checks bound the configuration
observation but do not pause the helper or make an atomic controller snapshot.

The observed software selection resolves one previous unknown: the helper's
post-initialization table and index imply code **0x2f** at the pinned lookup.
The observer did **not** read the live physical-link image, MCU power byte,
timer latency, clock progression, antenna/PA state or RF output. **47 is a raw
radio code, not 47 dBm.** No new state import, calibration replacement or gain
increase follows from this result.

The observer performed no writes or HCI/register/EEPROM/radio operations; the
surrounding coordinator trial did perform native HCI/RF commands. The
coordinator reported trial exit status 0, all eight recovery checks passed and
the shared lock released. Those cleanup facts come from the coordinator's
completion message, rather than either copied configuration artifact. On-air
transmission remains unverified by these two artifacts.

## The path that actually executes

The main function allocates and zeroes **0x2ecc0** helper-adapter bytes at
0x4b04dc. Event 3 in `RtbtCoreThread` calls `BT_Initialise` directly at
**0x4afd3d**. The alternative `BthInitializeAdapter` path would first call
`BthInitializeAsic` at 0x4ad311, but the event-3 path does not call that wrapper.

Crucially, `BT_Initialise` performs the following operations itself:

| Helper field/action | Writer / exact site | Later reader / consequence |
| --- | --- | --- |
| +0x28 RFVersion = 0xa0 | 0x4a3893 | `RADIO_Initialise` 0x401066 selects RT3290 function table |
| +0x29 EEPROMVersion = 1 | 0x4a388b | `RF_Initialise_3290` 0x402c3b and later power branches choose format interpretation |
| +0x2a bUseEfuse | EFUSE_CTRL read then bit extraction/store at 0x4a3850 | `Bth_EEPROM_READ16` 0x4a945e selects EFUSE versus serial EEPROM |
| +0x20 MACVersion = 0x32900003 | 0x4a38a6 | Reviewed bridge replaces it with measured 0x32900015 before capability selection |
| +0x2ec00 cached BT control = 0xfe010307, upper word zero | 0x4a38b2 | Register-access paths test BT_EN bit 0; this is a software default, not a live register measurement |
| +0x2ec6d LE flag = 0 | 0x4a38f6 | Reviewed bridge changes it to 1 before LE configuration and RF initialization |
| Call LE configuration | 0x4a392e | Initializes scan/advertising/initiator power indices |
| Call RADIO_Initialise | **0x4a39b4** | Dispatches through RT3290 radio table to **RF_Initialise_3290 at 0x402810** |

The ELF `RADIO_FUNC_RT3290` table at 0x4b3320 contains 0x402810 as its first
function pointer. The call at 0x4010bf is therefore concrete, not an assumed
initialization step inferred from a name. RF initialization runs after the
bridge's pre-capability import point. Its initialization writes may still fail
or use unexpected calibration data; this static call path does not certify
hardware readback or RF operation.

The kernel
[`BthInitializePrerequire` source](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L1012)
reads EFUSE selection, ASIC revision, EEPROM version and RF version into its own
adapter. The helper's event-3 initialization does not import that complete
structure. It deliberately re-reads the selector and supplies fixed RF/version
defaults. Kernel and helper pointers/layouts must not be treated as one object.

## Power-code flow: actual dependencies, not zero-filled guesses

`LECFG_Initialise` initializes three separate bytes:

- +0x2eb40 = **3** at 0x4a46fc: the index used by scan and LE test link creation.
- +0x2eb41 = **3** at 0x4a4707: the advertising power index.
- +0x2eb42 = **3** at 0x4a4712: the initiator power index.

`RF_Initialise_3290` selects/assigns the global `gTxPwrTable` pointer at
0x702598 (stores at 0x402fcd/0x402fe0/0x402fed). The ELF defaults are:

| Table | Address | Original bytes | Default index 3 |
| --- | --- | --- | --- |
| class 1 | 0x6f4188 | 04 0c 1c 2c 3c | 0x2c |
| class 2 | 0x6f418d | 04 0c 1c 2c | 0x2c |

These are original file bytes, not the live tables after calibration overrides,
and **0x2c is a radio code, not 44 dBm**.

`_PLINK_NewLEAdv` reads the advertising index at **0x4353a7**, stores it in
physical-link object +4, dereferences `gTxPwrTable[index]` at
**0x43548c–0x4354a1**, and stores that byte in MCU link image **+0x24** at
**0x4354a8**. `_PLINK_NewLETest` follows the same table path but takes its index
from +0x2eb40 at **0x4356e5**, storing image +0x24 at **0x4357e4**. DTM TX is
therefore not an independent calibration/power path.

[`MCU_LE_PHY_LINK_STRUC`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/include/rt3298_iomap.h#L1671)
labels byte +0x24 `TxPwr`, with bits 0–5 significant. The link image is written by
`_PLINK_WriteMcuLink` to `0xe400 + 64 * physical_index`; its image start is
physical-link object +0x20. Thus the helper's power byte is **physical-link
object +0x44**, and the MCU destination byte is
`0xe400 + 64 * physical_index + 0x24`.

The observed **logical** advertiser link index 24 does not establish physical
index 24. Advertising selects a physical pool entry 12–14 in this helper; follow
logical-link +0x68 → logical transport +0x10 → physical link, then read physical
link +2 for the serialized physical index. For physical index 12, the power-byte
destination is **0xe724**. Keep both indices in future evidence rather than
assuming their table bases or strides are interchangeable.

The normal successful link-construction path dereferences `gTxPwrTable` without a
null fallback. Given the reported completed link setup, a null table pointer is
inconsistent with that path unless the actual execution differed from the pinned
binary/observations. A readable pointer does not establish that its calibrated
bytes are correct, nonzero or suitable for the board.

`LLCFG_ReadAdvertisingChannelTxPower`, HCI opcode 0x2007, copies the software
byte at +0x2eb41 directly into its reply (0x4a58e8). In this binary that reply
cannot independently verify the calibrated radio code or physical output power.
The name/service payload bytes likewise contain no evidence of the MCU TxPwr
field's value.

## EEPROM and crystal calibration: what is initialized, what is unknown

The normal event-3 path does **not** leave all calibration fields zero:

- RF/BBP initialization tables are traversed and may receive EEPROM byte
  overrides before register programming.
- EEPROM word **0x3a** supplies a crystal/XO code; its low byte is ORed with
  0x80 and passed with an RF79 read to `RFMultiStepXoCode` at 0x402c32.
- In the nonzero-version branch, EEPROM word **0xcc** becomes the private
  calibration-reference word at **+0x7758**. Values outside
  `0x0aff < value <= 0x0e00` are replaced with **0x0cec** at 0x402d05.
- RF39/RF40 reads populate **+0x775c/+0x775d** before they are packed into the
  shared MCU word at **0xf020**, along with the modem compensation byte.
- With imported LE flag 1, RF initialization also writes LE latency control
  **0x954** (0x403320 onward). That gate is already covered by the existing
  import; it is not a newly identified missing flag.

The precise power-table interpretation depends on +0x29, which the helper
hardcodes to **1**. By contrast the kernel source reads EEPROM word 0x02 and
uses its low byte. The branches in `RF_Initialise_3290` differ materially:

| Version branch | Inputs and writes |
| --- | --- |
| version 0 | Word 0xd0 low-byte high nibble selects class, low nibble alters low bits of each selected table entry |
| version nonzero | Word 0xa4 upper-byte high nibble selects class; words 0xd0/0xd2/0x9c replace class-1 bytes in little-endian order; 0xffff words leave defaults |

A format mismatch is a **conditional discrepancy**, not evidence that this
board has version zero. The actual EEPROM version and calibration words were
not read in this offline pass and remain null in the audit result.

Synthetic, explicitly supplied words illustrate why a post-initialization table
snapshot matters:

- With all words 0xffff, version 1 leaves index 3 at 0x2c; version 0 clears its
  low bits and yields 0x28.
- With version 1 and words 0xa4/0xd0/0xd2/0x9c all zero, the code falls back to
  class 1 and produces five zero table bytes. Zero is not the code's sentinel for
  absent calibration; 0xffff is.
- Selecting class 2 in the nonzero-version branch leaves the class-2 table
  defaults even while the class-1 override bytes change.

These tests do not show zero or failed EEPROM reads on the laptop. They also do
not establish that code zero disables TX. There is no justified calibration-word
replacement or gain increase to make from the static examples.

## Timer, clock and antenna distinctions

One private helper field really is outside the nine-byte import:
**+0x2ec6e, bHwTimerSupported**. The fresh adapter is zeroed; the inspected direct
setter to one is `BthInitializeAsic` at **0x40b413**, which the event-3 path
bypasses. The kernel source sets its own flag and enables
`CmbCtrl.AuxOpt |= AUX_OPT_INTF_CLK_MASK`; that hardware operation and private
helper flag are separate state.

The zero helper flag selects an implemented fallback. `DM_Enlist_Timer` skips
`Tmr_Start_Timer`; `RtbtSetCoreIdleTime` branches to a software `KeSetTimer` at
0x4af5d6, and `LM_Task` still processes expired timers. Hardware-timer interrupts
are ignored on that branch. This is an actual initialization discrepancy worth
recording, but it does not mean the native oscillator is off or advertising is
blocked. Blindly importing the flag would change timer behavior without proving
that the hardware interrupt/timer path is correctly configured.

`LCCMD_LEAdvertiseRequest` does not read this flag to schedule the MCU start. It
reads `LLINK_ReadMasterPicoClock` at **0x4262e9**, then forms
`(clock + 4) & 0x0ffffffc`. `PNET_Initialise` initializes the master clock selector
to register **0x620**; this selector is not a missing zero-filled value on the
normal path. Clock progression and register-access success were not measured
here. Callback status zero alone does not establish continued on-air scheduling.

The shared-source register definitions identify RF_CTRL **0x728** TX/PA/TRSW
mode fields and BT_FUN_CTRL **0x3c0** clock/RF enables plus INV_TR_SW1. They do
not establish the correct board-specific override values. `LC_ANTENNA_MODE`
**0xf026** is named, but no definite host-side antenna-mode writer was identified
in the inspected initialization/advertising paths. Firmware ownership, PA gating,
antenna switching and their live values remain unresolved. No missing
helper-adapter antenna byte was found that can responsibly be imported as a TX
fix. Successful RX establishes useful receive operation, not the TX switch/PA
path or its radiated power.

## Concrete remaining evidence, without a proposed state patch

The bounded software-configuration observation above completes the first gate
for that run. The remaining useful records from a future coordinator-owned
session would contain:

1. At link serialization: the actual logical/physical indices, physical-link
   object +4, its 64-byte MCU image and image TxPwr byte +0x24. Compare that byte
   with the selected table at the recorded index. Correct advertising payload
   bytes do not substitute for this power-image comparison.
2. The already measured kernel EEPROM version, if available from existing
   evidence, compared with helper constant 1; calibration values/return status
   from that same initialization epoch rather than guessed replacements.
3. Existing startup readbacks/errors for the XO/reference path and shared
   compensation word, plus clock samples tied to the advertising interval.
   Separate process fields from hardware/MCU readbacks and from a calibrated RF
   observation.
4. A receiver observation whose timestamps demonstrably overlap the bounded
   advertising window, before concluding that TX is absent.

These are a prioritized evidence checklist, not authorization for this stream
to inspect a process, query devices, enable DTM TX or change any field/register.
No new hardware procedure or patch is supplied. The coordinator retains the
shared lock, hardware decisions and recovery ownership.

Reproduce the completed checks using the cache from `native_audit.py`:

```bash
python3 tracks/proprietary-gfsk/native_tx_audit.py
python3 -m unittest discover -s tracks/proprietary-gfsk/tests -v
```

The audit invokes only `nm` and `objdump`. Six new tests check literal EEPROM
word vectors, blank/zero distinctions, class-selection branches, reference clamp
boundaries, clock wrap and physical-versus-logical addressing. That audit brought
the suite to 21 tests; the observer adds seven checks, for 28 passing tests.
No assertion in these models claims a working TX, a failed TX or a fix.
