# Debugger-free Bluetooth receive and telemetry trial

`bridge-utility-001` completed on 15 November 2026 using native coordinator
commit `356a601405fbf9978183b3d24c2dd9d3208da4b6` and the separately reviewed
[bridge source](https://github.com/bnelabs/rt3290-radio-lab/pull/15), commit
`fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a`. The bridge library SHA-256 is
`a0aa3a243f668531fc575997f9087488291b621f6577f2d19dbd48544eb72c6b`.

The process-local bridge imported the measured ASIC word `0x32900015` and its
vendor-derived LE flag into the helper's private adapter state before capability
selection. One initialization epoch passed both pre-import and post-initialization
guards. No debugger ran. The launcher sealed the original helper and bridge in
memory; the helper file, firmware and persistent system configuration were not
changed. This remains an experimental launch procedure, with no boot installation.

Four local information queries succeeded under the Bluetooth 4.0 profile. A
ten-second passive scan then received **13 advertising reports**, with **11
distinct reported addresses** and reported RSSI **−91 to −39 dBm**. Address count
does not establish physical device count. BlueZ's separate decoder agrees with
the count and RSSI range. No known transmitter or independent RF CRC was checked.

Next, three two-second nonconnectable, nonscannable [BTHome updates](BTHOME_BEACON.md)
completed. All eleven explicit advertising commands returned status zero. The
encoded laptop readings were battery 100% and CPU control temperatures 65.25,
64.88 and 66.00 degrees Celsius. These are system readings, not room temperatures.
**Independent reception of the transmitted payloads remains unverified.**

All eight recovery checks passed. No USB roam, HCI failure or sync timeout was
found in the trial's kernel interval. The retained kernel tail also contains
older events; the assessment filters from the helper's recorded process-start
time rather than attributing historical events to this trial.

[Published evidence](evidence/bridge-utility-001/) contains aggregates,
provenance, state guards, query results and recovery records. Raw HCI, BlueZ,
helper and kernel recordings stay in the ignored local run directory; their
sizes and hashes are published. The native suite has 53 passing focused tests;
the separate bridge suite has eight tests covering fifteen inert preload cases.

This removes the debugger requirement for experiments such as a laptop telemetry
publisher or a phone-to-laptop BLE message service. An owned receiver must still
verify advertised values, and an owned client must demonstrate a connection and
two-way exchange before claiming either complete use case.

Reproduction requires the exact reviewed bridge, existing pinned build and fresh
baseline. The coordinator holds the shared hardware lock through recovery:

```bash
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/evidence/build-reproduced.json new-bridge-trial \
  --bridge-utility /absolute/path/to/tracks/bluetooth-bridge
```

## Live transmit-configuration follow-up

`bridge-tx-config-001` repeated the receive/telemetry procedure and ran the
separate bounded process observer from proprietary-GFSK commit
`98b6bf737149237d8268da92638a00cdfcc5b830`. The observer inherited the existing
coordinator lock through the identified helper's FD 9; it acquired no new lock,
opened no radio and wrote no target memory. Identity, mappings and repeated
configuration reads agreed.

The helper reports RF version `0xa0`, format selector `1`, EFUSE enabled,
power indices `3/3/3`, hardware-timer flag `0` and class-1 power table
`02 0d 1e 2f 3f`. All selected raw codes are `0x2f`. These nonzero runtime
table contents differ from the original ELF defaults. They establish populated
software configuration, not physical EEPROM format, MCU application, emitted
power in dBm or successful RF transmission.

That trial also received five advertising reports in ten seconds, with matching
BlueZ decoding, then completed all eleven BTHome advertising commands. All eight
recovery checks passed. [Evidence](evidence/bridge-tx-config-001/) distinguishes
the observer's read-only scope from the surrounding coordinator's actual HCI
and radio operations. External reception of transmitted payloads is unconfirmed.
