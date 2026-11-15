# Bounded BLE ATT text console

This track prepares one owned-phone text exchange through the native RT3290
helper and the Linux LE fixed ATT channel. The committed evidence is **offline**:
32 pure or fake-transport tests on each of Python 3.12 and 3.14, an inert native
layout probe, and PLAN output. No Bluetooth socket, helper process, controller,
or phone was used to produce these artifacts. No packages were installed.
Live results belong to the coordinator's separately archived native trial.

The server defaults to PLAN. Execution requires the coordinator's existing
exclusive hardware lock on FD9, root, the reviewed kernel and PCI function,
a live original helper with verified imported idle bridge state, fresh successful
LE information queries, and kernel MGMT POWERED+LE settings. It neither starts
the helper nor changes MGMT settings. See [ABI-REVIEW.md](ABI-REVIEW.md) for the
Python tuple blocker, native structures, and minimal kernel-state prerequisite.

## Offline checks

Run from the repository root; these commands do not open Bluetooth sockets:

```bash
/usr/bin/python3 tracks/bluetooth-console/server.py
/usr/bin/python3 tracks/bluetooth-console/server.py --listen-preflight
/usr/bin/python3 -m unittest discover -s tracks/bluetooth-console/tests -v
python3 -m unittest discover -s tracks/bluetooth-console/tests -v
cc -std=c11 -Wall -Wextra -Werror -o /tmp/rt3-console-abi tracks/bluetooth-console/abi_fixture.c
/tmp/rt3-console-abi
python3 tools/verify_evidence.py
```

The C program contains only layout declarations and printing. It checks native
C alignment against the field types transcribed from the kernel headers; it is
not a compilation against the kernel build tree. The source manifest hashes the
actual reviewed kernel headers. No third-party source is bundled.

## Coordinator runbook

The coordinator owns native setup, common-lock acquisition, source pinning,
service/module state, capture, and full recovery. This server is a subordinate
process within that bounded trial. Use an explicitly reviewed revision; do not
launch it while another radio trial owns the common lock.

1. Complete the pinned bridge startup and verify its helper identity, imported
   state, zero initialization scan fields, and successful local LE queries.
2. Read MGMT Controller Info on the specific controller. Require the expected
   public address, supported LE, current POWERED and LE, and no MGMT-managed
   advertising. If LE is off, only the coordinator may perform one reviewed
   MGMT Set LE (`0x000d`, value `01`) transaction, require its matching successful
   Command Complete and four returned settings bytes, then independently reread
   Controller Info. A settings bit alone does not establish command success.
3. First run a listener preflight of at most ten seconds. This opens a read-only
   MGMT control socket and an LE-public L2CAP listener, sets low security and a
   64-byte receive MTU, and never opens the raw advertising socket. It emits
   `listener_ready` immediately, then a final summary. An unexpected connection
   fails this preflight. Archive its outcome before starting a phone session.
4. Have the owned phone and a foreground BLE GATT client ready before starting
   the console session. No app installation is part of this repository track.
5. Start one session of at most 600 seconds (default 120) with a new private directory,
   journal and summary. Inherit FD9 through the coordinator wrapper. The server
   emits a flushed `console_ready` JSON event only after advertising enable
   completes successfully. It includes the name, UUIDs and remaining serving
   time, without a controller or peer address.
6. Perform the phone procedure below. After one client closes, the request cap
   is reached, a protocol failure occurs, or time expires, let cleanup finish.
7. Preserve the private raw journal locally, publish the sanitized summary and
   journal SHA-256, and run the coordinator's complete recovery checks. A failed
   cleanup command requires the coordinator's recovery; never ignore its status.

The subordinate invocation, after those checks and under the existing lock, is:

```text
/usr/bin/python3 tracks/bluetooth-console/server.py --execute \
  --controller <selected-hci> --address <verified-public-address> \
  --queries <fresh-queries.json> --state <verified-bridge-state.json> \
  --journal <new-private-directory/raw.jsonl> \
  --summary <new-summary.json> --seconds 120
```

For step 3 add `--listen-preflight --seconds 10`. The private journal parent must
already be mode 0700. Files must not already exist. No address is committed in
this runbook. An external timeout that kills the process during its cleanup
reserve defeats the server's cleanup; the coordinator must allow that reserve
and retain its own recovery path.

## Owned iPhone/iPad procedure

Once the coordinator sees `console_ready`, scan in the foreground client for
**RT3-Lab** and connect. Discover this primary service and characteristic by
UUID, rather than relying on a previously cached handle:

| Item | UUID / properties |
| --- | --- |
| Service | `7a329000-4b1e-4a7d-9c52-000000000001` |
| Text characteristic | `7a329000-4b1e-4a7d-9c52-000000000002` |
| Properties | Read and Write **with response**; current value handle 9 |

Choose a fresh printable ASCII nonce for this trial. For example, change the
four hex digits in `ios-rt3-7c91` before writing. Select UTF-8/text input, use
**Write with response**, then explicitly press **Read** on the same
characteristic. For that example the phone UI must show:

```text
ack:ios-rt3-7c91
```

If the client shows bytes, the matching example response is
`61 63 6b 3a 69 6f 73 2d 72 74 33 2d 37 63 39 31`.
Record the fresh nonce and readback privately. `ping` also reads back `pong`,
but a fresh nonce better distinguishes this trial from a cached value.

The default ATT MTU 23 supports this example without negotiation. At MTU 23 a
Write Request carries at most 20 text bytes and a Read Response at most 22 value
bytes, so use a nonce of at most 18 bytes for a single complete acknowledgement.
A client may negotiate MTU 64. The application caps text input at 48 UTF-8 bytes;
long values can be read with Read Blob. It rejects invalid UTF-8, control text,
empty writes, prepare/execute writes and writes to other attributes. Write
without response is ignored. There are no notifications, executable commands,
file operations, or pairing/bonding implementation in the ATT engine. Use
synthetic lab text on this unencrypted low-security channel.

## Limits and evidence interpretation

There is one connection and no automatic restart, retry, scanning, random-address
change, central connection initiation, or direct transmitter test. The fixed
legacy connectable advertisement uses public addressing, channels 37/38/39,
100–150 ms intervals, the service UUID and name. Flags `02` mean general
discoverability; this dual-mode controller does not advertise BR/EDR-unsupported.
An empty scan response clears earlier host scan-response data.

The serving deadline reserves six seconds inside the maximum 600-second process
budget for cleanup. Each HCI operation has a bounded deadline. At most 256 ATT
PDUs and 1024 private journal records (262144 bytes) are retained. Journal failure
stops serving while allowing cleanup. All raw ATT, HCI and MGMT bytes, including
text and peer addresses, go only to the new mode-0600 private journal. Public
summary fields contain status, counts, UUIDs and a journal hash.

A successful legacy peripheral connection ends that connectable advertisement.
The server relies on this only after matching the accepted L2CAP peer to a
successful peripheral-role LE Connection Complete. It then disconnects only that
owned handle and requires Disconnection Complete; it does not send a redundant
advertising-disable command for that verified connection. Otherwise, after any
advertising-enable attempt it explicitly requests disable. Command Complete and
Command Status outcomes are preserved in `hci_command_statuses`.

A phone can disconnect just after the initial queued-event drain. The resulting
Disconnect command (`0x0406`) may return Unknown Connection Identifier (`0x02`).
This one status is accepted as a completed cleanup race only when an exact,
successful Disconnection Complete for the already verified owned handle has
been observed, before or after that command rejection. The same bounded cleanup
deadline applies and no second Disconnect command is sent. The summary retains
status `0x02` and sets `owned_disconnect_status_race_confirmed: true`. A missing,
failed or other-handle disconnect event, or any other command status including
`0x0c`, remains an error. Six focused fixtures cover these boundaries. This race
handling has not been validated on a live connection by this track.

`advertising_enable_succeeded`, `accepted_ATT_channel`, discovery responses,
`writes_accepted`, and `full_reads_after_write` describe distinct server-side
facts. Queuing a response does not prove the phone displayed it. The server
always reports `phone_confirmed_response: false`; only a separately documented
human observation of the owned phone reading the matching fresh acknowledgement
can establish the intended two-way text result. No such result is claimed here.
