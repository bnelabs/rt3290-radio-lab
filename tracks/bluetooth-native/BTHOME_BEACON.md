# Laptop telemetry publisher

This active experiment turns the laptop's own battery and CPU control-temperature
readings into BTHome v2 advertising data. Three planned updates each advertise
for two seconds at a requested interval of 500–510 ms, then disable before the
next update. Advertising type 3 is nonconnectable and nonscannable. The address
is a newly generated static random address for this trial. No peer is selected.

The [BTHome format](https://bthome.io/format/) supplies packet ID, battery and
temperature fields. The encoder is checked against its independently published
temperature/humidity vector. A generic lab name is included. Flags are `0x02`
(LE general discoverable), retaining the actual dual-mode hardware capability
rather than asserting BR/EDR is unsupported. CPU control temperature is explicitly
different from room temperature. Missing temperature is omitted, not invented.

The fixed command set is LE Set Random Address, the exact nonconnectable
advertising parameters, the validated telemetry payload and advertising enable/
disable. Setup must have positive LE-query and observed fresh-idle evidence.
Any failed command stops the procedure; after any enable attempt it requests
disable. The outer coordinator closes/removes the temporary stack and performs
the established recovery checks.

```bash
python3 tracks/bluetooth-native/bthome_beacon.py
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/evidence/build-reproduced.json bthome-beacon-001 --bthome-beacon
```

The first command previews real local measurements and the encoded/decoded
payload without radio access. Controller acceptance of advertising commands
must be reported separately from independent on-air reception. A cooperating
BTHome receiver could use these packets for battery/thermal alerts or automation;
that integration is not established by a command-completion trace alone.

The source audit ruled out two other apparent accelerator leads: `LL_Encrypt`
calls the helper's software `aes_encrypt_128`; `LL_Rand` expands a seed through
the helper's linear congruential generator. Seed setup reads register `0x620`.
These paths do not establish a hardware AES offload or hardware entropy source.

## First live control result

`bthome-beacon-001` completed three planned two-second advertising cycles.
All eleven commands returned status zero: static random address, advertising
parameters, and three data/enable/disable sequences. Payloads contained battery
100% and CPU control-temperature readings 77.00, 75.38 and 72.25 degrees Celsius,
with distinct packet IDs. These are recorded sysfs values, not room temperatures.
All eight recovery checks passed, with no USB roam or HCI/sync failure logged.

[The evidence](evidence/bthome-beacon-001/) confirms the controller command and
encoding path. Independent RF reception of these transmitted payloads remains
unverified. The prior passive test established receive operation separately.
The native track now has 53 passing focused tests, including ten publisher tests.

The later [debugger-free bridge trial](BRIDGE_UTILITY.md) repeated all three
advertising cycles successfully after a passive receive test. External reception
of the transmitted payloads remains the next gate in both trials.
