# Zigbee and Thread PHY

Uses covered: 2.4 GHz IEEE 802.15.4 sensor frames.

First pass: [findings and reproduction](REPORT.md),
[coordinator experiment and recovery](EXPERIMENT.md),
[pinned sources](sources.json), and [generated evidence](results/).
The offline tools use Python's standard library and establish no live RT3290
reception or Thread network. Start with:

```bash
python3 -m unittest discover -s tracks/zigbee-thread -p 'test_*.py' -v
python3 tracks/zigbee-thread/run_synthetic.py
```

## First pass

Build a source-backed offline 2.4 GHz 802.15.4 receive/validation experiment: standard chip-to-symbol mappings, O-QPSK/half-sine assumptions, preamble/SFD/length and FCS. Cross-check known vectors from primary sources and distinguish chip/bit decoding from a calibrated I/Q demodulator. Add synthetic positive/negative tests and a reproducible corpus inspection where meaningful. Quantify the snapshot-duration limit and design a short known-packet live experiment. No Thread network or actual RF reception claim without evidence.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-zigbee-thread`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.
