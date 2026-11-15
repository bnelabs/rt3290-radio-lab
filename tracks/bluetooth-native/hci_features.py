#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Decode saved H4 Command Complete events offline, never contact a controller."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

# Zero-based Supported_Commands bits from Core 6.0 Vol 4 Part E section 6.27.
# Read Local Supported Commands has no bit: octet 14 bit 4 is reserved.
COMMANDS = {0x1001: ('read_local_version', 115, 9),
            0x1002: ('read_local_commands', None, 65),
            0x1003: ('read_local_features', 117, 9),
            0x2003: ('le_read_local_features', 202, 9)}
SCAN_COMMANDS = {'le_set_scan_parameters': 210, 'le_set_scan_enable': 211}


def parse_complete(frame):
    """Require one complete H4 event, including 04 0e length header."""
    raw = bytes.fromhex(frame)
    if len(raw) < 7 or raw[:2] != b'\x04\x0e' or raw[2] != len(raw) - 3:
        raise ValueError('Expected one exact-length H4 Command Complete event')
    opcode = int.from_bytes(raw[4:6], 'little')
    if opcode not in COMMANDS:
        raise ValueError(f'Unexpected query opcode 0x{opcode:04x}')
    name, _, expected = COMMANDS[opcode]
    params = raw[6:]
    status = params[0]
    if status == 0 and len(params) != expected:
        raise ValueError(f'Wrong successful response length for {name}')
    row = dict(opcode=f'0x{opcode:04x}', name=name, status=status,
               raw_h4=raw.hex(' '), values=None)
    if status:
        return row
    values = params[1:]
    if opcode == 0x1001:
        hci, revision, lmp, manufacturer, subversion = struct.unpack('<BHBHH', values)
        row['values'] = dict(hci_version=hci, hci_revision=revision,
                             lmp_version=lmp, manufacturer=manufacturer,
                             lmp_subversion=subversion)
    else:
        row['values'] = values.hex(' ')
    return row


def decode(events):
    rows = {}
    for frame in events:
        row = parse_complete(frame)
        name = row['name']
        if name in rows and rows[name] != row:
            raise ValueError(f'Conflicting responses for {name}; separate controller/session captures')
        rows[name] = row
    def payload(name):
        row = rows.get(name)
        if row and row['status'] == 0:
            return bytes.fromhex(row['values'])
        return None
    commands, features = payload('read_local_commands'), payload('read_local_features')
    le_features = payload('le_read_local_features')
    supported = {name: bool(commands[bit // 8] & (1 << (bit % 8)))
                 if commands is not None and bit is not None else None
                 for name, bit in {**{r[0]: r[1] for r in COMMANDS.values()}, **SCAN_COMMANDS}.items()}
    observed = {name: rows[name]['status'] == 0 if name in rows else None
                for name, _, _ in COMMANDS.values()}
    lmp_le = bool(features[4] & 0x40) if features is not None else None
    consistent = None
    if lmp_le is not None and commands is not None and 'le_read_local_features' in rows:
        consistent = bool(lmp_le and supported['le_read_local_features'] and le_features is not None)
    return dict(evidence_class='offline-decoding-of-supplied-events', responses=rows,
                advertised_commands=supported, successful_query_responses=observed,
                command_bitmap_limitations={'read_local_commands': 'No assigned bit; octet 14 bit 4 is reserved.'},
                lmp_le_controller_bit=lmp_le,
                le_features=le_features.hex(' ') if le_features is not None else None,
                le_hci_evidence_consistent=consistent,
                le_advertisement_reception=None,
                limitation='HCI reports helper/controller capabilities; no on-air reception is established.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='JSON with provenance and events: [H4 hex strings]')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    data = json.loads(raw)
    result = decode(data['events'])
    result.update(input_sha256=hashlib.sha256(raw).hexdigest(), provenance=data['provenance'])
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end='')


if __name__ == '__main__':
    main()
