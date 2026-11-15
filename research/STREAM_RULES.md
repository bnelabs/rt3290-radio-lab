# Rules for independent RT3290 research streams

The user requested separate research streams covering the hardware's uses,
including Bluetooth, Zigbee, and other spectra. `research/streams.json` is the
coordinator's registry. Each track owns `tracks/<id>/` and a dedicated branch.

## Workspace and integration

Create a managed worktree from `research/capability-streams`. Await creation and
use its returned `workspaceRoot` for every shell operation and file edit. Work
on `research/stream-<id>`. Do not switch branches in the inherited main checkout.
Read your track README for the concrete first-pass deliverable.

Keep new source, results, tests, references, and reports under your track folder.
Import existing root modules without modifying them. Do not edit root reports,
the shared evidence manifest, other tracks, or this registry. Keep external
checkouts, environments, downloaded proprietary firmware, and build outputs
ignored. Record source revisions and hashes rather than committing third-party
driver trees or firmware images.

Run appropriate focused verification, commit and push the dedicated branch, and
open a draft PR targeting `research/capability-streams`. Report findings, evidence
paths, verification, remaining uncertainty, commit, and PR URL. Do not merge.

## Shared hardware

The first pass permits read-only hardware inventory, source inspection, offline
analysis, and driver builds against installed headers. It does not include
loading modules, binding/unbinding devices, tuning radios, changing interfaces,
Bluetooth discovery, transmitting, installing system packages or drivers, or writing
PCI/MMIO/EEPROM/flash. Those are coordinated experiments in the main task, not
independent actions by competing tracks. Produce an executable experiment and
recovery procedure where a live test is the next evidence gate.

Local virtual environments and development dependencies are allowed. Reuse the
existing signal-analysis environment read-only if suitable; do not modify a
shared environment while another track may be using it.

For any subsequently coordinated radio mutation, the coordinator holds the
shared lock at `<absolute git-common-dir>/rt3290-hardware.lock` for the entire
setup, experiment, recovery, and state verification. All worktrees use the same
git common directory. A lock prevents cooperating tasks from colliding; it does
not make arbitrary hardware operations reliable. Preserve the active USB
network connection and record the final state of the disconnected internal NIC.

No persistent boot configuration, firmware replacement, EEPROM programming, or
unattended repeated hardware trial is part of this first pass.

## Evidence standard

Consult primary sources for protocol facts and hardware programming. Pin source
revisions where possible. Distinguish source definitions, read-only observations,
synthetic tests, recorded-corpus results, and new live reception. A synthesizer
register readback is not a frequency measurement or a protocol decode.

The sample clock, physical I/Q layout, time ordering, gain, and receive passband
are unverified. Preserve unknown values as null. Label assumed rates, encodings,
frequency labels, link budgets, and generated signals explicitly. Do not present
synthetic success as RT3290 reception. CRC/FCS, framing, and known-content checks
are required before claiming a decoded protocol; waveform repetition alone is
insufficient. Avoid inventing spatial coordinates or motion labels.

Keep earlier evidence byte-identical. Use existing recorded buffers read-only.
New evidence should identify its input hashes, tool/source revisions, parameters,
and reproduction command. The coordinator refreshes the shared manifest after
reviewing and integrating a completed track.
