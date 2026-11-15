# Measured Bluetooth ASIC version

The coordinator's second temporary local-query trial, `asic-query-001`, read
the Bluetooth ASIC version register at offset `0x300` on 2026-11-15. It returned
**`0x32900015`**: family `0x3290`, revision `0x0015`. The pinned vendor source's
LE eligibility threshold is revision `0x0011`, so this measured revision passes
that check. This supports investigating the helper's later software override;
it does not establish working BLE radio operation.

## What was measured

The unchanged, pinned helper and the previously reproduced module registered
`hci0`. After controller startup, [the read-only observer](observe_asic.py)
borrowed the helper's existing device descriptor with `pidfd_getfd` and issued
one `READ32` ioctl (`0xc0046b02`) for offset `0x300`. It neither reopened the
character device nor issued a register-write ioctl. The shared hardware lock,
helper identity, PCI identity and character-device identity were checked first.

The register definition comes from pinned `loimu/include/rt3298_iomap.h`:
`ASIC_VER_CSR` is `0x300`, the high word identifies the family, and the low word
identifies the revision. The same header defines the LE threshold as `0x11`.
The driver read path and observer request layout are documented in
[the observer](observe_asic.py). This is a Bluetooth-function register read,
separate from the Wi-Fi MAC version register and the helper's hardcoded word.

## Result and limits

The original helper still exposed the Bluetooth 2.1 profile. Three local
information queries succeeded; the LE feature query returned Command Disallowed
(`0x0c`). That result is consistent with [the traced helper override](LIVE_QUERY.md),
which replaces its adapter-version word with `0x32900003` and clears the LE flag
after ASIC initialization. The newly observed register value is not that
software word. This trial did not capture the helper's earlier in-memory flag.

No inquiry, scanning, advertising or pairing was requested. The trial exited
1 because of the known LE query rejection. All eight
[baseline recovery checks](evidence/asic-query-001/recovery.json) passed.
These are final-state checks, not a measurement of uninterrupted connectivity.
No persistent module, service or boot configuration was installed.

[Saved evidence](evidence/asic-query-001/) includes the register result, original
query replies, before/after inventories, recovery checks, HCI recording, helper
log, build/tool provenance, trial-window kernel excerpt and SHA-256 manifest.
The observer/coordinator version is commit
`6f6db8f7add21c05f79912b58917dd1c3d680660`. All **22 native-track tests** pass.

## Next experiment

The separate [offline gate study](https://github.com/bnelabs/rt3290-radio-lab/pull/14)
verified the relevant initialization/dispatch behavior with hardware paths
stubbed. A candidate should preserve the ASIC-derived version and LE decision,
record those fields, and first attempt only local information queries under
the existing recovery procedure. No modified helper was executed in this trial.
Successful local LE replies would still require a separate known-beacon
reception experiment before claiming physical BLE support.
