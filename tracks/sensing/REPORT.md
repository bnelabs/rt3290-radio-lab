# Sensing first pass — 2026-11-15

The RT3290 currently provides packet-power and channel-activity observables,
not a validated CSI, Doppler or 3D interface. The separate USB adapter advertises
5 GHz monitor and beamformee capabilities, but its installed source gives a
specific reason not to infer working feedback generation from those flags.
An offline VHT SU feedback parser works on a pinned published recording.
**No local feedback reception, controlled motion, multipath estimate or spatial
reconstruction was demonstrated in this pass.**

## What was observed, and on which radio

| Observable | Internal RT3290 | Separate USB RTL8811AU / Archer T2U Nano |
| --- | --- | --- |
| Bound driver, read-only sysfs | `rt2800pci`, PCI `1814:3290` | `rtw_8821au`, USB `2357:011e` |
| Current configuration | Managed, disconnected, `phy4`, no current channel reported | Managed, connected, `phy0`, primary 5200 MHz, width 80 MHz, center 5210 MHz |
| Advertised PHY | 2.4 GHz, HT MCS 0–7/32; monitor | 2.4/5 GHz; one VHT stream; monitor; SU/MU Beamformee |
| Station signal query in this pass | Empty: RSSI is absent, not zero | One peer; cached signal, signal average, chain signal, receive counters |
| Survey query in this pass | 13 historical channel-counter rows; all marked `[in use]` by the driver | Successful empty output: occupancy is unavailable, not zero |
| Per-subcarrier complex CSI | No interface established | No interface established |
| VHT feedback reception | Not a 5 GHz/VHT capture path | Advertised monitor path; not exercised, and not established on the current managed link |
| Raw snapshot sampling/coherence | Sample rate, layout, ordering, gain and phase coherence remain unknown | No raw-sample interface investigated |

Evidence: [RT3290 read-only snapshots](results/rt3290-readonly.jsonl),
[USB read-only snapshots](results/usb-readonly.jsonl), and the coordinator's
[baseline](../../hardware/streams-baseline.json). The snapshots contain command
arguments, return codes, hashes of unedited command output, tool hashes, query
durations and kernel/driver context. They omit SSIDs and raw station MACs;
`peer_sha256` is a stable grouping key, **not anonymization**. The baseline has
full PHY capability text. Queries were sequential, not atomic. A stable pair of
`iw info` results cannot exclude an intervening channel excursion.

The two USB snapshots showed 65 additional RX packets and a 4 dB change in
reported last-packet signal. This is an ordinary driver observation with no
scene or motion labels. Last-packet RSSI can vary with packet selection,
interference, transmitter power, rate, AGC and traffic; it is not motion evidence.
See [USB differences](results/usb-difference.json). `valid` in these difference
files refers to the **CCA counter difference only**, independently of station
fields. Both live CCA differences correctly remain invalid/null.

## Driver and implementation evidence

Exact remote file revisions, sizes, SHA-256 values and download URLs are in
[sources.json](sources.json). Remote source files and the external pcap are
ignored in `.cache/`. Installed source/module hashes are in
[local-source-audit.json](results/local-source-audit.json). The local DKMS tree
has no Git metadata; source/binary correspondence was **not verified**. Linux
v6.8 below is upstream reference source, not asserted to match Ubuntu's complete
running `6.8.0-149-generic` source.

* [`rt2800_agc_to_rssi` and `rt2800_process_rxwi`](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L855)
  convert descriptor RSSI using EEPROM offsets and LNA gain, then export the
  maximum of descriptor-chain values as one RSSI value. For RT3290 this does not
  create extra receive chains. Rate/mode, GI and width are descriptor metadata;
  this receive path does not export a complex channel vector. Calibration error
  and packet selection remain relevant to comparing RSSI across devices.
* [`rt2800_get_survey`](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L12280)
  exposes millisecond active/busy/extension-busy totals. Its `IN_USE` assignment
  tests the global off-channel state rather than checking whether the returned
  channel is current. This explains why the flag alone cannot identify a tuned
  channel in the observed multi-row RT3290 dump. `rt2800_update_survey` reads
  hardware counters into software totals: ordinary query access is read-only
  from userspace but can consume clear-on-read counter state in the driver.
* Installed `/usr/src/rtw88-0.6/main.c:1699` (`rtw_init_vht_cap`) sets SU/MU
  beamformee bits. In the same local tree, `rtw8821a.c:860` has
  `config_bfee = NULL`, `cfg_csi_rate = NULL`, and the hardware spec has
  `csi_buf_pg_num = 0` and no explicit beamformer-slot counts. `support_bf` reads
  `Y`, but this is insufficient to establish working sounding responses or
  host-visible CSI. It is evidence of an implementation gap worth testing, not
  a proof that no firmware path could ever produce a report.
* Installed `rx.c:204` (`rtw_rx_fill_rx_status`) supplies power, per-chain power,
  frequency, rate, width and `tsf_low` packet timing to mac80211. When PHY status
  is absent it sets `RX_FLAG_NO_SIGNAL_VAL`. Timing metadata is not carrier phase
  and does not synchronize this adapter with the RT3290. The local
  `mac80211.c:286` filter implementation accepts monitor-related flags, but the
  local ops table has no `get_survey` callback. That agrees with an empty USB
  survey query; it does not prove a hardware CCA counter is impossible to access.
* [Wi-BFI at `47ca7f842d6efdff2f83b981a7c119327e8dc2d6`](https://github.com/kfoysalhaque/Wi-BFI/tree/47ca7f842d6efdff2f83b981a7c119327e8dc2d6)
  reconstructs feedback matrices from 802.11ac/ax traces using Pyshark/tshark and
  explicit transmitter geometry/codebook assumptions. Its capture shell script
  is not run here. Our narrow parser derives fields and size checks from the
  [Wireshark v4.4.0 dissector](https://gitlab.com/wireshark/wireshark/-/blob/v4.4.0/epan/dissectors/packet-ieee80211.c#L15577),
  and action/category identifiers from [Linux's 802.11 definitions](https://github.com/torvalds/linux/blob/v6.8/include/linux/ieee80211.h#L3683).
* [BFMSense](https://www.usenix.org/conference/nsdi24/presentation/yi) demonstrates
  sensing from feedback matrices in its own experimental system. Its results
  motivate this track; they are not laptop results. Feedback matrices are
  quantized spatial information rather than arbitrary raw I/Q or full CSI.
  [Nexmon CSI's supported devices](https://github.com/seemoo-lab/nexmon_csi#nexmon-channel-state-information-extractor)
  are specific Broadcom chips; its ready-made firmware path does not list either
  local adapter.

Reinspect installed artifacts without changing hardware:

```bash
rg -n 'rtw_init_vht_cap|BEAMFORMEE_CAPABLE' /usr/src/rtw88-0.6/main.c
rg -n 'config_bfee|cfg_csi_rate|csi_buf_pg_num|bfer_.*max' /usr/src/rtw88-0.6/rtw8821a.c
rg -n 'get_survey|configure_filter' /usr/src/rtw88-0.6/mac80211.c
```

## Concrete offline and read-only tooling

[measure.py](measure.py) uses only the Python standard library. It issues a fixed
allowlist of `iw info`, `iw phy info`, `iw station dump` and `iw survey dump`
queries, plus sysfs/proc reads. It never scans, changes interfaces or channels,
loads modules, creates packet sockets or transmits. Signal, average signal and
chain values stay separate. Unknown physical sample rate, I/Q layout, coherence,
coordinates and motion labels remain null. Query failures and empty successful
outputs stay distinct.

Offline differences require matching boot, radio label, device, driver,
interface, channel/mode/width and increasing monotonic time. CCA is computed only
from the current channel reported by `iw info`, not historical `[in use]` flags.
Missing, reset, duplicate, stale and impossible counters yield null occupancy.
Station comparisons stay per peer/association; absent association time, RX
counter reset or no new RX packets suppresses signal changes. Even a nonzero RX
count cannot guarantee that the driver's RSSI is new or identify which packet
updated it. No statistical detection or localization is performed.

[feedback.py](feedback.py) reads **offline pcapng enhanced-packet blocks with
radiotap**, checks framing, CRC-32 when the FCS is present, VHT Action / Action No
Ack category 21/action 0, MIMO controls, codebook, subcarrier count and exact report
size. It conservatively excludes MAC-fragmented, protected, segmented and MU
reports. Missing FCS stays a structural candidate; it cannot count as an
integrity-verified report. The parser does not reconstruct angles or V matrices,
parse HE feedback, reassemble fragments, deduplicate retries, estimate sounding
cadence, or identify a person/scene. Width code 3 cannot distinguish contiguous
160 MHz from 80+80 MHz. Radiotap's frequency is driver metadata and is the primary
channel; it is not a measured RF center or echo delay.

| Evidence class | Result | Meaning and limit |
| --- | --- | --- |
| Original deterministic synthetic fixture | One accepted report; CRC corruption, absent FCS, bad-FCS flag, fragment and short report rejected/qualified | Parser controls only; no RF signal generated or received |
| Pinned third-party Wi-BFI `11ac_SU_3x1_40.pcapng` | 631 packets; 31 pass FCS and report-size checks; 600 excluded for nonzero MAC fragment numbers | Those 31 are full 3-row/1-column SU reports, width code 1, 108 subcarriers. Capture radiotap primary is 5745 MHz. No local reception or motion labels |
| Preserved RT3290 observatory session | 12 valid counter windows, 714/6052 ms busy (11.7978%); median of window RSSI medians −73 dBm, range −78…−49 dBm | Mixed traffic at 2437 MHz, no fixed peer/scene; 66/85 records flagged bad FCS. RSSI includes those records. The 19 upstream “valid FCS” labels only mean bad-FCS flag absent; raw bytes unavailable for independent CRC checking |
| This pass's read-only inventory | Internal RSSI absent; USB cached RSSI present; neither has a usable current-channel CCA difference | Inventory and driver observability, not a sensing experiment |

Results: [synthetic](results/feedback-synthetic.json),
[published recording](results/feedback-recorded.json),
[historical replay](results/historical-observatory.json).
Input and tool hashes are in each output. Third-party raw traces/driver trees are
not committed; the synthetic fixture is original test data.

From the repository root, offline reproduction needs Python 3 only (fetching
references is the optional network step):

```bash
python3 tracks/sensing/fetch_sources.py
python3 -m unittest discover -s tracks/sensing/tests -v
python3 tracks/sensing/fixtures.py tracks/sensing/.cache/synthetic-feedback.pcapng
python3 tracks/sensing/feedback.py tracks/sensing/.cache/synthetic-feedback.pcapng --evidence-kind synthetic_fixture
python3 tracks/sensing/feedback.py tracks/sensing/.cache/11ac_SU_3x1_40.pcapng --evidence-kind third_party_recording
python3 tracks/sensing/replay_recorded.py
bash -n tracks/sensing/coordinator_capture.sh
```

Read-only snapshot example (no setup, root or radio changes):

```bash
python3 tracks/sensing/measure.py observe --interface wlo1 --radio-label internal-rt3290
python3 tracks/sensing/measure.py observe --interface wlxd03745071a6d --radio-label usb-rtl8811au
```

For `measure.py diff`, give two individual JSON snapshot files. `observe --count`
writes JSONL; select individual lines into separate files first. Do not mix
snapshots from independent radios. Read-only queries still have latency and
ordinary associated networking continues in the background.

## Establishing repeatable sensing

**RSSI mapping:** measure surveyed positions and antenna orientations externally;
record position uncertainty, fixed peer, frequency/width, transmitter power,
packet/rate mix, RX count and RSSI freshness. No position can be recovered from a
single RSSI value without a separately validated propagation model. Keep each
radio's calibration and links separate. The present corpus has no positions and
therefore cannot be turned into an attenuation map.

**Motion / multipath:** use an owned fixed transmitter/receiver, fixed channel and
antenna arrangement, synchronized independent ground truth and randomized,
repeated empty/still/moving blocks on multiple days. Establish stationary
variance and packet-loss/interference controls first. Predeclare a score and
threshold from training blocks, then report held-out false-alarm rate, detection
rate, confidence intervals and sensitivity to traffic/power changes. No thresholds
or motion labels are learned from the current unlabeled corpus. RSSI may show a
repeatable attenuation change but cannot uniquely attribute it to a reflection
or locate its source. Multipath characterization needs calibrated complex CSI
across subcarriers or validated known-preamble channel estimates, with CFO/SFO,
AGC, packet timing and phase-offset controls.

**Doppler:** a frequency shift requires a coherent complex time series and known
times across observations. RSSI polling and an isolated uncalibrated device-memory
buffer do not supply this. In a bistatic link Doppler depends on both path
projections, so even a measured shift does not uniquely imply speed without
geometry. For a conditional monostatic model, `f_D = 2v/λ`; at 0.5 m/s the maximum
radial shift is about 8.1 Hz at 2.437 GHz or 17.3 Hz at 5.2 GHz. These are planning
calculations, not measured shifts. Need a calibrated clock, adequate coherent
observation time/cadence and stationary reference to separate oscillator drift
from motion. Software timestamps from two independent NICs do not establish a
shared LO or phase-coherent array.

**3D / echo range:** neither local interface provides calibrated delay, azimuth
and elevation. One stationary receive chain is insufficient for a general scene
of multiple unknown reflectors. Need known transmitter/receiver geometry, a
calibrated multi-antenna aperture or controlled spatial scan plus coherent
reference, synchronization and enough bandwidth. Conditional monostatic ordinary
delay resolution `c/(2B)` is 7.49 m at 20 MHz or 3.75 m at 40 MHz; actual effective
bandwidth remains unknown. Precision in fitting one known target is different
from resolving multiple reflectors. See the primary [TI radar discussion](https://www.ti.com/lit/wp/spyy005a/spyy005a.pdf)
and [WiTrack's custom FMCW/antenna system](https://witrack.csail.mit.edu/witrack-paper.pdf).
No imaginary scene coordinates or 3D plot is supplied.

## Next live feedback gate — coordinator only, not executed

The existing USB adapter remains the active network link. Its managed data path
does not constitute a promiscuous 802.11 management-frame capture. This first
pass cannot validate 5 GHz feedback reception without crossing the interface
mutation boundary. Merely reading a beamformee flag or a `support_bf` parameter
cannot answer whether reports actually appear on this link. A same-channel
monitor VIF on the USB adapter is a possible later coordinated experiment
(the software monitor mode is advertised), but adding it changes interface
configuration and its reception/link reliability are untested. It is not run
in this pass.

Use an **additional dedicated idle monitor adapter**, an owned AP with multiple
transmit antennas and an owned beamformee known to support sounding. A one-stream
beamformee can still report an AP's multi-row channel direction; one stream does
not by itself mean the feedback has no angles. The matrix's dimensions describe
the sounded link, not the sniffer's antenna count. Capturing a third party's
feedback also does not require the sniffer itself to generate feedback. Conversely,
the local USB adapter's incomplete beamformee callbacks weaken the proposal to
use this laptop as the sounding participant without a separate validation.

[coordinator_capture.sh](coordinator_capture.sh) is an executable **future**
30-second passive capture/recovery plan, syntax-checked only. It requires
`dumpcap` already available and a separate third PHY with no interfaces; neither
prerequisite is established here. Provisioning that idle capture adapter is a
separate coordinator task. It locks the shared absolute git-common-dir lock,
refuses either original PHY and any busy/preconfigured spare, snapshots both
original interfaces, creates/tunes only `sensingmon` on the spare, records pcapng,
deletes the temporary monitor on exit/signals, and verifies original association
identity/frequency and the internal card's disconnected state before releasing
the lock. No modules, NetworkManager settings or boot files are touched.

```bash
# FUTURE COORDINATOR ONLY: after provisioning a separate idle phyN.
# Run from the repo root; output is ignored and may contain network traffic.
sudo bash tracks/sensing/coordinator_capture.sh phyN wlxd03745071a6d wlo1 tracks/sensing/.cache/owned-feedback.pcapng
python3 tracks/sensing/feedback.py tracks/sensing/.cache/owned-feedback.pcapng --evidence-kind coordinated_live_capture
```

Before execution the coordinator must confirm the expected primary 5200 MHz /
80 MHz / 5210 MHz-center link and spare hardware's channel support; the example
is not permission to retune the existing USB adapter. If setup/capture/recovery
fails, stop, inspect the before/after snapshots and original interfaces, and
manually remove only `sensingmon` on the spare if cleanup failed. Do not rebind or
reconfigure the active USB adapter as recovery. Retain the shared lock through
any manual cleanup and final state checks; if the script has already exited,
reacquire it before manual cleanup. As with any userspace trap, SIGKILL or a
kernel hang cannot guarantee automatic cleanup.

Require complete integrity-checked known-peer reports, valid dimension/codebook
interpretation, independent Wireshark/Wi-BFI comparison, deduplication and enough
repeatable report cadence before calling the stream usable for sensing. No
reports in a short passive window may mean no sounding occurred, receiver
filtering or a parser limitation; it does not prove absent hardware support.
Then conduct labeled stationary/motion controls. The supplied parser accepts
only SU unsegmented reports; an owned MU/HE or fragmented trace needs a different
validated decoder rather than relaxing these checks.

## First-pass verification and state

Focused tests cover CRC failure, absent FCS, invalid/reserved controls, protection,
fragmentation, truncation, extended radiotap alignment, pcapng endianness/sections,
counter resets, missing/duplicate counters, channel/device separation, stale
signal handling and the fixed read-only query allowlist. The downloaded corpus
has its own hash-pinned regression. The synthetic fixture is reproducible from
`fixtures.py`. No driver build was necessary: the delivered tools are offline
Python plus an unexecuted coordinator shell plan.

The original USB association and internal disconnection were retained. No module
load/unload, binding, scan, tuning, packet capture, transmission command or system
installation was performed in this pass. Earlier evidence and the shared
manifest remain unchanged. Verification commands and final read-only state are
recorded in [verification.json](results/verification.json).
