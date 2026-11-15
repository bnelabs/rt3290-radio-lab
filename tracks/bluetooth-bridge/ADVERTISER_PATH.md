# Separate nonconnectable advertiser path: static notes

A useful next application is an owned status beacon using legacy nonconnectable,
non-scannable advertising. This file identifies the host/helper command path;
it is not an RF safety certification or an advertising trial. The bridge itself
sends no advertising commands. The coordinator owns any later bounded live test
and its independent receiver/payload check.

For the pinned original helper, advertising type **3** in LE Set Advertising
Parameters (`0x2006`) maps to PDU type **2** (`ADV_NONCONN_IND`) in
`LL_ConvertHCIAdvTypeToPDUAdvType`, `0x444d54`; the branch is at `0x444d81-87`.
This avoids accepting connections or answering scan requests under the requested
Bluetooth behavior. Actual firmware behavior remains to be checked independently.

The minimal separate command sequence is idle-state validation, `0x2006` with
fixed type 3/public own address/channel map 7/filter policy 0 and a reviewed
interval, `0x2008` with at most 31 bytes of reviewed advertising data, then
`0x200a 01`; bound the duration and use `0x200a 00` in cleanup after any enable
attempt. Advertising configuration and enable are hardware/RF changes. Do not
assume redundant disable succeeds; scan disable already demonstrated that the
vendor state machines are not universally idempotent.

| Actual helper entry / call | Address and behavior |
| --- | --- |
| HCI advertising parameters | `0x40f11e -> LECFG_SetAdvertiseParameter(0x4a55f4)` |
| Configuration guard | `0x4a560f-1a` rejects changes if activity word `+0x2eb90 & 1` is set |
| Stored parameters | interval min/max `+0x2eb0a/0c`, HCI type `+0x2eb0e`, channel map `+0x2eb11` |
| HCI advertising data | `HCI_LE_Set_Advertising_Data_Command(0x40f320)` |
| HCI enable/disable | `HCI_LE_Set_Advertise_Enable_Command(0x40f3e8)` validates byte 0/1, then calls `LL_SetAdvertiseEnable(0x4394fc)` |
| State events | enable invokes `LLadv_StateHandler(0x43836f)` event 5 at `0x439532`; disable invokes event 6 at `0x439552` |
| Native start path | link allocation `LINK_NewLEAdv(0x42e15a)`, PDU construction `LL_MakeUpMCUAdvertisePDU(0x444d97)`, then `LCCMD_LEAdvertiseRequest(0x426115)` at `0x438686` |
| Start callback | `LLadv_LCCmdAdvertiseCB(0x4380e2)` invokes the state handler with event 7 at `0x43812b` |
| Native stop path | `LCCMD_LEAdvertiseCancelRequest(0x426488)` at `0x438848` |
| Stop callback | `LLadv_LCCmdAvertiseCancelCB(0x4381a4)` invokes state event 10 at `0x4381ed` |

The enable HCI handler returns `status | 0x7f`; the state machine/callback flow
constructs command-complete events. Wait for the matching actual `0x200a`
completion and require success, not merely successful socket send. Queue/link
allocation failure, pending state, null link or missing MCU completion can still
prevent advertising. A status-zero reply alone does not prove an over-air beacon.

Before any later trial, independently observe the owned beacon on a controlled
receiver and compare a known payload with a changing sequence number. Do not
publish nearby third-party identifiers. A status beacon needs no scan-response,
connection, pairing, GATT, encryption or firmware update. This source review does
not implement or authorize those additional paths.
