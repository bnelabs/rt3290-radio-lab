# State-preserving local-query experiment

**Archived failed experiment:** `preserve-query-001` reached `0x4a3916` before
`0x4ad316` and stopped before capability setup. All eight recovery checks passed.
No adapter fields, ASIC register or explicit local query were captured.
[The saved evidence](evidence/preserve-query-001/) preserves this failure.

The live path receives kernel event 3 and calls `BT_Initialise` directly at
`0x4afd3d`. It bypasses the helper's ASIC initializer. The kernel makes its own
ASIC decision but transfers only a four-byte event, not its adapter fields.
The helper zeros its separate allocation. Removing two assignments cannot
preserve a kernel decision the helper never received. The earlier seeded
offline model exercises a different caller and is conditional evidence only.
Do not rerun this candidate as a BLE fix. The remaining sections record the
original preparation and assumptions for review, not a validated live procedure.

This candidate removes only the two unconditional assignments documented in
[the original trial](LIVE_QUERY.md). Its full SHA-256 is
`3922a8eaa883ce58de402dc3273c6475d81957c2623cdf049f2b419e69b2775a`.
The original input hash, exact preimages, offsets and equal-length NOPs are
enforced by [helper_candidate.py](helper_candidate.py). Firmware and capability
tables remain unchanged. The candidate preserves a zero ASIC-derived LE flag;
it never assigns one. No binary is committed or installed.

The [measured register](ASIC_QUERY.md) is `0x32900015`. Before interpreting any
candidate response, [trace_helper.py](trace_helper.py) records the adapter's
8-byte ASIC word and 1-byte LE flag at two hardware breakpoints:

| Site | State | Adapter pointer |
| --- | --- | --- |
| `0x4ad316` | `BthInitializeAsic` has returned | saved pointer at `rbp-8` |
| `0x4a3916` | immediately before `BTCFG_Initialise` | saved pointer at `rbp-0x18` |

Both snapshots must have the same pointer, ASIC word `0x32900015` and flag 1,
consistent with the vendor revision comparison. Pointer-derived addresses are
checked against writable process mappings. No heap scan, inferior function call
or adapter-field write is used. GDB manages process startup and its own loader/
thread machinery. Stops affect timing, so this is an instrumented experiment.
The original procedure schedules a separate ASIC register READ32 after debugger
detach and before the four explicit local queries. None of those steps was
reached in this failed trial. The module and embedded firmware remain the prior versions.

## Reviewed additional initialization

The offline study's enabled LE configuration writes `0x90c=0`, `0x910=0` and
`0x924=1`: random-address and whitelist initialization. Native `RFinit3290`
additionally writes LE latency control `0x954=0x000c0004`. `LESTS_Initialise`
clears status; `LL_Initialise` registers callbacks; test initialization clears
DUT/test state. No unconditional direct startup scan, advertising, connection
or test-start call was found. HCI startup itself issues setup commands, which
must be preserved in the trace. Normal firmware/radio initialization and indirect
callbacks remain outside a proof of RF silence.

The helper has existing limitations: firmware-load timeout returns are not
propagated by `BT_Initialise`, RF-write status handling is weak, two timer
interfaces are no-ops, and its system-time function returns only `tv_usec`.
Local HCI replies cannot establish MCU, timing, link-layer or RF health.

## Coordinator execution

Prepare the fixed image offline; then use the shared-lock, temporary-load and
eight-check recovery envelope with a new run name:

```bash
python3 tracks/bluetooth-native/helper_candidate.py --prepare
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/evidence/build-reproduced.json preserve-query-001 \
  --preserve-asic-and-le
```

No inquiry, scanning, advertising, pairing, connection, test-mode or firmware-
upgrade command is requested by this experiment. On any unexpected state,
timeout or recovery mismatch, stop without automatic retries and preserve logs.
The coordinator uses exact trial PIDs and ordinary module removal; never force
unload. Successful LE information replies establish the running software's
exposed capability only. A known-beacon reception test is a separate gate.
