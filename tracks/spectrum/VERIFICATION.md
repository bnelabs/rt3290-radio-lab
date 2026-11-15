# Verification record

Executed on 2026-11-15 in the managed spectrum worktree. No hardware mutation
or system installation was performed.

| Command | Result |
| --- | --- |
| `python3 tracks/spectrum/analyze_spectrum.py --check-sources` | Generated the track's derived outputs; all five cached source files match pinned lengths and SHA-256 values. |
| `python3 tracks/spectrum/test_spectrum.py -v` | 12 tests passed, including original-corpus checks and negative controls. |
| `python3 tracks/spectrum/analyze_spectrum.py --check --check-sources` | All 21 trials reconciled; committed-output candidates exactly reproduce; source hashes match. |
| `python3 tracks/spectrum/check_reference.py tracks/spectrum/examples/synthetic-reference.json` | Synthetic affine model passed; candidate 20 MHz rate / 2.2 GHz zero offset reproduced. Physical measurements remain null. Output saved in `results/synthetic-reference-fit.json`. |
| `python3 tools/verify_evidence.py` | 165 existing evidence files, four legacy/control runs, 12 isolated captures, five passive observatory sessions, 21 tuning probes (15 complete) verified. |
| `git diff --check` | Passed. |

The main reconciliation records input file sizes, hashes and its own tool hash
in `results/trials.json`. The synthetic fit records its tool and input hashes.
The baseline code/corpus revision is
`af1870cddc0ea3c090f2a6d25e50953137b3542e`. Source revision/byte identity is
recorded in `sources.json`.

The read-only inventory command was:

```bash
python3 tools/inventory_radios.py --output tracks/spectrum/inventory-readonly.json
```

It returned two Wi-Fi PHYs, no HCI controllers, successful capability reads,
stock rt2800pci binding, no capture helper and disconnected/managed internal
Wi-Fi. The USB PHY's advertised 5 GHz capabilities are separate from RT3290.
