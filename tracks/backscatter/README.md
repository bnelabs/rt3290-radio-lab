# Backscatter and cross-radio signaling

Uses covered: Wi-Fi backscatter tags and cross-technology communication.

## First pass

Study concrete published backscatter and cross-technology systems using their primary papers/source. Map which RT3290 packet receive features are actually usable, and what external tag, exciter or cooperating receiver/transmitter is required. Deliver a runnable timing/link/airtime or packet-compatibility experiment with source-backed assumptions and validation, plus an implementation-ready known-message experiment. Keep receiver-side passive Wi-Fi, active waveform emulation, and beacon-timing signaling distinct; do not imply the laptop alone is a passive tag.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-backscatter`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.

## First-pass result

See [FINDINGS.md](FINDINGS.md) for the source-backed capability map, airtime
experiment, evidence limits, and offline commands. The standard-library tools
and synthetic results are in this folder. [LIVE_EXPERIMENT.md](LIVE_EXPERIMENT.md)
is the unexecuted coordinator handoff for known-message reception and recovery.
