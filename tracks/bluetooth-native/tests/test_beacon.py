# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bthome_beacon import PARAMETERS, allowed, command, decode, encode, read_measurements


class BeaconTests(unittest.TestCase):
    def test_published_bthome_temperature_humidity_vector(self):
        # Independent BTHome v2 format example at https://bthome.io/format/
        payload = bytes.fromhex('0201060b094449592d73656e736f720a16d2fc4002c40903bf13')
        self.assertEqual(decode(payload), {'temperature_centi_c': 2500, 'humidity_centi_percent': 5055})

    def test_owned_telemetry_encoding(self):
        payload = encode(9, 97, -125)
        self.assertEqual(decode(payload), dict(packet_id=9, battery_percent=97, temperature_centi_c=-125))
        self.assertLessEqual(len(payload), 31)
        self.assertIn(bytes.fromhex('d2fc40000901610283ff'), payload)

    def test_unknown_temperature_is_omitted(self):
        self.assertEqual(decode(encode(0, 100)), dict(packet_id=0, battery_percent=100))

    def test_invalid_measurements_rejected(self):
        for args in [(-1, 50), (256, 50), (0, 101), (0, -1), (0, 50, 32768)]:
            with self.assertRaises(ValueError): encode(*args)

    def test_invalid_or_truncated_elements_rejected(self):
        for payload in [b'', b'\x00', b'\x04\x16\xd2', bytes.fromhex('0716d2fc4002c4')]:
            with self.assertRaises(ValueError): decode(payload)

    def test_parameters_are_nonconnectable_nonscannable(self):
        self.assertEqual(struct.unpack('<HHBBB6sBB', PARAMETERS), (800, 816, 3, 1, 0, bytes(6), 7, 0))
        active = bytearray(PARAMETERS); active[4] = 0
        self.assertFalse(allowed(0x2006, active))

    def test_static_random_address_constraints(self):
        self.assertTrue(allowed(0x2005, bytes.fromhex('0102030405c0')))
        for value in [bytes(6), bytes.fromhex('0000000000c0'), b'\xff' * 6, bytes.fromhex('010203040500')]:
            self.assertFalse(allowed(0x2005, value))

    def test_unrelated_commands_and_payloads_are_rejected(self):
        for opcode, data in [(0x200d, b''), (0x200c, b'\x01\x01'), (0x2008, b'\x01x' + bytes(30))]:
            self.assertFalse(allowed(opcode, data))
        payload = encode(0, 50, 2500)
        self.assertTrue(allowed(0x2008, bytes([len(payload)]) + payload.ljust(31, b'\x00')))

    def test_sensor_provenance_and_unreadable_optional_sensor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); battery = root / 'power/BAT0'; battery.mkdir(parents=True)
            (battery / 'type').write_text('Battery\n'); (battery / 'capacity').write_text('43\n')
            cpu = root / 'hwmon/hwmon1'; cpu.mkdir(parents=True)
            (cpu / 'name').write_text('k10temp\n'); (cpu / 'temp1_input').write_text('66250\n')
            data = read_measurements(root / 'power', root / 'hwmon')
            self.assertEqual(data['battery_percent'], 43)
            self.assertEqual(data['temperature_centi_c'], 6625)
            self.assertEqual(data['temperature_source'], str(cpu / 'temp1_input'))

    def test_status_only_completion_validation(self):
        class Reply:
            def __init__(self, frame): self.frame = frame; self.sent = []
            def sendall(self, data): self.sent.append(data)
            def settimeout(self, _): pass
            def recv(self, _): return self.frame
        sock = Reply(bytes.fromhex('04 0e 04 01 0a 20 00'))
        responses = []
        command(sock, 0x200a, b'\x01', responses)
        self.assertEqual(sock.sent, [bytes.fromhex('01 0a 20 01 01')])
        for bad in [bytes.fromhex('04 0e 05 01 0a 20 00 ff'), bytes.fromhex('04 0e 04 01 0a 20 0c')]:
            with self.assertRaises((ValueError, RuntimeError)):
                command(Reply(bad), 0x200a, b'\x01', [])


if __name__ == '__main__': unittest.main()
