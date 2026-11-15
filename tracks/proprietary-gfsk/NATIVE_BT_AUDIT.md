# Native RT3298 path: a better demodulator candidate, not an ESB receiver yet

The coordinator's native Bluetooth result changes the RF evidence: that separate
function has now delivered native LE 1M advertising reports. It does **not** show
that arbitrary nRF24L01+ ESB packets can pass the controller. The pinned RTBT
source and helper expose a packet-level path before HCI filtering, and a useful
Direct Test Mode (DTM) experiment. They do not expose a verified arbitrary-bit or
I/Q receive interface, a selectable ESB CRC, or a known LE packet-parser bypass.

**Decision:** keep the Wi-Fi sample-calibration work, but prioritize a bounded
native **valid/bad-CRC DTM descriptor test** before attempting ESB through this
function. The normal HCI advertising path cannot serve as a general ESB decoder.
The remaining raw-descriptor route is conditional, not ruled out physically.

This follow-up performed only source reads, binary disassembly and offline
models/tests. No native helper, HCI command, module operation, device read,
transmission, register write or firmware change was executed.

## Inputs and provenance

The upstream revision is
[`loimu/rtbth-dkms@dea896a66a21c713d4a0b77a0ebc45a891234f21`](https://github.com/loimu/rtbth-dkms/tree/dea896a66a21c713d4a0b77a0ebc45a891234f21).
All 32 input file hashes were matched to pristine blobs from the existing local
Git object database. The live thread's working files were not edited or trusted
as an unpinned binary source. `tools/rtbt` is an unstripped x86-64 ELF with SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`.
The referenced firmware file hash is
`a1fab24d6f7563e5752c4db14e3d1d5e4e595a914d74ae4df2bd6c5b270fe8fb`;
its MCU implementation was not reverse engineered in this pass.

`native_references.json` records those inputs and normative sources. It also
identifies the coordinator's `tracks/bluetooth-native/PASSIVE_BLE.md` by its
observed commit and file hash. The ten advertising reports are an existing
coordinator result; this track did not reproduce them or inspect private raw
broadcasts. The supplied BTHome transmission investigation is not used as proof
of ESB reception.

## What reaches the host before HCI?

The manufacturer's source
[`LE_RXBI_STRUC`, lines 1165–1192](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/include/rt3298_iomap.h#L1165)
defines four 32-bit little-endian words:

| Word / bits | Field | What it establishes |
| --- | --- | --- |
| W0[11:0], [15:12] | Len, Type | Reported packet length/type; Len comment includes PDU, CRC and optional MIC |
| W0[16], [24], [25] | AdvTag, CRC, ADV | CRC=1 is a BLE error indication; ADV distinguishes advertising/data |
| W0[30:29], [31] | ChSel, QSel | Selection fields; no evidence these are sample lanes |
| W1[6:0], [12:8] | ChNo, LlIdx | Reported channel and logical-link index |
| W1[26:16], W2[27:0] | IntrSltCnt, BtClk | Controller timing counters; not an ADC clock |
| W3[7:0], [9:8], [15:12], [31:16] | Rssi, Lna, BBAck, PDUHeader | Raw level/gain/status and the parsed 16-bit BLE header |

[`BthRxPacket`, line 1342](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_pci.c#L1342)
passes the 16-byte descriptor and following `Len` bytes to `rtbth_rx_packet`.
The source `BthPacketFilter` checks available/DDONE state, not CRC.
[`rtbth_rx_packet`, line 1624](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L1624)
enqueues descriptor + length + bytes, and the `tr_rx` ioctl copies them to the
helper. None of these source checks proves that the modem/MCU delivers a
CRC-failed or non-BLE packet to DMA in the first place.

The binary's `RtBtRxNotifyHandler` calls `RtbtReceivePacket` at **0x4af94c** after
ioctl **0xc0046b0b**. Immediately before that call, the x86-64 argument registers
are RDX=descriptor pointer, RCX=payload pointer, R8=reported length; RSI is the
reported read index. This is the first concrete observation point for a later
coordinator session. Read at most 16 descriptor bytes and `min(R8, 64)` payload
bytes after validating pointers against that session's buffers. The ordinary
ioctl path already consumes a DMA/FIFO entry; opening another competing reader
would interfere with the helper.

`RtbtReceivePacket` at 0x4ab95a looks up the descriptor's logical-link index and
invokes its receive callback. The normal scan callback `LLscan_ReceiveCB` at
0x446a67 explicitly reads descriptor byte 3, masks bit 0 and returns early when
set (**0x446b2f–0x446b49**). This is RXBI CRC bit 24. It next requires advertising
classification and recognized PDU types/lengths. Disabling a HCI duplicate filter
or address allowlist cannot remove these earlier framing gates. Capturing HCI
advertising events consequently cannot reveal arbitrary rejected ESB bytes.

## Programmable fields and the limit of their meaning

The source
[`MCU_LE_PHY_LINK_STRUC`, line 1645](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/include/rt3298_iomap.h#L1645)
has a 32-bit AccessAddress at byte +8 and three CrcInit bytes at +12, followed by
hop, encryption and scheduling information. `_PLINK_WriteMcuLink` at 0x435ca7
writes the 64-byte image to `0xe400 + 64 * physical_link_index`; this follows
from `(index + 0x390) << 6` in the actual helper.

| Static evidence | Exact site / definition | Consequence |
| --- | --- | --- |
| Normal scan initialization | `_PLINK_NewLEScan` 0x4352a7, +0x8 = 0x8e89bed6; +0xc..e = 55 55 55 | Known BLE advertising synchronization and CRC seed |
| DTM initialization | `_PLINK_NewLETest` 0x435752, +0x8 = 0x71764129; +0xc..e = 55 55 55 | Known test synchronization and CRC seed, not a 24/32/40-bit selectable ESB address |
| DTM command path | `LL_ReceiverTest` 0x4478f9 calls `LCCMD_LESetTestModeRequest`; command ID 0x3a at 0x427edd | Distinct MCU path with two argument bytes; no CRC polynomial/width option identified there |
| Classic test table | CSR 0x7c4/0x7cc, whitening bit 6; fixed mode bit 5; owner bit 7 | Real definitions and writes, but LE applicability is unproved |
| Classic table writer | `BBTEST_PrepareToChangeTestMode` shifts the whitening argument by 6 at 0x437a72, writes table at 0x437b01 | Shows a genuine classic test control, not just a suggestive symbol |
| Distinct classic command | `LCCMD_SetTestModeRequest` calls that table writer and enqueues ID 0x0f | Its inspected callers are classic LMP test handling/exit; the LE test path does not call it |
| Test result | `LLTest_LCCmdTestEndCB` reads 0xf024, then reports a 16-bit packet count | A count is not a raw packet or a known-content decode |
| Modem indirect access | MDM_CTRL 0x6a0, MDM_RDATA 0x6a4 | Address/data access exists; numbered BBP/RF registers provide no documented raw sampler, bandwidth or deviation control |

The RF initialization path is also concrete: `RF_Initialise_3290` calls
`BthWriteRFRegister` at 0x402b2a and `RtbtWriteModemRegister` at 0x402bbf using
18 RF and 14 BBP three-byte table entries. The audit preserves their original
bytes as numeric data, with hashes, before the helper applies EEPROM overrides.
For example BBP defaults include register 21=0x04 and 22=0x92; those numbers
are not documented bandwidth or deviation settings. The open source labels
modem register 0x10=0x37 as a normal packet-detection threshold. It provides no
calibration linking that threshold or the opaque initialization values to
nRF24 sensitivity, filter width, Gaussian BT or frequency deviation. Changing
them would be a new hardware experiment, not a source-backed compatibility fix.

The header's `ECO_CTL_CSR` 0x820 fields EDRLen0CRCEn and HECErrBIEn are not a
documented LE CRC-disable or ESB polynomial selector. Likewise LE logical
transport PreCRC/NowCRC fields have no documented bypass semantics. The LE
**white list** at 0x924 is an address filter, not data whitening.

The [Bluetooth DTM specification, §4.1.1–4.1.4](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/low-energy-controller/direct-test-mode.html)
defines an unwhitened packet, sync bits `10010100100000100110111010001110` in
transmission order, and CRC seed 0x555555. The binary's test access address agrees
with those bits. That makes DTM useful for isolating whitening in a later test;
it does not establish that the firmware implements it correctly, delivers
CRC-bad frames, or accepts ESB header and CRC formats. No firmware changes or
guessed register writes are needed for the proposed first gate.

## Exact comparison with the ESB target

The [Nordic specification, §5.2 and §7.3](https://devzone.nordicsemi.com/cfs-file/__key/communityserver-discussions-components-files/4/nRF24L01P_5F00_PS_5F00_v1.0.pdf)
lists typical 1 Mbit/s frequency deviation ±160 kHz. At that rate
`h = 2*deviation/bitrate = 0.32`. The
[BLE physical specification, §2–§3.1](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/low-energy-controller/physical-layer-specification.html)
uses 1 Msym/s GFSK, BT=0.5 and modulation index 0.45–0.55. Thus the bit rate and
modulation family overlap, but standard LE performance is not a guarantee at the
nRF24 deviation. Neither a measured native filter bandwidth nor a verified
modulation/deviation adjustment was found in the inspected RT3290 path.
This is a sensitivity question for a calibrated source, not proof of impossibility.

The standard LE center grid is 2402, 2404, …, 2480 MHz. The binary validates HCI
DTM RF index 0..39 and maps 0→logical 37, 12→38, 39→39, with the intervening data
indices rearranged. These indices must not be confused with nRF channel numbers:
DTM index 12 is 2426 MHz / nRF RF_CH 26 / BLE logical channel 38. The earlier
Wi-Fi-side proposal at **2437 MHz / nRF RF_CH 37 has no exact standard LE center**.
A seven-bit ChNo or classic fixed-channel field is not evidence that LE HCI can
select arbitrary 1 MHz steps.

[BLE packet processing](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/low-energy-controller/link-layer-specification.html)
uses a 32-bit access address, a byte-sized PDU header/length interpretation,
24-bit CRC over the PDU, and ordinary channel-dependent de-whitening before CRC.
ESB/DPL instead has 3/4/5 address bytes, a **nine-bit** PCF and CRC8/CRC16 over
address + PCF + payload. Supplying a CRC seed cannot change polynomial, width,
coverage or bit alignment. Programming a different access address alone is
insufficient.

`native_model.py` quantifies a deliberately favorable synthetic counterexample:

- nRF on-air address **94 82 6e 8e** exactly matches DTM sync 0x71764129 after
  accounting for BLE's LSB-first octets versus ESB's MSB-first representation.
  The numeric hex bytes 71 76 41 29 would not match. Normal advertising sync
  similarly corresponds to nRF air address 6b 7d 91 71.
- Even with a four-byte matching address and whitening assumed off, ESB payload
  `0011aa55`, PID 0, NO_ACK 1 projects to BLE header bytes **08 01**: type 8 and
  length 1 in the legacy scanner interpretation. This is not an accepted
  advertising header. DTM also retains its own header/type and CRC rules.
- After that four-byte sync, ESB PCF + payload + CRC16 always contains
  `9 + 8*L + 16 ≡ 1 (mod 8)` bits. BLE header + payload + CRC24 is byte aligned.
  Recovering complete ESB tails from a byte-delimited BLE packet path is an
  additional unresolved gate; reconstructing an unobserved final CRC bit would
  not be a full measured CRC check.

These are bit-algebra models, not simulations of RT3298 acquisition, demodulator
thresholds or DMA behavior. The independent DTM sync and Core channel-37
whitening sequence pass tests. The parser decodes only synthetic descriptor
words; it does not fabricate native ESB observations or convert raw RSSI to dBm.

## Bounded next experiment and stop conditions

This is a proposal for the coordinator, **not executed and not currently exposed
by this track as a hardware command tool**. The native track's existing fixed
allowlists/recovery procedures must be explicitly extended and reviewed before
adding DTM commands. Do not attach to or change another stream's active helper.

1. Use one fresh coordinator-owned native session with the already validated
   measured-state import. Hold the common hardware lock through setup, capture,
   test end, source stop and final recovery. Keep the USB Internet connection
   intact and restore the recorded disconnected internal Wi-Fi state. Do not
   change firmware, EEPROM, boot configuration or arbitrary modem registers.
2. First establish the read-only userspace observation point using an owned,
   known BLE advertisement. Capture at most **five** records at the pre-call
   site 0x4af94c, each limited to 16 RXBI bytes plus 64 payload bytes. Validate
   header extraction, reported length, payload transformations and whether CRC
   octets are preserved. Log binary hash, pointers/bounds, descriptor and bytes;
   passive debugger instrumentation itself needs the coordinator's review.
3. With a calibrated external programmable source (for example an owned Nordic
   raw-radio development board or an SDR), arm native **LE Receiver Test** HCI
   opcode 0x201d, RF index **12**. Require successful completion before starting
   the externally timed train. Use genuine unwhitened DTM 1M packets at 2426 MHz,
   sync 0x71764129, seed 0x555555, eight-byte known test payload and correct BLE
   CRC24. Transmit at most **32 packets, 1 ms apart**; limit reception to **2 s**.
   Never use native LE Transmitter Test (0x201e) in this receive proposal.
4. Always issue **LE Test End** (0x201f) after an attempted receiver-test start,
   then run native recovery and baseline checks before releasing the lock.
   Preserve the count and any pre-HCI RXBI records separately. Repeat only as
   separately reviewed sessions: one otherwise identical 32-packet train with a
   final CRC bit flipped, and one source-off control. No automatic retries.
5. The discriminating result is whether **CRC=1 descriptors with the exact known
   payload reach the pre-HCI observation point**. A valid count alone does not
   establish raw delivery. If valid DTM packets increment the count but no DMA
   records appear, the MCU may consume this test traffic internally; this path
   has not exposed a raw receiver. If bad-CRC records do appear, quantify byte
   order, header separation and tail completeness before proposing ESB.
6. Only after that gate should a later review consider a cooperating 1 Mbit/s
   ESB source on an exact overlapping center, beginning with the four-byte
   sync-compatible address above. Require demonstrably complete ESB bits,
   CRC16 and independent content. A normal nRF24 packet's trailing-bit issue,
   different deviation, header length/type behavior and any need for parser
   bypass remain unresolved; do not silently alter the source into a BLE packet
   and call it ESB. The existing five-byte-address ambient target is not covered
   by a successful special four-byte-address experiment.

Stop on unexpected HCI status, missing end completion, pointer/length mismatch,
helper fault or failed recovery. End the source first, then use the native
track's established helper/module teardown and state comparison; do not force
unload or rebind around an active capture. An HCI/count miss cannot distinguish
RF loss, address qualification, parser rejection and DMA suppression without the
positive-control stages above.

## Reproduce this audit offline

From the repository root, after obtaining an existing checkout containing the
pinned revision:

```bash
python3 tracks/proprietary-gfsk/native_audit.py --prepare-from /ABS/PATH/TO/loimu
python3 -m unittest discover -s tracks/proprietary-gfsk/tests -v
```

Preparation uses `git show` and verifies each input hash before storing an
ignored local copy. The auditor only invokes installed `nm` and `objdump`; it
never executes `rtbt`. Later runs need only `python3 .../native_audit.py`.
[results/native-audit.json](results/native-audit.json) records input hashes,
14 function-byte hashes and checked instruction sites, ten source definitions,
source lines, tool versions, all 40 frequency mappings and synthetic projections.
No full disassembly, third-party code tree or proprietary firmware is committed.
Earlier result JSON and the shared evidence manifest remain byte-identical.
