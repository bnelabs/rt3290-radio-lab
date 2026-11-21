# SPDX-License-Identifier: GPL-2.0-only
"""Pure bounded ATT engine. No sockets, hardware, shell commands or file I/O."""
from dataclasses import dataclass
import struct
import uuid

NAME = b'RT3-Lab'
SERVICE_UUID = '7a329000-4b1e-4a7d-9c52-000000000001'
TEXT_UUID = '7a329000-4b1e-4a7d-9c52-000000000002'
MAX_MTU, MAX_TEXT, VALUE_HANDLE = 64, 48, 9


def u16(value):
    return struct.pack('<H', value)


def uuid_wire(value):
    return uuid.UUID(value).bytes[::-1]


@dataclass(frozen=True)
class Attribute:
    handle: int
    kind: bytes
    value: bytes
    end: int = 0
    writable: bool = False


class ATT:
    def __init__(self):
        self.mtu = 23
        self.value = b'ready'
        self.writes = []
        self.reads = []
        self.attributes = [
            Attribute(1, u16(0x2800), u16(0x1800), end=5),
            Attribute(2, u16(0x2803), b'\x02' + u16(3) + u16(0x2a00)),
            Attribute(3, u16(0x2a00), NAME),
            Attribute(4, u16(0x2803), b'\x02' + u16(5) + u16(0x2a01)),
            Attribute(5, u16(0x2a01), b'\x00\x00'),
            Attribute(6, u16(0x2800), u16(0x1801), end=6),
            Attribute(7, u16(0x2800), uuid_wire(SERVICE_UUID), end=10),
            Attribute(8, u16(0x2803), b'\x0a' + u16(VALUE_HANDLE) + uuid_wire(TEXT_UUID)),
            Attribute(VALUE_HANDLE, uuid_wire(TEXT_UUID), b'', writable=True),
            Attribute(10, u16(0x2901), b'Write ping; read pong'),
        ]

    def error(self, opcode, handle, code):
        return b'\x01' + bytes([opcode]) + u16(handle) + bytes([code])

    def current(self, attribute):
        return self.value if attribute.handle == VALUE_HANDLE else attribute.value

    def handle(self, pdu):
        if not pdu:
            return None
        opcode = pdu[0]
        # ATT commands and peer responses must never elicit an Error Response.
        if opcode & 0x40 or opcode in (0x01, 0x03, 0x05, 0x07, 0x09, 0x0b, 0x0d, 0x0f, 0x11, 0x13, 0x19, 0x1b, 0x1d, 0x1e):
            return None
        if len(pdu) > self.mtu:
            return self.error(opcode, 0, 0x04)
        if opcode == 0x02:
            if len(pdu) != 3:
                return self.error(opcode, 0, 0x04)
            client_mtu = int.from_bytes(pdu[1:], 'little')
            if client_mtu < 23:
                return self.error(opcode, 0, 0x04)
            self.mtu = min(client_mtu, MAX_MTU)
            return b'\x03' + u16(MAX_MTU)
        if opcode in (0x04, 0x06, 0x08, 0x10):
            minimum = {0x04:5, 0x06:9, 0x08:7, 0x10:7}[opcode]
            if len(pdu) < minimum or opcode == 0x04 and len(pdu) != 5 or opcode in (0x08, 0x10) and len(pdu) not in (7, 21):
                return self.error(opcode, 0, 0x04)
            start, end = struct.unpack('<HH', pdu[1:5])
            if not start or start > end:
                return self.error(opcode, start, 0x01)
            candidates = [a for a in self.attributes if start <= a.handle <= end]
            if opcode == 0x04:
                if not candidates:
                    return self.error(opcode, start, 0x0a)
                width = len(candidates[0].kind)
                rows = []
                for attr in candidates:
                    if len(attr.kind) != width or 2 + sum(map(len, rows)) + 2 + width > self.mtu:
                        break
                    rows.append(u16(attr.handle) + attr.kind)
                return b'\x05' + bytes([1 if width == 2 else 2]) + b''.join(rows)
            if opcode == 0x06:
                kind, value = pdu[5:7], pdu[7:]
                rows = [u16(a.handle) + u16(min(a.end or a.handle, end)) for a in candidates
                        if a.kind == kind and self.current(a) == value]
                if not rows:
                    return self.error(opcode, start, 0x0a)
                return b'\x07' + b''.join(rows[:(self.mtu - 1) // 4])
            kind = pdu[5:]
            if opcode == 0x10 and kind not in (u16(0x2800), u16(0x2801)):
                return self.error(opcode, start, 0x10)
            rows, width = [], None
            for attr in candidates:
                if attr.kind != kind:
                    continue
                value = self.current(attr)
                prefix = u16(attr.handle)
                if opcode == 0x10:
                    prefix += u16(attr.end or attr.handle)
                row = prefix + value[:self.mtu - 2 - len(prefix)]
                if width is None:
                    width = len(row)
                if len(row) != width or 2 + sum(map(len, rows)) + len(row) > self.mtu:
                    break
                rows.append(row)
            if not rows:
                return self.error(opcode, start, 0x0a)
            return bytes([0x11 if opcode == 0x10 else 0x09, width]) + b''.join(rows)
        if opcode in (0x0a, 0x0c, 0x12):
            if len(pdu) < 3 or opcode == 0x0a and len(pdu) != 3 or opcode == 0x0c and len(pdu) != 5:
                return self.error(opcode, 0, 0x04)
            handle = int.from_bytes(pdu[1:3], 'little')
            attr = next((a for a in self.attributes if a.handle == handle), None)
            if attr is None:
                return self.error(opcode, handle, 0x01)
            if opcode == 0x12:
                if not attr.writable:
                    return self.error(opcode, handle, 0x03)
                raw = pdu[3:]
                if not raw or len(raw) > MAX_TEXT:
                    return self.error(opcode, handle, 0x0d)
                try:
                    text = raw.decode('utf-8')
                except UnicodeDecodeError:
                    return self.error(opcode, handle, 0x13)
                if not text.isprintable():
                    return self.error(opcode, handle, 0x13)
                self.value = b'pong' if raw == b'ping' else b'ack:' + raw
                self.writes.append(dict(input=raw, value=self.value))
                return b'\x13'
            value = self.current(attr)
            offset = int.from_bytes(pdu[3:5], 'little') if opcode == 0x0c else 0
            if offset > len(value):
                return self.error(opcode, handle, 0x07)
            response = value[offset:offset + self.mtu - 1]
            self.reads.append(dict(handle=handle, offset=offset, value=response))
            return bytes([0x0d if opcode == 0x0c else 0x0b]) + response
        return self.error(opcode, int.from_bytes(pdu[1:3], 'little') if len(pdu) >= 3 else 0, 0x06)
