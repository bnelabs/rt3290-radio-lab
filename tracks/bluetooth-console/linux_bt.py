# SPDX-License-Identifier: GPL-2.0-only
"""Pinned Linux Bluetooth ABI and bounded protocol framing. No import-time I/O."""
import ctypes
import errno
import re
import socket
import struct
import time
from att import NAME, SERVICE_UUID, uuid_wire

AF_BT, BTPROTO_L2CAP, BTPROTO_HCI = 31, 0, 1
SOL_BT, BT_SECURITY, BT_RCVMTU = 274, 4, 13
ADV_PARAMETERS = struct.pack('<HHBBB6sBB', 160, 240, 0, 0, 0, bytes(6), 7, 0)
ADV_DATA = b'\x02\x01\x02\x11\x07' + uuid_wire(SERVICE_UUID) + bytes([len(NAME) + 1, 0x09]) + NAME
ADV_PAYLOAD = bytes([len(ADV_DATA)]) + ADV_DATA.ljust(31, b'\0')
EMPTY_SCAN_RESPONSE = bytes(32)


def address_bytes(address):
    if not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', address):
        raise ValueError('Expected a public Bluetooth address')
    value = bytes.fromhex(address.replace(':', ''))[::-1]
    if value in (bytes(6), b'\xff' * 6):
        raise ValueError('Invalid local public address')
    return value


def sockaddr_l2(address):
    # Linux sa_family_t, LE PSM, bdaddr_t, LE CID, address type, alignment pad.
    return struct.pack('<HH6sHBx', AF_BT, 0, address_bytes(address), 4, 1)


def sockaddr_hci(index=0xffff, channel=0):
    if not 0 <= index <= 0xffff or channel not in (0, 3):
        raise ValueError('Unsupported HCI socket binding')
    return struct.pack('<HHH', AF_BT, index, channel)


class NativeABI:
    def __init__(self):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.libc.bind.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint]
        self.libc.bind.restype = ctypes.c_int
        self.libc.accept4.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        self.libc.accept4.restype = ctypes.c_int
        self.libc.getpeername.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        self.libc.getpeername.restype = ctypes.c_int

    def bind(self, sock, raw):
        value = ctypes.create_string_buffer(raw)
        if self.libc.bind(sock.fileno(), value, len(raw)):
            error = ctypes.get_errno()
            raise OSError(error, errno.errorcode.get(error, 'bind failed'))

    def accept(self, listener):
        fd = self.libc.accept4(listener.fileno(), None, None, socket.SOCK_CLOEXEC)
        if fd < 0:
            error = ctypes.get_errno()
            raise OSError(error, errno.errorcode.get(error, 'accept failed'))
        return socket.socket(AF_BT, socket.SOCK_SEQPACKET, BTPROTO_L2CAP, fileno=fd)

    def peer(self, sock):
        value, length = ctypes.create_string_buffer(14), ctypes.c_uint(14)
        if self.libc.getpeername(sock.fileno(), value, ctypes.byref(length)) or length.value != 14:
            raise OSError('Expected a complete Linux L2CAP peer address')
        family, psm, address, cid, kind = struct.unpack('<HH6sHBx', value.raw)
        if family != AF_BT or psm != 0 or cid != 4 or kind not in (1, 2):
            raise OSError('Accepted channel is not LE fixed ATT')
        return address, kind


def parse_mgmt_info(frame, index):
    if len(frame) < 6:
        raise ValueError('Truncated management event')
    event, controller, length = struct.unpack('<HHH', frame[:6])
    if len(frame) != 6 + length:
        raise ValueError('Management event length mismatch')
    if controller != index or event not in (1, 2):
        return None
    if length < 3:
        raise ValueError('Missing management completion header')
    # MGMT Command Complete and Command Status both use opcode, then status.
    # HCI Command Status has a different layout and is parsed separately.
    opcode, status = struct.unpack('<HB', frame[6:9])
    if opcode != 4:
        return None
    if status or event != 1:
        raise RuntimeError(f'Management Read Info failed: {status:#x}')
    data = frame[9:]
    if len(data) != 280:
        raise ValueError('Unexpected Read Controller Info structure length')
    return dict(address=data[:6], supported_settings=int.from_bytes(data[9:13], 'little'),
                current_settings=int.from_bytes(data[13:17], 'little'))


def read_mgmt_info(index, abi, factory=socket.socket, journal=None):
    with factory(AF_BT, socket.SOCK_RAW, BTPROTO_HCI) as sock:
        abi.bind(sock, sockaddr_hci(channel=3))
        sock.settimeout(3)
        packet = struct.pack('<HHH', 4, index, 0)
        if journal is not None:
            journal.add('mgmt_tx', packet)
        sock.sendall(packet)  # Read Info only; no Set LE.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            sock.settimeout(max(.001, deadline - time.monotonic()))
            frame = sock.recv(4096)
            if journal is not None:
                journal.add('mgmt_rx', frame)
            value = parse_mgmt_info(frame, index)
            if value is not None:
                return value
    raise TimeoutError('No matching management Read Info completion')


def require_mgmt_ready(info, address):
    if info['address'] != address_bytes(address):
        raise ValueError('Management public address differs from the selected adapter')
    if not info['supported_settings'] & (1 << 9):
        raise ValueError('Kernel does not report LE support')
    if info['current_settings'] & ((1 << 9) | 1) != ((1 << 9) | 1):
        raise ValueError('Kernel requires POWERED and LE settings; coordinator must review MGMT Set LE')
    if info['current_settings'] & (1 << 10):
        raise ValueError('Kernel-managed advertising is active; exclusive raw advertising is required')


class HCICommandError(RuntimeError):
    def __init__(self, opcode, status, event):
        self.opcode, self.status, self.event = opcode, status, event
        super().__init__(f'HCI {opcode:#x} {event} status {status:#x}')


class HCI:
    def __init__(self, sock, journal, deadline=None):
        self.sock, self.journal = sock, journal
        self.connections, self.disconnected = {}, set()
        self.responses = []
        self.owned_handle = None
        self.disconnect_status_race_confirmed = False
        self.deadline = deadline

    def receive(self, timeout):
        self.sock.settimeout(max(.001, timeout))
        frame = self.sock.recv(260)
        self.journal.add('hci_rx', frame)
        if len(frame) < 3 or frame[0] != 4 or len(frame) != frame[2] + 3:
            raise ValueError('Malformed H4 event')
        if frame[1] == 0x3e and len(frame) >= 4 and frame[3] == 1:
            if len(frame) != 22:
                raise ValueError('Malformed legacy LE Connection Complete')
            if frame[4] == 0:
                handle = int.from_bytes(frame[5:7], 'little')
                if handle > 0x0eff or frame[7] != 1:
                    raise ValueError('Expected one peripheral-role connection')
                self.connections[handle] = (frame[9:15], frame[8])
        if frame[1] == 5:
            if len(frame) != 7:
                raise ValueError('Malformed Disconnection Complete')
            if frame[3] == 0:
                self.disconnected.add(int.from_bytes(frame[4:6], 'little'))
        return frame

    def command(self, opcode, params):
        allowed = ((opcode == 0x2006 and params == ADV_PARAMETERS) or
                   (opcode == 0x2008 and params == ADV_PAYLOAD) or
                   (opcode == 0x2009 and params == EMPTY_SCAN_RESPONSE) or
                   (opcode == 0x200a and params in (b'\0', b'\1')) or
                   (opcode == 0x0406 and self.owned_handle is not None and
                    params == struct.pack('<HB', self.owned_handle, 0x13)))
        if not allowed:
            raise ValueError('HCI command outside the fixed console procedure')
        deadline = min(time.monotonic() + 3, self.deadline) if self.deadline is not None else time.monotonic() + 3
        if deadline <= time.monotonic():
            raise TimeoutError('Session command deadline reached')
        packet = b'\1' + struct.pack('<HB', opcode, len(params)) + params
        self.journal.add('hci_tx', packet)
        self.sock.settimeout(max(.001, deadline - time.monotonic()))
        self.sock.sendall(packet)
        while time.monotonic() < deadline:
            frame = self.receive(deadline - time.monotonic())
            if frame[1] == 0x0e and len(frame) >= 6 and int.from_bytes(frame[4:6], 'little') == opcode:
                if len(frame) != 7:
                    raise ValueError('Expected exact status-only command completion')
                self.responses.append(dict(opcode=hex(opcode), status=frame[6], event='command_complete'))
                if frame[6]:
                    raise HCICommandError(opcode, frame[6], 'command_complete')
                return
            if frame[1] == 0x0f and len(frame) == 7 and int.from_bytes(frame[5:7], 'little') == opcode:
                self.responses.append(dict(opcode=hex(opcode), status=frame[3], event='command_status'))
                if frame[3]:
                    raise HCICommandError(opcode, frame[3], 'command_status')
                if opcode == 0x0406:
                    return
        raise TimeoutError(f'No matching command completion: {opcode:#x}')

    def own_connection(self, address, kind):
        deadline = min(time.monotonic() + 3, self.deadline) if self.deadline is not None else time.monotonic() + 3
        while True:
            matches = [h for h, a in self.connections.items() if a == (address, kind - 1) and h not in self.disconnected]
            if len(matches) == 1:
                self.owned_handle = matches[0]
                return self.owned_handle
            if time.monotonic() >= deadline:
                raise TimeoutError('No matching peripheral LE connection event for accepted peer')
            self.receive(deadline - time.monotonic())

    def disconnect_owned(self):
        if self.owned_handle is None or self.owned_handle in self.disconnected:
            return
        raced_status = False
        try:
            self.command(0x0406, struct.pack('<HB', self.owned_handle, 0x13))
        except HCICommandError as error:
            if error.opcode != 0x0406 or error.status != 0x02:
                raise
            # The peer may close after the caller's event drain. Status 0x02
            # alone is insufficient: require the successful owned-handle event.
            raced_status = True
        deadline = min(time.monotonic() + 3, self.deadline) if self.deadline is not None else time.monotonic() + 3
        while self.owned_handle not in self.disconnected:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Owned LE connection did not disconnect')
            self.receive(remaining)
        self.disconnect_status_race_confirmed = raced_status
