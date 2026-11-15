# Spectrum first pass — 2026-11-15

The preserved corpus establishes **15 completed snapshots and six acquisition
failures across 21 trials**, with stock-driver recovery recorded every time.
It establishes no new-band reception. Nineteen trials preserve actual RF8/RF9/
RF11 readback; the two earliest failures do not. The separate USB device
advertises ordinary 5 GHz Wi-Fi capability. None of these observations measures
an RF receive passband.

This pass used source inspection, read-only inventory and offline programs.
It did not load a driver, tune a radio, discover Bluetooth devices, transmit,
install a package, or write device registers. Earlier evidence and the shared
evidence manifest were left unchanged.

## RT3290-specific source trace

[sources.json](sources.json) pins five source files by revision, length and
SHA-256, with exact line locations. Linux v6.8 resolves to
`e8f897f4afef0031fe618a8e94127a0934896aba`; the vendor tree is
`25f97eddb95d1412693b9546cb27149fb9fb934d`. These are review sources, not the
exact distribution-patched running driver or an authoritative RF datasheet.
Third-party files are kept only in ignored `.cache/`.

| Path | Concrete source finding | Constraint |
| --- | --- | --- |
| Synthesizer | Vendor channel switching labels RF8=N, RF9 low nibble=K, RF11 bits 1:0=R. Linux RF3290 writes the same table fields. | All observed probes retained RF11=0x4a, R field=2. The numeric R code is not a measured physical division ratio. |
| Extended N | The vendor comment says RF9's upper N bits are set to zero. | The current helper writes RF9 as K only. Its `10*N+K` label model cannot directly encode 5180 MHz; this is a limit of this helper recipe, not proof that the silicon has only eight N bits. No extended-N recipe is validated. |
| Channel table | Linux limits RF3290 to the first 14 entries of `rf_vals_3x`; the same array also contains 5 GHz entries used by other RF chips. | The shared array's 5 GHz rows are not an RT3290 tuning recipe. No verified alternate divider path was found. |
| Oscillator trim | RF17 uses the crystal offset code, bounded to 0x5f. | Fine trim is distinct from selecting a band. Neither the physical reference clock nor an out-of-table equation was measured. |

Sources: [vendor channel switch](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt3290.c#L2335),
[Linux channel implementation](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L3301),
[field definitions](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800.h#L2376).

RF3 bit 7 requests VCO calibration. The vendor describes self-clearing
completion; Linux's VCO routine waits at least 1 ms. Neither path measures
frequency. Four preserved failure headers have RF3=0x08 despite failed capture
and stop handshakes. A cleared request therefore cannot be the acceptance
criterion. [VCO routine](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L5540).

`CMB_CTRL` at 0x20 has `XTAL_RDY` (bit 22) and `PLL_LD` (bit 23).
Both drivers check them while enabling WLAN and handling clock/power readiness.
They are candidates for future diagnostic recording, **not established RF
synthesizer lock indicators**. The existing probe headers do not contain them.
Their role in a power-up path does not prove a relationship to a new RF8/RF9
setting. [Register definitions](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800.h#L140),
[WLAN enable](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L454).

RF30 RX_H20M and BBP4 select normal receive bandwidth modes. The vendor
RT3290 channel path additionally programs RF31 bits 7:3 as receive filter
control, and RF32 bits 7:3 for transmit filtering. Generic RF31 field labels
must not be transferred between chips without checking the chip-specific
implementation. These controls do not specify a calibrated acquisition
passband. [Vendor filter programming](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt3290.c#L2378).

Following the actual `RTMPFilterCalibration` call, rather than its nearby
comment, finds an RT3290 branch using RF36 loopback and BBP158/159 passband and
stopband test tones. It calibrates filter codes for 20/40 MHz modes through an
internal path. It does not measure antenna, matching network, external
filtering, LNA sensitivity or out-of-band rejection. It was inspected only and
must not be copied into this pass's receive-only procedure.
[RT3290 filter calibration](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt30xx.c#L236).

The vendor defaults select one TX and one RX path, with antenna/coexistence
switch logic elsewhere. The laptop's exact antenna routing, matching and
frequency response remain unknown. No board schematic or measured S-parameters
were established. Thus a programmed LO would still leave the analog receive
chain as a separate evidence gate. [Antenna defaults](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt3290.c#L1956).

## Reconciliation of every recorded trial

[trials.csv](results/trials.csv) gives all **21 individual rows**, including
requested versus observed tuples, completion, restoration and module build.
[trials.json](results/trials.json) links and hashes each input, checks binary
headers against JSON and buffer sidecars, and retains unknowns as null.

| Nominal MHz label | Requested N / K, decimal | Complete / trials | Actual setting evidence |
| --- | --- | --- | --- |
| 978 | 97 / 8 | 0 / 1 | Header: RF8/RF9/RF11=0x4a0861; stop failed |
| 1090 | 109 / 0 | 0 / 1 | Header: 0x4a006d; stop failed |
| 1575 | 157 / 5 | 0 / 1 | Header: 0x4a059d; stop failed |
| 2200 | 220 / 0 | 1 / 1 | Snapshot: 0x4a00dc |
| 2300 | 230 / 0 | 0 / 1 | Error only; actual tuple and restoration unobserved |
| 2390 | 239 / 0 | 1 / 1 | Snapshot: 0x4a00ef |
| 2402 | 240 / 2 | 1 / 1 | Snapshot: 0x4a02f0 |
| 2426 | 242 / 6 | 1 / 1 | Snapshot: 0x4a06f2 |
| 2437 | 243 / 7 | 9 / 9 | All snapshots: 0x4a07f3 |
| 2480 | 248 / 0 | 1 / 1 | Snapshot: 0x4a00f8 |
| 2500 | 250 / 0 | 1 / 2 | First error has no header; later snapshot: 0x4a00fa |
| 2550 | 255 / 0 | 0 / 1 | Header: 0x4a00ff; stop failed |

All 19 preserved headers validate the retained channel-six baseline,
RF readback, TX-chain/PA gating, MAC RX-only configuration, disabled DMA/bus
mastering and register restoration. These configuration checks are not
independent emissions or frequency measurements. All 19 show calibration
self-clearing, including four failures. The two earlier errors preserve no
register header, so their recovery rests on supervisor records and the filtered
kernel log. That log contains six capture-stop failures overall.

The trials span three module hashes (8, 3 and 10 trials respectively).
In particular, 2500 fails under the first build and succeeds under the second.
Source revisions for each historical module cannot be recovered from the binary
hash alone; the present helper is only a reference implementation. Cleanup
changes and build differences confound a frequency-only comparison. Nine
successful 2437 controls support recovery, not statistical tuning reliability.

## Targets and separate USB PHY

[target-constraints.json](results/target-constraints.json) separates chip
constraints, targets, and driver-advertised PHY capability.

| Target | Evidence and next constraint |
| --- | --- |
| 433 / 868 MHz | No trials. Helper label tuples 43/3 and 86/8 exist only as hypotheses; no validated oscillator/divider/analog response. |
| 978 / 1090 MHz | Actual tuples read back, but capture and stop failed. These are UAT/1090ES frequencies; availability of a local transmission is separate. [FAA](https://www.faa.gov/air_traffic/technology/equipadsb/installation). |
| 1575 MHz | Actual tuple read back but capture failed. GPS L1 is **1575.42 MHz**, 420 kHz above this integer label. No GPS acquisition demonstrated. [NIST](https://www.nist.gov/pml/time-and-frequency-division/popular-links/time-frequency-z/time-and-frequency-z-g). |
| 2200 / 2390 / 2500 MHz | Completed snapshots make them characterization candidates. A known external tone must distinguish actual reception from noise, images, leakage and internal clocks. |
| 2402 / 2426 / 2480 MHz | Completed snapshots, without verified RF frequency or protocol decode. In-band known-source work is the stronger first calibration control. |
| 5 GHz | No RT3290 recipe established. The separate USB adapter advertises 25 centers at 5180–5825 MHz. Use its normal Wi-Fi capability for Wi-Fi investigations; raw I/Q access is unverified. |

The fresh [read-only inventory](inventory-readonly.json) at
`2026-11-15T10:02:42+03:00` identifies `2357:011e` TP-Link Archer T2U Nano,
reported by `lsusb` as RTL8811AU, using `rtw_8821au` on phy0. The module name
and USB product label describe the same adapter; they are not evidence of two
USB radios. Its driver advertises monitor mode, HT20/HT40, one VHT stream,
SU/MU beamformee and no 160/80+80 support. There are 39 listed centers: 38
enabled and disabled 2484 MHz. Of those, 25 are in 5 GHz and 16 carry a radar
detection flag. These are current driver/regulatory advertisements, not raw
sample bandwidth or a continuous 2.4–5.8 GHz tuning range.

Internal phy4/rt2800pci lists 14 centers at 2412–2484 MHz, with channel 14
disabled and no advertised 5 GHz band. The inventory records the internal NIC
as disconnected/managed and no capture helper loaded. No connection or PHY
configuration changed during collection.

## Reproduce and verify

These commands use only Python's standard library and read existing buffers:

```bash
python3 tracks/spectrum/analyze_spectrum.py --check
python3 tracks/spectrum/test_spectrum.py -v
python3 tracks/spectrum/check_reference.py tracks/spectrum/examples/synthetic-reference.json
python3 tools/verify_evidence.py
```

Running the analyzer without `--check` refreshes only this track's derived
results. `--check-sources` additionally verifies an optional local `.cache/`
against the pinned hashes. To populate that cache, download the `url` of each
entry in `sources.json` to `.cache/<name>`; third-party code is not committed.
No network access is needed for the ordinary audit or tests.

Verification passed: 12 focused tests; all 21 original trials reconciled;
the shared verifier checked 165 evidence files, four legacy/control runs,
12 isolated captures, five observatory sessions and the 21 tuning probes.
The tests reject altered register readback, decimal-frequency parsing errors,
invented early-failure observations, fixed-tone responses, inconsistent tone
motion, weak source-off controls and unsupported external provenance claims.

[synthetic-reference-fit.json](results/synthetic-reference-fit.json) exercises
the conditional tone-fit checker with **generated coordinates only**. Its
20 MHz candidate rate and 2.2 GHz zero-offset frequency are assumed in the
fixture, not RT3290 measurements. Even a passing external fit leaves physical
clock, physical layout and actual reception fields unknown until independent
checks exclude ambiguity.

The next live gate and recovery commands are in [EXPERIMENT.md](EXPERIMENT.md).
They require a coordinator-held lock and an independently measured source;
none was executed in this pass.
