# Frontier radio research: what this hardware can support

Assessment dated 2026-11-14. This pass adds source research, read-only hardware
inventory, and reproducible engineering calculations. It does **not** demonstrate
a new protocol decoder, radar image, satellite reception, or continuous sampling.
Earlier working observatory tools remain in [PRACTICAL_USE_CASES.md](PRACTICAL_USE_CASES.md).

Subsequent hardware experiments are recorded in [TUNING_PROBES.md](TUNING_PROBES.md):
21 trials tested synthesizer settings beyond the normal channel table, including
nominal BLE advertising centers. Those trials do not establish a new RF band or
BLE decoding; they add a separate experimental tuning path to this earlier plan.

The RT3290 has a credible role in experiments beyond network diagnostics. The
strongest paths are its dormant Bluetooth function, calibrated in-band waveform
reception, and receiving purpose-built Wi-Fi backscatter tags. General 3D imaging
needs measurements that the present software does not expose. Aircraft ADS-B is
outside the established RF path. Satellite reception depends on an exact mission
and downlink; the label “S-band” alone is insufficient.

## Evidence and feasibility

| Direction | Present evidence | Engineering assessment |
| --- | --- | --- |
| Native BLE on Bluetooth PCI function | Function `1814:3298` exists, no driver bound, no HCI controller; source contains LE registers | Investigate controller/firmware support before building a Wi-Fi-side decoder |
| BLE through Wi-Fi-side capture | Receiver-dependent 32 KiB buffers; format/clock unknown | Plausible in-band research; no packet decoded |
| Zigbee / Thread 2.4 GHz PHY | Frequency overlap; no O-QPSK decoder demonstrated | Plausible after calibration; long packets exceed likely snapshot durations |
| Proprietary 2.4 GHz GFSK | Frequency overlap for some channels/protocols | Target one known transmitter and packet format; no universal decoder |
| Multipath / channel impulse response | Raw snapshot mechanism; no validated preamble or CSI extraction | Potential foundation for sensing after waveform validation |
| Motion / Doppler / vibration | Normal packet RSSI exists; raw phase continuity not established | Controlled RSSI experiments possible; precision coherent sensing remains unproved |
| RF attenuation map / tomography | Packet reception and RSSI | Can collect spatial measurements with known positions; geometry reconstruction needs multiple paths and ground truth |
| 3D echo map / synthetic aperture / holography | One Wi-Fi receive chain; no coherent spatial reference or validated echo timing | Present stack cannot deliver a defensible 3D map |
| Beamforming-feedback sensing | Laptop also has a 5 GHz USB Wi-Fi adapter | Separate promising route if monitor reception and suitable local feedback frames are verified |
| Wi-Fi backscatter sensor receiver | RT3290 receives legacy 802.11b frames | Compatible receiver role is plausible; requires an external tag and excitation source |
| Cross-technology communication | Published commodity Wi-Fi examples exist | Porting experiment; depends on PHY/payload control and a cooperating receiver |
| Aircraft ADS-B / transponder replies | No supported 978/1090 MHz path | Additional RF receiver hardware required |
| Satellite downlinks | No spacecraft signal detected; physical passband uncalibrated | Common examples out of band; any in-band mission needs a link budget and a real reception test |

“Plausible” is an inference from frequency overlap, architecture, or published
systems. It is not a working result on this laptop.

## BLE has two distinct paths

BLE uses GFSK in the 2.4 GHz band. The primary advertising channels are 37 at
2402 MHz, 38 at 2426 MHz, and 39 at 2480 MHz. A first raw-decoding experiment
should target a known legacy LE 1M advertisement, using the advertising access
address, channel-dependent dewhitening, length, and CRC for validation.
See the [Bluetooth primer](https://www.bluetooth.com/bluetooth-le-primer/) and
[link-layer specification](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/low-energy-controller/link-layer-specification.html).

The separate Bluetooth function may provide a more direct route. The RT3298
[register map](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/include/rt3298_iomap.h#L935)
defines LE random-address, whitelist, logical-transport, and latency controls.
These are concrete clues to LE functionality, although shared source definitions
do not establish which features this particular controller and firmware expose.
The local [read-only inventory](hardware/frontier-context.json) confirms that
Linux currently has no bound driver or HCI controller for that function.

The discontinued [rtbth driver](https://github.com/loimu/rtbth-dkms/tree/dea896a66a21c713d4a0b77a0ebc45a891234f21)
uses a userspace `rtbt` binary. Its
[firmware notes](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/tools/Readme.md)
describe a separate 40,955-byte Bluetooth image. The already-analyzed 4 KiB Wi-Fi
firmware does not settle the Bluetooth controller's capabilities. No driver or
Bluetooth firmware was installed in this pass.

The decisive native-BLE test is to obtain a working HCI transport, read controller
features, and receive passive LE advertising reports from a known owned beacon.
That could support environmental beacon telemetry and experiments with owned
sensors. Normal HCI scanning would not imply promiscuous capture of arbitrary
connected Bluetooth traffic or access to raw radio samples. Bluetooth direction
finding and newer channel sounding are separate capabilities and cannot be
inferred from these old LE register definitions.

The raw-capture prototype currently accepts only Wi-Fi channels 1, 6, and 11.
None fully contains a nominal 2 MHz primary BLE advertising channel within an
ideal 20 MHz window. BLE 37 is at channel 1's lower edge. BLE 38 is better placed
with Wi-Fi channel 4 (2427 MHz, offset -1 MHz); BLE 39 with channel 13 (2472 MHz,
offset +8 MHz). Channels 4/13 require extending and testing the capture wrapper;
normal monitor tuning on those channels is already supported. These offsets are
a planning model, **not measured filter acceptance**. Decoder development should
begin with channel 38 rather than assume the edge of channel 1 passes BLE 37.

## Zigbee, Thread, and proprietary radios

The conventional 2.4 GHz IEEE 802.15.4 PHY uses channels 11–26 at
`2405 + 5 × (channel - 11)` MHz, 250 kbit/s data, and 2 Mchip/s half-sine O-QPSK
spreading. These facts specify the required demodulator; a Wi-Fi packet monitor
does not automatically export those packets.
The [TI CC2420 datasheet](https://www.ti.com/lit/ds/symlink/cc2420.pdf) documents
the PHY and framing.

Channels 17/18 at 2435/2440 MHz are convenient initial targets near the already
tested raw Wi-Fi channel 6 center, 2437 MHz. Use a known device sending short,
repeatable frames. Require a valid PHY header, length, spreading-symbol sequence,
and frame CRC. Receiving the PHY does not reveal encrypted application payloads;
Thread's use of the same PHY does not make this card a Thread border router.

For proprietary radios, Nordic's
[nRF24L01+ specification](https://docs-be.nordicsemi.com/bundle/nRF24L01P_PS_v1.0/raw/resource/enus/nRF24L01P_PS_v1.0.pdf)
provides a concrete GFSK target with 250 kbit/s, 1 Mbit/s, and 2 Mbit/s options.
Only overlapping channels are candidates. Unknown hopping, whitening, addressing,
and framing require protocol-specific analysis. Successful reception would enable
experiments with one's own telemetry links or sensor boards. Frequency overlap
alone does not establish reception, and protocol demodulation does not supply
cryptographic keys.

## The snapshot duration is a real research constraint

The buffer contains 32,768 bytes. **If** those are eight-bit I plus eight-bit Q,
it contains 16,384 complex samples. The capture clock is still unknown:

| Assumed clock, not measured | Hypothetical duration |
| --- | --- |
| 20 MS/s | 819.2 microseconds |
| 40 MS/s | 409.6 microseconds |
| 80 MS/s | 204.8 microseconds |

Calculated airtime examples: a maximum legacy LE 1M advertisement takes 376
microseconds; a conventional 802.15.4 ACK with a five-byte PSDU takes 352
microseconds; a 127-byte PSDU with PHY overhead takes 4,256 microseconds.
A packet also has to begin early enough in the capture to fit. Longer BLE PHYs
and extended advertisements are outside this simple legacy example.

Offline decimation reduces stored data after acquisition; it cannot lengthen the
original observation. Capturing long packets would require proven lower-rate
acquisition, decimation before buffering, a deeper buffer, or continuous capture.
Concatenating independent snapshots does not recreate missing parts of an
unknown packet. The recorded 0.69-second helper execution is software overhead,
not the sample duration or a demonstrated sustainable repetition interval.

## Can it make a 3D map from echoes?

Radio-based 3D reconstruction is real science. The present implementation lacks
validated complex samples, echo timing, phase coherence, and a known spatial
aperture. A stationary single receive chain does not generally identify the
azimuth, elevation, and range of multiple unknown reflectors. The Wi-Fi and USB
adapters also have independent clocks; software timestamps do not make them a
coherent two-element array. No simultaneous transmit/receive echo path has been
established on the RT3290.

For ordinary delay-based monostatic radar, `range resolution ≈ c/(2B)`:

| Assumed effective bandwidth | Ordinary separation of range responses |
| --- | --- |
| 20 MHz | 7.49 m |
| 40 MHz | 3.75 m |

These are conditional resolution figures, not measured RT3290 performance or
universal limits on parameter-estimation accuracy. Effective bandwidth may be
less than the nominal channel width. A single reflector's position or small
displacement can sometimes be estimated more precisely with a suitable model,
high SNR, and calibrated phase. Such precision does not by itself resolve a room
full of nearby reflectors. In bistatic geometry the corresponding **total-path**
resolution is `c/B`, before accounting for geometry.
See [TI's radar fundamentals](https://www.ti.com/lit/wp/spyy005a/spyy005a.pdf).

Two published approaches illustrate the missing hardware:

- [WiTrack](https://witrack.csail.mit.edu/witrack-paper.pdf) used a custom FMCW
  radio sweeping 1.69 GHz and three receiving antennas. Its centimeter-scale
  tracking results are not evidence that an ordinary 20 MHz NIC provides that
  capability.
- [Wi-Fi holography](https://arxiv.org/pdf/1612.03194) used a scanning antenna,
  stationary reference antenna, and external coherent analog/digitizer paths.
  Moving a single antenna can create a synthetic aperture, but accurate position
  and a recoverable phase reference are essential. Ordinary independent RSSI
  readings do not reproduce that measurement.

An achievable intermediate experiment is to estimate a channel impulse response
from a validated Wi-Fi training sequence, then test whether moving a known
reflector changes its multipath components reproducibly. Another is a spatial
RSSI attenuation map with externally supplied positions. Reconstructing physical
walls or objects requires additional measurements, geometry, and validation.
A generated room image would need independent ground truth to validate its shape.

At 2.45 GHz, wavelength is about 12.24 cm. A 1 m/s radial target gives about
16.34 Hz monostatic Doppler. A single hypothetical 819-microsecond capture has
ordinary Fourier bins around 1.22 kHz. Reliable slow-motion or vibration spectra
therefore call for a much longer coherent observation, or a validated sequence
of phase-related packet measurements. Driver rebinds cannot be assumed to retain
that phase. These calculations concern ordinary spectral resolution, not every
possible short-record estimator.

## Other substantial engineering directions

| Experiment and use | Why it is interesting | Required evidence before calling it working |
| --- | --- | --- |
| Wi-Fi training-sequence/channel estimator | Multipath sensing, propagation experiments, foundation for passive radar | Known preamble, independent clock/layout validation, repeatable channel changes with a known reflector |
| Coherent synthetic aperture / RF holography | Spatial field reconstruction and emitter/reflector localization | Known positions, stable reference phase across measurements, reconstructed calibration target |
| Spatial attenuation tomography | Material/obstruction experiments and coarse spatial inference | Multiple known links/positions, controlled baseline, withheld-position/object validation |
| Vibration / rotating-object sensing | Contactless mechanical measurements | Sufficient temporal sampling and coherent stability; frequency agrees with an independent reference |
| Owned-device RF fingerprint experiments | Study oscillator offsets, I/Q imbalance, and transmitter variation | Valid waveform, controlled gain, different-day/temperature tests separating device effects from channel effects |
| Beamforming-feedback sensing | Channel-sensitive measurements without reverse engineering this ADC | Capture and decode appropriate local feedback frames, then demonstrate a repeatable labeled motion effect |
| Backscatter sensor reception | Use the legacy Wi-Fi receiver in a low-power sensor experiment | External tag and exciter; known sensor values received in CRC-valid Wi-Fi packets |
| Wi-Fi-to-Zigbee waveform emulation | Cross-technology communication using carefully chosen ordinary Wi-Fi payloads | Chip-specific PHY/payload control and a real Zigbee receiver accepting known frames |
| Timing-based cross-technology messages | Coordination between otherwise incompatible radios | Cooperating endpoint, measured timing/energy resolution, recover known messages |

**Beamforming feedback is the most interesting separate software path on the
whole laptop.** [Wi-BFI](https://arxiv.org/abs/2309.04408) describes decoding
802.11ac/ax feedback; [code is available](https://github.com/kfoysalhaque/Wi-BFI).
[BFMSense](https://www.usenix.org/conference/nsdi24/presentation/yi) demonstrated
sensing and trajectory tracking using such information. The USB adapter could
potentially observe suitable 5 GHz frames from a cooperating local AP/client.
It need not itself be the multi-antenna device producing feedback. Monitor
compatibility, channel bandwidth, frame delivery, report structure, and report
rate must all be checked. The current observatory discards frame bodies and
cannot supply this dataset. No BFI capture was made, and no change was made to
the adapter carrying the Internet connection. This route does not establish a
general-purpose 3D mapper or RT3290 CSI support. The
[Nexmon CSI project](https://github.com/seemoo-lab/nexmon_csi) lists specific
Broadcom chips; neither this RT3290 nor the USB Realtek chip is listed.

**Backscatter offers a concrete role for the RT3290's existing packet decoder.**
[Passive Wi-Fi](https://www.usenix.org/conference/nsdi16/technical-sessions/presentation/kellogg)
demonstrated purpose-built tags producing 802.11b-compatible transmissions.
Inference: the RT3290's working legacy receive path makes it a reasonable
receiver candidate, pending a tag experiment. The laptop alone does not become
a passive tag or a source of arbitrary reflection-modulated waveforms. An
external tag and suitable RF excitation are required.

For cross-technology transmission,
[WEBee](https://www-users.cse.umn.edu/~tianhe/Papers/WEBee.pdf) demonstrated
Wi-Fi-payload-based Zigbee emulation with an Atheros AR2425 and CC2420 receiver.
Portability depends on scrambling/coding, payload control, and rate selection;
RT3290 compatibility is untested. This is a transmit-side technique, not a
ready-made Zigbee receiver. [FreeBee](https://www-users.cse.umn.edu/~tianhe/Papers/FreeBee.pdf)
instead encodes messages in beacon timing and needs compatible cooperating
endpoints. [LEGO-Fi](https://tns.thss.tsinghua.edu.cn/sun/members/XiuzhenGuo/Lego-Fi_confer.pdf)
demonstrated receiver-side cross-demapping on USRP, so its existence does not
prove those internal demodulator stages are accessible on this NIC.

## Aircraft and satellites

Airliner ADS-B and Mode S replies use **1090 MHz**; UAT uses **978 MHz**, mainly
in the United States. These are outside both demonstrated Wi-Fi receive bands.
See the [FAA explanation](https://www.faa.gov/air_traffic/technology/equipadsb/installation).
Changing firmware or Wi-Fi channels does not establish a receiver there.
Use an appropriate receiver and antenna for an aircraft-data project. An external
mixer/filter/oscillator could in principle translate a signal into this card's
band, but that is a new RF front end and still depends on validating its sample
path. It is not an existing capture capability.

Satellite reception requires an exact **space-to-Earth downlink** frequency,
modulation, bandwidth, antenna, polarization, sensitivity, and Doppler plan.
[GPS L1/L2](https://gssc.esa.int/navipedia/index.php/GPS_General_Introduction)
are outside this radio's established path.
[NASA's ground-system table](https://www.nasa.gov/smallsat-institute/sst-soa/ground-data-systems-and-mission-operations/)
includes S-band downlinks at 2200–2290 MHz: being called S-band does not put them
inside the RT3290's 2.4 GHz tuning range.

It would also be incorrect to say every satellite signal is out of band.
[NASA's spacecraft-communications catalog](https://www.nasa.gov/smallsat-institute/sst-soa/soa-communications/)
lists some transmitter products with 2400–2450 MHz options. That establishes a
possible frequency overlap, not an identified active mission or sufficient
sensitivity with the laptop antenna. No spacecraft signal has been captured.
The exact downlink and link budget must be established first. For
[QO-100](https://amsat-dl.org/en/p4-a-nb-transponder-bandplan-and-operating-guidelines/),
the approximately 2.4 GHz allocation is the **uplink**; its approximately
10.49 GHz downlink needs a different receive front end. Receiving Wi-Fi from a
satellite Internet terminal would measure the local Wi-Fi link.

## Priority and reproducibility

1. Investigate the Bluetooth function's HCI/LE support. Its LE register evidence
   makes it a stronger first BLE avenue than guessing the Wi-Fi ADC format.
2. Validate the Wi-Fi snapshot clock, packing, chronology, and frequency
   orientation against a known waveform. Then choose **one** short-packet
   target: BLE advertising or 802.15.4 on a convenient channel.
3. Check the separate USB/BFI route on a cooperating network before investing
   in a custom RT3290 CSI extractor.
4. Pursue a known-target multipath experiment or an external backscatter tag.
5. Attempt 3D reconstruction only after obtaining calibrated phase/spatial
   measurements. Aircraft and common out-of-band satellite projects need an
   appropriate RF front end.

Suggested acceptance gate for the first non-Wi-Fi raw decoder: multiple complete
CRC-valid frames matching an independently known transmitter payload and channel,
plus receiver-off/noise/wrong-channel controls. Preamble correlation, plausible
plots, or a single cherry-picked packet are insufficient. No step above is
marked implemented merely because a paper demonstrated it on other hardware.

Reproduce the numerical models offline:

```bash
.venv/bin/python frontier_feasibility.py --plot
python3 tools/verify_evidence.py
```

Outputs: [machine-readable calculations](results/frontier-feasibility.json),
[conditional-model figure](frontier-limits.png), and
[primary-source catalog](frontier-references.json). The calculator inventories
the existing captures and keeps the sample clock and calibrated passband null.

![Conditional capture-duration and radar-resolution calculations](frontier-limits.png)
