# Same-card Bluetooth as an ADC reference — offline phase 2

**A useful relative reference is plausible; simultaneous operation is not yet
validated, and the current wrappers cannot run this experiment safely by
nesting them.** A known LE 1M packet could constrain word/symbol ratio and relative
lane timing without buying a signal generator. It cannot supply an independent
absolute clock if the two functions derive their timing from the same reference.
Known-payload reception, RF coupling and coexistence still need demonstration.

This pass ran only Python analysis, synthetic controls and source inspection.
It did not execute the native Bluetooth helper, contact hardware, transmit,
load modules or change shared files. Earlier sampling results are unchanged.

## What is now supported by evidence

The coordinator's [native BLE report at b3a84f5](https://github.com/bnelabs/rt3290-radio-lab/blob/b3a84f5a63c80574913f3fb9b4aa65efcad77c56/tracks/bluetooth-native/PASSIVE_BLE.md)
records ten opportunistic advertising reports after temporary measured-state
import, with recovery verified. It is not a controlled-transmitter or simultaneous
ADC result. Decoding its saved Local Supported Commands reply gives:

| Command | Opcode | Supported-command bit | Saved bit |
| --- | --- | ---: | --- |
| Set Random Address | 0x2005 | 204 | true |
| Set Advertising Parameters | 0x2006 | 205 | true |
| Set Advertising Data | 0x2008 | 207 | true |
| Set Advertising Enable | 0x200a | 209 | true |
| LE Transmitter Test v1 | 0x201e | 229 | true |
| LE Test End | 0x201f | 230 | true |

The indices are cross-checked against pinned
[BlueZ source](https://kernel.googlesource.com/pub/scm/bluetooth/bluez.git/+/a93047cd044fb17d687f43bef95289ec834876b2/monitor/packet.c).
These are advertised capabilities, not observed successful transmit commands.
No existing query tool's command allowlist is expanded by this change.
[bt-reference-sources.json](bt-reference-sources.json) pins this input, source
revisions, hashes and the reviewed line locations.

Offline `nm`/`objdump` inspection of the original helper (SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`)
finds actual DTM handlers, not only capability-table bits. At `0x40fdc4`,
`HCI_LE_Transmitter_Test_Command` bounds RF channel ≤39, length ≤37 and payload
type ≤7, then dispatches `LL_TransmitterTest`. That path builds test metadata and
submits `LCCMD_LESetTestModeRequest`; the PDU builder writes metadata at MCU
address `0xde80`, rather than constructing a host PRBS waveform. The actual
firmware payload therefore still needs comparison with the specification.

At `0x447632`, `LLTest_LCCmdTxTestCB` writes zero HCI status when its link
argument is non-null; its incoming third byte argument is saved but unused.
`LL_TestEnd` at `0x447ac2` can generate immediate idle success and zero count
without submitting an MCU request. This makes a zero-status completion
especially weak evidence of RF transmission or shutdown. These are static
binary observations; the helper was never executed. Its image and disassembly
remain ignored, with hashes/symbol ranges recorded for reproduction.

## Audit of the actual capture lifecycle

The audited helper/supervisor bytes are unchanged from the prior sampling pass
and match the coordinator branch. Linux v6.8 is a pinned review source; it is not
asserted to be the exact Ubuntu-patched running source.

| Operation in the current path | Scope established by code | Remaining coexistence question |
| --- | --- | --- |
| Helper selects `0000:02:00.0`, vendor/device 1814:3290; uses that driver's BAR | Does not look up Bluetooth `.1` | Separate PCI functions do not establish separate analog/clock resources |
| `pci_clear_master(pdev)` before native suspend | Clears bus mastering on Wi-Fi `.0`; `.1` is not its argument | Do not reenable `.0` DMA after the host rings have been freed |
| `dev_close(monitor)` then `rt2x00lib_suspend` | Stops Wi-Fi, removes its IRQ handler/DMA resources, and requests Wi-Fi MCU sleep | Bluetooth transport survival through this exact transition has not been measured |
| Raw Wi-Fi mailbox wake and capture, Wi-Fi IRQ mask zero | Uses `.0` MMIO; no global `disable_irq()` or parent/slot reset in this helper | MCU/clock/coexistence side effects and RF arbitration remain unknown |
| `.0` device lock, RTNL and wiphy locks during takeover | Serializes Wi-Fi host state | Does not serialize the Bluetooth firmware or use a shared Wi-Fi/Bluetooth CSR mutex |
| Supervisor `finally` unbinds/binds `.0` | Stock Wi-Fi teardown/probe; no explicit `.1` unbind | Stock initialization changes WLAN clock/reset, antenna selection, oscillator and coexistence settings |
| Recovery checks in current sampling wrapper | Wi-Fi `.0`, USB route/IP, helper absence | Does not snapshot or restore Bluetooth HCI, helper process, `.1`, rfkill or service state |

Relevant source paths are the [helper](../../locked-capture/rt3290_capture.c),
[supervisor](../../locked-capture/supervise_capture.py), and pinned
[native suspend](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2x00dev.c#L1572),
[MMIO teardown](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2x00mmio.c#L182),
[Wi-Fi sleep](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800pci.c#L216),
[WLAN enable/reset](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L456)
and [RT3290 coexistence initialization](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L5885).

IRQ handling deserves precise language. Both drivers request `IRQF_SHARED`.
Wi-Fi uninitialization calls `free_irq(irq, rt2x00dev)`, removing its registered
handler, while Wi-Fi IRQ-off writes its device interrupt mask and drains its
tasklets. This is not a blanket disabling of a shared host IRQ line. The pinned
[Bluetooth wrapper](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_pci.c#L324)
returns `IRQ_HANDLED` unconditionally even when its callback did not claim work.
These facts warrant checking actual IRQ assignment and error counters during a
coordinated trial; this pass made no new inventory and does not assert that the
two functions actually share an IRQ on this laptop.

The Bluetooth sources also toggle BT_RESET and oscillator calibration in
`BthInitializePrerequire`, and use function-specific combo/oscillator registers.
The BT disable routine intentionally preserves BT_RF_EN, citing a Wi-Fi
channel-13 workaround. There is no evidence here that a stock Wi-Fi rebind
while the Bluetooth transmitter is active preserves either radio's state.
The [AzureWave RT3290 module example](https://fccid.io/m/9645db6f30621a5194630ebeb422326e77f2777d7ca00d9e66f4ba85fe0d4780.pdf#page=4)
also describes a Bluetooth/Wi-Fi receive antenna path. That is another module,
not an identification of this laptop's wiring. Leakage, saturation, antenna
switching or arbitration muting Wi-Fi RX are all unresolved. Do not disable
coexistence protections to force a positive result.

### Lock nesting and the required lifecycle change

The current Bluetooth `coordinator_trial.sh` opens a fresh FD 9 and flocks it.
The sampling one-shot requires the parent's inherited FD 9. Opening the same
lock file a second time yields a different open-file description; an exclusive
lock conflicts even for related processes. Nesting the scripts therefore fails
the lock acquisition. Dropping the lock would remove coordination, not solve
the lifecycle problem. Python subprocesses also close extra descriptors unless
FD 9 is deliberately passed.

The Wi-Fi supervisor immediately enters its rebind path in `finally`, before
an outer caller can disable a Bluetooth source. Neither existing script offers
a combined setup or source-off-before-rebind phase. A timeout around `dd` is
also not proof that the kernel open/capture routine has returned. These are
concrete blockers to running the proposed experiment with the existing wrappers.

A successor coordinator must own **one** lock descriptor from baseline through
all cleanup, validate its device/inode in child processes, and factor reviewed
setup/query/cleanup functions rather than run the independent outer scripts.
Its mandatory ordering is:

```text
lock + full baseline
  -> Bluetooth initialized, idle, measured-state import verified
  -> Wi-Fi monitor prepared; idle-Bluetooth/ADC coexistence gate passes
  -> known source enabled; exact command completion succeeds; stop deadline armed
  -> one ADC snapshot
  -> source STOP attempted in every success/error/signal path
  -> source STOP completion verified; Bluetooth fully quiesced/closed
  -> capture operation returned; capture helper unloaded
  -> Wi-Fi .0 unbind/bind and management/disconnected-state recovery
  -> Bluetooth baseline + Wi-Fi baseline + USB route/IP continuity verified
  -> release original lock
```

The stop watchdog may fire while ADC readout is still pending. Wait for that
operation to return before unloading its helper; do not rebind underneath it.
An unsuccessful STOP or stuck kernel/helper requires the coordinator to retain
the lock and perform manual recovery. A fresh attempt is not an error handler.
The combined controller and pre-rebind hook have not been implemented or live
validated in this offline pass. The plan command explicitly reports this gate.

## Prefer short DTM packets for the first reference

Per [Core 5.4 HCI](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/host-controller-interface/host-controller-interface-functional-specification.html),
v1 transmitter test uses opcode 0x201e and RF channel `N=(MHz-2402)/2`; 0x201f
ends the test. The returned Test End count is received packets; its transmitter
value is zero, not proof of emitted packets. V1 supplies no requested TX power.
Do not infer a low transmit level from the short planned source window.

Use PRBS9, length 16, nominal RF channels 17/18 (2436/2438 MHz), with normal
Wi-Fi channel 6 (nominal 2437 MHz). These offsets avoid experimental RF-register
extrapolation. They remain frequency labels until an RF path is established.
HCI channel numbers in DTM are **not** Link Layer physical indices such as the
advertising channel 38.

The [DTM format](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/low-energy-controller/direct-test-mode.html)
uses its own sync word, no whitening, and CRCInit 0x555555. The model's 16-byte
packet lasts 208 assumed microseconds on LE 1M and repeats nominally every
625 microseconds. A 37-byte held-out packet lasts 376 assumed microseconds.
HCI completion timestamps do not locate packet starts within an ADC buffer.
At a hypothesized 20 Mword/s a 32 KiB buffer spans only 409.6 microseconds;
an uncontrolled start can miss a complete 376-microsecond packet. At sufficiently
high word rates even the short packet will not fit. No negative trial identifies
the clock or proves absence of a signal.

An owned ADV_NONCONN_IND is a useful alternate challenge. The offline plan sets
a lab static-random address, known A/B advertising data, nonconnectable type,
one primary channel, and requested interval 100–110 ms. The
[primary advertising frequencies](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/low-energy-controller/link-layer-specification.html)
are 2402/2426/2480 MHz. Current Wi-Fi capture choices 1/6/11 do not place one near
the center of the nominal HT20 span; 2426 is 11 MHz below channel 6. It would
need a reviewed ordinary channel-four capture option, not a claim of reception
from filter skirts. The sparse advertising event interval also makes random
one-shot overlap less likely than DTM. Advertising support is not established
by the earlier passive scanner success.

## Runnable offline discriminator

```bash
# Review generated bytes only; neither command opens a socket or sends anything.
tracks/sampling/.venv/bin/python tracks/sampling/analyze_bt_reference.py plan --kind dtm
tracks/sampling/.venv/bin/python tracks/sampling/analyze_bt_reference.py plan --kind advertising --label A

# Reproduce synthetic controls and three immutable earlier-buffer comparisons.
OPENBLAS_NUM_THREADS=1 tracks/sampling/.venv/bin/python tracks/sampling/analyze_bt_reference.py selfcheck
OPENBLAS_NUM_THREADS=1 tracks/sampling/.venv/bin/python -m unittest discover -s tracks/sampling/tests -v

# A future supplied after-buffer; numbers are hypotheses, not calibrated rates.
tracks/sampling/.venv/bin/python tracks/sampling/analyze_bt_reference.py analyze \
  /path/to/after.bin --kind dtm --length 16 --word-sps 5,10,20,40
```

`bt_reference.py` constructs exact legacy advertising and unwhitened DTM bits,
including CRC, then an ideal LE 1M Gaussian FSK model. Protocol values were
checked against official specifications; an independent
[published complete advertising vector](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-61/out/en/low-energy-controller/sample-data.html)
checks CRC serialization and whitening. `bt_calibrate.py` matches locally
centered phase increments, fitting constant CFO and spectral sign. It searches
explicit word orders/pairings and word/symbol seeds, with a bounded refinement
around the best lane-a seed. It uses fractional peak interpolation to estimate
relative lane delay. Every qualifying result requires correlation ≥0.8, valid
framing, correct CRC and the exact configured PDU on **both** lanes.

The filter/BT/modulation-index model, uniform stride within each lane and finite
seed family are assumptions. Gain changes, clipping, native low-bit precision,
unknown front-end filtering, phase wraps, clock variation and unsearched
encodings can cause rejection or timing bias. The numerical refinement grid is
not a measurement uncertainty. Pair reversal changes the sign of the inferred
delay; duplicated lanes can both decode while supplying only one timeline.
The output deliberately leaves physical sample rate null and verified physical
I/Q layout/absolute calibration false.

There is a second, experimentally demonstrated ambiguity: the synthetic uniform
10 Mword/s packet also decodes after a stride-two address transpose at a
5 Mword/s hypothesis. Taking every other word preserves this narrowband packet;
the unused/reordered buffer regions need not cross the matched packet window.
Both can satisfy framing, CRC and known-content gates, and the decimated model
can have a higher correlation. The tool reports distinct compatible rate/order
families and **does not select the highest score as physical chronology**.
The 1% grouping of nearby numerical fits is descriptive, not clock uncertainty.
Some aliases even match the two lanes to different copies of the repeated
packet, yielding a delay of thousands of words; that is not a within-word delay
measurement. Such candidates must remain explicit unresolved alternatives.

After selecting a candidate on the 16-byte packet, hold that word/symbol ratio
fixed for the 37-byte challenge (`--length 37 --word-sps CANDIDATE --no-refine`).
Likewise fit advertising A and test distinct B without retuning the ratio.
Do not reuse a fitted packet as an independent held-out trial. A second packet
alone need not remove the decimation ambiguity. Selecting full-buffer order
requires known waveform coverage across the proposed bank boundaries/wrap seam,
consistent inter-packet timing/phase and all intervening samples, not only a
single matching window. DTM repetition and a short capture can leave this gate
unresolved even with correct payloads. An external broad reference remains the
stronger option when the same-card source cannot exercise those boundaries.

## Controls and current results

[bt-reference-results.json](bt-reference-results.json) includes source/input
hashes, generation truth, search settings and each gate result. Fourteen
synthetic controls produced six positives and eight negatives. They recover
uniform spacing (0.5 word stride), gapped spacing (0.125), duplication (0),
reversed pairing (-0.5), spectral inversion, ±1 MHz generated CFO, an injected
fractional word rate, and the injected inverse memory interleave **among multiple
compatible alternatives**. Every synthetic positive retains two nominal rate
families in the default search. Focused tests verify this ambiguity rather than
claim a unique address-order recovery.

A wrong CRC or a different valid known-length advertisement can have high
correlation but fails acceptance. A tone, packet-length AM envelope, frozen
words, white noise, shuffled words and reversed word chronology also fail.
Three earlier uncontrolled recorded buffers yield zero qualifying hypotheses;
they had no controlled source and provide no new absence-of-BLE evidence.
All positive waveform/decode/calibration results in this pass are synthetic.

Keep the evidence levels separate:

| Observation | What it can support |
| --- | --- |
| CCA/busy-time change or repeated energy envelope | Activity associated with source state; not payload reception or sample rate |
| HCI command success or controller advertising report | Native controller behavior; not an independent ADC waveform/CRC check |
| High waveform correlation | A bounded model candidate; neither framing nor CRC is implied |
| Exact framing + CRC + configured payload in ADC candidate lanes | Known waveform/content under that byte/time hypothesis; validate on a distinct challenge |
| Consistent candidates across challenge, order and frequency controls | Relative layout/time-order and nominal symbol-ratio evidence, conditional on the RF path |
| Independent timed/frequency reference | Required to promote an absolute measured ADC clock or measured RF frequency |

Even an exact same-card payload match does not independently distinguish analog
RF leakage from an internal digital/test coupling path. Check the actual ADC
source and known test/loopback state; use nominal 2436/2438 changes to test the
expected signed frequency shift while preserving stock Wi-Fi tuning. An external
receiver/instrument would still be needed for an independent RF-path claim.

## What can be calibrated without new gear

Let both clocks have an unknown common factor `1+epsilon`:
`Fword=Fword_nom*(1+epsilon)` and `Rbit=1 MHz*(1+epsilon)`. Measured words/bit
are `Fword_nom/1 MHz`, independent of epsilon. Multiplying that ratio by the
nominal 1 MHz cannot recover the absolute clock error. The result artifact
includes a -30/0/+30 ppm counterexample with the same ratio and different true
rates. Whether the exact laptop clock tree shares this factor is unmeasured;
the same card supplies no independently measured time standard.

The no-new-gear experiment could therefore resolve useful *relative* questions
if successful: whether the two lane pairs are time-shifted copies, whether word
order follows a tested interleave when full-buffer/seam checks resolve the aliases,
how many word steps span a symbol under each surviving hypothesis, and whether
the candidate mapping generalizes to new known bits. It cannot yet claim converter
precision, absolute frequency/time accuracy, full receive passband, spatial
measurements or continuous acquisition.

## Bounded coordinator runbook after the lifecycle gate

1. Review/implement the single-owner lifecycle above in a track-local successor.
   Snapshot both PCI functions, HCI/helper/module/rfkill/service state, both Wi-Fi
   interfaces, USB device/route/IP and relevant logs. Preserve all source hashes.
   Timed link/NetworkManager events are needed to check USB continuity; equal
   before/after snapshots alone cannot establish uninterrupted connectivity.
   Never use the independent wrappers as nested setup/cleanup owners.
2. Run one **nontransmitting** idle-Bluetooth plus ADC coexistence check first,
   including exact pre/post local HCI replies and joint recovery. This gates the
   actual quiesce/sleep/wake/IRQ/rebind path; source inspection is not its substitute.
3. Separately gate one supported DTM start and explicit Test End while ADC is not
   taking over, with a requested maximum 50 ms source window. Record actual
   command/STOP timing and first failure; no automatic retry. This establishes
   command behavior only, not measured RF emission. V1 power remains unverified.
4. If both gates pass, plan at most five snapshots: source-off control, then
   `(RF17,length16)`, `(RF17,length37)`, `(RF18,length16)`, `(RF18,length37)`,
   all PRBS9. Each source window has its own stop watchdog and verified STOP
   before Bluetooth closure and Wi-Fi rebind. A miss is recorded; do not keep
   capturing until a desired result appears. Further trials need a new plan.
5. Fit the short-packet candidate, test the long-packet holdout with fixed rate,
   compare sign-corrected frequency shifts and test full-buffer/seam chronology. Report every
   hypothesis, CRC/content rejection and incomplete frame. Keep physical rate
   unknown until independent validation. No success is claimed from CCA alone.
6. On any failure, stop the sequence and retain the original lock. Attempt source
   STOP first; then close HCI, terminate the identified helper without force,
   and restore Bluetooth `.1`/modules/rfkill/service using its verified recovery
   procedure. Wait for ADC kernel activity to return before helper unload;
   only then recover Wi-Fi `.0` by its reviewed rebind and management procedure.
   Verify the complete original baseline and USB route/IP, then release the lock.
   If the kernel/helper or STOP path is stuck, keep the session under manual
   coordinator recovery; do not force unload, reset the parent bus or enable DMA
   against freed rings. Unexpected Wi-Fi association must be disconnected under
   the same lock and recorded.

The exact native startup, measured-state import and recovery remain owned by
the Bluetooth coordinator. No live command in this runbook was executed here.
