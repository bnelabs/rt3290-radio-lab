# SPDX-License-Identifier: GPL-2.0-only
"""One bounded MGMT Set LE command for the coordinator's temporary controller.

No import-time I/O. Kernel settings can change before an HCI command fails, so
require the matching successful Command Complete, then independently Read Info.
The caller supplies the reviewed native sockaddr ABI and owns setup/recovery.
"""
import socket
import struct
import time


def parse_set_le(frame, index):
    if len(frame) < 6:
        raise ValueError('Truncated MGMT event')
    event, controller, length = struct.unpack('<HHH', frame[:6])
    if len(frame) != length + 6:
        raise ValueError('MGMT event length mismatch')
    if controller != index or event not in (1, 2):
        return None
    if length < 3:
        raise ValueError('Missing MGMT command header')
    opcode, status = struct.unpack('<HB', frame[6:9])
    if opcode != 0x000d:
        return None
    if status or event != 1:
        raise RuntimeError(f'MGMT Set LE failed: event={event}, status={status:#x}')
    if length != 7:
        raise ValueError('Set LE must return exactly four settings bytes')
    settings = int.from_bytes(frame[9:], 'little')
    if settings & ((1 << 9) | 1) != ((1 << 9) | 1):
        raise RuntimeError('Set LE completion lacks POWERED or LE')
    return dict(opcode='0x000d', matching_command_complete=True,
                status=0, current_settings=hex(settings))


def set_le_once(index, abi, sockaddr_hci, factory=socket.socket):
    if type(index) is not int or not 0 <= index < 0xffff:
        raise ValueError('Expected a specific controller index')
    with factory(31, socket.SOCK_RAW, 1) as sock:
        abi.bind(sock, sockaddr_hci(channel=3))
        sock.settimeout(4)
        sock.sendall(struct.pack('<HHHB', 0x000d, index, 1, 1))
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            sock.settimeout(max(.001, deadline - time.monotonic()))
            result = parse_set_le(sock.recv(4096), index)
            if result is not None:
                return result
    raise TimeoutError('No matching Set LE completion')
