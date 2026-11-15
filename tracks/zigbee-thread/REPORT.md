# Offline 2.4 GHz 802.15.4 first pass

This pass establishes a tested **chip/frame validator and a coherent synthetic
waveform reference**. It establishes no RT3290 Zigbee or Thread reception.
The source audit checked all sixteen standard chip sequences, four external
serialized packet vectors, and 382 CRC inputs against OpenThread's independent
table. Nineteen focused tests pass. No module was built, loaded or installed;
no interface, radio setting or transmitter was changed.

## Protocol facts and their implementation

The [TI CC2420 Rev. C datasheet](https://www.ti.com/lit/ds/symlink/cc2420.pdf),
Table 3 and section 10, defines sixteen 32-chip sequences for 4-bit symbols.
The effective data rate is 250 kbit/s at 2 Mchip/s. Symbols within each octet
travel low nibble first; the strings in `phy802154.py` run left to right from
C0 through C31. The SFD octet `a7` therefore spreads as symbol 7 followed by A.

TI's Figure 7 makes the timing explicit: even chips drive I, odd chips drive Q,
each branch updates every `2*Tc`, Q is displaced by `Tc = 0.5 us`, and each
half-sine pulse spans `2*Tc = 1 us`. This resolves the ambiguous prose beneath
Table 3 about a half-chip offset. The independently inspected
[GNU Radio O-QPSK flowgraph](https://github.com/bastibl/gr-ieee802-15-4/blob/a210b11fed2d307ef797ea79842b54f4e8ed3dd5/examples/ieee802_15_4_OQPSK_PHY.grc)
uses a four-sample half-sine pulse and a two-sample Q delay, agreeing with that
branch-symbol interpretation. The synthetic convention maps chip 1 to +1.
An actual carrier phase, spectral orientation and component polarity remain to
be measured on RT3290.

The [GNU Radio packet sink](https://github.com/bastibl/gr-ieee802-15-4/blob/a210b11fed2d307ef797ea79842b54f4e8ed3dd5/lib/packet_sink.cc)
uses **FM-discriminator chip sequences**, which its source explicitly
distinguishes from the standard O-QPSK sequences. Sending those discriminator
bits into this standard-chip validator would use the wrong representation.
No GPLv3 implementation code from that project is included here; the decoder
was written from protocol definitions and source-backed vectors.

TI sections 16.1, 16.2 and 16.4 specify a four-zero-octet preamble, SFD `a7`,
one-byte PHR with a zero reserved high bit and a seven-bit PSDU length, and a
two-byte FCS within that length. The FCS covers the MAC bytes before FCS,
excluding preamble, SFD and PHR. The generator polynomial is
`x^16 + x^12 + x^5 + 1`. The
[OpenThread simulated radio](https://github.com/openthread/openthread/blob/9ccf9f0bef80238cdf67fcb325ac447ed395c061/examples/platforms/simulation/radio.c#L200)
provides the independent reflected table, zero initialization and low-byte-first
append convention. The bitwise implementation here uses reflected `0x8408`
with no final XOR, also named CRC-16/KERMIT.

The PHY validator supports PSDU lengths 3–127 and checks complete framing and
FCS. It does not validate MAC addressing/security semantics, identify a Zigbee
or Thread upper layer, decrypt payloads, or implement a network stack. A valid
FCS alone does not establish ownership, authentication or a protocol above MAC.

## Evidence and controls

| Evidence | Result and limits |
| --- | --- |
| [sources.json](sources.json), [source-check.json](results/source-check.json) | Six primary source files pinned by revision and SHA-256; Git blob hashes checked for the five repository files. TI PDF table checked locally; web search extraction contained incorrect chip strings. |
| [vectors.json](vectors.json) | OpenThread diagnostic ACK `0200ffc0ba`; three Scapy serialized PSDUs with FCS `39b5`, `66ac`, `c116` in air byte order. These are external software fixtures, not RT3290 captures. |
| [test_phy802154.py](test_phy802154.py) | All sixteen mappings; known SFD order; framing/FCS failures; five-chip correction; six-chip midpoint rejection; arbitrary chip alignment; known-content mismatch; waveform and storage controls. |
| [synthetic-controls.json](results/synthetic-controls.json) | Exact known 12-byte PSDU recovered from integer-quantized, noisy ideal O-QPSK with supplied timing, phase and CFO. Six negative controls rejected, plus wrong expected content. No inferred receiver sensitivity or error rate. |
| [corpus-inspection.json](results/corpus-inspection.json) | 31 recorded 32 KiB buffers checked against their existing metadata hashes; 29 completed receiver ADC buffers, two earlier controls; six failed tuning trials separately excluded. Existing snapshot containers and before/after bytes cross-checked. |

The shortest independent packet vector is OpenThread's diagnostic ACK:
`00000000 a7 05 0200ff c0ba` as a complete PPDU, taking 352 us.
The constructed data example is
`00000000 a7 0c 418801cdabffff40e85a 3569`, taking 576 us. Its MAC bytes include
one chosen payload octet `5a`; its generated waveform is explicitly synthetic.
The Scapy fixtures are longer (76, 122 and 124 PSDU octets), so their successful
offline chip validation does not establish they could fit a single RT3290
snapshot at an assumed Wi-Fi-like sample rate.

The chip codebook's minimum Hamming distance is 12. The optional hard-decision
radius is bounded at five errors per 32-chip symbol and rejects non-unique
decisions. It defaults to exact matching. This bound concerns hard-chip
decisions; it is not a measured SNR, coding gain, LQI or receiver BER.

## Snapshot-duration constraint

For a hypothetical uniformly timed complex stream,
`T = N_complex / Fs`; a full standard PPDU takes `32*(6 + L_PSDU)` us.
The upper bound is `floor(T_us/32) - 6` PSDU octets, capped at 127, before
any timing guard, filter transient or final half-sine tail. These are calculations
under assumptions, not measured sample clocks or durations.

| Assumed complex rate | Two complex values/32-bit word: 16,384 values | Conditional maximum PSDU | One selected halfword/word: 8,192 values | Conditional maximum PSDU |
| --- | ---: | ---: | ---: | ---: |
| 8 MS/s | 2,048 us | 58 bytes | 1,024 us | 26 bytes |
| 16 MS/s | 1,024 us | 26 bytes | 512 us | 10 bytes |
| 20 MS/s | 819.2 us | 19 bytes | 409.6 us | 6 bytes |
| 40 MS/s | 409.6 us | 6 bytes | 204.8 us | No supported complete frame |

A maximum-length 127-byte PSDU needs **4,256 us** including SHR/PHR. At an
assumed 20 MS/s, the one-selected-halfword hypothesis can hold the 352 us ACK
with at most 57.6 us left for placement/guard, but cannot hold the 576 us data
example. The two-complex-values hypothesis could hold that data example with
243.2 us left. At 40 MS/s, the selected-halfword hypothesis cannot hold even
that ACK. Packet start placement and contiguous chronology matter as much as
the raw byte count; host readout or poll latency is not capture duration.

## What the preserved corpus can establish

The corpus inspection reads files only, imports the existing snapshot decoder
without editing it, and records each input and metadata hash. It preserves
sample rate, I/Q layout, chronology, gain, physical center and passband as
`null`. Extrapolated RF-probe labels remain nominal hypotheses. Two frozen or
non-ADC legacy controls and the six failed trials are not interpreted as
negative receptions.

There is no known transmitted 802.15.4 content in these captures and no
calibrated conversion from the recorded memory to chronological I/Q or chips.
Accordingly this pass does **not** run an arbitrary byte-to-chip search and
report its failure as a reception result. The result's decoded-packet count
is `null` (not tested), with no new live reception. See the earlier
[layout investigation](../../LAYOUT_RESEARCH.md) for the evidence that packing
and within-word chronology need calibration first.

## Reproduction

All runtime tooling uses Python's standard library. Run from the repository root:

```bash
python3 -m unittest discover -s tracks/zigbee-thread -p 'test_*.py' -v
python3 tracks/zigbee-thread/run_synthetic.py
python3 tracks/zigbee-thread/inspect_corpus.py --output tracks/zigbee-thread/results/corpus-inspection.json
python3 tracks/zigbee-thread/phy802154.py chips tracks/zigbee-thread/examples/known-packet.chips --expected-psdu 418801cdabffff40e85a3569
python3 tracks/zigbee-thread/phy802154.py coherent-iq tracks/zigbee-thread/.cache/known-packet.cf32le --chips 1152 --samples-per-chip 5 --start-sample 19 --phase-radians 0.58 --cfo-cycles-per-sample 0.007 --expected-psdu 418801cdabffff40e85a3569
python3 tracks/zigbee-thread/prepare_experiment.py
python3 tools/verify_evidence.py
```

The coherent I/Q command requires known start, integer samples per chip, phase
and carrier correction. It provides no blind acquisition, fractional timing or
clock tracking, channel estimation/equalization, frequency scan or calibrated
RT3290 input adapter. Its float32 I/Q file format is an explicit software
interface, not a discovery of the device's physical layout. CLI exit codes are
0 for a validated frame, 1 for no accepted frame, and 2 for invalid input.

To repeat the optional source audit, use already cached sources with
`python3 tracks/zigbee-thread/check_sources.py`. On a fresh checkout,
`python3 tracks/zigbee-thread/check_sources.py --fetch` explicitly downloads the
six pinned files to ignored `.cache/`. That audit needs the existing Poppler
`pdftotext` executable; the protocol tests and synthetic pipeline do not.
Downloaded third-party sources and synthetic float32 outputs remain ignored.
No system installation is required or performed. Python 3.14.7 was used here.

The next hardware gate and finite known-packet procedure, including lock and
recovery steps, are in [EXPERIMENT.md](EXPERIMENT.md). They are left for the
coordinator; [experiment-plan.json](results/experiment-plan.json) is an offline
plan, not an execution log.
