# Temporary Bluetooth local-query trial

On 2026-11-15, the coordinator executed one reviewed temporary-load trial on
`0000:02:00.1`. The driver and original pinned helper registered `hci0`; local
version, command-list and BR/EDR feature reads succeeded. BlueZ decoded the
returned version as **Bluetooth 2.1**, manufacturer Ralink Technology Corporation
(91). The LE feature read returned Command Status **0x0c, Command Disallowed**.
The LMP LE-controller bit and legacy LE scan-command bits were clear.

This establishes a local HCI exchange through the loaded driver/helper. It does
not establish an on-air Bluetooth connection, BLE advertisement reception,
physical RF performance, or a lack of LE capability in the silicon.

## Execution and recovery

The reviewed procedure ran from the Bluetooth worktree:

```bash
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/tracks/bluetooth-native/evidence/build-reproduced.json local-query-001
```

The shared Git hardware lock covered setup, queries and cleanup. No inquiry,
scan, advertising or pairing was requested. Normal controller initialization
also issued local setup commands, recorded in the HCI trace. The script exited
1 because of the LE query status; it did not repeat the experiment.

All eight [recovery checks](evidence/local-query-001/recovery.json) passed:
PCI binding/enable state, HCI controllers, rfkill, tracked modules, internal Wi-Fi
management/disconnection, connected-device states, the temporary character node,
and the Bluetooth service matched the baseline. A separate post-trial read-only
inventory confirmed no `rtbth`, Bluetooth core, capture helper or HCI controller
remained. The internal NIC was disconnected/managed under its stock driver.
These final-state checks do not measure whether connectivity was uninterrupted.

The module SHA-256 was
`89b81bd95398dd03eeb23334af675c21ca7a31b1289329da269d12a8556eecb2`;
the original helper SHA-256 was
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`.
The procedure/tool commit was `d0978b0d4d3db20c970fe0637ad9df61df4eae46`.
The standalone firmware-upgrade utility was not used. All trial components
were temporary; no package, service or boot configuration was installed.

## Saved evidence and decoder correction

[The evidence folder](evidence/local-query-001/) preserves before/after state,
original query JSON, build and tool provenance, helper log, BlueZ text and
btsnoop records, a trial-window kernel excerpt, assessment, and file hashes.
The original local `runs/` directory stays ignored. The excerpt's selection and
the original kernel-tail hash are recorded in the assessment.

The live exchange exposed an offline decoder error: `0x1002` was incorrectly
mapped to Supported_Commands octet 14 bit 4. That position is reserved in
[Core 6.0 Vol 4 Part E section 6.27](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host-controller-interface/host-controller-interface-functional-specification.html).
The corrected decoder leaves that bitmap result null and records the
successful query response separately. A regression test checks both values of
the reserved bit. Original `queries.json` remains byte-identical, including its
old interpretation; [decoded.json](evidence/local-query-001/decoded.json) is the
corrected offline result.

```bash
python3 tracks/bluetooth-native/hci_features.py \
  tracks/bluetooth-native/evidence/local-query-001/queries.json
btmon -r tracks/bluetooth-native/evidence/local-query-001/hci.btsnoop
python3 -m unittest discover -s tracks/bluetooth-native/tests -v
```

## Why this is not a hardware LE verdict

The live command and feature bytes match the helper's static CoreV21 tables.
Further static disassembly found that `BthInitializeAdapter` calls
`BthInitializeAsic`, then `BT_Initialise`. `BT_Initialise` unconditionally writes
the helper's adapter-version field to `0x32900003` at virtual address
`0x4a38a6` and clears its LE-enable byte at adapter offset `0x2ec6d` at
`0x4a38f6`, before configuration-table initialization. The hardcoded word is
software state, not an observed ASIC register.

`Dispatch_Le_Control_Command` tests that same flag at `0x40eedf`; its zero path
returns `0x0c` at `0x40eeea`. This is a software explanation consistent with the
live result. The runtime ASIC word and earlier flag value were not logged, so
the test cannot say whether preserving the ASIC-derived state would enable LE.
The original helper's debug-print path is effectively silent in this build.

The inspected newer helper is byte-identical outside the embedded replacement
firmware interval `[0xf4320, 0xfe31b)`. Its 39,797 differing bytes lie entirely
inside that interval; the host initialization and LE-dispatch instructions are
unchanged. Replacing the firmware alone does not remove the explicit host-side
override. It was not tried as a second hardware experiment.

The subsequent [offline gate study](https://github.com/bnelabs/rt3290-radio-lab/pull/14)
validated initialization and dispatch with hardware operations stubbed and both
initial flag values tested. A second original-helper trial then
[measured the actual ASIC register](ASIC_QUERY.md) as `0x32900015`, above the
vendor source's LE threshold. Any modified-helper local-query trial should
preserve and record genuine ASIC-derived state rather than force feature bits.
A known-beacon test remains a separate gate before claiming working BLE reception.
