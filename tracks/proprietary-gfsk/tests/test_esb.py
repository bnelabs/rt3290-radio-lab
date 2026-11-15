# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import random
import sys
import unittest

TRACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRACK))
from esb import MAX_BITS, clean_bits, crc_bits, decode_at, encode, scan


def division_crc(bits, width):
    """Independent GF(2) long division, with initial-register contribution."""
    value = (int(bits or '0', 2) << width) ^ (((1 << width) - 1) << len(bits))
    divisor = {8: 0x107, 16: 0x11021}[width]
    while value.bit_length() > width:
        value ^= divisor << (value.bit_length() - width - 1)
    return value


class ESBTests(unittest.TestCase):
    def test_external_vectors(self):
        for vector in json.loads((TRACK / 'vectors.json').read_text())['vectors']:
            with self.subTest(vector=vector['id']):
                bits = clean_bits(vector['bits'])
                address = bytes.fromhex(vector['address_air_hex'])
                frame = decode_at(bits, 0, address, vector['crc_width'], bytes.fromhex(vector['payload_hex']))
                self.assertTrue(frame.expected_payload_match)
                self.assertEqual(frame.pid, vector['pid'])
                self.assertEqual(frame.no_ack, vector['no_ack'])
                self.assertEqual(frame.crc_hex, vector['crc_hex'])
                self.assertEqual(frame.bit_length, len(bits))
                self.assertEqual(encode(address, bytes.fromhex(vector['payload_hex']), frame.pid,
                                        frame.no_ack, frame.crc_width), bits)

    def test_independent_static_example_rejected(self):
        for vector in json.loads((TRACK / 'vectors.json').read_text())['excluded_vectors']:
            bits = clean_bits(vector['bits'])
            self.assertEqual(crc_bits(bits[8:-16], 16), int(vector['crc_hex'], 16))
            self.assertEqual(int(bits[32:38], 2), vector['pcf_length'])
            self.assertEqual(scan(bits, bytes.fromhex(vector['address_air_hex']), 16)[0], [])

    def test_crc_against_long_division(self):
        rng = random.Random(3290)
        for width in (8, 16):
            for length in (0, 1, 8, 9, 33, 49, 81, 305):
                for _ in range(10):
                    bits = ''.join(rng.choice('01') for _ in range(length))
                    self.assertEqual(crc_bits(bits, width), division_crc(bits, width))
        self.assertEqual(crc_bits(''.join(f'{b:08b}' for b in b'123456789'), 16), 0x29b1)
        self.assertEqual(crc_bits(''.join(f'{b:08b}' for b in b'123456789'), 8), 0xfb)

    def test_synthetic_matrix(self):
        # 3 address lengths x 2 MSBs x 2 CRCs x 4 lengths x 4 PIDs x 2 NO_ACKs = 384.
        for address in (b'\xc2\xa7\x39', b'\x42\xa7\x39', b'\xc2\xa7\x39\xd4',
                        b'\x42\xa7\x39\xd4', b'\xc2\xa7\x39\xd4\x6b', b'\x42\xa7\x39\xd4\x6b'):
            for width in (8, 16):
                for length in (0, 1, 4, 32):
                    payload = bytes((i * 71 + 3) % 256 for i in range(length))
                    for pid in range(4):
                        for no_ack in (False, True):
                            bits = encode(address, payload, pid, no_ack, width)
                            frames, capped = scan('0010110' + bits + '00', address, width, payload)
                            self.assertEqual(len(frames), 1)
                            self.assertFalse(capped)
                            self.assertEqual(frames[0].bit_offset, 7)
                            self.assertEqual(frames[0].bit_length, 8 + 8 * len(address) + 9 + 8 * length + width)
                            self.assertTrue(frames[0].expected_payload_match)
                            self.assertEqual(frames[0].pid, pid)
                            self.assertEqual(frames[0].no_ack, no_ack)

    def test_single_bit_errors_and_truncation(self):
        address = bytes.fromhex('c2a739d46b')
        for width in (8, 16):
            bits = encode(address, bytes(range(32)), 2, True, width)
            for i in range(len(bits)):
                broken = bits[:i] + str(1 - int(bits[i])) + bits[i + 1:]
                self.assertEqual(scan(broken, address, width)[0], [])
            for end in range(len(bits)):
                self.assertEqual(scan(bits[:end], address, width)[0], [])

    def test_framing_and_known_content_negatives(self):
        address, payload = bytes.fromhex('c2a739d46b'), bytes.fromhex('0011aa55')
        bits = encode(address, payload, 1, True)
        self.assertEqual(scan(bits, address[::-1])[0], [])
        self.assertEqual(scan(bits[::-1], address)[0], [])
        inverted = bits.translate(str.maketrans('01', '10'))
        self.assertEqual(scan(inverted, address)[0], [])
        # Preamble is not covered by CRC, but its expected polarity still matters.
        self.assertEqual(scan('01010101' + bits[8:], address)[0], [])
        self.assertEqual(scan(bits[:48] + f'{33:06b}' + bits[54:], address)[0], [])
        # Omitting the ninth PCF bit or padding PCF to two bytes must not pass.
        self.assertEqual(scan(bits[:56] + bits[57:], address)[0], [])
        self.assertEqual(scan(bits[:57] + '0000000' + bits[57:], address)[0], [])
        frames, _ = scan(bits, address, 16, b'wrong')
        self.assertEqual(len(frames), 1)
        self.assertFalse(frames[0].expected_payload_match)
        # Correctly re-CRC'd unrelated content is not a known-content success.
        other = encode(address, b'abcd', 1, True)
        self.assertFalse(scan(other, address, 16, payload)[0][0].expected_payload_match)

    def test_noise_frozen_and_limits(self):
        address = bytes.fromhex('c2a739d46b')
        rng = random.Random(24)
        noise = ''.join(rng.choice('01') for _ in range(100_000))
        for bits in (noise, '0' * 5000, '1' * 5000, '01' * 5000):
            self.assertEqual(scan(bits, address)[0], [])
        for bits in ('01x', '0' * (MAX_BITS + 1)):
            with self.assertRaises(ValueError):
                scan(bits, address)
        for width in (0, 12, 32):
            with self.assertRaises(ValueError):
                scan('', address, width)
        for address_bad in (b'', b'ab', b'abcdef'):
            with self.assertRaises(ValueError):
                encode(address_bad, b'x')
        with self.assertRaises(ValueError):
            encode(address, bytes(33))
        with self.assertRaises(ValueError):
            encode(address, b'', pid=4)
        with self.assertRaises(ValueError):
            scan('', address, max_hits=257)
        bits = encode(address, b'hello')
        frames, capped = scan(bits * 4, address, max_hits=3)
        self.assertEqual(len(frames), 3)
        self.assertTrue(capped)
        self.assertFalse(scan(bits * 3, address, max_hits=3)[1])


if __name__ == '__main__':
    unittest.main()
