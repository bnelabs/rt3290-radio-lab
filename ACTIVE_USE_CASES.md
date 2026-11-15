# Active uses of the RT3290 laptop

The latest work moves beyond observing radio activity. The following table keeps
working components separate from complete, independently tested applications.
Track implementations and evidence remain in separate draft PRs rather than
being merged into this coordination branch.

| Use | Demonstrated component | Remaining end-to-end check |
| --- | --- | --- |
| Offline phone-to-laptop file exchange | Internal WPA2 AP plus a real iPhone 1 MiB browser roundtrip with matching SHA-256 | Demonstrated on an owned iPhone: one 1 MiB download/upload with matching SHA-256; sustained throughput and arbitrary-file UI remain untested |
| Travel-router Internet sharing | iPhone Internet access through the internal 2.4 GHz AP and separate USB 5 GHz uplink | Demonstrated on the iPhone with Cellular Data off, successful Internet fetch and forwarding in both directions; throughput and two-client isolation remain untested |
| Laptop battery/thermal beacon | Three BTHome payload updates per trial encode real battery and CPU control-temperature readings; all eleven advertising commands complete successfully | Independent phone/receiver observes the exact transmitted payloads |
| BLE text or control channel | Debugger-free native BLE setup and receive path work; a real ATT listener and connectable GATT service pass hardware setup checks | Owned phone connects, writes a known message and reads the matching response |
| Radio development test bench | Source-backed BLE reference generator, synthetic calibration controls and known-frame validators exist | A measured known RF reference establishes sample rate, layout and usable passband |

The current file endpoint is a diagnostic service: a fixed generated test file
and a bounded upload to a private temporary path. It is a basis for local file
exchange, not a finished arbitrary-file browser or permanent guest network. The first short windows ended before the phone tested. A longer session
(`ap-client-004`) completed a real phone roundtrip and Internet check. An initial
join error was followed by a successful association; the single result does not
establish repeatability or a causal fix for that initial error.

The telemetry beacon describes the laptop itself. CPU control temperature is
not room temperature. A cooperating automation receiver could use the values
for battery/thermal actions after exact packet reception is checked. Advertising
command completion alone does not establish that integration.

## Results and evidence

The [native Bluetooth trial](https://github.com/bnelabs/rt3290-radio-lab/blob/67e12aaa6411a693b96eeb282786e22836ad7021/tracks/bluetooth-native/BRIDGE_UTILITY.md)
received **13 advertising reports in ten seconds** with **11 distinct reported
addresses**, reported RSSI **−91 to −39 dBm**, and matching BlueZ decoder results.
Addresses are not physical device counts. All eight recovery checks passed.
The same run completed three nonconnectable telemetry advertising cycles. Raw
third-party advertisements remain local; aggregates and file hashes are public.

The bridge imports measured ASIC state into the original helper's private
adapter memory before capability selection. It does not require GDB and leaves
the helper file and firmware unchanged. This is an experimental launch workflow;
no permanent driver or boot configuration is installed.

The [Wi-Fi service work](https://github.com/bnelabs/rt3290-radio-lab/pull/9)
activated the AP in five bounded trials. All passed host-local HTTP/DNS and
all twenty-nine final recovery checks. The fifth completed a real iPhone 1 MiB
download/upload with the expected hash, one associated station, 2,212 outbound
and 4,193 established-inbound forwarded packets, and a successful external
fetch. The user confirmed both PASS results with Cellular Data off. Endpoint
snapshots retain the USB uplink context; temporary home-network roams were logged
during the longer session, so uninterrupted association is not claimed. NetworkManager left a new empty
IPv4 NAT table after teardown; the coordinator removed only that verified empty
session-created object before the final audit. Runtime passwords, the temporary
profile and the session's DHCP/DNS state were removed.

## What deeper testing has established

Native BLE is the strongest additional hardware capability so far. Its separate
controller delivers real reports, while the Wi-Fi-side sample path still needs
calibration. Bluetooth source review does not establish an arbitrary GFSK modem:
stock scanning fixes BLE framing/access-address behavior and rejects CRC errors
before the HCI report boundary. The helper's encryption path calls software AES;
its random-data path uses a linear congruential generator. Neither establishes a
hardware cryptographic accelerator or hardware entropy service.

The sampling stream has built a deferred single-capture module with 68 passing focused tests so Wi-Fi-side
quiescence can happen before a Bluetooth reference transmitter starts. Restoration
must wait until the source is stopped and physical Bluetooth-enable state has
been read. HCI success or module absence alone is insufficient evidence of RF
silence. This joint live experiment has not been executed.

Zigbee/Thread, proprietary nRF24-like traffic, backscatter, spatial sensing and
other RF bands retain their own validation gates. Existing synthetic validators
and nominal tuning settings do not establish working live applications in those
areas. See the [stream registry](research/streams.json) for the precise evidence.
