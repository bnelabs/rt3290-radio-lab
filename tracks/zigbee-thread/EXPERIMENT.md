# Coordinator-only known-packet gate

**Proposed, not executed.** The independent pass stops before hardware changes.
Generate the concrete plan offline with
`python3 tracks/zigbee-thread/prepare_experiment.py`. The protocol validator is
ready for chronological standard hard chips or explicit float32 I/Q with
supplied synchronization. Calibration and packet acquisition remain work for
the coordinator and sampling track.

## Conditions to establish first

Record the transmitter model/firmware revision, separate conventional sniffer,
actual PSDU and FCS, nominal channel, reference clock, gain/attenuation and test
geometry. Use an owned isolated diagnostics board; no Thread network setup is
needed. The baseline inventory is the existing
[streams-baseline.json](../../hardware/streams-baseline.json), not a fresh
hardware observation made by this track.

The sampling gate must establish rate, I/Q components, word chronology and
circular-buffer seam, frequency sign, and usable receive passband from an
independent known waveform. Require an uninterrupted span exceeding 352 us
plus placement guard/tail for the ACK; use 576 us plus guard/tail for the data
packet. If only 204.8 us is available, a complete standard ACK cannot fit and
this experiment needs a longer capture mechanism first.

Use stock RT3290 channel 6 (nominal 2437 MHz). External IEEE 802.15.4 channel 17
is nominally 2435 MHz, so its hypothesized baseband offset is -2 MHz. This
channel pairing is a frequency-plan inference using TI section 26 and the
existing Wi-Fi inventory; it does not measure the RT3290 oscillator or filter.
Do not use an extrapolated RF8/RF9 setting for the first validation.

## Finite reference waveform

On an owned board implementing the pinned
[OpenThread diagnostics commands](https://github.com/openthread/openthread/blob/9ccf9f0bef80238cdf67fcb325ac447ed395c061/src/core/diags/README.md),
these commands prepare the shortest known reference:

```text
diag start
diag channel 17
diag power -20
diag frame -b 0 -r 0 0200ffc0ba
```

Check `Done` after each and confirm the chosen low power is supported on that
board. Verify the actual transmitted PSDU with the conventional receiver: some
radio APIs regenerate or omit FCS in host buffers. The expected over-air bytes
are `02 00 ff c0 ba`, not RSSI/LQI bytes that some receivers append in place of
the FCS. This first ACK tests the PHY path; it carries no sensor payload.

When capture readiness and the finite burst have been coordinated, issue:

```text
diag send async 64
```

This emits a bounded maximum of 64 frames, with 22.528 ms total nominal frame
airtime excluding gaps/driver overhead. It is not a sustained transmission or
a hardware retry loop. The present capture supervisor exposes no external
"armed" trigger. A finite burst and a one-shot capture can miss each other;
record the actual overlap using an external timing reference/sniffer. Human
or host timestamps alone do not align sub-millisecond windows. Without a full
packet opportunity, a failed decode is inconclusive. Add a coordinated trigger
or verified scheduling mechanism before making negative reception claims.

After the short gate passes and measured duration allows the larger packet,
the optional one-payload-byte test is:

```text
diag frame -b 0 -r 0 418801cdabffff40e85a3569
diag send async 64
```

Expected PSDU: `41 88 01 cd ab ff ff 40 e8 5a 35 69`; full PPDU 576 us.
Verify board framing and actual bytes independently again. The chosen payload
octet `5a` has no Zigbee/Thread application semantics.

## Shared-lock capture and recovery

The coordinator holds the common lock throughout setup, transmission control,
one-shot capture, recovery and final checks. These are future commands, not
commands executed in this pass. In a coordinator shell at the repository root:

```bash
rt3290_common_dir=$(git rev-parse --path-format=absolute --git-common-dir)
exec 9>"$rt3290_common_dir/rt3290-hardware.lock"
flock -n 9
```

Continue only if `flock` succeeds. Keep this shell and descriptor open. Record
`nmcli -t -f DEVICE,TYPE,STATE device status` and the active connection list
before setup; the USB adapter must remain connected and internal `wlo1` must
be disconnected. Use the unchanged supervisor after its current build/BTF/PCI
checks have been reviewed and the external timing method is ready:

```bash
sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 0
```

One capture per reviewed trial. Preserve its new directory, raw snapshot,
before/after bytes, result JSON, transmitter/sniffer timing log and hashes.
The supervisor writes into its normal `locked-capture/runs/` location; those
future shared evidence writes belong to the coordinator, not this branch.
Do not invoke the module's debugfs read directly. No EEPROM, firmware,
persistent configuration, native Bluetooth transport, or USB-driver change
is part of the proposed experiment.

The supervisor already attempts helper unload, stock-driver rebind and managed
mode restoration in `finally`. Before releasing the lock, require:

- `helper_unloaded`, `driver_rebound`, and `management_restored` are true;
  `capture_module_present` is false; capture completed/stopped; no new PCI
  error bits, capture error or kernel Oops/BUG/call trace.
- `/sys/module/rt3290_capture` is absent and PCI `0000:02:00.0` is bound to
  `rt2800pci`.
- `nmcli -g GENERAL.STATE,GENERAL.NM-MANAGED device show wlo1` reports
  `30 (disconnected)` and `yes`; the same USB connection remains active.

On any failed recovery check, keep the lock and stop experiments. Inspect the
saved result and logs; do not automatically retry. If the helper has unloaded
but stock binding/management did not recover, the coordinator can perform the
existing targeted recovery, after rechecking PCI identity and disconnected
internal state:

```bash
sudo python3 - <<'PY'
from pathlib import Path
pci = Path('/sys/bus/pci/devices/0000:02:00.0')
assert (pci / 'vendor').read_text().strip() == '0x1814'
assert (pci / 'device').read_text().strip() == '0x3290'
assert not Path('/sys/module/rt3290_capture').exists()
if (pci / 'driver').exists():
    assert (pci / 'driver').resolve().name == 'rt2800pci'
    Path('/sys/bus/pci/drivers/rt2800pci/unbind').write_text('0000:02:00.0')
Path('/sys/bus/pci/drivers/rt2800pci/bind').write_text('0000:02:00.0')
PY
sudo nmcli device set wlo1 managed yes
```

If the helper remains loaded/busy, stop and resolve that state before any PCI
unbind; do not force-remove a busy module. A kernel hang cannot be made safe
by a userspace cleanup script. Preserve the active USB path and collect the
failure rather than schedule repeated trials.

On the external diagnostics board, finish with `diag repeat stop` (if supported
in the current state), `diag radio sleep`, and `diag stop`. The finite send
already terminates; these commands leave diagnostics disabled. Recheck the
internal NIC, USB connection and helper state, record final inventory, and only
then close the lock descriptor with `exec 9>&-`.

## Acceptance and controls

After calibrated demodulation, require the eight zero preamble symbols, SFD
7/A, valid PHR length/reserved bit, full PSDU FCS and exact known content.
Use `phy802154.py chips ... --expected-psdu 0200ffc0ba` for the ACK or the
documented float32 CLI with **measured**, independently recorded parameters.
No parameter search on a buffer may silently become a calibration claim.

Schedule separate transmitter-off and wrong-content reference controls as
coordinated trials, each with recovery checked. Record failed acquisition,
clipped amplitude, inadequate duration, absent overlap and unresolved packing
as separate limits. A preamble correlation, chip pattern, tone, repetition or
synthesizer readback alone does not pass. Even a successful known MAC/PHY
packet would leave Thread networking and Zigbee application decoding unproven.
