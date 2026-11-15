# Coordinator procedure: independent RF reference, then one isolated snapshot

**Not executed in this pass.** These commands change the internal radio state
and are solely a procedure for the coordinator's later authorized experiment.
There is no automatic trigger, driver loader, transmitter or retry loop in the
track tooling. Use the coordinator's main hardware checkout for the existing
supervisor, which writes new run directories outside this track; independent
tracks must not execute that supervisor or alter shared evidence.

## Discriminating setup

1. Resolve the sampling track's clock, byte/lane mapping, spectral orientation
   and circular ordering against a characterized waveform. Record measured
   quantities and uncertainties separately from hypotheses. Independently
   establish the actual RF frequency/passband; RF8/RF9 readback is insufficient.
2. Use an owned BLE source configured out-of-band for a short, nonconnectable
   LE 1M advertisement on **channel 38 only**, fixed known AdvA and fixed known
   AdvData. Use a valid AD structure containing a run nonce, or a counter with
   an independently logged value. An independent calibrated SDR/reference
   receiver must recover the same exact PDU with valid CRC. Do not assume the
   SIG's illustrative `01 02 03` AdvData is an application-valid AD structure.
3. Keep the packet short enough for the measured capture window. For example,
   a 12-octet payload (6-byte AdvA plus 6-byte AdvData) takes 176 µs on LE 1M;
   the 8,192-sample/80 MHz hypothesis cannot fit it. Use a source-off control
   and one source-on trial, initiated manually and inspected separately.
   Do not add a batch/retry loop. A missed packet in an untriggered one-shot
   snapshot is inconclusive.
4. Keep the USB Wi-Fi connection active and the RT3290 disconnected. Record
   route/interface state before setup and after recovery. Use only the
   installed kernel headers and the known local supervisor/helper; stop if
   the live PCI identity, BTF or preflight differs from the expected setup.

The reference receiver/source configuration is equipment-dependent and is not
implemented by this repository. Do not substitute native Bluetooth scanning
on the shared device during a Wi-Fi-side capture. The independent reference
PDU bytes are the ground truth for `--expected-pdu` after layout conversion.

## One-shot command sequence (coordinator only)

Run inside the coordinator's hardware checkout. Hold this shell and its lock
through setup, capture, any recovery and final state checks. `git --path-format`
produces the common absolute lock path across managed worktrees:

```bash
exec 9>"$(git rev-parse --path-format=absolute --git-common-dir)/rt3290-hardware.lock"
flock -x 9
mkdir -p tracks/ble-waveform/results/coordinated
python3 tools/inventory_radios.py --output tracks/ble-waveform/results/coordinated/before.json
ip route get 1.1.1.1
nmcli -g GENERAL.STATE,GENERAL.NM-MANAGED device show wlo1
make -C locked-capture -j2
sudo -n python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 8 --probe-mhz 2426
```

The last command is exactly **one** existing supervisor invocation. Its
`--probe-mhz 2426` is still a nominal register hypothesis until independently
measured. The helper build must succeed before invoking it. The supervisor
checks RT3290 identity and live BTF, disables the experimental TX chain/PA and
DMA/bus mastering during capture, verifies restoration and attempts stock
rebind and management restoration in `finally`. None of this makes kernel
capture fault-proof. Do not call its `snapshot` file or load the helper directly.

Inspect the newly created `rf-probe-runs/<run>/result.json` before another action.
Require completed capture, stop verification, every probe invariant, no new PCI
status bits, register restoration, helper unloaded, driver rebound and
management restored. A helper/kernel error is a stop condition for this
experiment even if a historical batch tool permits other outcomes.

After the supervisor exits, still holding the lock:

```bash
python3 tools/inventory_radios.py --output tracks/ble-waveform/results/coordinated/after.json
readlink /sys/bus/pci/devices/0000:02:00.0/driver
test ! -d /sys/module/rt3290_capture
nmcli -g GENERAL.STATE,GENERAL.NM-MANAGED device show wlo1
ip route get 1.1.1.1
```

Check that the stock driver is `rt2800pci`, the internal NIC is disconnected
(state 30) and managed, and the USB connection/route matches the before record.
A changed route or interface state is not a successful recovery. Keep the lock
until the coordinator has assessed and resolved any discrepancy.

## Recovery if the supervisor did not finish cleanly

Do not start another capture. Keep the lock. Preserve the supervisor record,
`dmesg`/kernel diagnostics and independent reference recording. If a process
is stuck in kernel context or helper unload fails, do not forcibly remove the
module or try repeated device writes. Escalate to a controlled reboot when the
coordinator can safely do so; no userspace timeout guarantees kernel recovery.

If the system is responsive and the coordinator confirms no capture is still
running, use the same stock rebind path as the supervisor. Run commands
as a function so a failed step stops recovery while the calling shell keeps
the shared lock:

```bash
recover_ble_capture() {
    if [ -d /sys/module/rt3290_capture ]; then
        sudo -n rmmod rt3290_capture || return 1
    fi
    if [ -L /sys/bus/pci/devices/0000:02:00.0/driver ]; then
        printf '%s' 0000:02:00.0 | sudo -n tee /sys/bus/pci/drivers/rt2800pci/unbind >/dev/null || return 1
    fi
    printf '%s' 0000:02:00.0 | sudo -n tee /sys/bus/pci/drivers/rt2800pci/bind >/dev/null || return 1
    sudo -n nmcli device set wlo1 managed yes || return 1
}
recover_ble_capture
```

Then repeat the after-inventory and state checks above. Never write EEPROM,
flash, firmware or persistent boot configuration. Do not change USB Wi-Fi,
global rfkill or NetworkManager service state. Failure to restore the specified
state remains a failed experiment and must be reported.

After all state checks pass, release the lock explicitly:

```bash
flock -u 9
exec 9>&-
```

## Offline acceptance

Preserve source configuration, exact source PDU, independent reference capture,
new raw buffer/snapshot/result hashes, measured calibration and tool revisions.
Convert bytes to complex samples using the separately validated mapping and
ordering; this track does not guess a physical layout for the coordinator.
Run `receive.py iq --input candidate.npy --assumed-rate-hz <rate> --channel 38
--expected-pdu <reference-pdu-hex>` offline. A measured noninteger clock requires
an independently validated resampler before this integer-SPS receiver.

The gate passes only for a complete preamble/access address, supported header,
length and valid CRC, exact known content matching the reference, and a measured
RF/sample interpretation. Source-off and wrong-channel checks must reject the
known content. A single failure stops additional live attempts pending review;
no short-buffer miss proves RF incapability. Connected sensor telemetry, LE
2M/Coded, long advertisements and continuous capture remain separate work.
