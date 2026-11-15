# Capture encoding and acquisition

Uses covered: Sample clock, I/Q mapping, chronology, gain and continuous capture.

## First pass

Dig into the strong within-word/across-word correlation asymmetry documented in LAYOUT_RESEARCH.md. Test alternative lane/time-spacing and memory-interleave models on immutable recorded buffers with controls. Trace capture buffer size/banking, pointer units, ADC clocks, trigger offsets and DMA ownership in chip-specific or qualified related-chip sources. Produce a runnable discriminator, focused validation, and a precise known-reference experiment that could establish rate and time order. Audit the resource requirements for continuous acquisition without claiming it works.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-sampling`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.
