# Existing-helper TX configuration observer

`observe_native_tx.py` is **PLAN by default** and performs no target access unless
`--execute` is supplied. The coordinator can invoke it inside an existing root
BLE utility session while retaining that session's exclusive common lock on
**FD 9**. The observer does not acquire the lock or start a hardware session.

```bash
# Offline, no process/device access:
python3 tracks/proprietary-gfsk/observe_native_tx.py

# Coordinator only, inside the existing root session with FD 9 still inherited:
python3 tracks/proprietary-gfsk/observe_native_tx.py --execute \
  --bridge-state /ABS/TRIAL/helper-state.json \
  --output /ABS/NEW/tx-config.json
```

The input must be the verified process-local bridge record for that still-running
helper: original ELF SHA, PID/start ticks, nine-byte import, unchanged code and
firmware, and matching before/after-initialization adapter pointers. The observer
rechecks the live root process's start ticks and executable SHA before and after
reading. It requires the pinned ET_EXEC text mapping and guarded private
adapter/global/data mappings, matched to the executable's device/inode and ELF
file offsets where applicable. It never discovers or selects another helper.

Two back-to-back snapshots must match, with stable identity/maps and the inherited
exclusive lock still held. Each reads at most **29 process-memory bytes**:

- Adapter +0x20 and +0x2ec6d verify the measured ASIC word and imported LE flag.
- +0x28..0x2a: RF version, EEPROM format version, EFUSE selection.
- +0x2eb40..0x2eb42: scan/test, advertising and initiator power indices.
- +0x2ec6e: the private hardware-timer flag.
- ELF global **0x702598**: the power-table pointer, then exactly **five** bytes
  at class-1 table **0x6f4188** or **four** at class-2 table **0x6f418d**.

Those addresses are unambiguous only for original helper SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`,
source revision `dea896a66a21c713d4a0b77a0ebc45a891234f21`. Their actual symbol
addresses and transmit lookup sites are pinned in
[the dependency audit](NATIVE_TX_STATE.md) and verified by the offline observer
checks. An unfamiliar table pointer, incompatible mapping, out-of-range index,
identity change or unlocked FD causes refusal; no address or length is guessed.

Target memory is opened read-only and read with `pread`. Target metadata is read
from `/proc`; local bridge/ELF/Git-lock metadata supplies identity guards. There
are no HCI calls, ioctls, EEPROM/device opens, ptrace attachment, native-helper
execution or target writes. Output is published to a new file after all guards
pass; existing evidence is never replaced.

Public output contains raw configuration bytes/codes and verification flags.
PID, start ticks, adapter/table pointers, mapped paths and process identifiers are
omitted. `measured_power_dbm` remains null and `rf_transmission_verified` remains
false. Matching repeated snapshots are a bounded consistency check, not a paused
process or an atomic snapshot of all controller state. The observer does not
read MCU memory or claim that a power byte was applied on air.

This track tested the observer with synthetic ELF/maps/memory/bridge/lock
fixtures and its default plan. The coordinator subsequently executed the pinned
observer commit `98b6bf737149237d8268da92638a00cdfcc5b830` in the existing native
`bridge-tx-config-001` session. Its wrapper inherited the already-held helper
FD 9 through `pidfd_getfd`, without opening another lock file. The observer's
identity/mapping/lock guards passed and its repeated snapshots matched.

The [redacted result](results/bridge-tx-config-001/tx-config.json) records RF
version **0xa0**, helper EEPROM format **1**, EFUSE selection **true**, all three
power indices **3**, hardware-timer flag **0**, and class-1 table
**02 0d 1e 2f 3f**. Each selected code is **0x2f (47)**. The
[tool provenance](results/bridge-tx-config-001/tx-config-tool-provenance.json)
matches this observer's exact source hash. See the
[source interpretation](NATIVE_TX_STATE.md#coordinator-observation-bridge-tx-config-001).

The observer performed no target writes or HCI/register/EEPROM/radio operations.
That statement applies to the observer; the surrounding coordinator trial did
perform native HCI/RF commands. This stream accessed only the two exported
files, and performed no live process or hardware access. The coordinator
confirmed trial exit status 0, all eight recovery checks passed, and lock release.
