# Proprietary 2.4 GHz GFSK

Uses covered: Known nRF24-like telemetry and sensor links.

## First pass

Select one concrete 2.4 GHz protocol supported by primary documentation, such as the nRF24 Enhanced ShockBurst packet format. Implement or validate a bounded offline framing/address/CRC experiment with independent vectors and synthetic positive/negative tests. Separate modulation compatibility, framing compatibility and hopping/address knowledge. Assess which existing capture/tuning settings could contain a known short frame under explicit bandwidth and timing assumptions, and specify the required cooperating test transmitter.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-proprietary-gfsk`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.
