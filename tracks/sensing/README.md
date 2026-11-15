# RF sensing and spatial measurements

Uses covered: RSSI mapping, motion, multipath, CSI, beamforming feedback, Doppler and 3D feasibility.

## First pass

Separate the actual observables available through the RT3290 from the separate 5 GHz USB adapter. Inspect monitor/beamforming-feedback capabilities and relevant primary-source implementations without interrupting the active USB link. Deliver a concrete labeled RSSI/channel-measurement tool, packet/parser experiment or observability check with focused tests and synthetic/recorded evidence. Specify what would establish repeatable motion/multipath sensing and what coherence, geometry or hardware is missing for Doppler and 3D. No invented coordinates, measured scenes or motion labels.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-sensing`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.
