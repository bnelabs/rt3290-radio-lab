# Other RF spectra and tuning

Uses covered: Sub-GHz, aircraft, satellite, 2.4 GHz tuning and the separate 5 GHz adapter.

## First pass

Trace RT3290-specific synthesizer fields, divider paths, VCO calibration, receive filters, analog/antenna constraints and possible lock indicators using primary sources. Reconcile all 21 existing tuning trials with actual register settings and failures. Inspect the separate USB PHY capabilities read-only. Produce a machine-readable target/constraint map and runnable offline checks distinguishing nominal tuning labels from measured reception, including 433/868/978/1090/1575/2200 MHz and 5 GHz. Define an independent oscillator or known-signal experiment for promising settings. Do not run new tuning probes in this first pass.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-spectrum`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.

## First-pass artifacts

- [Findings and source trace](REPORT.md), [pinned sources](sources.json).
- [All 21 reconciled trials](results/trials.json), [CSV](results/trials.csv),
  and [target/constraint map](results/target-constraints.json).
- [Read-only inventory](inventory-readonly.json) distinguishes the USB 5 GHz
  PHY from the internal RT3290.
- [Coordinator experiment and recovery](EXPERIMENT.md); no live trial was run.

Reproduce with no extra dependencies or hardware access:

```bash
python3 tracks/spectrum/analyze_spectrum.py --check
python3 tracks/spectrum/test_spectrum.py -v
python3 tracks/spectrum/check_reference.py tracks/spectrum/examples/synthetic-reference.json
python3 tools/verify_evidence.py
```

The reference example is synthetic. Its assumed 20 MHz rate and 2.2 GHz
zero-offset frequency are not hardware measurements. Physical clock, layout,
RF lock and passband remain unverified.
