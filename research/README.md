# Independent radio capability streams

The coordinator maintains [the registry](streams.json); each track has a
separate task, worktree, branch, and evidence folder. First passes use read-only
hardware inspection and offline work. Shared-radio experiments are scheduled
centrally under [the stream rules](STREAM_RULES.md).

All nine initial passes have been delivered as separate draft PRs. The
coordinator reran **165 focused tests** across the latest track versions,
including the Bluetooth live-follow-up and register-observer regressions.
Another **16 tests** cover the separate offline Bluetooth gate study, for
**181 passing tests** across these versions. Detailed code and evidence are
published in the linked PRs; this branch maintains their registry.

| Completed pass | Result | Draft PR |
| --- | --- | --- |
| Native Bluetooth | Temporary measured-state import exposes LE; ten advertising reports received in a ten-second passive window; recovery passed | [#11](https://github.com/bnelabs/rt3290-radio-lab/pull/11) |
| Raw BLE | Published-vector validator and synthetic receiver; bounded search of three recorded buffers found no accepted frame | [#8](https://github.com/bnelabs/rt3290-radio-lab/pull/8) |
| Zigbee / Thread | Standard chip/frame validator and coherent synthetic waveform reference; raw-radio reception untested | [#10](https://github.com/bnelabs/rt3290-radio-lab/pull/10) |
| Proprietary GFSK | Bounded ESB parser checked against published vectors and an independent decoder | [#5](https://github.com/bnelabs/rt3290-radio-lab/pull/5) |
| Other spectra | All 21 old tuning trials reconciled; chip-specific constraints and separate USB bands documented | [#7](https://github.com/bnelabs/rt3290-radio-lab/pull/7) |
| Sampling | Word-local dependence persists across controls; 23 address-order models do not resolve timing/layout | [#12](https://github.com/bnelabs/rt3290-radio-lab/pull/12) |
| Wi-Fi diagnostics | Auditor checks 82 saved windows and exposes counter, FCS-policy and comparison limits | [#6](https://github.com/bnelabs/rt3290-radio-lab/pull/6) |
| Sensing | Read-only observables and offline VHT parser; 31 integrity-checked reports in a published reference capture | [#9](https://github.com/bnelabs/rt3290-radio-lab/pull/9) |
| Backscatter | Known-message validator and timing model; external tag/exciter requirements specified | [#13](https://github.com/bnelabs/rt3290-radio-lab/pull/13) |

The [verified passive BLE result](https://github.com/bnelabs/rt3290-radio-lab/blob/b3a84f5a63c80574913f3fb9b4aa65efcad77c56/tracks/bluetooth-native/PASSIVE_BLE.md)
is **ten advertising reports in a ten-second window**, with reported RSSI from
**−85 to −64 dBm**. Ten distinct reported addresses are not a physical device
count. Parameter setup, scan enable and disable all succeeded; BlueZ's separate
decoder agrees with the count and RSSI. All eight recovery checks passed, with
no USB roam, HCI failure or sync timeout logged in that trial. Raw third-party
broadcast details remain local; the public evidence contains aggregates and hashes.

This uses an explicit temporary import of measured ASIC version `0x32900015`
and its vendor-derived LE flag into the original helper's adapter memory. The
original helper file/firmware stays unchanged. It exposes the Bluetooth 4.0
profile and successful LE information replies. A permanent driver/helper fix,
controlled-message comparison, independent RF CRC, range and reliability are
still unverified. An earlier import-only trial recorded a USB AP roam of unknown
cause; final-state recovery does not establish uninterrupted connectivity.

The initial two-instruction candidate stopped safely after exposing a wrong
startup assumption: kernel and helper have separate state, and kernel event 3
does not transfer the ASIC decision. The [corrected offline study](https://github.com/bnelabs/rt3290-radio-lab/pull/14)
now checks 40 cases, including four actual event-path models; its earlier 36
seeded cases remain conditional function experiments. A first scan procedure
also stopped on redundant idle-disable rejection. The successful procedure
requires observed idle state before setting passive parameters.

| Practical use | Evidence and remaining work |
| --- | --- |
| Passive BLE activity and signal summaries | Ten live reports; packet-type/length counts and RSSI summary available in the temporary lab setup |
| Debugging known beacons and advertised sensor values | Receive path demonstrated; needs a known transmitter/message and format-specific parsing |
| Wi-Fi channel/activity and receive-health diagnostics | Existing utilities plus auditor for 82 saved measurement windows |
| Coarse proximity or location comparisons | RSSI is observable; controlled repeated measurements and calibration still needed |
| Zigbee/Thread, proprietary telemetry, other bands, backscatter and spatial sensing | Offline tools and constraints documented; live protocol results still unverified |

The common Wi-Fi-side raw-capture gate remains independent sample-clock, layout
and RF-reference calibration. Native BLE reception does not establish these
other radio capabilities.

| Stream | Uses covered | First discriminating result |
| --- | --- | --- |
| [Native Bluetooth](../tracks/bluetooth-native/README.md) | Ordinary Bluetooth, passive LE advertising through the Bluetooth function | Build/inspect a transport compatible with this kernel; identify the real controller feature query path |
| [Raw BLE](../tracks/ble-waveform/README.md) | BLE beacons and owned sensor telemetry through Wi-Fi-side samples | Independently checked advertisement framing, whitening and CRC, then synthetic waveform validation |
| [Zigbee / Thread](../tracks/zigbee-thread/README.md) | 2.4 GHz 802.15.4 reception and sensor frames | Checked chip/symbol mapping and frame FCS; bounded offline receive experiment |
| [Proprietary GFSK](../tracks/proprietary-gfsk/README.md) | Compatible 2.4 GHz telemetry and nRF24-like links | Select one protocol and validate known frame/address/CRC vectors |
| [Other spectra](../tracks/spectrum/README.md) | RF tuning, sub-GHz, aircraft, satellite, and the separate 5 GHz adapter | Trace chip-specific tuning/dividers/filter limits and define independent frequency/reception tests |
| [Sample decoding](../tracks/sampling/README.md) | Capture format, clocks, buffer chronology, gain, continuous acquisition | Discriminate word/lane timing models using existing buffers and a controlled calibration design |
| [Wi-Fi diagnostics](../tracks/wifi-observatory/README.md) | Channel ranking, activity logging, receive health, rate audit, follow-up snapshots, before/after comparisons | Extend the existing tested utilities with reproducible measurements and meaningful controls |
| [Sensing](../tracks/sensing/README.md) | RSSI maps, motion, multipath, CSI, beamforming feedback, Doppler, and 3D feasibility | Identify actual observables and deliver a labeled measurement/parser workflow with validation gates |
| [Backscatter / cross-technology](../tracks/backscatter/README.md) | Wi-Fi backscatter reception and cross-radio signaling | Specify the missing tag/exciter/endpoints and check receiver/protocol constraints quantitatively |

`hardware/streams-baseline.json` records the starting hardware state. It confirms
two Wi-Fi PHYs and the separate `1814:3298` Bluetooth PCI function. The Bluetooth
function has no bound driver, no HCI controller is exposed, and the out-of-tree
`rtbth` module is not installed. This is a transport/software starting point;
it does not establish the controller's actual LE feature set.

The same inventory shows a useful distinction between the Wi-Fi devices. The
internal `rt2800pci` PHY advertises 2.4 GHz operation and monitor mode. The USB
`rtw_8821au` PHY advertises both 2.4 and 5 GHz operation, monitor mode, and SU/MU
beamformee capabilities with one VHT stream. These driver capabilities provide
a separate beamforming-feedback research lead; no feedback capture or sensing
result is established by this inventory.

Reproduce the read-only inventory with
`python3 tools/inventory_radios.py --output /tmp/rt3290-radio-inventory.json`.

The original sample-layout research remains in [LAYOUT_RESEARCH.md](../LAYOUT_RESEARCH.md).
Existing practical functions remain in [PRACTICAL_USE_CASES.md](../PRACTICAL_USE_CASES.md).
