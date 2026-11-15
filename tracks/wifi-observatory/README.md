# Practical Wi-Fi measurements

Uses covered: Channel planning, activity, receive health, rates, follow-up capture and before/after comparison.

## First pass

Review the existing radio_observatory.py and practical evidence, then add a concrete useful offline improvement or measurement-quality tool within this track. Validate interval/counter arithmetic, FCS accounting, sequential-channel comparisons, timing and follow-up-capture delay with meaningful fixtures. Deliver a reproducible analysis or labeled-session workflow and explicit interpretation limits. Prepare any short passive live measurement for coordinator scheduling; this first pass may not change interfaces or tune the radio.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-wifi-observatory`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.
