# OFF-001: capture never started; cause needs preparation/entry readbacks

The root coordinator's OFF-001 trial used `00c2401` and sealed bundle
`0a3df469d8b964a59fd9dd40746b33c6145fdf2ecfb8051ffae432be6ca39637`.
This stream inspected the saved artifacts read-only and performed no hardware
actions. [off-001-analysis.json](off-001-analysis.json) archives the aggregate
result, exact header, private-file hashes and deterministic hash of that hash
manifest. Raw artifacts remain in the original root-only `0700` directory.

The actual error was **EBUSY (16), before capture enable**, not a capture polling
timeout or a new PCI error. Header words show one attempt, state FAILED=5,
errno=16, core elapsed=4 us, completed=0 and stop_verified=0. PCI status was
`0x10 -> 0x10`, with no new bits; CAP stayed `0x01400000`. In that source,
`lab_trigger_once` can return EBUSY only when fresh DMA low bits, IRQ mask or
MAC RX/TX controls violate the entry guard, before its first write. Zero capture
flags are unstarted defaults here. `after.bin` is unfilled zero memory and is
**not ADC data or a negative RF observation**.

The original header records the initial stock DMA/IRQ/MAC values, not the fresh
failed guard values. Therefore OFF-001 cannot identify which control failed and
does not establish Bluetooth interference. Native bridge initialization did
complete while v5 was prepared. All 13 named baseline comparisons passed, with
the additional fresh post-helper-exit ASIC `0x32900015` / BT_FUN_CTRL `0xfe000206`
EN0 proof also passing. RF_EN remained set. No DTM start was sent; OFF did not
pass, so ON is not authorized by the tool's OFF prerequisite.

The root's separately reported BAR0 ranges are distinct: Wi-Fi
`f0210000..f021ffff`, Bluetooth `f0200000..f020ffff`. Source maps the Bluetooth
probe's own `pdev` BAR0 and every ioctl through `CSRAddress + offset`
([loimu PCI probe](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/rtbth_core_pci.c#L130),
[MMIO macros](https://github.com/loimu/rtbth-dkms/blob/dea896a66a21c713d4a0b77a0ebc45a891234f21/include/rtbt_pci.h#L158)).
Bluetooth WPDMA is offset `0x204`, reset `0x208`, IRQ mask `0x228`; Wi-Fi DMA is
`0x208`, IRQ mask `0x204`. Equal offsets in different BARs do not establish an
alias. Shared analog/clock/coexistence effects remain possible, not demonstrated.

There is a preparation-only alternative: v5 cleared MAC before native suspend,
but after the direct MCU wake it cleared only IRQ/DMA. Firmware can change
hardware state while driver PRESENT remains zero. The old v4's later RX-only
capture write explicitly clears TX; deferred v5 had left a longer interval
without an equivalent post-wake MAC-off write. This is a source-backed hypothesis,
not an observed cause. Upstream
[suspend/resume](https://github.com/torvalds/linux/blob/e8f897f4afef0031fe618a8e94127a0934896aba/drivers/net/wireless/ralink/rt2x00/rt2x00dev.c#L1572)
clears/sets PRESENT in explicit callbacks; no new call to the Wi-Fi resume
callback appears in this helper or the reviewed Bluetooth source. No live
driver-resume event was measured. These upstream sources are not asserted to be
the complete exact Ubuntu kernel source.

The instrumented revision observes all four controls after wake, then repeats
only `MAC = current_MAC & ~0x0c` while Bluetooth is absent. It observes the final
prepared tuple and fails preparation before Bluetooth if still unsafe. It never
clears unexpected DMA/busy/MAC after Bluetooth starts. The entry guard is unchanged
and now reads all four controls before evaluating it.

Diagnostic layout v1 uses header20=1, words35..38 for post-wake-before-clear,
39..42 for final prepared and 43..46 for trigger entry (DMA, IRQ, MAC, CAP each).
Word47 has validity bits0/1/2 for those phases. Unobserved zero fields are not
readbacks. The root-only read-only `guard` sysfs attribute additionally records
fixed controls, PCI command, driver flags, PBF, WLAN control and monotonic time
before/after Bluetooth initialization. Prepared snapshots are saved before the
READY assertion, including failed preparation.

OFF-001's parent capture-to-return interval was about 416 ms despite its 4 us
core guard. That does not isolate cold Python startup from sysfs/device-lock or
parent wait overhead. The revision records parent spawn request, child
before/after-write and kernel store-entry time (header29/30, low/high monotonic
ns), without calling that an ADC/RF clock calibration. The 50 ms source window
is unchanged. First run another OFF diagnostic lifecycle; do not run ON until
OFF passes and measured timing supports meaningful overlap. A ready worker
spawned before DTM is a follow-up if cold startup consumes the window.

For the next root run, redirect the large CLI JSON to a private sibling log
outside the new output directory; the output directory must not exist before
launch. Review the new committed source/build/runtime pins before execution.
