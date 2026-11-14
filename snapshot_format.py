# SPDX-License-Identifier: GPL-2.0-only
"""Decode preserved snapshots and check opt-in probe invariants; no hardware."""
import struct

PROBE_MHZ = (100, 433, 868, 978, 1090, 1575, 1800, 2200, 2300, 2390,
             2402, 2426, 2437, 2480, 2500, 2550)
HEADER_BYTES = {1: 64, 2: 96, 3: 128, 4: 192}


def decode_snapshot(raw):
    if len(raw) < 12:
        raise ValueError('Truncated snapshot')
    magic, version, count = struct.unpack_from('<3I', raw)
    if magic != 0x52333239 or version not in HEADER_BYTES or count != 32768:
        raise ValueError('Invalid snapshot magic, version, or buffer size')
    size = HEADER_BYTES[version]
    if len(raw) != size + 2 * count:
        raise ValueError('Snapshot length mismatch')
    header = struct.unpack_from('<' + str(size // 4) + 'I', raw)
    return header, raw[size:size + count], raw[size + count:]


def validate_probe_header(header):
    if (len(header) != 48 or tuple(header[:3]) != (0x52333239, 4, 32768)
            or not header[32]):
        raise ValueError('Not an opt-in tuning probe')
    mhz = header[32]
    if mhz not in PROBE_MHZ:
        raise ValueError('Probe setting outside the allowlist')
    expected = (header[17] & 0xff0000) | ((mhz % 10) << 8) | (mhz // 10)
    checks = {
        'stock_channel_six_retained_across_wake': header[16] == header[17] and (header[17] & 0xffff) == 0x07f3 and (header[17] >> 16) & 3 == 2,
        'synthesizer_register_readback_matches': header[33] == expected,
        'tx_chain_disabled': header[38] == header[37] & ~8,
        'pa_pins_disabled': header[40] == header[39] & 0xfcfffff0,
        'mac_rx_only': header[46] & 0x0c == 8,
        'dma_disabled': not header[47] & 5,
        'pci_bus_mastering_disabled': not header[15] & 4,
        'original_tuning_restored': header[42] == 1 and header[41] == header[17],
        'original_tx_chain_state_restored': header[44] == header[37],
        'original_pin_state_restored': header[45] == header[39],
    }
    failed = [key for key, value in checks.items() if not value]
    if failed:
        raise ValueError('Probe invariant failed: ' + ', '.join(failed))
    return checks
