# Sample layout and native precision investigation

On 2026-11-15, three fresh channel-six captures and an offline search of the
preserved buffers produced two useful findings: byte precision can vary within
a native-mode capture, and candidate sample correlation depends strongly on
the 32-bit memory-word boundary. Neither finding establishes a sample clock
or a physical I/Q mapping. The bounded legacy OFDM training search found no
qualifying pair; no packet was decoded.

## Fresh hardware controls

The unchanged version-four helper was rebuilt for kernel `6.8.0-149-generic`.
Its SHA-256 was `a44d08b101800475a7446e2f858860860672e3226262e3cb730cab0379844ca0`,
matching the final tuning-probe build. All three experiments used normal channel
six, without the experimental RF-frequency probe. Driver rebind, helper unload,
and restoration of managed mode succeeded after each attempt. The internal
adapter finished disconnected; the USB connection remained available.

| Run directory under `locked-capture/runs/` | Requested mode | BBP3 readback | Distinct byte values | Bytes with low three bits zero |
| --- | --- | --- | --- | --- |
| `1794724570754474626` | Native | `0xc0` | 111 | 99.228% |
| `1794724624306307477` | Forced eight-bit | `0x00` | 255 | 11.072% |
| `1794724625027775764` | Native | `0xc0` | 133 | 96.078% |

The earlier native control had 31 observed byte values. These new controls show
why that observation must not become a claim that native mode always stores
only five-bit values. Most native bytes remain multiples of eight, but small
regions contain values using the low three bits. The first native capture has
253 such bytes; the last has 1,285. Their exact word-aligned spans are preserved
in [the analysis](results/layout-analysis.json). A span records words containing
at least one nonzero low-bit byte, not a packet boundary or a proven mode change.

This is consistent with the upstream driver's
[RT3290 ADC initialization](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L6626),
which selects a lower-precision acquisition mode with switching enabled for
higher-precision data. It is an interpretation supported by driver configuration,
not proof that a particular island contains a successfully acquired packet.
Ambient traffic and gain were uncontrolled; the three buffers are not a
measurement of sensitivity, SNR, or effective converter resolution.

Hardware records are in [layout-context.json](hardware/layout-context.json) and
[the filtered kernel log](hardware/layout-kernel-log.txt). No capture-stop error,
kernel Oops, BUG, or call trace appears in that filtered experiment window.

## The word boundary carries structure

For each little-endian word with signed bytes `b0,b1,b2,b3`, define the two
candidate complex values `a = b0 + j*b1` and `b = b2 + j*b3`. The analysis compares
the magnitude of mean-centered normalized inner products:

- Within a word: correlation of `a[n]` with `b[n]` across the buffer.
- Across words: correlation of `b[n]` with `a[n+1]`.

Across all **29 completed receiver-enabled ADC buffers**, the within-word value
exceeds the across-word value in every case. Their medians are **0.749** and
**0.181**, respectively. Within-word values range from 0.674 to 0.876; across-word
values range from 0.036 to 0.519. Both legacy receiver captures, all twelve
isolated captures, and all fifteen successful tuning probes are included. The
two frozen legacy controls are excluded from those statistics.

This repeated asymmetry is a reason to investigate packing and acquisition
timing before treating the bytes as 16,384 uniformly spaced complex samples.
Possibilities include temporally separated lanes, staggered capture, or another
internal mapping. These statistics do not distinguish those explanations,
establish a second receive chain, or prove that consecutive bytes cannot be I/Q.
Captures span different builds, modes, and uncontrolled RF conditions.

Circular rotation of the buffer alone changes only a seam; it cannot remove a
pattern associated with every word boundary. The related
[RT5370 CAP_CTRL description](https://static6.arrow.com/aropdfconversion/8b8dbf42b8bef875a14067f3c09f96726a06bb69/rt5370n_datasheet.pdf#page=19)
names a captured-data start address, but does not establish its units or sample
chronology on this RT3290. The analyzer therefore retains memory order rather
than silently rotating by a guessed byte multiplier.

## A training-sequence test with explicit controls

[waveform_layout.py](waveform_layout.py) constructs the standard legacy Wi-Fi
long-training waveform from its subcarrier signs. The signs were cross-checked
against the pinned
[gr-ieee802-11 reference](https://github.com/bastibl/gr-ieee802-11/blob/ad0598e4a874f4b8e1f391a1e0323e80df2b34ff/lib/equalizer/base.cc).
The NumPy implementation uses correlation equations; no implementation from
that GPLv3 project is included.

The search evaluates fourteen signed-byte stream hypotheses: twelve word
permutations, with equivalent global I/Q exchanges removed, plus separate
streams from the first and second halfwords. Both spectral orientations are
tested. Word permutations retain reversed pair ordering. This covers the
ordinary four-byte permutations under the stated symmetry; other bit packings,
memory interleaves, and encodings remain possible.

For each stream, the search tries long-symbol lengths of 32, 64, 128, 256, and
512 hypothesized samples. These are dimensionless search settings, not a
sample-rate estimate. The 32-sample model is an aliased downsampling hypothesis;
it is not evidence of an intact 20 MHz waveform captured at a lower Nyquist rate.
A candidate must satisfy both requirements:

1. Two adjacent long-symbol windows have centered repetition correlation at
   least 0.8. Local centering removes the trivial constant-buffer match.
2. After correcting the frequency offset inferred from their relative phase,
   **both** windows match the known long-training template by at least 0.65.
   The same spectral orientation must pass for both windows.

All **31 available after-buffers** were searched: 29 receiver buffers and the
two frozen legacy controls. No qualifying training pair was found. Three
deterministic whole-word shuffles per buffer also produced no qualifying pair.
Shuffling preserves byte lanes and their within-word relationships while
disrupting word order. These 93 controls are diagnostic comparisons, not a
calibrated false-positive rate or independent new radio observations.

Synthetic validation recovers injected training with noise, gain/phase changes,
frequency offset, spectral inversion, and all retained word packings. Frozen
data, a single tone, white noise, an arbitrary repeated symbol, and incomplete
training do not pass. The reference waveform's occupied subcarriers are checked
separately. Exact short-period inputs evaluate each distinct phase once to
avoid repeating identical template comparisons.

The thresholds are conservative engineering choices. Severe multipath, weak
signals, fractional timing, a frequency offset outside the repetition estimator's
phase-wrap interval, a different PHY, or an untested encoding can cause a miss.
There is no SIGNAL-field decode, FEC validation, payload, or frame CRC in this
tool. Even a future training candidate would require those additional checks;
this negative result does not show that Wi-Fi signals are absent.

## Reproduce and continue

After installing the existing signal-analysis requirements:

```bash
.venv/bin/python analyze_layout.py
.venv/bin/python -m unittest discover -s tests -v
python3 tools/verify_evidence.py
```

The analyzer reads preserved buffers and writes `results/layout-analysis.json`
and `layout-results.png`. The JSON includes input hashes, analysis-source hashes,
layout results, precision-region spans, synthetic controls, and shuffled-word
controls. It does not access hardware.

The next discriminating experiment is a known, independently timed reference
waveform. Compare its phase increments within and between words, and its
frequency shift under a small verified tuning change. That can separate
uniform sampling from staggered or interleaved streams. A known packet would
also test whether native precision islands track actual receive events. More
uncontrolled snapshots cannot by themselves resolve the clock or mapping.

![Layout evidence, repetition controls, and fresh precision distributions](layout-results.png)
