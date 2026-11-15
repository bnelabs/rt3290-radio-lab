# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hci_features import decode
from passive_ble import PARAMETERS, Totals, command, parse_reports, validate_ready


def report(event=0, data=b'\x02\x01\x06', address=b'\x01\x02\x03\x04\x05\x06', rssi=-65):
    return bytes([event, 1]) + address + bytes([len(data)]) + data + struct.pack('b', rssi)


def frame(*reports):
    payload = b'\x02' + bytes([len(reports)]) + b''.join(reports)
    return b'\x04\x3e' + bytes([len(payload)]) + payload


class PassiveTests(unittest.TestCase):
    def test_fixed_parameters_are_passive_and_bounded(self):
        self.assertEqual(struct.unpack('<BHHBB', PARAMETERS), (0, 160, 48, 0, 0))

    def test_multiple_reports_empty_data_and_unknown_rssi(self):
        rows = parse_reports(frame(report(), report(data=b'', rssi=127)))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['rssi'], -65)
        self.assertEqual(rows[1]['data'], b'')

    def test_bad_lengths_counts_and_trailing_data_rejected(self):
        good = frame(report())
        for bad in [good[:-1], good + b'\x00', b'\x04\x3e\x02\x02\x00', good[:4] + b'\x02' + good[5:]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_reports(bad)

    def test_aggregate_omits_identifiers_and_payloads(self):
        totals = Totals()
        totals.phase = 'receive_window'
        totals.add(frame(report(data=b'PRIVATE_NAME')))
        totals.phase = 'disable_wait'
        totals.add(frame(report(data=b'PRIVATE_NAME')))
        value = totals.result()
        self.assertEqual(value['advertising_reports'], 2)
        self.assertEqual(value['distinct_reported_addresses'], 1)
        self.assertEqual(value['receive_window_advertising_reports'], 1)
        self.assertEqual(value['report_counts_by_phase'], {'receive_window': 1, 'disable_wait': 1})
        self.assertEqual(value['rssi_dbm_range'], [-65, -65])
        self.assertNotIn('PRIVATE_NAME', json.dumps(value))
        self.assertNotIn('010203040506', json.dumps(value))
        self.assertFalse(value['controlled_transmitter'])

    def test_unknown_rssi_excluded_and_malformed_counted(self):
        totals = Totals()
        totals.add(frame(report(rssi=127)))
        totals.add(frame(report())[:-1])
        self.assertIsNone(totals.result()['rssi_dbm_range'])
        self.assertEqual(totals.malformed, 1)

    def test_active_scan_or_unrelated_command_rejected_before_send(self):
        class ForbiddenSocket:
            def sendall(self, _):
                raise AssertionError('Unexpected transmission')
        for opcode, parameters in [(0x200b, b'\x01' + PARAMETERS[1:]), (0x200a, b'\x01'), (0x200d, b''), (0x200c, b'\x01\x00')]:
            with self.assertRaises(ValueError):
                command(ForbiddenSocket(), opcode, parameters, Totals(), [])

    def test_passive_parameters_and_completion_match(self):
        class ReplySocket:
            def __init__(self): self.sent = []
            def sendall(self, data): self.sent.append(data)
            def settimeout(self, _): pass
            def recv(self, _): return bytes.fromhex('04 0e 04 01 0b 20 00')
        sock, responses = ReplySocket(), []
        command(sock, 0x200b, PARAMETERS, Totals(), responses)
        self.assertEqual(sock.sent, [b'\x01\x0b\x20\x07' + PARAMETERS])
        self.assertEqual(len(responses), 1)

    def test_matching_completion_with_extra_return_bytes_is_rejected(self):
        class ExtraReply:
            def sendall(self, _): pass
            def settimeout(self, _): pass
            def recv(self, _): return bytes.fromhex('04 0e 05 01 0b 20 00 ff')
        with self.assertRaises(ValueError):
            command(ExtraReply(), 0x200b, PARAMETERS, Totals(), [])

    def test_saved_import_queries_establish_LE_HCI_only(self):
        path = Path(__file__).resolve().parents[1] / 'evidence/import-query-001/queries.json'
        result = decode(json.loads(path.read_text())['events'])
        self.assertTrue(result['le_hci_evidence_consistent'])
        self.assertEqual(result['responses']['read_local_version']['values']['hci_version'], 6)
        self.assertIsNone(result['le_advertisement_reception'])

    def test_scan_requires_observed_fresh_idle_state(self):
        path = Path(__file__).resolve().parents[1] / 'evidence/import-query-001/queries.json'
        decoded = json.loads(path.read_text())['decoded']
        good = dict(state_import_verified=True, post_initialization_scan_state=dict(field_0x2eb90=0, field_0x2eb94=0, field_0x2ebe0=0))
        validate_ready(decoded, good)
        for state in [{}, dict(good, state_import_verified=False), dict(good, post_initialization_scan_state=dict(field_0x2eb90=2, field_0x2eb94=0))]:
            with self.assertRaises(ValueError):
                validate_ready(decoded, state)


if __name__ == '__main__':
    unittest.main()
