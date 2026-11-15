# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import contextlib
import io
import socket
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

TRACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRACK))
from hci_features import decode, parse_complete
from preflight import sysfs_inventory
from query_controller import query, main as query_main


def complete(opcode, params):
    payload = b'\x01' + struct.pack('<H', opcode) + params
    return (b'\x04\x0e' + bytes([len(payload)]) + payload).hex(' ')


def successful_events():
    commands = bytearray(64)
    for bit in (115, 117, 202, 210, 211):
        commands[bit // 8] |= 1 << (bit % 8)
    return [complete(0x1001, bytes.fromhex('00 06 34 12 06 5b 00 78 56')),
            complete(0x1002, b'\x00' + commands),
            complete(0x1003, bytes.fromhex('00 00 00 00 00 40 00 00 00')),
            complete(0x2003, bytes.fromhex('00 01 00 00 00 00 00 00 00'))]


class DecodeTests(unittest.TestCase):
    def test_success_is_hci_only(self):
        result = decode(successful_events())
        self.assertTrue(result['le_hci_evidence_consistent'])
        self.assertTrue(result['advertised_commands']['le_set_scan_enable'])
        version = result['responses']['read_local_version']['values']
        self.assertEqual(version['hci_revision'], 0x1234)
        self.assertEqual(version['manufacturer'], 0x005b)
        self.assertEqual(version['lmp_subversion'], 0x5678)
        self.assertIsNone(result['le_advertisement_reception'])

    def test_missing_is_unknown(self):
        result = decode([])
        self.assertIsNone(result['lmp_le_controller_bit'])
        self.assertIsNone(result['le_hci_evidence_consistent'])

    def test_read_commands_has_no_support_bitmap_bit(self):
        for reserved_set in (False, True):
            with self.subTest(reserved_set=reserved_set):
                events = successful_events()
                mask = bytearray.fromhex(decode(events)['responses']['read_local_commands']['values'])
                if reserved_set:
                    mask[14] |= 0x10
                events[1] = complete(0x1002, b'\x00' + mask)
                result = decode(events)
                self.assertIsNone(result['advertised_commands']['read_local_commands'])
                self.assertTrue(result['successful_query_responses']['read_local_commands'])

    def test_recorded_local_queries_preserve_classic_profile_and_unknown_radio(self):
        import json
        recorded = json.loads((TRACK / 'evidence/local-query-001/queries.json').read_text())
        result = decode(recorded['events'])
        self.assertEqual(result['responses']['read_local_version']['values']['hci_version'], 4)
        self.assertFalse(result['lmp_le_controller_bit'])
        self.assertIsNone(result['advertised_commands']['read_local_commands'])
        self.assertTrue(result['successful_query_responses']['read_local_commands'])
        self.assertIsNone(result['le_advertisement_reception'])
        self.assertEqual(recorded['query_errors'][0]['opcode'], '0x2003')
        self.assertIn('0x0c', recorded['query_errors'][0]['error'])

    def test_unknown_command_is_not_support(self):
        events = successful_events()[:-1] + [complete(0x2003, b'\x01')]
        result = decode(events)
        self.assertIsNone(result['le_features'])
        self.assertFalse(result['le_hci_evidence_consistent'])

    def test_zero_le_features_is_legal(self):
        events = successful_events()[:-1] + [complete(0x2003, b'\x00' * 9)]
        self.assertTrue(decode(events)['le_hci_evidence_consistent'])

    def test_reject_bad_lengths_and_unexpected_opcodes(self):
        for frame in ('04 0e 01 01', complete(0x1002, b'\x00' * 64),
                      complete(0x1234, b'\x00'), '04 0e 04 01 03 20 00 ff'):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                parse_complete(frame)

    def test_reject_conflicting_sessions(self):
        with self.assertRaises(ValueError):
            decode([complete(0x2003, b'\x01'), complete(0x2003, b'\x00' * 9)])

    def test_lmp_mismatch(self):
        events = successful_events()
        events[2] = complete(0x1003, b'\x00' * 9)
        self.assertFalse(decode(events)['le_hci_evidence_consistent'])


class PreflightTests(unittest.TestCase):
    def test_absent_transport_without_device_access(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            p = root / 'bus/pci/devices/0000:02:00.1'
            p.mkdir(parents=True)
            (p / 'vendor').write_text('0x1814\n')
            (p / 'device').write_text('0x3298\n')
            # Opening any HCI socket would fail the test.
            with patch('socket.socket', side_effect=AssertionError('Unexpected socket')):
                result = sysfs_inventory(root)
            self.assertEqual(result['pci'][0]['driver'], None)
            self.assertEqual(result['hci_controllers'], [])
            self.assertFalse(result['modules']['rtbth'])


class FakeSocket:
    def __init__(self, frames):
        self.frames = iter(frames)
        self.sent = []
    def sendall(self, data):
        self.sent.append(data)
    def settimeout(self, seconds):
        pass
    def recv(self, size):
        return next(self.frames)


class QueryTests(unittest.TestCase):
    def test_skip_unrelated_event_and_opcode(self):
        expected = complete(0x1001, bytes.fromhex('00 06 34 12 06 5b 00 78 56'))
        sock = FakeSocket([b'\x04\xff\x00', bytes.fromhex(complete(0x2003, b'\x01')), bytes.fromhex(expected)])
        self.assertEqual(query(sock, 0x1001), expected)
        self.assertEqual(sock.sent, [bytes.fromhex('01 01 10 00')])

    def test_plan_opens_no_socket(self):
        with patch('sys.argv', ['query_controller.py']), patch('socket.socket', side_effect=AssertionError('Unexpected socket')), contextlib.redirect_stdout(io.StringIO()) as output:
            query_main()
        self.assertIn('"hci_socket_opened": false', output.getvalue())

    def test_timeout_does_not_retry(self):
        sock = FakeSocket([])
        sock.recv = lambda size: (_ for _ in ()).throw(socket.timeout())
        with self.assertRaises(socket.timeout):
            query(sock, 0x1001)
        self.assertEqual(len(sock.sent), 1)

    def test_stop_on_command_status_failure(self):
        sock = FakeSocket([bytes.fromhex('04 0f 04 01 01 03 20')])
        with self.assertRaises(RuntimeError):
            query(sock, 0x2003)


if __name__ == '__main__':
    unittest.main()
