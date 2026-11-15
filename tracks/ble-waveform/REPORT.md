# BLE waveform first pass

The offline LE 1M validator matches the Bluetooth SIG's independent complete
packet and whitening examples. Synthetic GFSK works under specified conditions.
No BLE frame was recovered from the three preserved nominal advertising-channel
buffers. No new hardware experiment was performed, and RT3290 BLE reception is
**not established**.

## Sources and independently checked representation

The normative source is Bluetooth Core **6.1**, Vol 6:

- [Part B](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-61/out/en/low-energy-controller/link-layer-specification.html),
  §§1.2, 1.4.1, 2.1, 2.3, 3.1.1 and 3.2: bit ordering, channel mapping,
  packet framing, CRC and whitening.
- [Part C](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-61/out/en/low-energy-controller/sample-data.html),
  §§4.1 and 4.2.1: independent expected whitening sequences and a complete
  channel-38 ADV_NONCONN_IND example.
- [Part A](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-61/out/en/low-energy-controller/physical-layer-specification.html),
  §§2 and 3.1: RF channels and GFSK modulation parameters.

[references.json](references.json) records version-specific official URLs and
consultation details. The direct document download returned HTTP 403; no local
HTML hash is claimed. Only the required numerical vectors are transcribed in
[known-vectors.json](known-vectors.json). No third-party source tree or firmware
is bundled.

The accepted subset is ADV_IND, ADV_NONCONN_IND, ADV_SCAN_IND and SCAN_RSP on
channels 37/38/39. Primary channel centers are 2402/2426/2480 MHz. The validator
requires an exact preamble and advertising access address, a two-octet header,
6–37 payload octets, appropriate reserved header bits and a correct CRC. ChSel
is permitted for ADV_IND. Directed advertising, scan/connection requests,
extended advertising, LE 2M, LE Coded and connection data are outside this pass.

The CRC polynomial is x^24+x^10+x^9+x^6+x^4+x^3+x+1, initialized to 0x555555.
PDU bits enter LSB first; CRC register bits leave MSB first. Whitening covers
the PDU and CRC continuously, with a fresh channel-derived x^7+x^4+1 LFSR.
The preamble and access address are unwhitened. See Part B above.

All tooling packs groups of eight **transmission-order bits** into octets with
the first bit in bit 0. This packing convention includes returned CRC octets;
it does not redefine the normative CRC serialization. The published example
produces:

```text
Channel: 38
Dewhitened PDU: 42 09 a6 a5 a4 a3 a2 c1 01 02 03
CRC packed in transmission order: ad b4 eb
Complete on-air packed octets: aa d6 be 89 8e 94 cc e2 85 fd 7d 43 4e 1a a7 ac ef cf a5
Advertiser display address: c1:a2:a3:a4:a5:a6
```

The published complete packet, rather than a local encode/decode round trip,
is the expected value. A separate GF(2) polynomial long-division model also
checks CRCs over 32 deterministic independently generated PDU byte strings.
Advertising data is returned as raw bytes: this pass does not validate AD
structures, sensor semantics, identity or authenticity.

## Synthetic evidence

[gfsk.py](gfsk.py) uses an ideal 1 Msymbol/s, BT=0.5, h=0.5 model with a Gaussian
kernel truncated to ±2 symbols. The receiver integrates complex phase
differences over one assumed symbol, tries every integer timing phase, both
frequency signs and CFO hypotheses −150/−75/0/+75/+150 kHz. It accepts only exact
40-bit preamble/access-address matches followed by header/length/CRC validation.
No bit corrections, approximate sync acceptance or partial packets are promoted.

The deterministic sweep contains 162 cases: 3 advertising channels × 3 injected
CFOs (−120/0/+120 kHz) × 3 random seeds × 6 SNR settings. Alternating seeds use
conjugated samples; each packet starts after an integer offset and guard period.
SNR is per complex sample relative to unit signal power, **not Eb/N0**.

| SNR per complex sample | Expected PDU recovered / cases | Unexpected frames |
| --- | ---: | ---: |
| No added noise | 27 / 27 | 0 |
| 18 dB | 27 / 27 | 0 |
| 12 dB | 27 / 27 | 0 |
| 6 dB | 1 / 27 | 0 |
| 0 dB | 0 / 27 | 0 |
| −6 dB | 0 / 27 | 0 |

All 152 single-bit corruptions of the published packet are rejected. Twenty
complex Gaussian-noise buffers, a modulated bad-CRC packet, a wrong-channel
packet, zero/constant buffers and four-sample repetition produce no accepted
frames. Focused tests also plant 100 exact sync/header matches with bad CRCs,
check 200,000 random bits, reject truncations/wrong CRC serialization/invalid
lengths and reserved bits, and cover minimum/maximum supported payload lengths.
These are finite controls, not a measured false-positive probability.

Corpus-sized insertion controls recover the reference at each tested rate when
it fits (five cases). The 8,192-sample, 80 MHz case cannot hold even the minimum
supported 128 µs packet; no reference is inserted. A separate quantized signed
8-bit I,Q control passes through the shared `word_0123` layout adapter. These
controls establish tooling behavior only.

At low SNR the simple phase discriminator is weak. It has no channel-select
filter, fractional timing recovery, clock-drift correction, adaptive carrier
tracking, multipath equalization or interference cancellation. The sweep is
not receiver qualification or an RT3290 sensitivity measurement.

## Recorded corpus evidence

The existing root snapshot parser checks the snapshot and probe invariants;
the after-buffer must match its embedded snapshot copy and metadata SHA-256.
The complete results include metadata, snapshot and input hashes, tool hashes,
parameters and per-hypothesis outcomes in [results/first-pass.json](results/first-pass.json).
The source baseline is `af1870cddc0ea3c090f2a6d25e50953137b3542e`.

| Nominal setting | Recorded after-buffer | SHA-256 |
| --- | --- | --- |
| 2402 MHz | `rf-probe-runs/1794689232025283645/after.bin` | `887733f620933bca9bd2b16ec7b8a19c8053faae84854990783d979c44883bc8` |
| 2426 MHz | `rf-probe-runs/1794689233223493496/after.bin` | `2fced99f73d6016b4a2855231457a8def71e087e176ef7615442a427436ac8e6` |
| 2480 MHz | `rf-probe-runs/1794689234071926273/after.bin` | `962f4160d775332eba70bfa2df1e677d2a91a3ce93334ee4c2f594dd4df15172` |

Each 32 KiB buffer is searched under the shared `waveform_layout.layouts`
family: 12 signed-byte word permutations (16,384 candidate complex samples)
and two independent halfword lanes (8,192 samples). Each is tried at **assumed**
20/40/80 MHz complex sample rates and the nominal matching advertising channel.
Both signs, every integer timing phase and all five CFO hypotheses are tried.
Search is linear file order without circular unwrapping, lane delay correction,
or reversal. Other encodings and sample clocks remain possible.

There are 126 layout/rate combinations and 58,800 timing/CFO/polarity attempts:
**zero exact sync candidates and zero CRC-valid frames**. The best diagnostic
40-bit sync distances are 6, 5 and 6 bit errors for the three buffers respectively;
these approximate matches are rejected and are not packet evidence.

Actual sample clock, I/Q encoding, chronology, gain, receive passband and physical
center frequency remain `null`. RF8/RF9 labels and readbacks are not frequency
measurements. No known BLE transmitter/reference capture accompanied these
historical snapshots. Unknown chronology or a packet crossing the buffer edge
can also defeat this search. The negative result supports only the bounded
search outcome, not BLE absence or impossibility of Wi-Fi-side reception.

At LE 1M, packets in this subset require 128–376 µs, and the published example
requires 152 µs. The conditional buffer durations below are arithmetic models,
not measured capture durations:

| Candidate stream | 20 MHz assumed | 40 MHz assumed | 80 MHz assumed |
| --- | ---: | ---: | ---: |
| 16,384 samples | 819.2 µs | 409.6 µs | 204.8 µs |
| 8,192 samples | 409.6 µs | 204.8 µs | 102.4 µs |

Only a full packet inside the available window can pass. Snapshot duration does
not include driver setup/readout time. Occasional one-shot snapshots also have
unknown overlap with advertising events, so no reception-rate estimate is made.

## Reproduction and validation

Fourteen focused tests passed. The existing evidence verifier passed for all
165 manifest files, 4 legacy/control runs, 12 isolated captures, 5 passive
sessions and 21 tuning-probe trials (15 completed). All four documented Bash
blocks passed `bash -n` without execution. Recorded tool/input hashes match
the final analysis artifact; see [results/verification.json](results/verification.json).

Run from the repository root. The packet CLI uses only Python's standard
library. Tests, waveform mode and the analysis need the pinned NumPy version in
[requirements.txt](requirements.txt). The original shared environment was reused
read-only for this pass (Python 3.14.7, NumPy 2.5.4). A separate track-local virtual
environment can be used:

```bash
python3 -m venv tracks/ble-waveform/.venv
tracks/ble-waveform/.venv/bin/python -m pip install -r tracks/ble-waveform/requirements.txt
tracks/ble-waveform/.venv/bin/python -m unittest discover -s tracks/ble-waveform/tests -v
tracks/ble-waveform/.venv/bin/python tracks/ble-waveform/analyze.py --output tracks/ble-waveform/results/first-pass.json
python3 tools/verify_evidence.py
```

Validate supplied on-air bits, with a byte-exact known-content gate:

```bash
python3 tracks/ble-waveform/receive.py bits --channel 38 --hex aad6be898e94cce285fd7d434e1aa7acefcfa5 --expected-pdu 4209a6a5a4a3a2c1010203
```

`receive.py iq --input candidate.npy --assumed-rate-hz 20000000 --channel 38
--expected-pdu ...` consumes a one-dimensional complex NumPy array with pickle
disabled. Explicit sample-layout conversion must occur first. Output preserves
its hash and assumptions; it never marks RT3290 reception established. Exit
status is 0 for an accepted frame satisfying any requested expected PDU, 1 for
no match and 2 for invalid input. Rates are bounded to integer multiples of
1 MHz between 4 and 80 MHz; noninteger measured rates require an independently
validated resampling step.

The analyzer writes only beneath this track and uses no network or hardware.
It records tool hashes to identify the implementation without a self-referential
commit hash. The subsequent Git commit pins the full deliverable. Shared evidence
is checked against the original manifest and is not modified here.

## Next coordinated evidence gate

See [COORDINATED_EXPERIMENT.md](COORDINATED_EXPERIMENT.md) for the executable
one-shot capture and recovery procedure. First calibrate the sample format,
clock and RF frequency with an owned known transmitter and an independent
reference receiver. Then require the exact known advertiser/PDU content, valid
framing/CRC, and agreement with the reference capture. A CRC match alone would
not settle the uncalibrated sample format or establish sensor telemetry.
