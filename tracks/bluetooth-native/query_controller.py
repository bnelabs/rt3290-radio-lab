#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Coordinator-only local HCI reads. Default prints a plan and opens no socket."""
import argparse
import datetime
import json
from pathlib import Path
import re
import socket
import struct
import time

from hci_features import COMMANDS, decode


def query(sock, opcode, seconds=4):
    # Filter in software too: unrelated asynchronous events are not a reply.
    sock.sendall(b'\x01' + struct.pack('<HB', opcode, 0))
    deadline = time.monotonic() + seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f'No matching reply to 0x{opcode:04x}')
        sock.settimeout(remaining)
        frame = sock.recv(260)
        if len(frame) < 3 or frame[0] != 4 or frame[2] != len(frame) - 3:
            continue
        if frame[1] == 0x0e and len(frame) >= 7 and int.from_bytes(frame[4:6], 'little') == opcode:
            return frame.hex(' ')
        if frame[1] == 0x0f and len(frame) == 7 and int.from_bytes(frame[5:7], 'little') == opcode:
            if frame[3]:
                raise RuntimeError(f'Command Status error 0x{frame[3]:02x} for 0x{opcode:04x}')


def collect(controller, pci, output):
    device = Path('/sys/class/bluetooth') / controller / 'device'
    if pci not in device.resolve().parts:
        raise ValueError('Controller parent does not match the requested PCI BDF')
    physical = Path('/sys/bus/pci/devices') / pci
    if (physical / 'vendor').read_text().strip() != '0x1814' or (physical / 'device').read_text().strip() != '0x3298':
        raise ValueError('Expected the Ralink Bluetooth PCI function')
    result = dict(provenance='coordinated-live-local-HCI-query', observed_at=datetime.datetime.now().astimezone().isoformat(),
                  controller=controller, pci=pci, events=[], query_errors=[])
    try:
        with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
            # SOL_HCI=0, HCI_FILTER=2; 16-byte native struct hci_filter.
            sock.setsockopt(0, 2, struct.pack('@IIIH2x', 1 << 4, (1 << 14) | (1 << 15), 0, 0))
            sock.bind((int(controller[3:]),))
            for opcode in COMMANDS:
                try:
                    result['events'].append(query(sock, opcode))
                except (OSError, TimeoutError, RuntimeError) as error:
                    result['query_errors'].append(dict(opcode=f'0x{opcode:04x}', error=str(error)))
                    break  # A failing transport is a stop condition, not a retry loop.
        result['decoded'] = decode(result['events'])
    finally:
        output.write_text(json.dumps(result, indent=2) + '\n')
    return 1 if result['query_errors'] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Coordinator only, under the shared hardware lock.')
    parser.add_argument('--controller', default='hci0')
    parser.add_argument('--pci', default='0000:02:00.1')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r'hci[0-9]+', args.controller):
        parser.error('Expected hci followed by an index')
    if not args.execute:
        print(json.dumps(dict(execute=False, hci_socket_opened=False,
                              opcodes=[f'0x{k:04x}' for k in COMMANDS],
                              prerequisite='Coordinator holds the shared lock across setup, query and recovery.')))
        return
    if args.output is None:
        parser.error('--output is required with --execute')
    raise SystemExit(collect(args.controller, args.pci, args.output))


if __name__ == '__main__':
    main()
