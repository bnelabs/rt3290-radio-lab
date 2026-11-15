# Event-driven helper initialization: corrected call chain

The helper's `BthInitializeAdapter` is not the entry point used by the observed
native startup. The kernel initializes one adapter and sends an event number;
the helper handles that event by calling `BT_Initialise` on a different adapter.
The helper's ASIC initializer is bypassed on this route. Removing assignments
cannot transfer the kernel's fields into the helper.

The earlier 36 emulation cases were seeded function experiments. Their result
was conditional on providing a word/flag or executing the helper's ASIC
initializer. Describing that seeded route as the actual native startup was an
incorrect inference. Those cases are retained and labeled, with four event-path
cases added for the two pinned binaries and original/two-NOP variants.

## Kernel side: hardware-derived state

These references use pinned loimu source revision
`dea896a66a21c713d4a0b77a0ebc45a891234f21`; the coordinator's compatibility edit
affects HCI device metadata, not this event path.

| Source location | Operation |
| --- | --- |
| [`rtbth_core_us.c:715`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_us.c#L715) | Opening the character device attaches/registers the HCI device |
| [`rtbth_core_bluez.c:193`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_bluez.c#L193) | HCI open calls `os_ctrl->hps_ops->open(os_ctrl->dev_ctrl)` |
| [`rtbth_core_init.c:1742`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L1742) | Callback is kernel `rtbt_hps_open` |
| [`rtbth_core_init.c:1565`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L1565) | Calls kernel `BthInitialize` |
| [`rtbth_core_init.c:1118`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L1118) | Calls `BthInitializePrerequire`, then adapter initialization |
| [`rtbth_core_init.c:1023`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L1023) | Reads `ASIC_VER_CSR` into kernel `pAd->MACVersion` |
| [`rtbth_core_init.c:41`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_init.c#L41) | Runs kernel `BthInitializeAsic`, then sends `INIT_COREINIT_EVENT` |
| [`rtbth_hlpr_hw.c:92`](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_hlpr_hw.c#L92) | Applies ASIC revision branches; the enabled branch sets kernel `bLESupported` at line 131 |

The kernel adapter is separately allocated in `rtbt_dev_ctrl_init`,
`rtbth_core_init.c:1348-1371`. Its address and layout must not be treated as the
helper allocation or read through the helper's memory.

## Event boundary: no field transfer

`INIT_COREINIT_EVENT` is enum value 3 (`include/rtbth_us.h:33-41`).
`rtbth_core_us.c:386-409` queues that enum and waits for SYNC with timeout `HZ`.
`rtbth_us_read` copies only `sizeof(RTBTH_EVENT_T)` to user memory at lines
799-805, four bytes on this ABI. `RTBTH_IOCSYNC` at lines 1795-1799 only sets the
wait flag and wakes the waiter. These operations do not copy ASIC/LE fields.

The first and second helper breakpoints add timing to this one-second SYNC
window. A first-stop-to-detach measurement is not the total kernel wait time.

## Helper side: direct initialization on a separate allocation

All addresses below refer to the full original SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`.
The firmware-only helper has identical code at these locations.

| Helper address | Operation |
| --- | --- |
| `0x4b04a0` | `main` allocates `0x2ecc0` bytes |
| `0x4b04dc` | `main` zeroes that allocation with `RtlZeroMemory` |
| `0x4b0501` | Calls `RtbtCoreThread(pAd)` directly |
| `0x4af9c1` | `RtbtCoreThread` saves its adapter pointer at `rbp-0x38` |
| `0x4afa02` | Opens `/dev/rtbth`; stores its fd at adapter `+0x2ecb8` |
| `0x4afa5e` | Runs helper `LM_Initialise`, then queue setup; no helper ASIC initializer is called here |
| `0x4afaba` | Reads a four-byte event into local `rbp-0x18` |
| `0x4afc20` | Checks a positive event-read result and dispatches via table `0x4d9c80` |
| `0x4afcdf` | Event 3 branch; allocates two helper buffers |
| `0x4afd3d` | Calls `BT_Initialise` directly |
| `0x4afd42` | Return from `BT_Initialise`; starts preparing SYNC |
| `0x4afd5c` | Executes `RTBTH_IOCSYNC` (`0xc0046b0c`) |

The table maps events 0/1/2 to `0x4afc42`, event 3 to `0x4afcdf`, event 4 to
`0x4afd7d`, event 5 to `0x4aff43`, and event 6 to `0x4aff52`. Event 5 only prints
`init complete`; that text does not establish firmware or radio health.

The helper also contains another route:
`rtbt_hps_open(0x4b1b6a) -> BthInitialize(0x4adbe1) ->`
`BthInitializePrerequire(0x4ad424) -> BthInitializeAdapter(0x4ad2e0) ->`
`BthInitializeAsic(0x40afb0) -> BT_Initialise(0x4a37be)`.
`rtbt_hps_open` is referenced by the helper table at `0x7019a0`, but the observed
event-3 route does not invoke it. The statement is route-specific; these symbols
are not claimed universally unreachable.

HCI Reset is a different path. `HCI_Reset_Command(0x40d0db)` calls
`LM_SoftReset(0x46f7f8)`, whose disconnect/timeout flow reaches
`LM_SoftReset_Timeout(0x46f49e)` and `BT_SoftReset(0x4a3b0b)` at `0x46f4d8`.
It does not supply an alternate call to `BT_Initialise`. Seeing a host Reset in
the HCI capture does not identify the direct initialization call as Reset handling.

## What was observed, inferred and emulated

The coordinator's `preserve-query-001` GDB log stopped first at `0x4a3916`.
The expected `0x4ad316` stop had not occurred. The script rejected that ordering,
terminated the helper, and recorded zero field snapshots. The coordinator
reported all eight recovery checks passing and no explicit local queries.
The failed trial therefore demonstrates the ordering mismatch; it does not
supply a live zero/zero field reading.

Static initialization and the event boundary imply a separately zeroed helper,
without a copy of the kernel's hardware-derived decision. The new emulator
models that state and executes the real event-dispatch/direct-call fragments:

| Variant | Before direct call | Before capability setup | After initialization | LE dispatch |
| --- | --- | --- | --- | --- |
| Original | word 0, flag 0 | word `0x32900003`, flag 0 | word `0x32900003`, flag 0 | `0x0c` |
| Two NOPs | word 0, flag 0 | word 0, flag 0 | word 0, flag 0 | `0x0c` |

Both choose HCI/LMP version 4 and BR/EDR capability tables in the isolated model.
These results are stored in `results/emulation.json`, with code-fragment hashes,
three snapshots per case and explicit stub calls. The kernel, main, preceding
LM/queue setup and SYNC operation are not executed. This is a bounded software
experiment with modeled surroundings, not full process or driver validation.

## Correct observation sites and next implication

Before the direct call, stop at `0x4afd3d`: adapter `$rdi`, cross-check saved
`rbp-0x38`, event at `rbp-0x18` equals 3. An alternative entry stop is `0x4a37ca`,
after `BT_Initialise` saves its pointer at `rbp-0x18`.

Before capability setup, `0x4a3916` uses `$rdi` or saved `rbp-0x18`; its caller
return at `rbp+8` must be `0x4afd42`. After initialization, `0x4afd42` uses the
`RtbtCoreThread` frame and saved `rbp-0x38`. These frame offsets differ.

Importing the measured ASIC word and derived flag at `0x4a3916`, then verifying
them at `0x4afd42`, is a distinct intervention in the original helper's data.
It precedes capability/LE/MCU/radio setup but does not synchronize other fields
such as hardware-timer support. The import must be explicit, measured, bounded
and separately reviewed. [LOCAL_QUERY_PROPOSAL.md](LOCAL_QUERY_PROPOSAL.md)
describes that scope without calling it preservation or RF validation.
