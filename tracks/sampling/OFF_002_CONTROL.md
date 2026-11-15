# OFF-002 passed; warm the trigger worker before any ON trial

The root coordinator's OFF-002 on `66e10f7` / sealed bundle `b2603961...` completed
one ADC capture, verified capture stop and saw no new PCI status bits. The fresh
post-helper-exit ASIC/BT_EN0 proof and all 13 named baseline checks passed.
[off-002-control.json](off-002-control.json) retains aggregate observations and
private-file hashes; raw files remain root-only. This agent only read artifacts.

The diagnostic tuples were:

| Stage | DMA | IRQ mask | MAC | CAP |
| --- | --- | --- | --- | --- |
| After firmware wake, before clearing | `0x65` | `0` | `0x0c` | `0x01400000` |
| Final preparation while BT idle | `0x60` | `0` | `0` | `0x01400000` |
| After BT initialization / trigger entry | `0x60` | `0` | `0` | `0x01400000` |

Thus MAC RX/TX enables were observed after wake; the preparation-only clear
removed them and the observed fixed controls stayed unchanged through Bluetooth
initialization. This supports the preparation explanation for OFF-001. Its exact
failed register was not recorded, so that earlier unobserved value is not invented.
No analog coexistence, RF silence or unique ADC clock follows from these controls.

Cold trigger startup does not fit the source window: parent capture event to
kernel entry was **70.2843 ms**, child before-write to kernel entry **0.272879 ms**,
child write **16.717710 ms**, and core capture/readout **16.369 ms**. The overall
parent capture-to-return interval was **115.937954 ms**. These are host monotonic
timings, not an ADC clock calibration. The 50 ms window remains unchanged.

The revised runtime starts/imports a child and waits for its ready pipe BEFORE
arming DTM. The child opens no trigger while waiting. After DTM Command Complete,
the parent sends one fixed GO frame carrying the existing absolute deadline.
EOF, malformed input or expiration aborts without opening sysfs. An unreleased
child receives EOF and is joined before any module removal. A released child
must actually return; no kernel-task kill is used. ON also rejects a kernel-entry
timestamp outside the scheduled window. Status zero still does not prove RF TX.

No C or binary changes are needed. `prepare_v5_build.py --clone-runtime OLD_BUNDLE`
copies the immutable build and seals current runtime sources, preserving identical
v5/BT modules and production bridge. The old sealed bundle remains unchanged.
The exact-bundle OFF prerequisite requires a new warm OFF lifecycle, OFF-003,
before ON-001. Review [warm-worker-verification.json](warm-worker-verification.json)
for the new source/bundle pins, ordinary-file pipe/EOF/expired/timing tests and
binary identity comparisons. Root must verify actual warm release-to-entry timing
before ON; scheduling and HCI latency are not established hard RF-duration bounds.
