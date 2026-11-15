# Backscatter first pass

The RT3290 is a plausible **receiver** for an external tag that produces ordinary
802.11b packets. The laptop alone is not a passive backscatter tag. This pass
establishes a packet contract, an airtime constraint, and offline validation tools;
it does not demonstrate backscatter reception or any new RF reception.

## Published systems and required hardware

| System and primary source | Mechanism and external equipment | RT3290 role and evidence gate |
| --- | --- | --- |
| [Wi-Fi Backscatter, SIGCOMM 2014](https://iotwifi.cs.washington.edu/files/wifiBackscatter.pdf), §§3.2–3.4 | An external impedance-switching tag changes the channel of a cooperating Wi-Fi packet source. The receiver extracts tag bits from packet CSI or RSSI; these are not newly generated Wi-Fi payload bits. | Packet RSSI is available. No CSI export is established. A packet-rate RSSI experiment is plausible with an external tag, controlled packet stream, tag clock/preamble, and an independently logged message. RSSI fluctuations alone cannot identify tag bits. |
| [Passive Wi-Fi, NSDI 2016](https://files.usenix.org/s3fs-public/cdn/nsdi16-paper-kellogg.pdf), §§2–5 | A separate powered continuous-wave source illuminates an external digital backscatter tag, which synthesizes 802.11b packets through impedance switching and frequency translation. The paper implements all four legacy b rates. | The stock packet decoder is the useful interface; uncalibrated ADC buffers are unnecessary. Requires an actual tag/baseband implementation and CW exciter, then known-message reception with integrity checks. Ordinary laptop Wi-Fi transmission is an active control, not this tag. |
| [Interscatter, arXiv:1607.04663v1](https://arxiv.org/pdf/1607.04663v1), §§2.2–2.3.3 | A cooperating BLE transmitter supplies specially selected advertising content; an external single-sideband backscatter tag turns the resulting tone into 2–11 Mbps Wi-Fi. Whitening and frequency translation matter. | Candidate Wi-Fi receiver only. The baseline has no HCI controller, so a usable Bluetooth exciter is not established on this laptop. An external controlled BLE source and specialized tag are required. Its 31-byte advertising payload supplies a 248 µs tone window, creating the constraint below. |
| [WEBee, MobiCom 2017](https://experts.umn.edu/en/publications/webee-physical-layer-cross-technology-communication-via-emulation/), author/institution abstract and indexed paper §4 | Carefully chosen **active OFDM Wi-Fi payloads** emulate Zigbee. Published commodity endpoints include Atheros AR2425 and CC2420; USRP supports PHY evaluation. | Potential transmit-side port, requiring a cooperating Zigbee receiver, exact payload/rate control, and verified scrambling/coding/interleaving behavior. Existing b/g capability does not prove portability. No RT3290 emulation implementation or transmission was attempted. The original full PDF URL now returns 404; this pass does not claim a complete source-code port review. |
| [FreeBee, arXiv:1707.02915v1](https://arxiv.org/pdf/1707.02915v1), §§III and VI | Information is encoded by moving periodic beacon times, rather than altering payloads or reflecting a carrier. A cooperating receiver observes energy timing; the paper includes WARP and laptop platforms. | Wi-Fi beacon reception can commission timing measurements, but that is a same-technology control. Wi-Fi-to-Zigbee needs beacon scheduling control and an external RSSI-sampling endpoint. Reverse CTC needs continuous energy timing that the current RT3290 packet/survey interfaces do not establish. Packet RSSI and coarse survey counters are insufficient substitutes. |

The paper descriptions above are source findings. Applying them to RT3290 is an
inference with the explicit gates in the last column. No paper's range, power,
throughput, or packet-error result is adopted as a measurement of this laptop.

## What the receiver actually exposes

[Recorded summary](results/recorded-summary.json) hashes its four existing inputs.
The baseline identifies PCI `1814:3290`, `rt2800pci`, a disconnected internal NIC,
and advertised monitor/b-rate support. The specific 12-window
`sessions/packet-health-and-rates.json` corpus contains 85 records: 66 marked bad
FCS and 19 with the failure flag clear, including 14 at a reported 1 Mbps and five
at 12 Mbps. This establishes earlier packet reception and metadata, not reception
of the other b rates or a tag. The aggregate corpus discarded packet bodies, so
neither FCS recomputation nor known-content validation can be recovered from it.

The pinned upstream Linux reference is
[`e8f897f4afef0031fe618a8e94127a0934896aba` (v6.8)](https://github.com/torvalds/linux/tree/e8f897f4afef0031fe618a8e94127a0934896aba).
It is a reference for the installed Ubuntu `6.8.0-149` driver, not a claim that
their source trees are byte-identical. Relevant code:

- [`rt2800mmio_fill_rxdone`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800mmio.c#L124) propagates the hardware CRC-error flag and processes RXWI.
- [`rt2800_process_rxwi`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L899) supplies rate/mode and packet RSSI. The RSSI conversion collapses available chain values; it is not CSI.
- [`rt2800_config_filter`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L1971) can retain CRC-failed packets. Delivery of arbitrary non-Wi-Fi packets does not follow.
- [`rt2800_probe_hw_mode`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L11700) advertises CCK/OFDM and dBm signal; it does not set `RX_INCLUDES_FCS`. Consequently **appended FCS availability must be commissioned**, and stripped FCS is expected from this reference path.
- [`rt2x00lib_rxdone`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2x00dev.c#L737) initializes the RX descriptor to zero and assigns generic metadata. The inspected MMIO/RXWI path does not populate a receive timestamp. Precise hardware arrival timing is not established by that generic assignment.

No continuous RSSI stream, calibrated I/Q, sample clock, receive passband, tag
conversion loss, receiver sensitivity, or physical carrier-frequency measurement
was established. These remain unknown/null. No link range is estimated.

## Runnable packet and airtime experiment

[experiment.py](experiment.py) uses only Python's standard library and has no
hardware interfaces. [The generated plan](results/known-message.json) contains
the exact 16 PSDUs. Its demonstration nonce is fixed and is suitable only for
offline tests; the live procedure generates a fresh nonce.

The laboratory message is ASCII `RT3290-BACKSCATTER`. Each broadcast no-DS data
frame has a 24-byte MAC header, 8-byte LLC/SNAP header, 25-byte application header
(`RTBS`, version 1, 16-byte run nonce, sequence, length), 18 message bytes, a
4-byte application CRC32, and a 4-byte Wi-Fi FCS: **83 PSDU bytes**. Both CRCs use
the standard reflected CRC32, stored little-endian. Fields in the application
header are little-endian. The application sequence must equal the MAC sequence;
sequences are 0–15. The experimental EtherType is
[`0x88B5`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/include/uapi/linux/if_ether.h#L94).

The airtime model follows the DS/CCK branch of
[`ieee80211_frame_duration`](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/net/mac80211/util.c#L112),
subtracting its 10 µs SIFS term. For PSDU length L including FCS, the modeled PPDU
duration is `192 + ceil(8L/rate_Mbps)` µs with a long preamble, or
`96 + ceil(8L/rate_Mbps)` with a short preamble at 2 Mbps or higher. This excludes
ACK, contention, turnaround, exciter startup, and tag synchronization.

| Rate (Mbps) | Long preamble (µs) | Short preamble (µs) | Fits assumed 248 µs tone? |
| --- | ---: | ---: | --- |
| 1 | 856 | unsupported in this plan | No |
| 2 | 524 | 428 | No |
| 5.5 | 313 | 217 | Short only |
| 11 | 253 | 157 | Short only |

These are calculations, not measured airtimes. A continuous-wave exciter permits
the planned 1 Mbps long-preamble baseline. At an assumed 10 packets/s, its
PPDU-only duty fraction is 0.856%; exciter RF-on time can be much longer. For the
advertising-tone approach, even the 11 Mbps long-preamble frame exceeds the
window by 5 µs. Positive fit leaves unmeasured tag overhead to validate. The
paper's 38-byte 2 Mbps example must not be read as space for our 38 application
bytes: this model fits only 38 **total PSDU bytes** at 2 Mbps with short preamble.

Run from the repository root, fully offline:

```bash
python3 -m unittest discover -s tracks/backscatter -p 'test_*.py' -v
python3 tracks/backscatter/experiment.py demo --output tracks/backscatter/results
python3 tracks/backscatter/summarize_recorded.py
python3 tracks/backscatter/capture_existing.py
tcpdump -nn -vv -e -c 1 -r - < tracks/backscatter/results/synthetic.pcap
```

The last Python command is a dry run. `tcpdump` is an optional independent
container/framing check; stdin also avoids the host's path-access restriction on
the managed worktree. No package installation is needed for the Python tools.

[offline.json](results/offline.json) reports 16 unique valid synthetic packets
among 25 records, with nine distinct rejection/duplicate reasons. The strict
default requires a recomputed Wi-Fi FCS, application CRC, exact nonce/message,
sequence, addresses, channel label, and b-rate metadata.
[stripped-fcs-offline.json](results/stripped-fcs-offline.json) separately exercises
the opt-in `--allow-stripped-fcs` policy: 16 application-valid synthetic packets,
zero recomputed FCSs, and one rejected application CRC. This policy requires
radiotap Flags and a clear bad-FCS bit; it reports **driver-status-only** evidence
when FCS bytes are absent. It never fabricates an FCS. A capture's RF origin and
backscatter causality remain unverified by either policy.

The 18 tests cover airtime bounds, the CRC check vector, stale/wrong messages,
corruption with valid MAC FCS, FCS-policy separation, duplicate/missing sequences,
unsupported headers, malformed/truncated PCAP, endian/time units, aligned extended
radiotap headers, and the bounded recorder using local Unix sockets. All generated
signals and packet captures here are synthetic software fixtures.

## Next evidence gate

[LIVE_EXPERIMENT.md](LIVE_EXPERIMENT.md) gives the coordinator the exact frame
contract, active control, tag/exciter controls, bounded capture command, shared
lock procedure, and recovery checks. No external tag, exciter, or cooperating
Zigbee/BLE endpoint was available or tested in this pass. Hardware setup and RF
validation remain coordinator work.

[sources.json](sources.json) records paper SHA256s, upstream source revision/blob
hashes, reference locations, and the unavailable WEBee PDF. Third-party files
are ignored in `.cache/`. Optional network retrieval is
`python3 tracks/backscatter/fetch_sources.py`; cached integrity checking is
`python3 tracks/backscatter/fetch_sources.py --verify-only`. Neither is needed
to reproduce the offline results.
