# Temporary measured-state import

The failed [two-instruction candidate](CANDIDATE_TRIAL.md) exposed a missing
state transfer: kernel event 3 carries only its event number. The helper's own
zeroed adapter never receives the kernel's ASIC word or LE decision, and calls
`BT_Initialise` directly. The earlier seeded offline model assumed a different
entry path. The candidate is archived and its coordinator option disabled.

This separate diagnostic uses the **original helper file and firmware**. GDB
explicitly imports measured state into its temporary adapter memory. It is not
state preservation or a persistent fix, and any LE replies can still come from
host tables without proving working firmware, timers, link layer or radio.

At `0x4a3916`, immediately before `BTCFG_Initialise`, the driver requires:

- Original helper SHA-256 and the shared hardware lock; matching process identity.
- Event-3 caller return `0x4afd42` and a pointer from the reviewed `rbp-0x18` slot.
- Original helper fields `0x32900003` and LE flag 0, in writable mapped memory.
- A genuine register READ32 through its existing descriptor returning `0x32900015`.

It then writes exactly eight bytes at adapter offset `0x20` (the zero-extended
measured version) and one byte at `0x2ec6d` (the vendor revision comparison's
result). No capability tables, code, firmware or other fields are patched.
The register value and original values are logged. Reads verify the two writes.
At `0x4afd42`, after `BT_Initialise` returns, both fields and the pointer must
still match. The debugger detaches immediately. A second independent version
READ32 and process-identity check precede the four explicit local queries.

The kernel's event synchronization timeout is one second. The recorded
first-stop-to-detach interval covers only instrumentation, not the full kernel
deadline; inspect kernel/HCI traces for timeouts. Native startup may reach the
additional LE initialization reviewed in [CANDIDATE_TRIAL.md](CANDIDATE_TRIAL.md).
It is not established to be RF silent. No inquiry, scanning, advertising,
pairing, connection or test-mode command is requested by this trial.

The inert C fixture verifies the real GDB driver with a mocked register result;
it performs no radio access. Thirty-three focused tests cover the tools,
including exact import addresses/data and rejection before writes. The prior
positive and inconsistent-state termination fixtures also pass.

```bash
python3 tracks/bluetooth-native/check_trace_fixture.py --import-state
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/evidence/build-reproduced.json import-query-001 \
  --import-asic-state
```

The existing temporary-load, exact-PID cleanup and eight-check recovery envelope
applies. No automatic retry, forced unload or persistent installation is used.
Known-beacon reception remains a separate later experiment.

## First live result

`import-query-001` completed successfully. The original fields were observed as
`0x32900003` / flag 0; the version register returned `0x32900015`. The explicit
eight-plus-one-byte import was verified before configuration and after native
initialization. All four local query statuses were zero. HCI and LMP version
bytes were 6 (Bluetooth 4.0); LE feature bytes were `01 00 00 00 00 00 00 00`,
and the reported LE/scan command bits were set.

The first-stop-to-detach instrumentation interval was about 109 ms. The saved
kernel trial excerpt contains no HCI failure or synchronization-timeout message;
this is not full firmware/timing validation. All eight recovery checks passed.
The USB Wi-Fi log recorded a roam between access points during the trial, of
unknown cause. Final connected-state equality does not mean uninterrupted
connectivity. The original full kernel tail remains local; the published excerpt
omits unrelated USB AP identifiers and records that selection in the assessment.

[The hashed live evidence](evidence/import-query-001/) establishes exposed local
LE functionality after a diagnostic state import. It does not establish BLE
advertisement reception or a production driver/helper fix.
