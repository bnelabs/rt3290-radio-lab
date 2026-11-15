# Proposed coordinator gate: preserve ASIC state, then local queries only

**Proposal only. Nothing in this document has been run.** The offline matrix
supports a host-software gate explanation. A candidate helper is not established
as safe or functional on the physical controller by this isolated emulation.

## Before any hardware session

1. Review the two original assignments and the guest-only substitutions in
   `candidate-instructions.json`. Prefer the two-field candidate when the goal is
   to preserve both ASIC version and its derived LE decision. It must not replace
   a zero flag with one or alter supported-feature/command tables to advertise LE.
2. Complete a static review of the newly reachable native initialization paths,
   especially `RADIO_Initialise`, MCU, link layer, queues and coexistence. Those
   were stubbed in this study. Enabled `LECFG_Initialise` already attempts three
   register writes at `0x90c`, `0x910` and `0x924`; this is a hardware change before
   any information query is sent.
3. Prepare a private, temporary candidate from the exact reviewed original hash.
   Keep firmware bytes unchanged and record the candidate's full SHA-256, exact
   instruction preimages/replacements, source pin and tools. No candidate binary
   is produced by this study. Do not substitute the 2014 firmware-only helper as
   though it changed this host gate.
4. Add a reviewed observation method that records the in-memory ASIC word and LE
   flag just after `BthInitializeAsic`, and again before `BTCFG_Initialise`, without
   adding register writes or substituting synthetic values. The prior helper's
   `DebugPrint` implementation does not print these diagnostics. The original
   `0x32900003` overwrite is not an observation of hardware revision.
5. Update the coordinator's trial preparation to accept only that separately
   reviewed candidate hash. The original trial script intentionally validates
   the original helper hash and must not be bypassed silently. All modifications
   and instrumented paths need review before scheduling.

## One scheduled temporary session

The coordinator owns the exclusive common-directory `rt3290-hardware.lock`
through preflight, setup, query, recovery and final state verification. Preserve
the active USB network connection and the disconnected/managed internal NIC.
Use the original pinned firmware and the same reviewed kernel-module build so
that state preservation is the intended variable. Record that comparisons across
separate runs still have uncontrolled timing/device-state variation.

Use the existing preflight and recovery envelope with a bounded helper PID,
`btmon` capture and a new run directory. Record actual pre-configuration ASIC
word/flag before interpreting version or command responses. Stop if the ASIC word
is invalid (`0` or `0xffffffff`), does not match a reviewed chip family/revision,
or the captured state is ambiguous. A zero ASIC-derived LE flag remains zero.

Issue only Read Local Version Information (`0x1001`), Read Local Supported
Commands (`0x1002`), Read Local Supported Features (`0x1003`) and, if the preceding
state and LE bits warrant it, LE Read Local Supported Features (`0x2003`). Keep
exact Command Complete/Command Status bytes, statuses, timeouts and opcode
matching. Do not issue inquiry, scan, advertising-enable, pairing, connection,
Direct Test Mode, transmit or firmware-upgrade commands.

Use controller feature octet 4 bit 6, supported-command octet 25 bit 2 and the
successful `0x2003` result as separate observations. Supported Commands itself
has no assigned bitmap bit: octet 14 bit 4 is reserved in the
[Bluetooth HCI specification, section 6.27](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host-controller-interface/host-controller-interface-functional-specification.html).
A successful `0x1002` response establishes that read works. Version alone does
not prove optional capability support, and table changes do not prove RF behavior.

## Interpret and recover

- ASIC-derived flag 0 retained, BR/EDR tables and LE command refused: confirms the
  state-preserving candidate does not force LE; investigate the hardware gate
  separately.
- ASIC-derived flag 1 retained, LE tables and successful `0x2003`: validates a
  change in what the running helper exposes. RF reception remains unverified.
- Initialization errors, timeouts, crash, unexpected hardware state or new
  unsolicited activity: stop without retrying and preserve the failed evidence.

Perform the existing orderly HCI close, targeted helper shutdown, ordinary module
removal, temporary-node cleanup and before/after checks. Never force unload.
Resolve any failure before releasing the hardware for other tracks. This study
adds no boot configuration, system installation, persistent firmware change or
automatic repeated trial. A known-beacon passive-reception experiment would be a
separate later gate; it is outside this proposal.
