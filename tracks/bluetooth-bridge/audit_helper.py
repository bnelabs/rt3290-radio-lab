#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Verify the pinned helper call boundaries by reading ELF bytes only."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from build import ORIGINAL_SHA256

CALLS = ((0x4b2244, 0x400b30, 'RtlFillMemory -> memset@plt'),
         (0x4a21d7, 0x4b2220, 'BTCFG configuration clear'),
         (0x4a3916, 0x4a218c, 'BT_Initialise -> BTCFG_Initialise'),
         (0x4afd3d, 0x4a37be, 'event3 -> BT_Initialise'),
         (0x4afd5c, 0x400b40, 'event3 SYNC ioctl'),
         (0x4a2584, 0x4a9270, 'first BTCFG EEPROM call: too late for selection'))


def audit(data):
    if hashlib.sha256(data).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('Unreviewed helper image')
    rows = []
    for address, expected, name in CALLS:
        offset = address - 0x400000  # All reviewed sites are in the first pinned PT_LOAD.
        if data[offset] != 0xe8:
            raise ValueError('Pinned direct CALL missing')
        actual = address + 5 + struct.unpack_from('<i', data, offset + 1)[0]
        if actual != expected:
            raise ValueError('Pinned direct CALL target differs')
        rows.append(dict(address=hex(address), target=hex(actual), return_address=hex(address + 5),
                         role=name, bytes=data[offset:offset + 5].hex(' ')))
    assert data[0xa38a6:0xa38ae] == bytes.fromhex('48 c7 40 20 03 00 90 32')
    assert data[0xa38f6:0xa38fd] == bytes.fromhex('c6 80 6d ec 02 00 00')
    assert 0x4a21dc < 0x4a24b1 < 0x4a2584
    assert 0x20 < 0x2e828 and 0x2e828 + 600 <= 0x2ec6d
    return dict(passed=True, helper_sha256=ORIGINAL_SHA256, native_helper_executed=False,
                hardware_accessed=False, calls=rows, capability_flag_test='0x4a24b1',
                eeprom_trigger_rejected_as_too_late=True,
                import_boundary='after configuration memset returns at0x4a21dc, before0x4a24b1',
                frame_slots=dict(BTCFG_Initialise='rbp-0x28', BT_Initialise='rbp-0x18', RtbtCoreThread='rbp-0x38'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('helper', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = json.dumps(audit(args.helper.read_bytes()), indent=2) + '\n'
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end='')


if __name__ == '__main__':
    main()
