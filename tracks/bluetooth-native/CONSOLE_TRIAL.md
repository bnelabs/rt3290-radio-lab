# Owned-phone BLE message service

The coordinator can launch the separate
[BLE console stream](https://github.com/bnelabs/rt3290-radio-lab/tree/research/stream-bluetooth-console/tracks/bluetooth-console)
inside the temporary Bluetooth bridge/recovery envelope. The first gate binds a
Linux LE fixed ATT CID 4 listener for ten seconds without advertising. The full
gate advertises `RT3-Lab` and offers a bounded text characteristic for at most
600 seconds to one client (default server limit 120 seconds). It accepts text and returns an acknowledgement; it
does not execute shell commands or perform arbitrary laptop actions.

Kernel LE policy is a separate prerequisite. The wrapper reads Management
Read Controller Information, and if LE is disabled sends exactly one Management
Set LE command (`0x000d`, payload `01`) on this temporary controller. It requires
the matching Command Complete, status zero, exactly four returned settings bytes,
POWERED and LE bits, then an independent Read Info with the same public address.
All temporary controller policy disappears with the established module teardown.

This matters because Linux
[set_le_sync](https://github.com/torvalds/linux/blob/v6.8/net/bluetooth/mgmt.c)
sets `HCI_LE_ENABLED` before the HCI host-support command completes. A flag alone
can therefore survive a failed command. The installed kernel
[Management ABI](https://github.com/torvalds/linux/blob/v6.8/include/net/bluetooth/mgmt.h)
also puts opcode before status in both Management completion and status events.
The reviewed installed header SHA-256 is
`fe2be104fea1b57f3d727837a926c56af5fced206f1f438b0cfd8e0cce8cdf05`.
Six focused tests check command framing, exact response lengths, unrelated events,
failure despite an LE flag, missing settings and controller-index validation.

Use an owned iPhone/iPad with a BLE GATT client such as
[Nordic nRF Connect](https://www.nordicsemi.com/Products/Development-tools/nRF-Connect-for-mobile?lang=en).
Select the lab device and service `7a329000-4b1e-4a7d-9c52-000000000001`, then the
read/write characteristic ending `000000000002`. Write a fresh short ASCII nonce
with response, then read and confirm `ack:` followed by that exact nonce. An
example is `ios-rt3-7c91` and `ack:ios-rt3-7c91`; use a new suffix for each trial.
Seeing the device, a connection event or a queued ATT response alone does not
prove that the phone received the matching reply.

Raw HCI/ATT payloads and peer identifiers stay in private ignored recordings.
Public evidence contains stage results, aggregate counts, hashes and recovery
checks. Run only after the source revision is pinned and the shared hardware is
free. The coordinator owns the shared lock through final recovery.

```bash
sudo -n bash tracks/bluetooth-native/coordinator_trial.sh --execute \
  /absolute/path/to/evidence/build-reproduced.json new-listener-trial \
  --bridge-listener /absolute/path/to/tracks/bluetooth-bridge \
  /absolute/path/to/tracks/bluetooth-console
```

Use `--bridge-console` for the owned-phone session after the listener gate and
phone client are ready. Live results will be recorded separately from the
offline protocol fixtures.

## Live listener and short service gates

`bridge-listener-001` passed with coordinator commit `691cf43` and console commit
`6dad0e6bcff1164e7449aad70fd16e54bc055a2c`. Initial kernel settings were `0x81`:
powered with BR/EDR, but LE disabled. The exact Management Set LE completed
successfully and a fresh Read Info returned `0x281`. The LE-public ATT listener
then bound, applied security/MTU settings and listened for ten seconds. No
advertising or client connection was part of this gate.

`bridge-console-check-001`, coordinator commit `069d1c0`, repeated that transition
and started the connectable service. Advertising parameters, service/name
payload, empty scan response, advertising enable and explicit disable all
returned status zero. The 15-second maximum reserves six seconds for cleanup;
the no-client service path completed in about 9.02 seconds. No client connected,
so a phone write/read exchange remains unverified. Use `--bridge-console-check`
for this short hardware gate.

Both trials passed all eight recovery checks, with no USB roam, HCI failure or
sync timeout found in their recorded kernel intervals. Evidence is under
[listener](evidence/bridge-listener-001/) and
[short service](evidence/bridge-console-check-001/). Private Management/HCI/ATT
recordings remain local, with public hashes. The native suite has 59 focused
tests; the separate console suite has 26. An owned phone must still verify
on-air service discovery and a two-way message exchange.

## Longer owned-phone attempt

`bridge-console-001` used coordinator `21631cb` and console
`5f1bf3a1d39e06fe720d71378c268c72b5b6c6c3`, with a 600-second maximum and six
seconds reserved for cleanup. The service path lasted 594.11 seconds. All five
advertising commands succeeded, including explicit disable; all eight recovery
checks passed. No ATT client connected. The phone later reported “Still not
visible”; that reply arrived after shutdown, and the scan-attempt timing was
not independently verified. This establishes neither external reception nor a
confirmed RF transmission failure.

Read-only observations of the identified original helper found advertiser active
word `1`, pending word `0`, a live advertiser link and a 30-byte payload matching
the expected local name and service UUID. No process-memory write or new hardware
register operation was used. Static review traces the advertising response's
MCU status through to the successful HCI completion; it differs from the weaker
DTM callback. These are control-path observations, not independent RF reception.
[The evidence](evidence/bridge-console-001/) publishes these results and hashes
private recordings.

The current console pin is `a5a909b45d7e6f31a40fbdbdb0392a28871983cd`, with 32
focused tests. A narrowly handled peer-disconnect race preserves HCI status
`0x02` and requires a matching successful owned-handle disconnect event. Neither
that offline fix nor the longer window establishes two-way BLE messaging.
