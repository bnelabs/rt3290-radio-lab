# Joint coordinator: executable recovery engine and two exact source gates

The joint lifecycle is implemented in [joint_coordinator.py](joint_coordinator.py)
and executes against an inert backend. The requested live sequence is **blocked
by the unchanged ADC v4 entry point**. `--execute` exits 2 before opening a lock,
device, HCI socket or sysfs path. No live backend is supplied for an impossible
unbound-driver capture. This is a source gate, not a request for permission.

```bash
python3 tracks/sampling/joint_coordinator.py                     # default plan
python3 tracks/sampling/joint_coordinator.py --simulate           # execute inert lifecycle
python3 tracks/sampling/joint_coordinator.py --simulate --fault dtm_start
python3 tracks/sampling/joint_coordinator.py --simulate --stuck-capture
python3 tracks/sampling/joint_coordinator.py --simulate --bt-control 0xffffffff
python3 tracks/sampling/joint_coordinator.py --execute            # refused before HW access
python3 -m unittest discover -s tracks/sampling/tests -p test_joint_coordinator.py -v
```

All simulated operation times, register values and recovery results are labeled
fixtures. They are not observations of the card or successful native bridge
operation. The simulation has an actual state transition/recovery engine; it
does not merely print the proposed steps.

## Gate 1: ADC v4 cannot run after the proposed .0 suspend/unbind

The reviewed source hash is
`bd74934c36cbf0116fb2d357c48d2232ab74d60ab6e1246bc8931bea4b522c22`.

| Exact source location | Consequence |
| --- | --- |
| [rt3290_capture.c:193](../../locked-capture/rt3290_capture.c#L193) | Requires `.0` bound to `rt2800pci`; otherwise returns `-ENODEV` |
| [rt3290_capture.c:197](../../locked-capture/rt3290_capture.c#L197) | Uses `pci_get_drvdata()` and the stock driver's `hw->priv` |
| [rt3290_capture.c:220](../../locked-capture/rt3290_capture.c#L220) | Requires an up `rt3290lab` monitor belonging to that wiphy |
| [rt3290_capture.c:233](../../locked-capture/rt3290_capture.c#L233) | Requires PRESENT/STARTED/RADIO flags before its own quiesce/suspend |
| [supervise_capture.py:26](../../locked-capture/supervise_capture.py#L26) | Permits only stock channels 1, 6 and 11, so rejects 4 |
| [supervise_capture.py:175](../../locked-capture/supervise_capture.py#L175) | Performs Wi-Fi rebind inside `finally`, before an outer caller can stop Bluetooth |

Suspending `.0` first clears flags the helper requires. Unbinding also removes
the driver data and wiphy. Replacing a Bluetooth preflight condition with an
explicit capture-stage condition cannot remove these ADC dependencies. Simply
adding channel 4 to the Python choices does not fix them.

The next implementation must either provide a reviewed standalone ADC entry
point that owns unbound `.0` resources, or split the driver-assisted helper into
an explicit preparation phase while Bluetooth is idle and a separate trigger
phase that does not redo stock initialization after Bluetooth starts. Both are
new kernel/capture contracts; neither exists in v4. The tool deliberately does
not strip the driver/BTF/state checks to make the call proceed.

The visible bridge source reviewed here is `fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a`
and the native coordinator integration is `356a601`. The requested short ref
`3de7` was not resolvable in the shared object database during this pass. The
ADC blockers are independent of that bridge revision. After the capture gate
is resolved, the real adapter must pin the actual bridge API/build, accept only
the explicit prepared capture stage, and pass FD9 with `pass_fds=(9, ...)`.

## Gate 2: ordinary Bluetooth READ32 cannot verify a disabled function

Pinned driver revision: `dea896a66a21c713d4a0b77a0ebc45a891234f21`.
The actual close path is:

```text
rtbt_hci_dev_close                  rtbth_core_bluez.c:211
  -> rtbt_hps_close                 rtbth_core_init.c:1586,1596
  -> BthShutdown                    rtbth_core_init.c:1438,1447
  -> BthDisableBtFunc               rtbth_hlpr_hw.c:148..159
       cached BT_EN cleared
       FORCE read BT_FUN_CTRL
       clear bit 0 and FORCE write
       BT_RF_EN bit 2 intentionally preserved
```

This is the source-backed shutdown mechanism. PCI enable reference count zero,
HCI absence and module absence are not substitutes for observing its register
effect. `rtbt_dev_hw_deinit` at `rtbth_core_init.c:1277..1282` is a no-op; PCI
remove eventually calls `pci_disable_device` without providing a stop readback.

There is a further trap: `rtbth_us_pci32_read` at `rtbth_core_us.c:1189..1191`
uses `RT_IO_READ32`. Its macro at `include/rtbt_pci.h:158..170` checks the cached
BT_EN bit and **returns synthetic 0xffffffff without an MMIO read when it is
clear**. Borrowing the original helper descriptor does not bypass this gate.
A proposed post-close observer using that unmodified ioctl cannot prove EN=0.

[bt-stop-force-read.patch](bt-stop-force-read.patch) changes only the existing
READ32 wrapper for two fixed addresses: `ASIC_VER_CSR=0x300` and
`BT_FUN_CTRL=0x3c0`. Those use `RT_IO_FORCE_READ32`; all other reads keep the
original guard. The enclosing ioctl still requires `CAP_SYS_RAWIO`. The patch
adds no register write, transmit, reset, DMA, tuning or enable operation and
changes no write ioctl. `prepare_joint_build.py` applies it plus the already
reviewed kernel compatibility patch to an isolated ignored source archive.

```bash
# Requires the pinned local loimu checkout; no download/install/load is performed.
python3 tracks/sampling/prepare_joint_build.py --build
```

This candidate compiled against installed `6.8.0-149-generic` headers. Build,
patch and module hashes are recorded in
[joint-verification.json](joint-verification.json). It was
not loaded. Existing bridge/coordinator build pins must be explicitly reviewed
against this new candidate hash; the old module does not gain this behavior.

The future real backend must borrow the helper's existing character-device
descriptor while it is alive and verify its process/start/hash/device identity.
After Test End, HCI down and helper exit, a retained duplicate can read both
fixed registers while `.1` remains mapped. Require ASIC `0x32900015`, reject
all-ones/invalid identity, and require actual `BT_FUN_CTRL & 1 == 0`. Preserve
the returned RF_EN bit as data; EN=0 does not establish measured RF silence.

Close the retained descriptor before ordinary module removal. Its final close
also runs the original character-device release/detach path. No other helper
or HCI owner may reopen the device. The source remove/deinit paths do not enable
Bluetooth again; the coordinator must preserve that ordering and module mapping
until the read completes. Do not try to force a read after resources are freed
or reenable a PCI function merely to infer that RF stopped.

## Executed inert sequence and recovery policy

The fixed configuration is stock Wi-Fi channel 4 (nominal 2427 MHz), DTM RF
index 12 (nominal 2426 MHz), length 0, payload pattern 0. Start H4 bytes are
`01 1e 20 03 0c 00 00`; Test End is `01 1f 20 00`. These are source plans, not
sent commands. Length zero leaves no PRBS payload bits; the known 80-bit LE 1M
test packet consists of preamble, DTM sync word, two-byte header and CRC. It
does not use the advertising access address or whitening.
For this fixed empty packet the expected on-air octets (each transmitted least
significant bit first) are `55 29 41 76 71 00 00 1d b5 38`: DTM sync word
`0x71764129`, header `00 00` and CRC octets `1d b5 38`. These are generated
reference bytes, not captured bytes.

The engine validates an inherited FD9 through its backend and never reopens,
unlocks or replaces the parent's descriptor. The real parent must hold the
common Git hardware lock throughout recovery, including manual recovery.
An invalid lock aborts before even baseline collection.

1. Record the full joint baseline and prepare `.0` only while Bluetooth is idle.
2. Start the reviewed native bridge in the explicit prepared capture stage,
   obtain idle initialization evidence, and retain the existing control FD.
3. Take one OFF snapshot. Arm the stop deadline before any possibly successful
   DTM start; then take one ON snapshot. No retries or extra captures occur.
4. Test End is attempted in every relevant cleanup path, including partial
   start failure. Its known weak callback cannot prove RF stop. The inert deadline
   also invokes the source-backed HCI-close path during a slow capture. A live
   worker must serialize HCI command/close ownership and record actual timing;
   this simulation is not proof of a real 50 ms RF-duration bound.
5. Cancel and join the watchdog, close HCI, wait for the identified helper to
   exit without force, read the forced fixed-register proof and close the
   observer descriptor. A failure in one cleanup does not skip the independent
   shutdowns. A failed watchdog join withholds module removal and Wi-Fi rebind.
6. Wait for the capture operation to return. A user-space timeout is not proof
   that kernel activity ended. Never unload its module or rebind beneath it.
7. Remove temporary modules normally. Only verified BT_EN=0 plus completed
   helper/observer/watchdog/module shutdown and quiescent ADC permits stock
   Wi-Fi rebind. Otherwise withhold rebind and retain coordinator control for
   manual recovery. No forced module removal, parent-bus reset or DMA enable.
8. Verify both PCI functions, Bluetooth/rfkill/service/module state, internal
   Wi-Fi disconnected/managed, USB route/IP and timed link events against the
   original baseline. Equal endpoint snapshots alone do not establish continuity.

The supplied backend is entirely in memory and imports no hardware API. Tests
exercise partial start, failed STOP, failed HCI close, ordinary shadow-gated
reads, real-looking EN-still-set/invalid values, helper/descriptor/module/worker
failures, signal interruption, invalid lock, stuck capture and deadline firing.
They verify that forbidden rebind/unload operations are absent from error traces.

## IRQ/reset audit and interpretation

The existing ADC helper does not call global `disable_irq()`, reset the parent
bus or target `.1`. It clears bus mastering for `.0`, masks `.0` interrupts and
calls native suspend. Native MMIO teardown removes its own `IRQF_SHARED`
registration with `free_irq(irq, rt2x00dev)`. Bluetooth separately requests
`IRQF_SHARED`; its release uses `synchronize_irq` plus `free_irq` for its own
device identity. Neither is a blanket disable of all handlers on a shared line.
The actual IRQ topology was not inventoried here. A successor must not replace
this with global IRQ-line disable to simplify standalone capture.

Stock RT3290 initialization toggles WLAN clock/reset and programs antenna,
oscillator and coexistence controls. Those transitions must stay before Bluetooth
startup or after verified shutdown. One process lock does not serialize both
firmwares or prove analog coexistence. The existing helper also holds RTNL
during capture; USB link-management continuity needs observation in a live trial.

After a future valid capture, use the existing offline decoder with
`analyze_bt_reference.py analyze /path/after.bin --kind dtm --length 0`. Require
the exact DTM sync word, header/length and CRC on the known ON buffer and inspect
the OFF control. Record clipping, candidate layout, all rate/order aliases and
packet completeness. Energy/CCA or status-zero callbacks alone do not decode a
packet. An empty test packet provides less timing discrimination than the earlier
PRBS payload challenge; successful CRC still does not select a unique clock or
address order. No RF reception or calibration is claimed in this pass.
