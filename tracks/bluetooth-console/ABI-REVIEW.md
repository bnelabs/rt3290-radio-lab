# Primary-source ABI and kernel-state review

This review is pinned to Linux 6.8 and the installed Ubuntu
`6.8.0-149-generic` headers. It establishes the host ABI needed to attempt a
bounded listener; it does not establish that the vendor transport accepts an
incoming phone connection. Reviewed files, versions and SHA-256 values appear in
[evidence/sources.json](evidence/sources.json).

## CPython tuple blocker and native binding

Upstream CPython 3.12.3 parses a Bluetooth L2CAP address as `(address, psm)` using
`si`; it cannot express LE address type or fixed CID through that tuple. Its HCI
bind tuple also lacks a channel parameter. Upstream 3.14.0 adds L2CAP
`(address, psm, cid, address_type)` through `sH|HB` and HCI channel through `H|H`.
The system Python 3.12.3 exposes AF_BLUETOOTH and BTPROTO_L2CAP; the installed
Homebrew Python 3.14.7 exposes neither. Upstream version support therefore does
not establish support in either local build. Sources: [CPython 3.12.3
socketmodule.c](https://github.com/python/cpython/blob/v3.12.3/Modules/socketmodule.c#L2014),
[CPython 3.14.0 socketmodule.c](https://github.com/python/cpython/blob/v3.14.0/Modules/socketmodule.c#L2124).

`linux_bt.py` avoids both tuple parsers. It supplies numeric Linux family/protocol
constants and passes exact sockaddr bytes to libc `bind`, `accept4` and
`getpeername` through ctypes. Its generic socket object still performs
send/recv/setsockopt. The native sockaddr and socket methods are not exercised
against a live controller by the committed tests; both Python builds run the
same pure encoders and mocked transports. No BlueZ development package or
Python Bluetooth package was installed.

## Native layout

Linux `sockaddr_l2` contains a two-byte family, LE16 PSM, six-byte bdaddr, LE16 CID,
and one-byte address type. Natural two-byte alignment adds a final pad byte:
size 14, address offset 4, CID offset 10, address-type offset 12. The selected
binding has PSM 0, CID 4 and BDADDR_LE_PUBLIC 1. For synthetic
`12:34:56:78:9A:BC`, the full sockaddr is
`1f000000bc9a7856341204000100`. The address is reversed on the wire. A 128-bit
Bluetooth UUID is reversed as a whole, not encoded with UUID mixed-field
`bytes_le`. The inert C probe agrees with the Python byte fixture. Sources:
[Linux 6.8 l2cap.h](https://github.com/torvalds/linux/blob/v6.8/include/net/bluetooth/l2cap.h#L64),
[Linux 6.8 bluetooth.h](https://github.com/torvalds/linux/blob/v6.8/include/net/bluetooth/bluetooth.h).

The HCI sockaddr is three native two-byte fields: family, device, channel; size
6. Raw channel 0 binds the selected controller. Management channel 3 binds device
`0xffff` but every management command names the specific controller in its
header. SOL_BLUETOOTH is 274. BT_SECURITY is 4 with two-byte LOW/key-size value
`01 00`; BT_RCVMTU is 13 with a two-byte 64. The C fixture checks copied public
field layouts rather than importing a kernel build dependency. Sources:
[Linux 6.8 hci_sock.h](https://github.com/torvalds/linux/blob/v6.8/include/net/bluetooth/hci_sock.h),
[Linux 6.8 socket.h](https://github.com/torvalds/linux/blob/v6.8/include/linux/socket.h).

Linux rejects simultaneous nonzero PSM and CID, and restricts LE userspace fixed
CID binding to ATT CID 4. The listener uses SOCK_SEQPACKET in BASIC mode.
BT_RCVMTU sets the inbound MTU after binding; accepted sockets inherit it. A
fixed channel has sufficient outbound MTU for the capped 64-byte ATT responses.
The server does not set BT_SNDMTU. Sources:
[Linux 6.8 l2cap_sock.c](https://github.com/torvalds/linux/blob/v6.8/net/bluetooth/l2cap_sock.c#L100),
[Linux 6.8 l2cap_core.c](https://github.com/torvalds/linux/blob/v6.8/net/bluetooth/l2cap_core.c).

## Kernel LE state is separate from capability bytes

The helper's successful LE feature queries do not by themselves set the kernel's
HCI_LE_ENABLED host state. Linux connection paths consult that flag. This is a
reason to check kernel state before attempting the listener, rather than an
assertion that every possible incoming path fails at the same check. Source:
[Linux 6.8 hci_conn.c](https://github.com/torvalds/linux/blob/v6.8/net/bluetooth/hci_conn.c#L1379).

MGMT Read Controller Info opcode `0004` has an empty command payload. Its response
body is 280 bytes: address 6, version 1, manufacturer 2, supported settings 4,
current settings 4, class 3, name 249 and short name 11. POWERED is bit 0, LE is
bit 9, and managed advertising is bit 10. Both MGMT Command Complete event 1 and
Command Status event 2 begin with opcode LE16 then status U8; this differs from
HCI Command Status. Success requires event 1, exact matching opcode/index, zero
status, and the exact response size. Source: [Linux 6.8
mgmt.h](https://github.com/torvalds/linux/blob/v6.8/include/net/bluetooth/mgmt.h).

The minimal coordinator-owned state transaction, if LE is off, is MGMT Set LE
opcode `000d`, one-byte parameter `01`. A successful Command Complete returns
exactly four settings bytes. Require that success and POWERED+LE, then perform a
fresh Read Info. In `set_le_sync`, Linux sets HCI_LE_ENABLED before attempting
Write LE Host Supported; a later error can leave the flag set. A successful host
support update also refreshes advertising and scan-response data and passive-scan
state. `set_le_complete` sends Command Status on failure and settings on success.
These side effects belong in the coordinator's capture and recovery scope.
The console never performs Set LE and does not require bluetoothd. Source:
[Linux 6.8 mgmt.c](https://github.com/torvalds/linux/blob/v6.8/net/bluetooth/mgmt.c#L2122).

## Protocol bounds and remaining live gates

The implementation uses the standard ATT request/response opcodes and error
codes, with GAP Device Name/Appearance, a static GATT service, one custom text
service, and one Read/Write characteristic. The two-byte default service UUIDs
and 128-bit custom UUIDs require paginated discovery responses of equal-width
entries. ATT MTU is 23 initially and capped at 64. BlueZ's independent opcode
and error definitions were checked without linking or vendoring BlueZ. Source:
[BlueZ 5.72 att-types.h](https://github.com/bluez/bluez/blob/5.72/src/shared/att-types.h).

Live gates remain: successful minimal MGMT state setup; actual native listener
bind; raw connectable advertisement; accepted ATT channel matched to a peripheral
connection event; fresh phone write; explicit phone read of its matching
response; and complete native recovery. An HCI success status, discoverability,
or a server-side send cannot substitute for the phone readback gate. The committed
[verification record](evidence/verification.json) explicitly leaves these gates
unproven.


## Pinned helper advertiser state (static review)

The original loimu helper ELF has SHA-256
`3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b`.
Its symbols and disassembly establish the following adapter-relative host
fields without executing it:

| Offset | Width | Static meaning |
| --- | --- | --- |
| `0x2eb90` | u32 | Activity word; bit 0 advertising, bit 1 scanning |
| `0x2eb94` | u32 | Pending word; bit 0 advertising enable, bit 2 advertising cancel |
| `0x2ebd8` | u64 | Advertiser logical-link pointer |
| `0x2ebe0` | u64 | Scan-link pointer |
| `0x2eb0a`, `0x2eb0c` | u16 each | Advertising minimum and maximum intervals |
| `0x2eb0e`, `0x2eb0f` | u8 each | Advertising type and own-address type |
| `0x2eb11`, `0x2eb12` | u8 each | Advertising channel map and filter policy |
| `0x2eb13`, `0x2eb14` | u8, byte array | Advertising-data length and bytes |

`LLadv_StateHandler` stores the `LINK_NewLEAdv` result into `+0x2ebd8` at
`0x43861e`. It marks the pending and active bits after enqueueing the request
at `0x438694`/`0x43869b`. The advertiser callback is `0x4380e2`; it passes its
status argument into state-machine event 7. The handler tests that byte at
`0x43873f`/`0x438742`, maps zero to HCI success and nonzero to HCI `0x03`, emits
Command Complete at `0x438797`, then clears the pending enable bit. It does not
ignore the MCU callback status. Upstream `_LCEVHDR_CommandComplete` reads the MCU
event status byte at `0x429a46` and forwards it unchanged in EDX at `0x42a44b`.
The internal command `0x30` branch only locates the associated logical link.

Thus an advertising-enable Command Complete status zero establishes successful
MCU transaction acknowledgement on this path. An activity bit and nonzero link
pointer alone do not establish that acknowledgement, because those fields are
set before the callback. Neither establishes an over-air packet, phone
visibility, or an ATT exchange. Live read-only diagnostics and trial outcomes
are archived separately by the native coordinator. The local source used for
this review was `tracks/bluetooth-native/.cache/loimu/tools/rtbt`; the ELF and
its generated disassembly remain ignored and are not bundled here.
