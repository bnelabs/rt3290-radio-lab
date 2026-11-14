# Tested RT3290 utilities

These features were exercised on the laptop's idle internal RT3290 while the
USB adapter maintained its network connection. Every live session restored
normal adapter management. No observatory payloads, SSIDs, or addresses are saved.

## Channel survey and ranking

```bash
sudo python3 radio_observatory.py survey \
  --channels 1,2,3,4,5,6,7,8,9,10,11,12,13 \
  --rounds 3 --dwell 0.5 --output sessions/my-survey.json
python3 radio_observatory.py recommend sessions/my-survey.json
```

The [recorded survey](sessions/band-survey.json) contains 39 valid observation
windows across all 13 channels. It ranked channels 1, 11, and 6 at median busy
fractions of 10.297%, 12.127%, and 15.675%. This supports local channel planning;
it does not promise future throughput. Channels are visited sequentially, and
their overlapping readings are not a simultaneous wideband spectrum.

## Short-window activity recorder

```bash
sudo python3 radio_observatory.py watch --channels 6 \
  --rounds 240 --dwell 0.25 --threshold 20 --output sessions/my-activity.json
```

Hardware busy/active counter deltas reveal intermittent activity that an SSID
list misses. A JSONL journal is appended as observations arrive, and the final
JSON contains summaries and threshold crossings. Thresholds indicate activity,
not an automatically identified interference source or statistical anomaly.

The [24-window demonstration](sessions/activity-watch.json) measured 13.018%
median and 23.622% maximum busy occupancy on channel 6.

## Receive-health comparison

The same monitor aggregates frame types, retry flags, reported RSSI, legacy PHY
rates, and CRC status. Failed-CRC records are excluded from type/retry counts.
The demonstration counted **124 CRC-valid records**, including 113 beacons,
and separately counted 56 failed-CRC records. This supports receiver-placement
and reception-condition experiments. Failed CRC among observed records is not
a network packet-loss rate and does not identify the cause of bad reception.

The first two preliminary sessions include failed-CRC header classifications;
their metadata limits their use to occupancy and raw received/CRC counts.

## Legacy-rate beacon airtime audit

```bash
sudo python3 radio_observatory.py watch --channels 6 \
  --rounds 12 --dwell 0.5 --output sessions/my-receive-health.json
```

The [rate audit](sessions/packet-health-and-rates.json) saw intact frames at
**1 and 12 Mb/s**, seven intact beacons, and **20.984 ms** of observed beacon-octet
transmission time. The estimate is `observed_octets × 8 / reported_rate` for
unpadded, intact beacons. It excludes physical preambles, inter-frame intervals,
missed frames, and unreported retries: a lower bound, not total channel overhead.

## Activity-triggered follow-up snapshot

```bash
make -j2 -C locked-capture
sudo python3 radio_observatory.py watch --channels 6 \
  --rounds 24 --dwell 0.25 --threshold 10 --capture-on-alert \
  --output sessions/my-trigger.json
```

The monitor stops at its first qualifying window, releases its interface, and
invokes the isolated kernel capture supervisor. The [immediate-trigger test](sessions/immediate-trigger.json)
crossed a real 10% threshold at 13.333% occupancy and launched the helper about
**82 ms** after reporting the alert. Helper setup/capture took another **0.69 s**.
This can investigate persistent/recurrent activity; it cannot promise to record
the original brief burst or provide pretrigger recording.

## Before/after troubleshooting

```bash
python3 radio_observatory.py compare \
  sessions/survey-initial.json sessions/band-survey.json
```

The tool reports per-channel changes in median busy fraction in percentage
points. Measurements taken at different times do not establish that a specific
appliance, person, or other cause produced the change.

## New receiver-precision control

```bash
sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 8
.venv/bin/python analyze_precision.py
```

RT3290 initialization documents switched five-bit acquisition/eight-bit data
operation using BBP3 bits 6/7. The experimental option clears those receive-mode
bits with transmit and PCI bus mastering disabled. It uses no test waveform,
tone, loopback, firmware patch, or EEPROM programming.

In the native → forced-eight-bit → native sequence:

- BBP3 read back `0xc0 → 0x00 → 0xc0`.
- Forced mode produced **255 distinct byte values**, with 12.04% of bytes on the
  prior eight-step grid.
- The final native control produced **31 values**, all on that grid. The earlier
  native recording had a small off-grid segment.
- Tuning was retained, captures completed, no new PCI status bits appeared,
  and the stock driver recovered in every trial.

This validates control over recorded precision, not effective analog bit depth,
I/Q encoding, calibrated sensitivity, sample clock, or protocol decoding.

![Observed receive precision experiment](precision-results.png)

## Offline plots and checks

```bash
.venv/bin/python render_observatory.py \
  --survey sessions/band-survey.json --watch sessions/activity-watch.json \
  --output observatory-results.png
python3 -m unittest discover -s tests -v
python3 tools/verify_evidence.py
```

![Measured passive observatory results](observatory-results.png)

## Boundaries

Related-chip pattern-generator documentation does not establish receive-only
operation on RT3290. The vendor calibration path includes TX-filter testing;
no pattern or calibration-tone writes were performed. New capture metadata logs
test-path controls and BBP state, with related-chip interpretations qualified.

BLE/Zigbee decoding, calibrated sample clock, arbitrary-band reception,
continuous raw streaming, motion sensing, and emitter identification are not
claimed as working capabilities. The utilities above do not depend on them.

References: [RT3290 vendor initialization](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt3290.c),
[related-family manufacturer datasheet](https://www.acmesystems.it/old/WIFI-2/RT5370N_datasheet.pdf).
