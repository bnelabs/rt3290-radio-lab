# Coordinated validation procedure — not executed

This procedure is for the main coordinator after the sampling track establishes
clock, layout, chronology and usable bandwidth. It is not part of the completed
offline pass. Existing experimental capture/recovery limitations still apply.
No unattended trial loop, installation, persistent configuration or new tuning
recipe is required.

## Cooperating source

Supply an owned genuine nRF24L01+ module, suitable 3.3 V supply/decoupling and a
microcontroller with SPI, CE and an independently logged timing marker. A second
known-working ESB receiver or calibrated SDR should first verify the sender's
frequency, rate, address and payload; its record is independent evidence.

Use this explicit planned configuration, derived from Nordic's
[product specification](https://devzone.nordicsemi.com/cfs-file/__key/communityserver-discussions-components-files/4/nRF24L01P_5F00_PS_5F00_v1.0.pdf)
§7.3, §8.3 and §9. Record actual register readbacks and MCU firmware hash:

| Setting | Value |
| --- | --- |
| Mode | ESB/DPL PTX; 1 Mbit/s; no hopping |
| RF_CH | 37 decimal (nominal 2437 MHz) |
| SETUP_AW | 0x03 (5 bytes) |
| CONFIG | 0x0c while configuring; 0x0e after PWR_UP (CRC16, PTX) |
| EN_AA / EN_RXADDR | 0x01 / 0x01; retain ESB, request NO_ACK per frame |
| SETUP_RETR | 0x00; no automatic retransmissions |
| RF_SETUP | 0x02; 1 Mbit/s, nominal -12 dBm |
| FEATURE / DYNPD | 0x05 / 0x01 (dynamic length and dynamic NO_ACK) |
| TX_ADDR, RX_ADDR_P0 | Numeric address 0xc2a739d46b; SPI bytes 6b d4 39 a7 c2 |
| Payload bytes in FIFO upload order | 00 11 aa 55 |
| Write command | W_TX_PAYLOAD_NOACK, 0xb0 |
| Schedule | One bounded train, at most 1000 frames, 1 ms between packet starts |

Keep CE low while configuring. Read FEATURE/DYNPD back; stop if the requested
features did not latch rather than guessing clone-specific behavior. Allow the
specified startup/settling time (at least 1.5 ms after power-up); each CE pulse
must satisfy the >10 µs TX requirement. Wait for TX_DS before writing the next
packet, log status and clear its IRQ. End the bounded train with CE low and
PWR_UP clear. Include MCU timing markers for the actual train; do not derive
packet timing from a Linux command's launch time. If capture and the bounded
train do not overlap, record a timing miss and stop for review.

Verify on-air address order independently before interpretation. Do not reverse
payload bytes with the address register. PID can differ from the synthetic
fixture because it advances with FIFO loading; the parser supports all four
values. CRC must be computed for the actual PID. NO_ACK is required to be one
for this planned source. A second source receiver is useful for verification
but is not needed to acknowledge these packets.

## One capture and recovery under the shared lock

The coordinator holds the same absolute git-common-dir lock through preparation,
the single capture, recovery, external-source stop and final inventory. All
paths below are from the coordinator's selected repository root. The first two
Python commands are read-only hardware inventories. The supervisor command is a
**live hardware mutation** and was not run by this research stream.

```bash
# Keep this shell and file descriptor open until ALL final checks below finish.
common_dir=$(git rev-parse --path-format=absolute --git-common-dir)
exec 9>"$common_dir/rt3290-hardware.lock"
flock -n 9 || exit 1
mkdir -p tracks/proprietary-gfsk/.cache/coordinated
python3 tools/inventory_radios.py \
  --output tracks/proprietary-gfsk/.cache/coordinated/before.json
# Inspect: USB Internet connection remains active; wlo1 is disconnected/managed.
# Confirm no other RT3290 user, matching kernel/BTF, and working source stop.
make -j2 -C locked-capture
# Coordinate the bounded external train and preserve its timing log now.
# Do not use --probe-mhz; use the tested stock channel-six path.
sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 8
capture_rc=$?
# Stop the external transmitter now, including on capture failure.
python3 tools/inventory_radios.py \
  --output tracks/proprietary-gfsk/.cache/coordinated/after.json
# Inspect the new result.json and both inventories while STILL holding the lock.
# Do not continue to another capture after any failure.
printf 'capture exit code: %s\n' "$capture_rc"
# Release only after the recovery checks in the text below pass.
```

The supervisor validates PCI identity, disconnected state and current BTF before
capture, then attempts helper unload, stock-driver rebind and managed-state
restoration even if the read fails. Its new record must show capture completion,
verified stop, no new PCI status bits, driver_rebound, helper_unloaded,
management_restored and capture_module_present=false. Confirm wlo1 ends
**disconnected and managed**, its driver is rt2800pci, the temporary monitor is
gone, and the USB network retains its original connection. A capture failure is
not a reason to repeat automatically.

If normal cleanup failed but the supervisor has exited and the kernel remains
responsive, preserve its errors and inspect state while holding the lock. Stop
the external source first. If the helper remains loaded, try a normal
`sudo rmmod rt3290_capture` once; never force-unload or unbind beneath a still
running capture. Only after the helper is absent, the internal adapter remains
disconnected and no capture task is running, the existing stock recovery recipe
is:

```bash
sudo sh -c 'test ! -e /sys/module/rt3290_capture || exit 1
if [ -e /sys/bus/pci/devices/0000:02:00.0/driver ]; then
  printf %s 0000:02:00.0 > /sys/bus/pci/drivers/rt2800pci/unbind
fi
printf %s 0000:02:00.0 > /sys/bus/pci/drivers/rt2800pci/bind'
sudo nmcli device set wlo1 managed yes
```

Re-inventory and inspect the same final-state checks before releasing the lock
(`flock -u 9`). If the kernel/capture task is stuck, helper unload fails, driver
identity differs or PCI errors persist, stop here and leave recovery to the
coordinator; shell timeouts do not make kernel deadlocks recoverable. Do not
force rebind or issue repeated trials.

## Offline acceptance after acquisition

Preserve the raw snapshot byte-identically and identify every transform by
source hash and parameters: physical sample rate, layout/lanes, circular seam,
I/Q order, frequency sign, frequency correction, gain/normalization, filter,
symbol timing and hard-decision rule. This pass supplies only the last
hard-bit framing stage; calibration and a tested GFSK demodulator are still
required. Do not pass raw memory bytes directly to `esb.py`.

Save demodulated hard bits as ASCII in the track folder, with an accompanying
input-snapshot hash. Then run:

```bash
python3 tracks/proprietary-gfsk/esb.py PATH_TO_HARD_BITS \
  --address-air c2a739d46b --crc-width 16 --expect-payload 0011aa55
```

Require exact content, CRC16, the five-byte address, length 4 and NO_ACK 1. Retain
actual PID, offsets and all attempted hypotheses, including failed ones. Obtain
a separate source-off capture under the same lock/recovery discipline and an
independently verified second payload in a later reviewed trial. Neither an
energy rise, alternating preamble nor CRC-valid unrelated content is sufficient.
Frequency-offset response under a later small known source-frequency change
can further distinguish received RF from an internal artifact. Report misses as
bounded misses under the recorded settings, not a universal impossibility result.
