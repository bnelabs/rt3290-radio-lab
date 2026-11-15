# BLE from Wi-Fi-side waveforms

Uses covered: BLE advertisements and owned sensor telemetry.

## First pass

Implement a bounded offline legacy LE 1M advertisement validation path: access address, bit order, channel whitening, length and CRC. Verify against independent published or independently generated known vectors. If feasible add synthetic GFSK demodulation with controlled noise/offsets and test rejection of false frames. Examine the existing nominal 2402/2426/2480 buffers under explicitly assumed sample layouts/rates only. Produce runnable tooling, focused tests and results; synthetic success is not RT3290 reception.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-ble-waveform`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.
