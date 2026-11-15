# RT3290 Radio Lab

Firmware reverse engineering and experimental 2.4 GHz receiver capture on the
Ralink RT3290. This repository contains the research notes, original tooling,
recorded device-memory snapshots, recovery records, and offline signal analysis
from a Linux Mint laptop investigation.

**Research streams:** [nine independent capability tracks](research/README.md)
cover Bluetooth, raw BLE, Zigbee/Thread, proprietary radios, other spectra,
sampling, Wi-Fi diagnostics, sensing, and backscatter.

**Active-use results:** [Bluetooth and Wi-Fi service experiments](ACTIVE_USE_CASES.md)
now include debugger-free native BLE reception, accepted BTHome advertising
cycles, and a temporary WPA2 access point with a tested host-local file service.
An owned iPhone completed the 1 MiB wireless roundtrip and Internet relay test
with Cellular Data off. BLE service read/write remains a separate phone gate. Detailed implementations live in the linked draft track PRs.

**Latest investigation:** [sample layout and native precision](LAYOUT_RESEARCH.md)
adds three fresh channel-six controls. Native captures contain small regions
using additional byte precision, and all 29 completed receiver buffers show
stronger candidate-pair correlation within words than across word boundaries.
A controlled offline training-sequence search establishes no packet decode.

**Hardware update:** [21 tuning-probe trials](TUNING_PROBES.md) tested RF8/RF9
settings beyond the Wi-Fi channel table. Fifteen snapshots completed, six trials
failed, and all trials recovered through stock-driver rebind. Nominal frequency
labels are extrapolations; no new-band reception or protocol decode is proven.

**Research focus:** [frontier radio assessment](FRONTIER_RESEARCH.md) covers native
BLE clues in the separate Bluetooth function, Zigbee/proprietary reception,
3D sensing limits, beamforming feedback, backscatter, aircraft, and satellites.
It includes reproducible calculations and validation gates; these research
directions have not been demonstrated on this laptop.

**New:** [six tested practical workflows](PRACTICAL_USE_CASES.md): passive band
surveys, channel ranking, activity logging, receive-health/legacy-rate auditing,
activity-triggered snapshots, and before/after comparison. A reversible receive
precision experiment also produced 255 observed byte levels in forced mode;
its closing native control had 31. The latest controls show mixed native precision.

**Status:** a repeatable one-shot capture path has been demonstrated. The data
appears consistent with ADC/baseband snapshots, but sample rate, I/Q layout,
gain calibration, and physical passband remain unverified. No non-Wi-Fi protocol
has been decoded from these Wi-Fi-side raw buffers, and this is not a continuous
or calibrated SDR. Native BLE advertising reports have been received through the
separate Bluetooth PCI function, as documented in the active-use report.

![Candidate waveforms and normalized spectra from isolated captures](waveform-spectrum.png)

## Findings

| Area | Evidence |
| --- | --- |
| Firmware | 4 KiB image, verified CRC and SHA-256, coherent 8051 startup and command paths |
| Firmware interface | 21 host-command table entries, including internal-RAM and XDATA byte-read handlers |
| Receiver capture | Successful isolated trials with 32 KiB snapshots; corpus and recovery records verified offline |
| Tuning | Channels 1, 6, and 11 tested; RF8/RF9/RF11 retained across shutdown/wake in the final three trials |
| Isolation | Network-core shutdown, native driver suspend, PCI bus mastering disabled during capture, mandatory stock-driver rebind |
| Recovery | Helper unloaded and normal management restored after every isolated trial |
| Signal analysis | Signed-byte distributions, candidate waveforms, normalized spectra, and repetition searches |
| Open questions | I/Q mapping, sample clock, circular ordering, gain, calibrated bandwidth, and protocol decoding |

The internal RT3290 exposes ordinary 2.4 GHz Wi-Fi channel centers through Linux.
The separate USB adapter provides normal 5 GHz Wi-Fi. Its raw-sample interface
was not investigated. No FM, sub-GHz, GSM, or 5G cellular receiver was established.

Start with the [consolidated capability report](capability-report.txt) for the
evidence, limitations, references, and potential uses. BLE, Zigbee/Thread, and
proprietary 2.4 GHz signals through Wi-Fi-side samples are research possibilities
after calibration, not demonstrated decoders.

## Reproduce the offline analysis

These commands read recorded files; they do not access hardware or require root.
The recorded environment used Python 3.14. The dependency versions are preserved
in [requirements-signal.txt](requirements-signal.txt).

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-signal.txt
python tools/verify_evidence.py
python analyze_captures.py
python signal_analysis.py
python -m unittest discover -s tests -v
```

The last command writes `signal-analysis.json`, `candidate-spectrum.csv`, and
`waveform-spectrum.png`. Frequency is normalized to cycles per hypothesized
sample; the software does not invent a sampling rate or label uncalibrated data
in hertz or dBm. Generated JSON uses repository-relative paths.

## Firmware analysis

The expected firmware is identified in [firmware-manifest.json](firmware-manifest.json).
Supply the installed firmware locally; the proprietary image and generated
disassembly are not bundled. `dis51` is needed to generate the assembly listing.

```bash
python tools/prepare_firmware.py --source /lib/firmware/rt3290.bin.zst
python analyze_firmware.py
```

The preparation step verifies the expected SHA-256, size, and CRC and writes
ignored `rt3290.bin` and `rt3290.hex` files. The analyzer writes the host-command
map and an assembly listing with inline switch data marked. Indirect control
flow remains only partly reconstructed.

Upstream source URLs and hashes are recorded in
[references.json](references.json). Optional local copies can be obtained with
`python tools/fetch_references.py`; they are saved under ignored `references/`.
Upstream and vendor sources retain their own licenses.

## Hardware capture prototype

The tested machine used an AMD A8-4500M, 8 GB RAM, Linux Mint 22.3, kernel
`6.8.0-149-generic`, and PCI device `1814:3290` at `0000:02:00.0`, interface `wlo1`.
The snapshot helper is specific to that setup and running-driver layout.

```bash
make -j2 -C locked-capture
sudo python3 locked-capture/supervise_capture.py --channel 11
```

The supervisor verifies live BTF offsets, PCI identity, and that the internal
card is disconnected. It creates a temporary monitor, loads the helper, records
one snapshot, unloads the helper, and rebinds the stock driver on success or
failure. Raw snapshot channel choices are 1, 6, and 11; passive surveys also
exercised channels 1–13. It does not install a boot
module or replace firmware or EEPROM contents.

**This is a hardware research prototype.** Earlier direct userspace capture
caused a driver mailbox error. Use the supervisor for the isolated path; a
standalone module load/read bypasses its validation and required recovery.
Neither userspace timeouts nor cleanup code can guarantee recovery from an
arbitrary kernel deadlock. Do not treat the recorded BTF offsets as portable
across kernel or driver changes.

`capture_probe.py` and `passive_survey.py` preserve earlier experiments.
`capture_probe.py` is the superseded, unsynchronized prototype and is not the
recommended hardware path. No hardware experiment runs automatically during
verification or offline analysis.

## Repository map

| Path | Contents |
| --- | --- |
| `locked-capture/` | Kernel helper source, build recipe, BTF offsets, and capture supervisor |
| `locked-capture/runs/` | Twelve isolated trials with before/after buffers, complete snapshots, and recovery metadata |
| `rf-probe-runs/`, `TUNING_PROBES.md` | Separate tuning hypotheses, successful snapshots, failed-trial evidence, and conclusions |
| `capture-runs/` | Earlier controlled userspace experiments, including receiver-off and FEQ controls |
| `hardware/rt2x00lib-btf.txt` | Running-module type layout used in the investigation |
| `dispatch-map.json` | Extracted firmware command tables |
| `evidence-manifest.json` | Byte counts and SHA-256 hashes for preserved evidence |
| `tools/verify_evidence.py` | Offline hash, snapshot-format, capture-result, and recovery verification |
| `signal_analysis.py` | Offline signal hypotheses and scientific plots |
| `FRONTIER_RESEARCH.md`, `frontier_feasibility.py` | Source-backed feasibility assessment and conditional engineering models |
| `LAYOUT_RESEARCH.md`, `analyze_layout.py`, `waveform_layout.py` | Byte-layout hypotheses, native precision regions, and controlled legacy OFDM training search |
| `findings.txt`, `second-pass-findings.txt`, `third-pass-findings.txt` | Historical research passes |
| `capability-report.txt` | Consolidated findings, capabilities, limitations, and references |

The recorded `module_sha256` values identify the exact experimental binaries.
Kernel build outputs are excluded; a new build can have a different binary hash.
Raw buffers are unclassified device memory, not validated I/Q recordings.
Historical reports may reference local/generated files omitted from the repository.

## Next research steps

1. Calibrate sample clock, component order, gain, and frequency orientation
   against a known waveform.
2. Establish the capture-buffer pointer units, chronology, and usable passband.
3. Validate burst detection and a selected in-band modulation with that reference.
4. Investigate continuous capture only after its resource ownership and recovery
   can be made reliable.

## License

Original project code is licensed under **GPL-2.0-only**; see [LICENSE](LICENSE).
Referenced firmware and third-party source code retain their respective licenses.
No license grant over third-party material is implied by this repository.
