# Tests beyond the published channel table

On 2026-11-14, the internal RT3290 was exercised with **21 hardware trials across
12 synthesizer-setting hypotheses**. Fifteen trials returned complete 32 KiB
snapshots; six ended in helper I/O errors with capture-stop failures. The stock
driver was rebound successfully after every trial. All nine 2437 controls
completed. **No signal in a new RF band was identified.**

This answers a narrower question than proving an unlocked wideband receiver:
the radio accepts RF synthesizer register values beyond the driver's channel
table, but register acceptance and snapshot completion do not establish the
actual local-oscillator frequency, RF lock, sensitivity, or received protocol.

## What was tested

The Wi-Fi channel table maps channel six to RF8=243, RF9=7, RF11 low bits=2.
Across its normal 2.4 GHz entries, the frequency labels match `10 × RF8 + RF9`
in MHz. The probe preserves the divider and extrapolates only N/K. Outside the
normal table this equation is **an unverified hypothesis**, not an established
tuning law for the chip.

Sources: the
[RT3290 channel switch](https://github.com/pkeeper/rt3290sta/blob/25f97eddb95d1412693b9546cb27149fb9fb934d/chips/rt3290.c#L2292)
and Linux v6.8's
[RF3290 configuration and RF channel table](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2800lib.c).
The upstream source is a reference, not a claim that it is byte-identical to
the running distribution-patched driver. Running-driver layout was checked
against live BTF before each trial.

| Nominal MHz hypothesis | Completed snapshots / trials | Observation |
| --- | --- | --- |
| 978 | 0 / 1 | Capture and stop failed; diagnostic header preserved |
| 1090 | 0 / 1 | Capture and stop failed; diagnostic header preserved |
| 1575 | 0 / 1 | Capture and stop failed; diagnostic header preserved |
| 2200 | 1 / 1 | Changed buffer returned; no RF signal identified |
| 2300 | 0 / 1 | Helper I/O error and kernel capture-stop failure |
| 2390 | 1 / 1 | Changed buffer returned; no RF signal identified |
| 2402 | 1 / 1 | Changed buffer returned; no BLE packet decoded |
| 2426 | 1 / 1 | Changed buffer returned; no BLE packet decoded |
| 2437 | 9 / 9 | Normal channel-six controls completed |
| 2480 | 1 / 1 | Changed buffer returned; no BLE packet decoded |
| 2500 | 1 / 2 | One complete snapshot and one helper I/O error |
| 2550 | 0 / 1 | Capture and stop failed; diagnostic header preserved |

These are sparse trials, not a frequency sweep, passband measurement, or
statistical estimate of reliability. The 1575 label is integer MHz; it is not
an exact GPS L1 tuning claim. The allowlist also contains unexecuted hypotheses
at 100, 433, 868, and 1800 MHz; their presence in code is not a test result.
No 5 GHz divider recipe was borrowed from a different Ralink radio.

## Isolation, recovery, and failure evidence

The supervisor first tunes the normal idle adapter to channel six. The helper
closes the sole monitor through the network core, suspends the stock driver,
and disables PCI bus mastering and host DMA before touching the synthesizer.
During each instrumented probe, MAC control read back `0x8` (RX only), DMA
control `0x60` (enable bits clear), RF1 `0x7` (TX-chain enable clear), and
TX_PIN_CFG `0x50f00` (PA-enable pins clear). These are configuration checks;
no independent RF emissions measurement was available.

Only RF8/RF9 are changed to select the candidate. RF11 is never written. The
normal RF3 VCO-calibration request is issued; RF1 and PA-pin controls keep the
transmit path disabled. Tuning and gate values are restored, the helper is
unloaded, and the stock PCI driver is rebound after each attempt. The external
USB adapter remains the Internet connection.

The first 2500 attempt and the 2300 attempt failed before the diagnostic sidecar
was added. Their JSON error records and filtered kernel messages are preserved;
no snapshot was returned. Four later failures preserve a `last-status.bin` header
even though opening the snapshot returned `EIO`. At 978, 1090, 1575, and 2550:

- The requested N/K tuple read back correctly.
- RF3's calibration request cleared to `0x08`.
- Capture completion and the immediate stop handshake both failed.
- Original RF8/RF9/RF11 read back as `0x4a07f3`; configuration restoration passed.
- Stock-driver rebind recovered the adapter; subsequent 2437 controls completed.

This directly demonstrates why a self-clearing calibration request is **not a
sufficient RF-lock test**. No independent RF PLL lock indicator or oscillator
measurement was established. A failed capture is a failure of this acquisition
path at that setting, not proof that every possible receive path is impossible.

Cleanup was revised to restore the stock synthesizer before asking the capture
engine to stop: a missing or unsuitable clock could otherwise prevent that
handshake. The explanation is a hypothesis; the change did not eliminate all
failures. Module SHA-256 values in every record distinguish the experiment
builds. Results spanning those builds should not be treated as a controlled
comparison of only one hardware variable.

There were six logged capture-stop failures, no new recorded PCI status bits in
the preserved snapshot/status headers, and no observed kernel Oops/BUG/trace in
the filtered experiment log. Driver recovery is verified for all 21 trials.
For the two earlier errors without a status header, register restoration and
PCI status cannot be independently checked from the saved header. No helper
remained loaded at the end; the internal interface was disconnected and managed.

## What the observations mean

The successful nominal 2200, 2390, and 2500 snapshots justify further receiver
characterization. They do **not** establish reception at 2.2 GHz, 2.39 GHz, or
2.5 GHz. The bytes could contain noise, residual in-band responses, an unlocked
oscillator's output, aliases, or another uncharacterized internal signal path.
The packing and sample clock also remain unverified. Byte distributions are
reported in [the analysis JSON](results/rf-probe-analysis.json) as memory
statistics; they are not calibrated signal-power measurements.

There is no evidence here of a hidden universal band-unlock command. There is
evidence that host-side RF register programming is less restricted than normal
Wi-Fi channel selection. Software channel restrictions and analog receiver
capabilities are separate questions.

The nominal 2402/2426/2480 settings are useful additions for future BLE work:
they provide tested register/capture configurations aligned with primary BLE
advertising frequency labels. A known advertisement with correct dewhitening,
length, and CRC is still required to establish actual BLE reception.

No additional radio hardware or known test transmitter was available. Proving
out-of-band reception needs a signal with independently known frequency and
content. Its baseband offset should move predictably with small tuner changes,
and it should disappear when the source is removed or the receiver is detuned.
A valid decode or an independent frequency measurement would be substantially
stronger evidence than these register/capture outcomes.

## Reproduction and evidence

Offline analysis and verification do not access hardware:

```bash
.venv/bin/python analyze_rf_probes.py
python3 tools/verify_evidence.py
python3 -m unittest discover -s tests -v
```

An explicit live control trial, on this specific laptop/kernel:

```bash
make -j2 -C locked-capture
sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 8 --probe-mhz 2437
```

The probe allowlist is enforced in both userspace and the kernel. Values are
hypotheses; the helper does not bypass regulatory channel selection by enabling
transmission. Batch tools stop on helper/recovery failures and require inspection
before further experimentation. Kernel timeouts do not guarantee recovery from
an arbitrary kernel deadlock; the original prototype limitations still apply.

Evidence is in `rf-probe-runs/`, the
[filtered kernel log](hardware/rf-probe-kernel-log.txt), and
[machine-readable analysis](results/rf-probe-analysis.json). Snapshot format v4
adds probe readback, isolation, and restoration fields while keeping v1–v3
recorded evidence readable. Ten offline tests cover old/new buffer boundaries,
truncation, unexpected formats, incorrect readback, enabled TX/DMA, changed
divider, and missing restoration.

![Observed snapshot outcomes for nominal tuning hypotheses](rf-probe-results.png)
