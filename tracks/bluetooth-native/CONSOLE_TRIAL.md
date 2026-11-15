# Owned-phone BLE message service

The coordinator can launch the separate
[BLE console stream](https://github.com/bnelabs/rt3290-radio-lab/tree/research/stream-bluetooth-console/tracks/bluetooth-console)
inside the temporary Bluetooth bridge/recovery envelope. The first gate binds a
Linux LE fixed ATT CID 4 listener for ten seconds without advertising. The full
gate advertises `RT3-Lab` and offers a bounded text characteristic for at most
120 seconds to one client. It accepts text and returns an acknowledgement; it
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
