import struct
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kernel_le import parse_set_le, set_le_once


def frame(event=1, index=0, opcode=13, status=0, data=struct.pack('<I', 513)):
    payload = struct.pack('<HB', opcode, status) + data
    return struct.pack('<HHH', event, index, len(payload)) + payload


class KernelLETests(unittest.TestCase):
    def test_exact_success_and_unrelated_events(self):
        self.assertTrue(parse_set_le(frame(), 0)['matching_command_complete'])
        for value in (frame(index=1), frame(opcode=4), frame(event=6)):
            self.assertIsNone(parse_set_le(value, 0))

    def test_failure_even_if_settings_already_contain_LE(self):
        for value in (frame(status=3), frame(event=2, data=b'')):
            with self.assertRaises(RuntimeError): parse_set_le(value, 0)

    def test_truncation_and_inexact_returned_settings(self):
        for value in (b'', frame()[:-1], frame(data=b'\x01'), frame(data=bytes(5))):
            with self.assertRaises(ValueError): parse_set_le(value, 0)

    def test_missing_power_or_LE_is_rejected(self):
        for settings in (0, 1, 512):
            with self.assertRaises(RuntimeError):
                parse_set_le(frame(data=struct.pack('<I', settings)), 0)

    def test_fixed_command_and_matching_completion(self):
        class Sock:
            def __init__(self): self.frames = iter([frame(index=9), frame()]); self.sent=[]
            def __enter__(self): return self
            def __exit__(self, *args): self.closed=True
            def settimeout(self, value): pass
            def sendall(self, value): self.sent.append(value)
            def recv(self, limit): return next(self.frames)
        class ABI:
            def bind(self, sock, value): self.bound=value
        sock, abi = Sock(), ABI()
        self.assertEqual(set_le_once(0, abi, lambda **kw: kw['channel'], lambda *args:sock)['status'], 0)
        self.assertEqual(sock.sent, [bytes.fromhex('0d000000010001')])
        self.assertEqual(abi.bound, 3)
        self.assertTrue(sock.closed)

    def test_specific_index_required_before_socket_open(self):
        def forbidden(*args): self.fail('Socket opened before validation')
        for index in (-1, 65535, True, '0'):
            with self.assertRaises(ValueError): set_le_once(index, None, None, forbidden)
