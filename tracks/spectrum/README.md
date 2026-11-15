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
