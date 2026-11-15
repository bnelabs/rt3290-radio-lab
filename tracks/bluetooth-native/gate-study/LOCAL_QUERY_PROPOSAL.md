# Proposed coordinator gate: explicit measured-state import

The two-NOP preservation proposal is superseded. On the actual event-3 path,
the helper starts with a separate zeroed adapter; the kernel's ASIC word and LE
decision are not transferred. [The corrected event experiment](EVENT_PATH.md)
shows that both original and two-NOP variants keep LE disabled on this path.
The original 36 seeded cases remain conditional function models.

This study implements no bridge and runs no hardware session. The following is
an explicitly different, separately reviewed coordinator experiment: read the
actual register through the original helper's existing descriptor, then import
that word and the vendor-derived flag into the helper before capability setup.
This changes running helper data. It must not be called preservation or evidence
that these fields were already shared with the kernel.

## Fixed observation and intervention boundaries

Use the original pinned helper SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`,
unchanged code, capability tables and embedded firmware. Retain the prior reviewed
kernel-module build. Record all tools, input hashes, process identity and timing.

At hardware breakpoint `0x4a3916`, immediately before `BTCFG_Initialise`:

1. Validate the exact helper PID, start ticks and executable hash. Read the saved
   adapter pointer at `rbp-0x18`, cross-check `$rdi`, and verify both field ranges
   belong to writable mappings. Require the saved caller return at `rbp+8` to
   equal `0x4afd42`, identifying the direct event-3 call. A pointer from a different
   frame is not interchangeable with this one.
2. Record and require the original pre-intervention state: eight-byte word
   `0x32900003` at adapter offset `0x20`, byte flag `0` at offset `0x2ec6d`.
3. Duplicate the existing helper descriptor with `pidfd_getfd`; do not reopen
   `/dev/rtbth`, which has one-opener semantics and HCI attach/detach effects.
   Validate the inherited common lock, module, PCI identity, descriptor and helper
   hash. Perform one READ32 of offset `0x300`, close the duplicate, and retain the
   raw value and interpreted family/revision. Do not call inferior functions.
4. Require the reviewed actual word `0x32900015`; derive flag 1 from the vendor
   family/revision rule. Write only the zero-extended eight-byte word and one-byte
   flag at those two offsets, recording exact before/after bytes and readback.
   This imports a measurement; setting a literal flag without its checked
   measurement would be a different experiment. Unexpected input stops the trial.

Continue to `0x4afd42`, after `BT_Initialise` returns but before its event SYNC
ioctl. The adapter pointer is now saved at `rbp-0x38` in `RtbtCoreThread`.
Require the same pointer, word and flag, then detach promptly. These two points
bracket capability, LE, MCU, radio, coexistence and codec initialization. They do
not establish that every other hardware-derived field is correct or shared.

The kernel event handler waits only `HZ` (one second) for SYNC, at
`rtbth_core_us.c:409`. The second breakpoint is still before that acknowledgment.
Record instrumentation elapsed time and inspect kernel timeout/error logs.
First-stop-to-detach time excludes earlier kernel/setup latency and cannot prove
the kernel deadline was met. Existing firmware-load error propagation and timer
limitations remain; successful local replies cannot establish initialization or
RF health.

After detach, independently cross-check the ASIC register through the existing
helper descriptor and validate the same PID/start ticks/hash before queries.
Keep the two register reads distinct in provenance. No third read, repeated load,
retry or additional intervention is implied by this proposal.

## Session envelope and interpretation

The coordinator owns the exclusive common-directory `rt3290-hardware.lock`
through preflight, setup, intervention, queries, recovery and final verification.
Preserve the active USB network connection and disconnected/managed internal
NIC. Use a new run directory and retain HCI capture from before controller setup.
HCI startup can issue setup commands and hardware initialization enables DMA;
this is not a proof of RF silence.

The imported flag makes additional native paths reachable. LE configuration
writes `0x90c=0`, `0x910=0`, `0x924=1`; RF initialization can write
`0x954=0x000c0004`. The offline model intercepts those configuration writes and
stubs RF/MCU/link-layer work. It does not validate the old firmware's LE ABI,
hardware timers, coexistence arbitration, queued events or radio behavior.

Following successful readback and detach, issue only the four existing local
information reads: `0x1001`, `0x1002`, `0x1003`, `0x2003`. Keep exact matched
Command Complete/Command Status bytes, statuses, errors and timestamps. No
inquiry, scanning, advertising-enable, pairing, connection, test-mode, transmit
or firmware-upgrade command is part of this experiment.

Assess LMP feature octet 4 bit 6, supported-command octet 25 bit 2, scan-command
bits 26/2 and 26/3, and the successful `0x2003` response separately. Read Local
Supported Commands itself has no assigned command-bitmap bit. A successful
`0x1002` response establishes that read works; version and software table
selection establish no RF reception.

If the imported fields survive and LE replies succeed, the result supports
running software exposure after an explicit measured-state import. It does not
validate the rejected NOP candidate, unmodified-helper LE support, firmware
health or on-air BLE operation. On unexpected state, initialization error,
timeout, crash, unsolicited activity or recovery mismatch, stop without retrying
and preserve evidence.

Use the existing targeted helper shutdown, ordinary module removal, temporary
node cleanup and eight before/after checks; never force unload. Resolve any
recovery failure before other hardware work. A known-beacon passive-reception
experiment is a separate later gate.
