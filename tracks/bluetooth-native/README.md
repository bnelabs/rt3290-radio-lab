# Native Bluetooth controller

Uses covered: Ordinary Bluetooth and native LE advertising.

## First pass

Inspect the separate 1814:3298 function, current driver/firmware implementations and HCI transport. Compare the previously pinned loimu driver with current primary-source forks, pin revisions, and attempt an offline build against the installed 6.8.0-149-generic headers without installation or module loading. Trace the userspace helper/firmware dependency and actual HCI local-version, supported-command and LE-feature query path. Produce a read-only preflight tool, source/build evidence, and a concrete temporary-load/feature-query/recovery procedure for the coordinator. Register definitions alone cannot prove BLE.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-bluetooth-native`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.

## First-pass results

[Findings and primary sources](REPORT.md) · [Coordinator procedure](COORDINATOR.md)

Four pinned upstream/fork builds fail on the installed Ubuntu 6.8 headers. A
minimal compatibility patch builds successfully, including a fresh reproduction.
The helper/firmware dependency and actual HCI query flow are traced. No module,
helper, discovery or HCI query ran; native Bluetooth and BLE remain unverified.

Read-only preflight and offline checks:

```bash
python3 tracks/bluetooth-native/preflight.py
python3 -m unittest discover -s tracks/bluetooth-native/tests -v
python3 tracks/bluetooth-native/query_controller.py
bash tracks/bluetooth-native/coordinator_trial.sh
```

The last two commands print plans by default. Their execution options belong to
the coordinator's separately scheduled hardware session. See the report for
pinned builds, firmware hashes, evidence paths and reproduction commands.
