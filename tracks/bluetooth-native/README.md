# Native Bluetooth controller

Uses covered: Ordinary Bluetooth and native LE advertising.

**Latest verified result:** [a ten-second passive BLE listen](PASSIVE_BLE.md)
delivered ten advertising reports after an explicit temporary measured-state
import into the original helper. BlueZ independently decoded the same count and
RSSI range; all eight recovery checks passed. Raw third-party broadcast details
remain local. No permanent driver fix or controlled transmitter validation is
claimed. The earlier two-instruction candidate is archived after exposing a
missing kernel/helper state transfer.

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

**Coordinator follow-up:** [one temporary live local-query trial](LIVE_QUERY.md)
registered a controller and obtained three successful HCI replies. The original
helper exposed the Bluetooth 2.1 profile and rejected the LE read; recovery
matched the original state. That first trial did not test on-air reception.

The [second temporary trial](ASIC_QUERY.md) measured ASIC version `0x32900015`,
which passes the vendor source's LE revision check. The original helper still
disabled LE, and all eight recovery checks passed. At that stage the observer
and existing tools had 22 passing tests. The latest native suite has 43 passing
tests; the later passive reception result is linked above.

Four pinned upstream/fork builds fail on the installed Ubuntu 6.8 headers. A
minimal compatibility patch builds successfully, including a fresh reproduction.
The helper/firmware dependency and actual HCI query flow are traced. That initial
offline pass ran no module, helper, discovery or HCI query. The later coordinator
trial establishes local HCI replies. Later measured-state import and passive
reception are documented separately above.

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
