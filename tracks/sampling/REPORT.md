# Sampling first pass — 2026-11-15

The preserved data support **a strong relationship local to each memory word**.
They do not establish a uniform sample clock, physical I/Q pairing, time order,
or continuous acquisition. None of the tested memory interleaves repairs the
word-boundary asymmetry. Both gapped sampling and a shared within-word component
can reproduce it synthetically. A known, independently timed reference is the
next useful evidence gate.

This pass performed offline analysis and one isolated helper build. It loaded
no driver, changed no interface or radio setting, and created no live capture.
All deliverables are in this track; the earlier evidence and shared manifest
remain unchanged.

## Recorded-corpus findings

[results.json](results.json) identifies every input by path and SHA-256 and
records analysis-source hashes, runtime versions, parameters and controls.
The corpus is the same 31 after-buffers as the earlier layout investigation:
29 completed receiver-enabled ADC snapshots and two frozen legacy controls.
These observations are reused evidence, not 31 new receptions.

For signed bytes `b0,b1,b2,b3` in a little-endian memory word, let
`a[n]=b0+j*b1`, `b[n]=b2+j*b3`. These are candidate complex values. Correlations
are magnitudes of centered normalized complex inner products. A lag `k`
compares `a[n]` with `b[n+k]` and discards edges rather than wrapping them.

| Comparison | Result on the 29 receiver buffers |
| --- | --- |
| Cross-lag maximum | At zero in all 29, over -64…64 words plus ±128, ±256, ±512, ±1024, ±2048, ±4096 |
| Median within-word coherence | 0.749432 |
| Median boundary `b[n] → a[n+1]` | 0.181437 |
| Median boundary with pair order reversed, `a[n] → b[n+1]` | 0.323955 |
| Locally centered 256-word blocks | Within-word exceeds **both** boundaries in 926/928 valid blocks |
| Whole-word shuffle, 8 per buffer | Within-word unchanged; median boundary 0.008251 |
| Independent second-lane permutation, 8 per buffer | Median within 0.009223; maximum 0.025339 |
| Second-lane circular shift, 8 per buffer | Median within 0.008927; maximum 0.035313 |

The local blocks make slow drift in buffer mean/gain a weaker explanation of
the aggregate effect. The surrogates isolate within-word dependence from
between-word order. They are dependent diagnostic controls, not independent
radio trials, confidence intervals or a calibrated false-positive rate.

The 23 address-order models include memory order, whole-word reversal,
strided/contiguous 2/4/8/16-bank transposes, even/odd and reversed 16…512-word
blocks, and bit reversal of the 13-bit word address. Each is a bijection and
preserves bytes inside each word. The median better-of-two-boundaries score is
0.331831 in memory order, 0.087026 after a stride-two transpose and 0.012929
after the inverse transpose. Across all buffers, the largest improvement over
memory order from any model is only 0.001568. Selecting a maximum smoothness
score is not validation of a physical layout. Arbitrary interleaves, wider
delays and other bit encodings remain outside this bounded family.

Three lane partitions, each with both orientations of the second candidate
complex lane, are also scanned. This matters: a different pairing can retain
large correlation. For example `03_12_second_conjugated` has median best-lag
magnitude 0.691581 and also peaks at zero in all 29 buffers. Correlation alone
does not identify which byte is I or Q, or how many physical converters exist.

For the 27 isolated/tuning snapshots, the raw 13-bit pointer and trigger-offset
fields, metadata hashes and hypothetical rotations using 1/2/4/8 bytes per
pointer unit are retained. No multiplier is adopted. A word-aligned circular
rotation moves a seam; it cannot remove structure at every word boundary.
The 13-bit range fitting 8192 host words is suggestive of four-byte units only
under additional assumptions about the captured region and pointer semantics.

## Synthetic discrimination and its limit

The fixed seed is 329015. Inputs are generated in memory and their hashes are
recorded. The Gaussian-filtered noise model supplies a stationary continuous
signal; its uniform, gapped and address-scrambled observations are separate
controls. Synthetic signed bytes are rounded and clipped explicitly.

| Generated model | Within-word | Memory boundary `ab` | Interpretation |
| --- | ---: | ---: | --- |
| Uniform filtered noise, adjacent values | 0.774916 | 0.774128 | Near-balanced neighboring edges |
| Same signal, within spacing 1 / word stride 4 | 0.776358 | 0.110100 | Time gaps can cause the asymmetry |
| Shared random component inside each word | 0.749379 | 0.021871 | A different mechanism can also cause it |
| Uniform signal with stride-two address scrambling | 0.774916 | 0.097378 | Inverse transpose restores boundary score to 0.774128 |
| Independent white pairs | 0.007345 | 0.009223 | Searching many lags still produces small accidental maxima |
| Frozen word | null | null | Zero variance is undefined, never a perfect match |

These controls validate the discriminator's behavior. They are not RT3290
reception, model fits to the radio, or proof that the real signal is stationary.

## Capture engine and clock audit

[sources.json](sources.json) contains pinned revisions, source hashes and line
locations. The Linux revision is the v6.8 commit
`e8f897f4afef0031fe618a8e94127a0934896aba`; it is a review reference, not a claim
that this is the exact Ubuntu-patched running driver.

The RT3290-specific [Linux BBP initialization](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L6626)
selects switched acquisition/data precision. The pinned
[vendor RT3290 initialization](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt3290.c#L1947)
also selects BBP3 acquisition precision. Neither supplies a calibrated capture
clock. BBP bandwidth, precision and the TSSI ADC6 path must not be conflated
with capture sample cadence. The vendor
[capture union](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/include/rtmp.h#L177)
names four byte lanes without assigning I/Q or times.

The related [RT5370 draft datasheet](https://static6.arrow.com/aropdfconversion/8b8dbf42b8bef875a14067f3c09f96726a06bb69/rt5370n_datasheet.pdf#page=15)
defines a 32 KiB host PBF window at `0x8000..0xffff`, selectable first/second
banks through SYS_CTRL bits 18:17, and capture mode at bit 14. Its
[capture-control table](https://static6.arrow.com/aropdfconversion/8b8dbf42b8bef875a14067f3c09f96726a06bb69/rt5370n_datasheet.pdf#page=19)
defines ADC/FEQ source, self-clearing start, manual trigger, and 13-bit trigger
offset/start-address fields. It does not specify their units. The interface
cycle counter and MAC/PBF clock selector describe other clocks. Pattern-memory
addresses belong to another test path. These family definitions do **not**
prove RT3290 capture bank span, automatic bank alternation or ADC rate. The PDF
was inspected through web extraction/screenshots; its local download timed out,
so its byte hash is honestly null. Other inspected source files have hashes.

The [existing helper](../../locked-capture/rt3290_capture.c) reads exactly 8192
32-bit words from one window. It preserves the prior bank selector and trigger
offset, enables ADC-source capture, waits 20 µs before manual trigger, polls
completion, then reads the window. It blocks PCI bus mastering **before** native
suspend frees host rings, leaves normal DMA disabled and requires a stock-driver
rebind. The recorded host trigger-to-readout times range from 10.077 to 42.125 ms
(27 available values). Poll timing is coarser than ADC timing and includes host
overhead; dividing 32768 by it is not a sample-rate measurement.

Normal [Linux packet RX](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800mmio.c#L611)
uses descriptor DMA addresses, DMA_DONE ownership and RX_CRX_IDX handoff. Its RX
ring has 128 entries. The [descriptor allocator](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2x00mmio.c#L100)
allocates coherent descriptor storage. None of these reviewed paths establishes
a raw ADC-to-host DMA route. Reenabling DMA after this helper's suspend would
reuse freed ring state, not create a streaming implementation.

## Continuous acquisition resource audit

These are conditional budgets for **assumed** packed signed-byte I/Q at two
bytes per complex value. They are not measured clocks or achieved throughput.
If values are duplicate lanes, gapped, or differently packed, revise the budget.

| Assumed complex values/s | Raw payload | 32 KiB duration | Buffers/s | Storage/minute |
| ---: | ---: | ---: | ---: | ---: |
| 5 M | 10 MB/s | 3.2768 ms | 305.2 | 0.6 GB |
| 10 M | 20 MB/s | 1.6384 ms | 610.4 | 1.2 GB |
| 20 M | 40 MB/s | 0.8192 ms | 1220.7 | 2.4 GB |
| 40 M | 80 MB/s | 0.4096 ms | 2441.4 | 4.8 GB |
| 80 M | 160 MB/s | 0.2048 ms | 4882.8 | 9.6 GB |

Float32 I/Q expands payload by four; at the assumed 20 Mvalues/s that is
160 MB/s before FFT, copies, queues or storage overhead. Bus, CPU and disk
sustainability were not measured. Even the fastest recorded one-shot host path
is much longer than an assumed 20 Mvalues/s buffer. The stopped-engine helper
cannot provide gap-free service by repeatedly invoking its existing readout.

A continuous design needs demonstrated producer/consumer ownership, a way to
read a stable bank while capture proceeds, overrun/sequence detection, timestamps
or measured sample counters, a safe DMA route or proven PIO budget, and bounded
backpressure/recovery. Two addressable banks alone do not provide these. No
continuous acquisition path has been implemented or demonstrated here.

## Reproduction and verification

```bash
python3 -m venv tracks/sampling/.venv
tracks/sampling/.venv/bin/python -m pip install -r tracks/sampling/requirements.txt
OPENBLAS_NUM_THREADS=1 tracks/sampling/.venv/bin/python tracks/sampling/analyze.py
OPENBLAS_NUM_THREADS=1 tracks/sampling/.venv/bin/python -m unittest discover -s tracks/sampling/tests -v
python3 tools/verify_evidence.py
python3 tracks/sampling/prepare_experiment.py --build
bash -n tracks/sampling/coordinator-one-shot.sh
```

Once NumPy is available, corpus analysis and tests need no network or hardware.
The preparation tool copies the unchanged one-shot source into an ignored,
track-local bundle and optionally builds against installed headers. It never
loads or installs the module. [verification.json](verification.json) records
the focused test results, evidence verification and build provenance.

The runnable [known-reference fitter](fit_reference.py) estimates candidate
word stride and within-word spacing from three independently known CW offsets;
its synthetic tests cover uniform/gapped/duplicate spacing and spectral
inversion, plus rejection controls. Physical rate/layout fields remain null or
false until independent validation. [EXPERIMENT.md](EXPERIMENT.md) supplies the
coordinator's precise reference sequence, executable one-shot procedure,
acceptance criteria and recovery instructions. None of those live steps ran.
