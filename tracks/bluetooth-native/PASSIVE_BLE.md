# Opportunistic passive BLE listen

After verified measured-state import and four successful local queries, this
experiment sets legacy LE scanning to passive type 0, 100 ms interval and
30 ms window, and listens for ten seconds with duplicate filtering enabled.
It explicitly disables scanning afterward; the outer coordinator also closes
the controller, terminates the helper, removes temporary modules and checks
baseline recovery. A failed command stops the procedure without a retry loop.

The fixed command set is `0x200b` for those exact passive parameters and `0x200c`
for enable/disable with duplicate filtering. No connection or advertising
command is exposed by the tool. Passive type 0 requests no scan-request PDUs,
per [Bluetooth HCI sections 7.8.10 and 7.8.11](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host-controller-interface/host-controller-interface-functional-specification.html).
This specifies the requested behavior; RF silence is not independently measured.

The user has nearby devices without a controlled transmitter or known message.
Valid legacy advertising reports therefore provide opportunistic controller
observations, without independent RF CRC or known-payload verification. Zero
reports cannot determine whether a nearby transmitter was advertising during
the scan window, or distinguish a firmware/timing/RF failure.

Only aggregate report counts, distinct reported address count, event/data-length
histograms and RSSI range are published. Address counts are not physical device
counts. Device names, addresses and payloads are omitted. Full raw HCI/btmon
recordings may contain third-party broadcasts and remain in ignored local runs;
their hashes can be recorded without publishing their contents.

The ten-second receive window begins after the enable completion. Reports during
command waits are counted separately by phase; actual window length and the
enable-attempt-to-disable-completion interval are recorded. Overall totals can
therefore include reports outside the requested ten-second receive window.

## First attempt and corrected precondition

`passive-ble-001` stopped on its first command: a redundant scan-disable returned
`0x0c`. No parameter/enable command or receive window followed. All eight recovery
checks passed; no HCI failure, sync timeout or USB roam was logged in that trial.

Static tracing found the vendor state machine rejects disable while already
idle: `LL_SetScanEnable` maps disable to event 2; `LLscan_StateHandler` requires
scan activity bit 1 at adapter `+0x2eb90`, with no pending state at `+0x2eb94`.
Fresh `LESTS_Initialise` sets both words to zero. This path returns `0x0c` before
any MCU cancel request, without a host-LE-support check.
Other invalid/pending states can return the same status. The first attempt did
not record these scan-state fields, so its status alone does not prove idle.

The revised procedure observes both words and scan-link pointer `+0x2ebe0` as zero at the post-initialization
breakpoint, requires that evidence before device access, then starts with passive
parameter setup. It still stops on every unexpected status and disables after
any enable attempt. No failed status is ignored. This is a reviewed sequence
correction, not an automatic repeat of the failed command.

```bash
python3 tracks/bluetooth-native/passive_ble.py
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/evidence/build-reproduced.json passive-ble-001 --passive-ble
```

The default standalone command prints a plan. Execution requires the inherited
common hardware lock, correct PCI parent and positive prior LE-query evidence.
The parser handles multiple legacy reports, exact lengths and unknown RSSI;
tests reject active-scan parameters and unrelated commands before any send.
