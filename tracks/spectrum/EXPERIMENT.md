# Coordinator-only frequency and receive-response experiment

This procedure is prepared for a later coordinated session. It has **not been
run**. The first pass ends at offline validation. A signal generator plus an
independent frequency reference/analyzer, or a known-content source independently
received by a calibrated receiver, is the missing prerequisite.

Start with the proven 2437 label and an in-band source. Only after that control
passes, consider the 2390 or 2200 label, one at a time. Defer failed sub-GHz,
978/1090/1575/2550 settings and the mixed-result 2500 setting until the
acquisition/stop failure is understood. No divider modification is proposed.

## Measurements that discriminate the hypotheses

1. Measure the external source frequency independently and save the instrument
   settings, frequency uncertainty, source level and output-off residual.
   Use controlled weak coupling or a shielded bench setup. Without a board RF
   input-level specification, do not connect an unattenuated generator to the
   antenna connector. Do not replace the laptop antenna or program EEPROM.
2. At a fixed tuner tuple and fixed gain/precision configuration, collect
   source-off and source-on snapshots. Repeat manually at three nearby,
   independently measured source frequencies. Example planning offsets are
   +250/+500/+750 kHz relative to the nominal label; their suitability depends
   on the actual passband. Do not assume 20 MHz sampling from the fixture.
3. Have the sampling track compare candidate layouts and chronology. Record
   the normalized peak coordinates without assigning hertz to the buffer yet.
   Peaks must move with the external source and disappear or weaken in the
   matched source-off control. A stationary peak is rejected.
4. For each fixed tuple, enter observations in the schema of
   `examples/synthetic-reference.json`, changing `evidence_class` to
   `external_known_source`. Include SHA-256 values for each source-on snapshot,
   source-off snapshot and independent source measurement under keys
   `on_snapshot_sha256`, `off_snapshot_sha256`, `source_measurement_sha256`.
   The checker validates hash syntax, not instrument authenticity or peak
   extraction. Preserve and independently verify the referenced files.

   ```bash
   python3 tracks/spectrum/check_reference.py tracks/spectrum/.scratch/observed-reference.json
   ```

   The default affine residual bound is 0.0001 cycles per candidate sample and
   the minimum on/off power ratio is 10 (10 dB). Set thresholds *before* looking
   at candidate results. Require three distinct source frequencies. The fitted
   sample rate, zero-offset source frequency and orientation remain conditional
   on the chosen layout and on an unwrapped response.
5. Then vary the tuner slightly, using only independently reviewed helper
   settings, with source frequency fixed. The peak should move in the opposite
   direction under the candidate mixing model. The current allowlist does not
   contain adjacent 1 MHz settings at 2200/2390: extending it requires a separate
   reviewed change, not an ad hoc register write. Do not bypass the allowlist.
6. Independently observe receiver oscillator leakage with a calibrated analyzer
   if detectable without enabling RT3290 transmission. Check whether the line
   is the fundamental, a harmonic or a shared clock, and how it changes with
   settings. No detected leakage is inconclusive. No RF test tone, PA enable,
   vendor filter-calibration routine or MMIO write outside the reviewed helper
   is needed for this measurement.
7. An affine tone fit is a necessary control, not a decode. Establish acquisition
   format and known-content framing/CRC separately before claiming a protocol.
   Use a calibrated reference receiver/filter controls to exclude source
   harmonics, receiver images and strong in-band leakage. Record source-off,
   detuned and stock-channel controls. Actual passband and sensitivity require
   controlled frequency/level measurements, including source-path calibration.

## Manual one-shot execution and recovery

Keep a single coordinator shell open for the entire setup, trial and recovery.
Use the managed worktree root as the working directory. Prepare a local output
directory and hold the **shared git-common-directory lock**, not a worktree-only
lock. Do not execute these commands during an independent stream pass.

```bash
mkdir -p tracks/spectrum/.scratch
spectrum_common_dir=$(git rev-parse --path-format=absolute --git-common-dir)
exec 9>"$spectrum_common_dir/rt3290-hardware.lock"
flock --exclusive --nonblock 9
```

If `flock` fails, stop; do not continue in that shell. Keep descriptor 9 open
through final state verification. Before any trial, inspect current state:

```bash
python3 tools/inventory_radios.py --output tracks/spectrum/.scratch/before.json
nmcli -g GENERAL.STATE,GENERAL.NM-MANAGED device show wlo1
iw dev
```

Require RT3290 `1814:3290` at `0000:02:00.0`, stock rt2800pci bound, internal
NIC disconnected and managed, no capture helper, no other RT3290 interface in
use, and USB connectivity intact. Rebuild for the installed kernel; the
supervisor itself verifies current BTF offsets. An offline successful build is
not sufficient authorization to run it.

```bash
make -j2 -C locked-capture
sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 8 --probe-mhz 2437
```

This is one control trial, with mandatory stock-driver rebind inside the
supervisor. Inspect its new `rf-probe-runs/<id>/result.json`, snapshot/header,
module hash, recovery flags and kernel messages before another command. The
existing supervisor saves new evidence in the shared corpus; the coordinator
owns that collection and later manifest update. Do not run an unattended loop.
If the control and independent source checks succeed, an explicitly selected
candidate is another single command, for example:

```bash
sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 8 --probe-mhz 2200
```

On any helper error, failed stop, restore mismatch, new PCI error or missing
recovery flag, stop experiments. Keep the lock. Save the result and kernel
messages, and confirm the supervisor process has exited before attempting
manual cleanup. Do not race a running or blocked kernel read. The supervisor
already attempts unload and stock-driver rebind on failure.

If the supervisor has exited and the host remains responsive, manual fallback
is the same narrowly scoped recovery on the internal PCI function:

```bash
# Only if still loaded, and only after the supervisor has exited:
sudo rmmod rt3290_capture
# Check the current binding first; unbind only if rt2800pci is still bound:
readlink /sys/bus/pci/devices/0000:02:00.0/driver
printf '%s' 0000:02:00.0 | sudo tee /sys/bus/pci/drivers/rt2800pci/unbind
# Bind only if currently unbound:
printf '%s' 0000:02:00.0 | sudo tee /sys/bus/pci/drivers/rt2800pci/bind
sudo nmcli device set wlo1 managed yes
```

Conditional comments above are operational gates, not a script to paste
indiscriminately. If unloading/rebinding blocks, avoid repeated attempts and
coordinate local recovery; no shell timeout guarantees recovery from a kernel
deadlock. Do not unload or reconfigure the USB driver.

Finish with a stock-channel control only after successful recovery. Record
the final state and inspect it before releasing the lock:

```bash
python3 tools/inventory_radios.py --output tracks/spectrum/.scratch/after.json
nmcli -g GENERAL.STATE,GENERAL.NM-MANAGED device show wlo1
iw dev
python3 tools/verify_evidence.py
flock --unlock 9
exec 9>&-
```

Require stock driver bound, no helper loaded, internal NIC disconnected and
managed, no leftover experiment monitor, and the original USB connection
preserved. The shared verifier will require a coordinator-reviewed manifest
refresh after newly collected evidence; do not edit it from a stream branch.
Preserve failed evidence and do not retry automatically.
