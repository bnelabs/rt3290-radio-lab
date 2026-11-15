# Independent radio capability streams

The coordinator maintains [the registry](streams.json); each track has a
separate task, worktree, branch, and evidence folder. First passes use read-only
hardware inspection and offline work. Shared-radio experiments are scheduled
centrally under [the stream rules](STREAM_RULES.md).

All nine initial passes have been delivered as separate draft PRs. The
coordinator reran **144 focused tests** across the latest track versions,
including the Bluetooth live-follow-up and register-observer regressions.
Another **13 tests** cover the separate offline Bluetooth gate study, for
**157 passing tests** across these versions. Detailed code and evidence are
published in the linked PRs; this branch maintains their registry.

| Completed pass | Result | Draft PR |
| --- | --- | --- |
| Native Bluetooth | Temporary controller answered three local queries; measured ASIC revision passes vendor LE check, but original helper disables LE; recovery passed | [#11](https://github.com/bnelabs/rt3290-radio-lab/pull/11) |
| Raw BLE | Published-vector validator and synthetic receiver; bounded search of three recorded buffers found no accepted frame | [#8](https://github.com/bnelabs/rt3290-radio-lab/pull/8) |
| Zigbee / Thread | Standard chip/frame validator and coherent synthetic waveform reference; raw-radio reception untested | [#10](https://github.com/bnelabs/rt3290-radio-lab/pull/10) |
| Proprietary GFSK | Bounded ESB parser checked against published vectors and an independent decoder | [#5](https://github.com/bnelabs/rt3290-radio-lab/pull/5) |
| Other spectra | All 21 old tuning trials reconciled; chip-specific constraints and separate USB bands documented | [#7](https://github.com/bnelabs/rt3290-radio-lab/pull/7) |
| Sampling | Word-local dependence persists across controls; 23 address-order models do not resolve timing/layout | [#12](https://github.com/bnelabs/rt3290-radio-lab/pull/12) |
| Wi-Fi diagnostics | Auditor checks 82 saved windows and exposes counter, FCS-policy and comparison limits | [#6](https://github.com/bnelabs/rt3290-radio-lab/pull/6) |
| Sensing | Read-only observables and offline VHT parser; 31 integrity-checked reports in a published reference capture | [#9](https://github.com/bnelabs/rt3290-radio-lab/pull/9) |
| Backscatter | Known-message validator and timing model; external tag/exciter requirements specified | [#13](https://github.com/bnelabs/rt3290-radio-lab/pull/13) |

The coordinator's first live Bluetooth trial exposed a **Bluetooth 2.1** profile
through the original helper, with no LE support exposed. Three local information
reads succeeded; the LE feature query returned Command Disallowed. All eight
baseline recovery checks passed. The helper's unconditional LE-flag clear was
then [validated offline](https://github.com/bnelabs/rt3290-radio-lab/pull/14)
in 36 emulated cases with hardware paths stubbed.

A second original-helper trial
[measured the Bluetooth ASIC register](https://github.com/bnelabs/rt3290-radio-lab/blob/a945aaf01929111f7c38d382fbb3dcbc17dd9286/tracks/bluetooth-native/ASIC_QUERY.md)
as **`0x32900015`**, above the vendor source's LE revision threshold `0x0011`.
The original helper still rejected the LE query, and all eight recovery checks
passed again. This supports a state-preserving software experiment; no patched
helper or physical BLE operation has been demonstrated.

No new on-air Bluetooth/BLE/Zigbee reception, out-of-band reception, continuous
raw stream or spatial sensing result is established. The common raw-capture
gate remains independent sample-clock, layout and RF-reference calibration.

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
