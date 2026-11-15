# SPDX-License-Identifier: GPL-2.0-only
"""Protocol vectors and controlled synthetic failures; no hardware access."""
import cmath
import json
import math
from pathlib import Path
import random
import unittest

import phy802154 as phy

FIXTURES = json.loads(Path(__file__).with_name('vectors.json').read_text())
KNOWN_MAC = bytes.fromhex('418801cdabffff40e85a')
KNOWN = phy.make_ppdu(KNOWN_MAC)


class ProtocolVectors(unittest.TestCase):
    def test_all_standard_chip_words_against_ti_table(self):
        self.assertEqual(list(phy.CHIP_STRINGS), FIXTURES['chip_strings_c0_first'])
        self.assertEqual(len(set(phy.CHIP_WORDS)), 16)
        distances = [(a ^ b).bit_count() for i, a in enumerate(phy.CHIP_WORDS)
                     for b in phy.CHIP_WORDS[i + 1:]]
        self.assertEqual(min(distances), 12)

    def test_nibble_and_c0_order_fixed_sfd_vector(self):
        self.assertEqual(phy.bytes_to_chips(b'\xa7'),
            '10011100001101010010001011101101'  # symbol 7, C0 first
            '01111011100011001001011000000111')  # symbol A, C0 first

    def test_external_packet_fcs_and_end_to_end_chips(self):
        for frame in FIXTURES['frames']:
            with self.subTest(frame=frame['id']):
                psdu = bytes.fromhex(frame['psdu_hex'])
                self.assertEqual(phy.fcs(psdu[:-2]).hex(), frame['fcs_air_hex'])
                ppdu = phy.SHR + bytes([len(psdu)]) + psdu
                self.assertTrue(phy.validate_ppdu(ppdu, psdu)['fcs_valid'])
                found = phy.find_chip_frames(phy.bytes_to_chips(ppdu), expected_psdu=psdu)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]['psdu_hex'], psdu.hex())

    def test_crc_empty_and_independent_check_string(self):
        self.assertEqual(phy.fcs(b''), b'\x00\x00')
        # CRC-16/KERMIT catalogue check; not a MAC packet or RF observation.
        self.assertEqual(phy.fcs(b'123456789'), b'\x89\x21')

    def test_header_outside_fcs(self):
        self.assertNotEqual(phy.fcs(KNOWN[:-2]), KNOWN[-2:])
        self.assertEqual(phy.fcs(KNOWN[6:-2]), KNOWN[-2:])

    def test_minimum_and_maximum_supported_lengths(self):
        for length in (1, 3, 125):
            mac = bytes(range(length))
            packet = phy.make_ppdu(mac)
            self.assertEqual(packet[5], length + 2)
            self.assertTrue(phy.validate_ppdu(packet)['fcs_valid'])
        for length in (0, 126):
            with self.assertRaises(ValueError):
                phy.make_ppdu(b'a' * length)


class CorruptionAndFraming(unittest.TestCase):
    def test_fcs_corruption_with_perfect_chip_words(self):
        broken = KNOWN[:-1] + bytes([KNOWN[-1] ^ 1])
        self.assertEqual(phy.find_chip_frames(phy.bytes_to_chips(broken)), [])
        with self.assertRaisesRegex(ValueError, 'FCS'):
            phy.validate_ppdu(broken)

    def test_wrong_sfd_preamble_reserved_length_and_truncation(self):
        broken_cases = [b'\x01' + KNOWN[1:], KNOWN[:4] + b'\x7a' + KNOWN[5:],
                        KNOWN[:5] + bytes([KNOWN[5] | 0x80]) + KNOWN[6:],
                        KNOWN[:-1], KNOWN + b'\x00',
                        KNOWN[:5] + bytes([KNOWN[5] - 1]) + KNOWN[6:]]
        for broken in broken_cases:
            with self.subTest(hex=broken.hex()), self.assertRaises(ValueError):
                phy.validate_ppdu(broken)
        for broken in broken_cases[:4] + broken_cases[5:]:
            self.assertEqual(phy.find_chip_frames(phy.bytes_to_chips(broken)), [])
        # The scanner permits data after a complete frame, unlike exact PPDU validation.
        self.assertEqual(len(phy.find_chip_frames(phy.bytes_to_chips(KNOWN + b'\x00'))), 1)

    def test_chip_and_nibble_reversal_are_rejected(self):
        chips = phy.bytes_to_chips(KNOWN)
        reversed_words = ''.join(chips[n:n + 32][::-1] for n in range(0, len(chips), 32))
        swapped_nibbles = ''.join(chips[n + 32:n + 64] + chips[n:n + 32]
                                  for n in range(0, len(chips), 64))
        self.assertEqual(phy.find_chip_frames(reversed_words), [])
        self.assertEqual(phy.find_chip_frames(swapped_nibbles), [])

    def test_chip_alignment_multiple_frames_and_known_content(self):
        chips = '10101010101' + phy.bytes_to_chips(KNOWN) + '11001' + phy.bytes_to_chips(KNOWN)
        found = phy.find_chip_frames(chips, expected_psdu=KNOWN[6:])
        self.assertEqual([x['start_chip'] for x in found], [11, 11 + len(KNOWN) * 64 + 5])
        self.assertEqual(phy.find_chip_frames(chips, expected_psdu=b'wrong'), [])

    def test_five_chip_correction_and_six_chip_ambiguity(self):
        # Nearest-word radius 5 is guaranteed unique by d_min=12, not by CRC.
        chips = list(phy.bytes_to_chips(KNOWN))
        for n in range(6 * 64, len(chips), 32):
            for bit in range(5):
                chips[n + bit] = '0' if chips[n + bit] == '1' else '1'
        self.assertEqual(phy.find_chip_frames(''.join(chips)), [])
        found = phy.find_chip_frames(''.join(chips), max_errors=5)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['corrected_chip_decisions'], 5 * (len(KNOWN) - 6) * 2)
        a, b = next((a, b) for i, a in enumerate(phy.CHIP_WORDS)
                    for b in phy.CHIP_WORDS[i + 1:] if (a ^ b).bit_count() == 12)
        diff = [bit for bit in range(32) if (a ^ b) & (1 << bit)]
        midpoint = a
        for bit in diff[:6]:
            midpoint ^= 1 << bit
        with self.assertRaises(ValueError):
            phy.decode_symbol(f'{midpoint:032b}', max_errors=5)
        with self.assertRaises(ValueError):
            phy.decode_symbol(phy.CHIP_STRINGS[0], max_errors=6)

    def test_repetition_and_random_chips_are_not_frames(self):
        rng = random.Random(154)
        controls = ['0' * 8192, phy.CHIP_STRINGS[0] * 256,
                    ''.join(str(rng.randrange(2)) for _ in range(16384))]
        for chips in controls:
            self.assertEqual(phy.find_chip_frames(chips, max_errors=4), [])

    def test_invalid_chip_domains(self):
        for chips in ('abc', '01 '):
            with self.assertRaises(ValueError):
                phy.find_chip_frames(chips)
        with self.assertRaises(ValueError):
            phy.chips_to_bytes('0')


class CoherentSyntheticWaveform(unittest.TestCase):
    def test_half_sine_and_q_delay_independent_initial_samples(self):
        actual = phy.oqpsk_half_sine(phy.CHIP_STRINGS[0], 2)
        # gr-oqpsk source: [0,sin(pi/4),1,sin(3*pi/4)] and Q delay=2.
        expected = [0j, math.sqrt(.5), 1 + 0j, complex(math.sqrt(.5), math.sqrt(.5)), 1j]
        for a, b in zip(actual, expected):
            self.assertAlmostEqual(abs(a - b), 0., places=12)
        self.assertEqual(len(actual), 66)  # 32 chips*2 samples, plus final Tc tail

    def test_all_chip_words_at_multiple_assumed_rates(self):
        chips = ''.join(phy.CHIP_STRINGS)
        for spc in (1, 2, 5, 10):
            signal = phy.oqpsk_half_sine(chips, spc)
            self.assertEqual(phy.coherent_chip_decisions(signal, len(chips), spc), chips)

    def test_known_timing_cfo_phase_noise_and_quantization(self):
        rng = random.Random(3290154)
        chips = phy.bytes_to_chips(KNOWN)
        spc, start, phase, cfo = 5, 19, .58, .007
        signal = [0j] * start + phy.oqpsk_half_sine(chips, spc)
        received = []
        for n, value in enumerate(signal):
            noise = .08 * complex(rng.gauss(0, 1), rng.gauss(0, 1))
            v = (value * cmath.exp(1j * (phase + 2 * math.pi * cfo * n)) + noise) * 60
            received.append(complex(round(v.real), round(v.imag)))
        recovered = phy.coherent_chip_decisions(received, len(chips), spc, start, phase, cfo)
        self.assertEqual(recovered, chips)
        self.assertEqual(len(phy.find_chip_frames(recovered, expected_psdu=KNOWN[6:])), 1)
        wrong_carrier = phy.coherent_chip_decisions(received, len(chips), spc, start)
        self.assertEqual(phy.find_chip_frames(wrong_carrier), [])

    def test_conjugated_q_not_silently_fixed(self):
        chips = phy.bytes_to_chips(KNOWN)
        signal = [v.conjugate() for v in phy.oqpsk_half_sine(chips)]
        recovered = phy.coherent_chip_decisions(signal, len(chips))
        self.assertNotEqual(recovered, chips)
        self.assertEqual(phy.find_chip_frames(recovered), [])

    def test_noise_constant_tone_and_truncation(self):
        chips = phy.bytes_to_chips(KNOWN)
        size = len(phy.oqpsk_half_sine(chips))
        rng = random.Random(154)
        for signal in ([1 + 1j] * size,
                       [cmath.exp(.17j * n) for n in range(size)],
                       [complex(rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(size)]):
            self.assertEqual(phy.find_chip_frames(phy.coherent_chip_decisions(signal, len(chips))), [])
        with self.assertRaises(ValueError):
            phy.coherent_chip_decisions([0j] * (size - 1), len(chips))
        with self.assertRaises(ValueError):
            phy.coherent_chip_decisions([complex(float('nan'), 0)] * size, len(chips))


class SnapshotDuration(unittest.TestCase):
    def test_conditionals_are_not_measurements(self):
        row = phy.snapshot_budget()
        self.assertAlmostEqual(row['conditional_duration_us'], 819.2)
        self.assertEqual(row['conditional_max_psdu_bytes_without_guard'], 19)
        self.assertIsNone(row['actual_sample_rate_hz'])
        row = phy.snapshot_budget(bytes_per_complex=4)
        self.assertAlmostEqual(row['conditional_duration_us'], 409.6)
        self.assertEqual(row['conditional_max_psdu_bytes_without_guard'], 6)
        self.assertFalse(row['known_12_byte_psdu_fits_without_guard'])
        row = phy.snapshot_budget(bytes_per_complex=4, assumed_rate_hz=40_000_000)
        self.assertFalse(row['minimum_ack_ppdu_fits'])
        self.assertEqual(row['conditional_max_psdu_bytes_without_guard'], 0)


if __name__ == '__main__':
    unittest.main()
