# Process-local Bluetooth ASIC state bridge

This supplies the missing user-space state handoff before capability selection,
without a debugger, helper-file patch, firmware change or installation. It is an
experimental preload shim for exactly the pinned x86-64 original helper and
kernel `6.8.0-149-generic`. No native helper or hardware trial was run here.
The coordinator owns loading, live trials, local HCI work and recovery.

The useful capability is a reusable helper process that imports the actual ASIC
word and vendor-derived LE flag before selecting tables, reports its resulting
Core 4.0/idle scan state, and can repeat that import for a later event-3
initialization after the preceding SYNC. Native BLE operation through this bridge
remains unverified. Prior successful GDB-assisted queries/reception are separate
coordinator evidence, not validation of this shim.

## Correct boundary and exact calls

The kernel and helper have separate adapters. Event 3 carries no ASIC fields.
The helper directly calls `BT_Initialise`, which assigns word `0x32900003` and
flag zero. The suggested first EEPROM ioctl is **too late**: its call at
`0x4a2584` follows table selection at `0x4a24b1`.

Instead, `BTCFG_Initialise` clears its configuration through
`RtlFillMemory -> memset@plt`. The intercepted clear covers only
`[pAd+0x2e828,pAd+0x2ea80)`. After implementing that clear, the shim derives
`pAd=destination-0x2e828`, validates the pinned frames and imports fields outside
that region before returning to the capability selector.

| Boundary | Exact address / return |
| --- | --- |
| `memset` return into `RtlFillMemory` | `0x4b2249` |
| Configuration clear return into `BTCFG_Initialise` | `0x4a21dc` |
| `BTCFG_Initialise` return into `BT_Initialise` | `0x4a391b` |
| `BT_Initialise` return into event-3 branch | `0x4afd42` |
| SYNC ioctl return in event-3 branch | `0x4afd61` |

The saved adapter pointers at `BTCFG rbp-0x28`, `BT_Init rbp-0x18` and
`RtbtCoreThread rbp-0x38` must agree; its event number at `rbp-0x18` must be 3.
Stack frames and the complete `0x2ecc0` adapter range must lie in writable
mappings. The original instruction preimages, data word `3` and flag `0` are
required. No malloc interposer or allocation guess is needed.

The shim validates the existing helper descriptor against the `/dev/rtbth`
inode and character device 192:0, PCI 1814:3298 at `0000:02:00.1`, bound driver
`rtbt` and loaded `rtbth` module. It performs one direct `SYS_ioctl` READ32 of
register offset `0x300` using the 16-byte x86-64 structure. Only actual value
`0x32900015` is accepted. The measured u32 becomes an eight-byte zero-extended
word at `+0x20`; the revision comparison derives the byte at `+0x2ec6d`.
Exactly those eight plus one bytes are intervention writes. Both are read back.

At the exact event-3 SYNC call, the shim verifies word/flag, command-table pointer
`0x4d71e0`, HCI/LMP versions 6, LE feature word 1, and zero scan activity/pending
words and null scan link. It then forwards the original SYNC through
`SYS_ioctl`. SYNC success means ioctl forwarding returned zero; the kernel can
already have timed out its one-second wait. Inspect kernel logs and full recovery.
The shim verifies software initialization state, not MCU/RF/timing correctness.

## Interposition and failure behavior

`memset` uses a volatile byte loop with compiler builtins and loop-to-libcall
conversion disabled. No `dlsym`, malloc interposition or recursive symbol lookup
is used. The ioctl assembly entry forwards the raw third argument register and
caller PC to a fixed C function, avoiding variadic reads for no-argument ioctls.
Ordinary ioctl calls retain direct syscall behavior. Only the exact event-3
SYNC site receives special checking.

Full executable and library SHA-256 checks occur in the Python launcher. It
copies identical verified bytes into sealed anonymous memfds, then execs the
helper with the same PID. No executable is written to disk. The child verifies
its `/proc/self/exe` inode against the inherited sealed executable descriptor,
plus original instruction preimages and the inherited common-lock inode.
The module build file is hash-checked; matching that file to the loaded kernel
module remains the coordinator's responsibility. This does not hash kernel memory.

The constructor removes `LD_PRELOAD` from the environment after loading, keeping
it out of later exec'd helper children. A private inherited JSONL log records
PID/start ticks, import epochs, enforced preimages, imported fields and verified
idle state. `report.py` normalizes only a complete production epoch ending in
`SYNC_forwarded`; partial, rejected and fixture records fail closed. Its
`state_import_verified` and `post_initialization_scan_state` keys support the
coordinator's existing guards. It makes no claim that a debugger detached.

A failure exits this exact process with status 125, before continuing unknown
initialization or forwarding a rejected SYNC. Exit closes its device descriptor;
the parent must still perform its existing HCI-down, helper shutdown, ordinary
module removal and eight recovery checks. Never force unload. The bridge performs
no module loading, retries, scanning, advertising, connections, installation or
service changes. A later event 3 can import once after the previous SYNC; a
soft-reset capability clear at return `0x4a3c99` preserves imported fields and
is forwarded without reimport. Unexpected full-init callers are rejected.

## Offline build and checks

```bash
python3 tracks/bluetooth-bridge/build.py
python3 -m unittest discover -s tracks/bluetooth-bridge/tests -v
python3 tracks/bluetooth-bridge/audit_helper.py /path/to/pinned/original/rtbt
python3 tracks/bluetooth-bridge/launch.py
```

The final command prints a plan. Build outputs stay in ignored `.cache/`.
`fixtures/helper.c` and `frames.S` are inert synthetic programs with matching
frame slots and generated fixture addresses. The fixture library has a separate
compile-time marker and **no real ioctl backend**. Production launch rejects it,
even with a matching manifest hash. Tests use private inert lock/device memfds;
they never take the real hardware lock or open the device. Results cover success,
repeat initialization, bad ASIC words/preimages/event context/descriptors/lock/
sealed identity, missing import and post-initialization mismatch. They validate
mechanics, not behavior of the native helper.

A separately scheduled coordinator may replace its direct helper launch with:

```bash
python3 tracks/bluetooth-bridge/launch.py --execute \
  --helper /path/to/pinned/original/rtbt \
  --build-report /path/to/reviewed/build-reproduced.json \
  --log /new/private/run/bridge.jsonl
python3 tracks/bluetooth-bridge/report.py /new/private/run/bridge.jsonl \
  --output /new/private/run/helper-state.json
```

It must already hold common lock FD 9, have loaded the reviewed module and
created the temporary device node. Poll the JSONL/report only until the existing
bounded startup deadline; require the same live PID/start ticks/executable hash
before local HCI work. Preserve the verified preload hash and source manifest.
This package intentionally does not edit the coordinator envelope or schedule a
live run. [ADVERTISER_PATH.md](ADVERTISER_PATH.md) records a separate advertiser
path for review, without enabling it.
