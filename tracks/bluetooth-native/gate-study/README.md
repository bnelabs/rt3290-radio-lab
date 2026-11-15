# Offline Bluetooth gate study

The original helper's `BT_Initialise` overwrites ASIC-derived state and disables
LE before capability setup. This study executes selected **actual x86-64 function
bytes inside Unicorn**, with explicit stubs for hardware and unrelated subsystems.
It never starts either native helper, runs embedded firmware, opens a device or
uses an HCI socket. All guest ASIC versions and EEPROM/MMIO values are synthetic.

**Result:** 36 emulated cases across two pinned helpers and 13 focused tests pass.
The original code clears an input LE flag of either 0 or 1 and produces a LE
command-dispatch return of `0x0c`. Removing the overwrite preserves the earlier
ASIC decision. Physical ASIC revision and radio LE support remain unknown.

## Inputs and reproducibility

| Input | Revision | Full helper SHA-256 |
| --- | --- | --- |
| [loimu](https://github.com/loimu/rtbth-dkms/tree/dea896a66a21c713d4a0b77a0ebc45a891234f21) | `dea896a66a21c713d4a0b77a0ebc45a891234f21` | `3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b` |
| [florescu-theodor-n4h](https://github.com/florescu-theodor-n4h/rtbth-dkms/tree/ccdb20ef878d5514d300308252c447ae119715f9) | `ccdb20ef878d5514d300308252c447ae119715f9` | `ffb56e6f3950ec0368e4d4bf492cf7f6964c12fe9054d4671b49530c7be7a706` |

The existing cached files were read as inputs and copied as nonexecutable files
under this study's ignored `.cache/`. No third-party source, helper, firmware,
patched helper or virtual environment is committed. The reader rejects all other
full-file hashes before emulation. Source input paths, hashes, function addresses,
function-byte hashes, candidate instruction substitutions, guest image hashes,
entry traces, instruction counts and every stub invocation are saved in
[results/emulation.json](results/emulation.json). The firmware replacement is the
only difference between the two input files: all 39,797 changed bytes are inside
`[0xf4320, 0xfe31b)`. Code and tables outside it are identical.

Run from the repository root. Supply the two cached helper files from the prior
track or fetch those exact repository revisions into an ignored location. Copy
only their bytes into the paths below; **do not execute them**. The CLI also
accepts explicit `--helper /path/to/cached/input` paths, so copying is optional.

```bash
python3 -m venv tracks/bluetooth-native/gate-study/.cache/venv
tracks/bluetooth-native/gate-study/.cache/venv/bin/python -m pip install \
  --only-binary=:all: --require-hashes -r tracks/bluetooth-native/gate-study/requirements.txt
tracks/bluetooth-native/gate-study/.cache/venv/bin/python \
  tracks/bluetooth-native/gate-study/emulate_gate.py \
  --helper tracks/bluetooth-native/gate-study/.cache/rtbt-original \
  --helper tracks/bluetooth-native/gate-study/.cache/rtbt-firmware-2014 \
  --output tracks/bluetooth-native/gate-study/.cache/reproduced.json
python3 tracks/bluetooth-native/gate-study/validate_results.py \
  tracks/bluetooth-native/gate-study/.cache/reproduced.json
tracks/bluetooth-native/gate-study/.cache/venv/bin/python -m unittest discover \
  -s tracks/bluetooth-native/gate-study/tests -v
```

Only the first two commands need network access when dependencies are absent.
With the local wheel cached, pip can use `--no-index --find-links` pointing at
`.cache/wheels`. The wheel hash in [requirements.txt](requirements.txt) pins the
Linux x86-64 Unicorn 2.1.4 distribution used here; the underlying emulator is
[Unicorn 2.1.4](https://github.com/unicorn-engine/unicorn/releases/tag/2.1.4).
See its [primary API tutorial](https://www.unicorn-engine.org/docs/tutorial.html)
for mapped-memory execution and hooks. No system package installation is needed.
Tests accept alternate input paths through `RTBT_GATE_ORIGINAL` and
`RTBT_GATE_NEWER`. The saved 36-case matrix can be checked with the stdlib-only
validator without installing Unicorn or supplying the helper.

## Executed code and modeled calls

The ELF64 reader maps its load segments into guest memory at their original
addresses. Execution is restricted to an explicit function-range allowlist and
known stubs. Unknown calls, guest syscall instructions, unbounded copies, writes
outside the fake adapter/stack, direct access to the deliberately unmapped mock
MMIO base, or an instruction/time limit fail the experiment. The native ELF
entrypoint, loader, libc, threads, signals, device operations and firmware are
never run. Unicorn's own installed native library implements the emulator; it is
not the helper under test.

These helper functions execute their real instructions:

| Function | Virtual address | Purpose |
| --- | --- | --- |
| `BthInitializeAdapter` | `0x4ad2e0` | Calls ASIC setup followed by Bluetooth initialization |
| `BthInitializeAsic` | `0x40afb0` | Exercises the existing ASIC-version comparisons and LE flag decision |
| `BT_Initialise` | `0x4a37be` | Exercises the unconditional state overwrites and calls configuration setup |
| `BTCFG_Initialise` | `0x4a218c` | Selects BR/EDR or LE-capable command/feature/version tables |
| `LECFG_Initialise` | `0x4a4552` | Initializes LE feature storage when enabled |
| `Dispatch_Le_Control_Command` | `0x40ee7b` | Enforces LE gate, opcode range and parameter length |
| `HCI_LE_Read_Local_Supported_Features_Command` | `0x40f0b0` | Runs the actual opcode-specific handler on the enabled path |
| `LECFG_ReadLocalSupportedFeatures` | `0x4a4813` | Reads LE feature bytes from guest state |

Two local data-unit serialization routines also execute actual instructions at
`0x40edf5` and `0x4a4520`. The completion-event function is a **stub** that walks
their guest data-unit list and records return parameters. It does not reproduce
event masks, HCI scheduling, kernel delivery or an on-wire HCI transport. For the
disabled case, the dispatcher returns integer `0x0c`; the enclosing Command
Status event construction is outside the emulated scope.

`RtlCopyMemory` and `RtlFillMemory` use bounded guest-memory copy/fill models.
`Bth_EEPROM_READ16` returns three synthetic address words, `0x1100`, `0x3322` and
`0x5544`; they are not device EEPROM. PCI read stubs return word zero and PCI
write stubs record offset/value without touching anything outside guest memory.
The fake adapter, stack and TLS canary are initialized explicitly.

`DebugPrint`, modem-register programming, link controller, queues, HCI framework,
link manager, link layer, MCU/firmware, radio, coexistence, codec and several
configuration-request handlers return from explicit stubs. Their names and each
call's arguments are recorded. `BthInitializePrerequire` is omitted: the study
seeds its ASIC-word output directly rather than reading a device. Further effects
of omitted initializers are unverified. This is an isolated function experiment,
not full-helper, firmware, kernel, DMA, radio, timing or teardown validation.

## Gate evidence

`BthInitializeAdapter` calls `BthInitializeAsic` at `0x4ad311`, then
`BT_Initialise` at `0x4ad31d`. The existing ASIC logic clears the LE flag for the
modeled `0x3290` version family through low word `0x0010`; higher modeled revisions
set it. The later initializer overwrites both:

| Instruction VA / file offset | Original bytes | Effect |
| --- | --- | --- |
| `0x4a38a6` / `0xa38a6` | `48 c7 40 20 03 00 90 32` | Set adapter ASIC word to `0x32900003` |
| `0x4a38f6` / `0xa38f6` | `c6 80 6d ec 02 00 00` | Clear adapter LE flag at offset `0x2ec6d` |

`BTCFG_Initialise` subsequently tests that flag at `0x4a24b1`. A cleared flag
selects `CoreV21SupportedCommands` at `0x4d7220`, features at `0x4d72a8` and
HCI/LMP version byte `0x04`. A set flag selects the Core 4.0 tables at
`0x4d71e0` / `0x4d72a0` and version byte `0x06`. The existing LE configuration
sets feature bytes to `01 00 00 00 00 00 00 00` on the enabled path. Disabled
`LECFG_Initialise` leaves old LE storage untouched; stale bytes alone are therefore
not evidence of support.

The LE dispatcher tests the same flag at `0x40eedf` and returns `0x0c` at
`0x40eeea` before entering the opcode-specific handler. With flag 1 and a
zero-parameter `0x2003`, actual guest instructions reach the handler and construct
return parameters `00 01 00 00 00 00 00 00 00` (status plus eight features).
Length 1 returns `0x12`; opcode `0x2020` returns `0x01` on the enabled path.

## Minimal behavior change and results

[Candidate instruction descriptions](candidate-instructions.json) record exact
preimages and equal-length NOP substitutions. They are applied **only in guest
memory**. No runnable patched helper is emitted.

1. `keep-le`: omit the seven-byte flag-clear instruction. This is the smallest
   behavioral change studied for the LE gate. It preserves an existing 0 or 1,
   but still leaves the ASIC word overwritten.
2. `keep-asic-and-le`: also omit the eight-byte ASIC-word assignment, preserving
   both fields. This is the candidate appropriate to the stated state-preservation
   goal. The study does not claim these NOP encodings minimize changed byte count
   or that other hardware-derived fields are preserved by the whole helper.

| Mode / change | Seed or ASIC decision | Resulting flag | HCI version | LE dispatch |
| --- | --- | --- | --- | --- |
| Configuration routines alone | flag 0 | 0 | `0x04` | `0x0c`, no completion |
| Configuration routines alone | flag 1 | 1 | `0x06` | `0x00`, synthetic feature parameters |
| Original `BT_Initialise` | either flag | 0 | `0x04` | `0x0c` |
| `keep-le` or `keep-asic-and-le` | flag 0 | 0 | `0x04` | `0x0c` |
| `keep-le` or `keep-asic-and-le` | flag 1 | 1 | `0x06` | `0x00` |
| Original adapter initialization | any of five modeled revisions | 0 | `0x04` | `0x0c` |
| State-preserving adapter initialization | `0x32900002`, `0x32900003`, `0x32900010` | 0 | `0x04` | `0x0c` |
| State-preserving adapter initialization | `0x32900011`, `0x3290001d` | 1 | `0x06` | `0x00` |

Both helpers give the same results. The preserved ASIC-derived zero stays zero;
no instruction forces LE on. The firmware-only update cannot remove the host
initializer's explicit override.

Enabling the modeled LE setup also calls PCI-write stubs for offsets `0x90c=0`,
`0x910=0` and `0x924=1`. Full radio/MCU/link-layer initialization remains stubbed.
A native trial with this candidate would change additional hardware paths during
startup, even if the operator issues only information queries.

## Verification and limits

[results/verification.json](results/verification.json) records 13 passing tests,
the independent 36-case checker, Python compilation and preserved-repository
verification. Tests include the ASIC gate boundary, zero preservation, malformed
commands, exact guest table bytes, both helper variants, stale feature storage,
three intercepted register writes, rejection of unpinned input, unmapped MMIO,
and rejection of unknown calls or missing hardware stubs.

The prior coordinator's live local-query trial is not reproduced or modified
here. This study supplies a software explanation that can be assessed alongside
that separately owned evidence. HCI/feature table selection is synthetic guest
behavior; it establishes neither actual ASIC version nor functional BLE reception.
No protocol packet, RF CRC, connection, advertising report or physical sample was
produced. [The next-test proposal](LOCAL_QUERY_PROPOSAL.md) is limited to a future
separately reviewed temporary local-query session.
