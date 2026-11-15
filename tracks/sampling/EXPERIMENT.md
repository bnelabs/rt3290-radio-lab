# Coordinator-only reference experiment

Status: **prepared offline; no live step executed by this research stream**.
The experiment aims to distinguish a uniform adjacent pair, short within-word
spacing with a larger word stride, duplicated/shared lanes and memory ordering.
It does not attempt a protocol decode or continuous capture.

## Reference and bounded sequence

Use an independently clocked/calibrated vector RF source and a reference
receiver or oscilloscope that measures the waveform's actual frequencies and
time scale. Keep the RT3290 on its normal channel-six setup. Configure the
external source nominal carrier at 2437 MHz, with CW offsets +137, +383 and
+911 kHz; these labels are not measurements of the RT3290 LO. Document actual
source frequency, reference clock accuracy, RF level, attenuation, reconstruction
filtering and reference receiver capture hash. Establish reception through a
coordinated, controlled RF connection or shielded fixture before interpreting
ambient captures. A nominal tuning-register value alone does not establish it.

Generate the exact stimulus files offline:

```bash
tracks/sampling/.venv/bin/python tracks/sampling/reference_waveform.py
```

The ignored `.cache/reference-waveforms/` directory contains 10 ms looping CW
files and a 2047-chip deterministic BPSK marker. Files are little-endian
float32 I/Q at an **external-source assumption** of 20 Mcomplex/s. Marker chips
run at 2 Mchip/s, ten reference samples/chip; chip values and file hashes are
included. This is not a statement about the RT3290 clock. The generator does
not access any RF device. The coordinator must use a source with the required
format or record an explicit, hashed conversion and independently measure its
output. Do not use the RT3290 pattern generator or its shared buffer as the
reference: that would make the timing/memory test circular.

Take a source-off control, then one native-precision capture at each CW offset,
with the reference instrument measuring each condition. Repeat the three CW
conditions twice more to expose drift. Then take three captures of the marker
with distinct externally recorded phases/start times. That is 13 planned,
individually supervised snapshots. There is no automatic sweep or retry. If a
capture, reference measurement or recovery fails, stop the sequence. Forced
eight-bit comparisons are a separate future gate after native mapping works.

## Executable preparation and one-shot capture

Preparation and optional compilation are offline and unprivileged:

```bash
python3 tracks/sampling/prepare_experiment.py --build
```

Copy the printed `bundle` path into `sampling_bundle` below. Each preparation
creates a new ignored directory under this track, copying the unchanged
supervisor, helper, offsets and snapshot parser. `preparation.json` records
their hashes and build status. The copied supervisor saves its runs inside the
bundle, avoiding new writes to the shared evidence folders or manifest.

The following command **loads a helper and changes the internal NIC** and is
for the coordinator's subsequently authorized live session only:

```bash
sudo -s
# Stay in this coordinator root shell until capture/recovery and final checks finish.
cd /absolute/returned/worktree
sampling_common=$(git -c safe.directory="$PWD" rev-parse --path-format=absolute --git-common-dir)
exec 9>"$sampling_common/rt3290-hardware.lock"
flock -n 9 || { echo 'Another coordinator owns the radio'; exit 1; }
sampling_bundle='/absolute/worktree/tracks/sampling/.cache/reference-RETURNED_SUFFIX'
bash tracks/sampling/coordinator-one-shot.sh \
  --execute-approved-reference "$sampling_bundle" tone137000_rep1
```

The wrapper runs exactly one native-precision snapshot, with no experimental
RF probe or RT3290 transmission configuration. It requires the coordinator
parent shell's inherited FD 9 to name the common Git directory's
`rt3290-hardware.lock`. That parent retains the lock through the supervisor's
recovery, verification and any subsequent manual recovery after a failed
one-shot. Do not open a competing lock descriptor in the wrapper. Preflight
requires the active route to use an up USB network
interface, the internal `wlo1` to be managed and disconnected, the stock driver
bound and the helper absent. The unchanged supervisor also checks PCI identity,
running module BTF offsets and live interface state before takeover.

After the supervisor's independent unload/rebind path, the wrapper records and
compares USB interface/device/IP state and verifies the internal adapter remains
managed, disconnected, bound to rt2800pci, with no capture helper loaded.
Use a unique label for each reference condition and retain the mapping from
labels to the returned run directories. Inventory, capture logs and new raw
buffers stay under the ignored bundle. Promote evidence only through the
coordinator's manifest review. This wrapper was syntax-checked, not live-tested.

## Differential-CW discriminator

The offline fitter reads only supplied after-buffers:

```bash
tracks/sampling/.venv/bin/python tracks/sampling/fit_reference.py \
  --capture 137000=/absolute/path/tone137000/after.bin \
  --capture 383000=/absolute/path/tone383000/after.bin \
  --capture 911000=/absolute/path/tone911000/after.bin
```

For each offset `f`, it measures `arg E[a[n]* a[n+1]]` and the equivalent
phase increment for `b`, plus `arg E[a[n]* b[n]]`. The asterisk here means
complex conjugation. Against frequency, the slopes are `2π*Tword` and
`2π*delta` under a common stable LO and a constant relative lane response.
Constant LO error and static lane phase cancel in the differential slopes.
Conjugation flips both signs; `delta/Tword` is invariant.

The fitter requires at least 1024 words and coherence ≥0.98 at word lags
1/2/4/8 on each lane and between paired lanes; phase-progression residual must
be ≤0.03 rad. Three-offset slope residuals must be ≤0.01 rad and the two lane
word-stride estimates must agree within 2%. These are engineering gates, not
calibrated uncertainty bounds. Frozen or noisy buffers fail with no estimate.

The default absolute interval bound is an **assumed 200 ns**, including any
effective inter-lane delay. The chosen offset gaps are less than half a cycle
over that bound, permitting phase unwrapping within it. Delays outside the
bound can alias into plausible candidates. The bound is not verified merely
because the fit passes. Unknown lane-dependent frequency response, LO drift,
gain changes, a different physical byte encoding or non-tone input can bias or
invalidate the model. Refit each repetition separately; use independently
measured offsets, not nominal labels, when they differ.

Interpret candidate `delta/Tword≈0.5` as consistent with uniform `ab` spacing,
`≈-0.5` as reversed pair order, near zero as shared/duplicated timing, and an
intermediate ratio as staggered/gapped timing under the stated model. Do not
round automatically to one of these. A word rate is not a complex sample rate:
only independently confirmed contiguous pairs would permit `Fcomplex=2*Fword`.
Every result deliberately leaves physical sample rate null and verified layout
false. Independent marker evidence is required to promote those fields.

## Marker, pointer and time-order acceptance

Use the separately recorded 2 Mchip/s reference marker to determine a coarse
word-time scale from multiple known chip transitions. This first validates or
rejects the 200 ns bound and its aliases. Compare the measured CW candidate
times `t_a[n]=t0+n*Tword`, `t_b[n]=t0+n*Tword+delta` against the independent
reference receiver timeline, including known pulse shaping. Fit gain, constant
phase and one buffer-start offset on a prefix only; reserve a disjoint ≥256-chip
known-content window for validation. Search both spectral orientations and the
explicit lane/address alternatives, recording the full search family.

Acceptance requires the same signed word stride/order across all CW repetitions
and marker trials, word-rate agreement within 0.2% (or a tighter measured clock
budget), and ≥256 exact held-out chip decisions on each hypothesized lane after
excluding measured transition settling. Wrong/reversed/scrambled marker controls
must fail. Document symbol windows, errors, gain, timing residuals and omitted
samples. A fit with unexplained jumps, repeated words or unresolved aliases
does not establish uniform sampling. These comparison/acceptance steps are a
specified next analysis gate; a hardware marker matcher has not yet been
validated. They do not establish a decoded wireless protocol or FCS.

With external timing/order established, test possible start-pointer units by
comparing independently timed marker alignment against `CAP_CTRL & 0x1fff` in
each snapshot. Evaluate 1/2/4/8-byte units and a possible next-write/end-pointer
convention without changing preserved data. Only a consistent fit through the
memory wrap seam in several distinct captures can select a unit and direction.
To measure trigger-offset units, a later reviewed helper must vary only that
field at several documented settings while holding the independently measured
reference fixed. The unchanged helper preserves it, so this first script cannot
measure that transfer function or the second bank. Never derive offset units
from host poll duration.

## Recovery if an attempt fails

The existing supervisor attempts helper unload, independent PCI rebind and
NetworkManager management restoration in `finally`. The wrapper stops on a
failed capture or failed final state check. It does not attempt an automatic
second capture. Keep the coordinator present for each one-shot; forced process
termination, a kernel fault or power loss can bypass software cleanup.

If manual recovery is needed, retain the coordinator parent shell and FD 9 for
**all** recovery and verification. If that shell was lost, first reacquire the
same shared lock in a new interactive root shell, using the lock-opening
commands above. No other track may begin a live experiment while recovery is
pending. The wrapper's initial state checks also reject an incompletely restored device.
Use the recorded USB route as the management path; do not change its interface.
For the known internal PCI device only, the previously established recovery is:

```bash
# In the existing coordinator root shell, still holding FD 9.
# Inspect module use and the failed capture log before unload; never force rmmod.
sampling_recover() {
  if test -d /sys/module/rt3290_capture; then rmmod rt3290_capture || return 1; fi
  if test -L /sys/bus/pci/devices/0000:02:00.0/driver; then
    echo 0000:02:00.0 > /sys/bus/pci/drivers/rt2800pci/unbind || return 1
  fi
  echo 0000:02:00.0 > /sys/bus/pci/drivers/rt2800pci/bind || return 1
  nmcli device set wlo1 managed yes || return 1
}
sampling_recover
# Parent shell and FD 9 remain alive if the recovery function fails.
nmcli -g GENERAL.STATE,GENERAL.NM-MANAGED device show wlo1
readlink /sys/bus/pci/devices/0000:02:00.0/driver
test ! -d /sys/module/rt3290_capture
ip -j route get 1.1.1.1
```

Require internal state `30 (disconnected)`, management `yes`, stock driver,
helper absent, capture interface gone, and the original USB route/IP still up.
If management restoration unexpectedly associates the internal NIC, disconnect
that internal interface explicitly under the lock and verify again. If unload,
rebind or state verification fails, retain control of the recovery session,
record the failure and stop further tests; do not force DMA enables, overwrite
firmware, change boot configuration or keep retrying the hardware.
