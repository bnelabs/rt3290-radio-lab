# SPDX-License-Identifier: GPL-2.0-only
import sys
import fcntl
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bt_reference import (Reference, advertised_commands, advertising, bits, crc, dtm, hci_plan, octets,
                          prbs9, validate_decisions, whiten)
from bt_calibrate import analyze, fit_pair, real_valid_correlation, synthetic_capture
from sampling_models import encode_pair, pair_lanes, words_from_bytes


class CoordinatorLockContractTests(unittest.TestCase):
    def test_fresh_open_conflicts_but_duplicated_description_reuses_lock(self):
        # Ordinary temporary file only; never open the actual hardware lock.
        cache = Path(__file__).resolve().parents[1] / '.cache'
        cache.mkdir(exist_ok=True)
        with tempfile.TemporaryFile(dir=cache) as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fresh = os.open('/proc/self/fd/' + str(lock.fileno()), os.O_RDWR)
            duplicate = os.dup(lock.fileno())
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fresh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(duplicate, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fresh)
                os.close(duplicate)


class ProtocolReferenceTests(unittest.TestCase):
    def test_saved_command_bitmap_is_capability_only_and_exactly_framed(self):
        mask = bytearray(64)
        mask[25], mask[26], mask[28] = 0xf7, 0xff, 0x7f
        reply = (bytes.fromhex('040e4401021000') + mask).hex()
        self.assertTrue(all(advertised_commands([reply]).values()))
        mask[28] &= ~0x20
        absent = (bytes.fromhex('040e4401021000') + mask).hex()
        self.assertFalse(advertised_commands([absent])['0x201e'])
        for events in ([], [reply[:-2]], [reply, absent]):
            with self.assertRaises(ValueError):
                advertised_commands(events)

    def test_independent_bluetooth_sig_complete_advertising_vector(self):
        # Core 6.1 Vol 6 Part C 4.2.1; expected values are not produced by this codec.
        reference = Reference('advertising', bytes.fromhex('4209a6a5a4a3a2c1010203'), 38)
        self.assertEqual(crc(reference.pdu).hex(), 'adb4eb')
        expected = ('01010101011010110111110110010001011100010010100100110011010001111010'
                    '00011011111110111110110000100111001001011000111001010011010111110111'
                    '1111001110100101')
        self.assertEqual(''.join(map(str, reference.wire_bits())), expected)

    def test_independent_whitening_prefixes_and_involution(self):
        expected = {37: '1011000101001011111010101000010110111100111001010110011000001101',
                    38: '0110101110100011001000100000010010011010011110111000011111110001',
                    39: '1111100011101100010100101111101010100001011011110011100101011001'}
        for channel, prefix in expected.items():
            sequence = whiten(np.zeros(64, dtype=np.uint8), channel)
            self.assertEqual(''.join(map(str, sequence)), prefix)
            np.testing.assert_array_equal(whiten(sequence, channel), np.zeros(64))

    def test_dtm_prbs_prefix_period_and_sync(self):
        sequence = prbs9(1022)
        self.assertEqual(''.join(map(str, sequence[:20])), '11111111100000111101')
        np.testing.assert_array_equal(sequence[:511], sequence[511:])
        reference = dtm()
        self.assertEqual(''.join(map(str, reference.wire_bits()[8:40])), '10010100100000100110111010001110')
        self.assertEqual(reference.manifest()['dtm_nominal_interval_us'], 625)
        # Core 5.4 Vol 6 F 4.1.4's independently published type-1 / length-37 header.
        self.assertEqual(''.join(map(str, bits(dtm(37, 1).pdu[:2]))), '1000000010100100')

    def test_framing_crc_and_known_payload_are_separate_gates(self):
        a, b = advertising('A'), advertising('B')
        result = validate_decisions(b.wire_bits(), a)
        self.assertTrue(result['framing_valid'])
        self.assertTrue(result['crc_valid'])
        self.assertFalse(result['known_pdu_match'])
        damaged = a.wire_bits().copy()
        damaged[-1] ^= 1
        result = validate_decisions(damaged, a)
        self.assertTrue(result['framing_valid'])
        self.assertFalse(result['crc_valid'])
        self.assertTrue(result['known_pdu_match'])
        self.assertFalse(validate_decisions(a.wire_bits()[:-8], a)['crc_valid'])

    def test_plan_contains_bounded_legacy_commands_without_transport(self):
        plan = hci_plan(dtm())
        self.assertEqual(plan['start_h4_hex'], '011e2003111000')
        self.assertEqual(plan['stop_h4_hex'], '011f2000')
        self.assertEqual(hci_plan(dtm(), 18)['rf_center_nominal_mhz'], 2438)
        plan = hci_plan(advertising())
        self.assertEqual([len(bytes.fromhex(p)) for p in plan['setup_h4_hex']], [10, 19, 36])
        self.assertEqual(plan['start_h4_hex'], '010a200101')
        for invalid in ((-1, 0), (38, 0), (16, 4)):
            with self.assertRaises(ValueError):
                dtm(*invalid)


class CalibrationTests(unittest.TestCase):
    def test_common_clock_error_cancels_out_of_word_symbol_ratio(self):
        n = np.arange(8192)
        for ppm in (-30, 0, 30):
            factor = 1 + ppm / 1e6
            normalized_symbol_times = n / (10e6 * factor) * (1e6 * factor)
            np.testing.assert_allclose(normalized_symbol_times, n / 10, atol=1e-12)

    def test_fft_correlation_matches_direct_centered_calculation(self):
        rng = np.random.default_rng(12)
        values, template = rng.normal(size=100), rng.normal(size=13)
        expected = [np.corrcoef(values[i:i + 13], template)[0, 1] for i in range(88)]
        np.testing.assert_allclose(real_valid_correlation(values, template), expected, atol=1e-12)

    def test_fractional_lane_spacing_cfo_conjugation_and_exact_crc(self):
        reference = dtm()
        for ratio, cfo, sign in ((.5, 1e6, 1), (.125, -1e6, -1), (0, 0, 1), (-.5, 1e6, -1)):
            with self.subTest(ratio=ratio):
                raw = synthetic_capture(reference, ratio=ratio, cfo_hz=cfo, sign=sign)
                result = fit_pair(*pair_lanes(words_from_bytes(raw)), reference, seeds=(10,))
                self.assertTrue(result['known_reference_crc_valid_on_both_lanes'])
                self.assertAlmostEqual(result['within_word_delay_over_stride_candidate'], ratio, delta=.02)

    def test_refined_nominal_clock_ratio_on_distinct_advertisement(self):
        reference = advertising()
        raw = synthetic_capture(reference, word_rate=10.012e6, ratio=.125, cfo_hz=-1e6)
        result = analyze(raw, reference, seeds=(5, 10, 20), orders=('memory',), pairings=('01_23',))
        self.assertEqual(result['qualified_hypothesis_count'], 1)
        candidate = result['hypotheses'][0]
        self.assertAlmostEqual(candidate['nominal_word_rate_from_assumed_1m_symbol_rate_hz'] / 10.012e6,
                               1, delta=.0003)
        self.assertFalse(result['absolute_clock_calibrated'])
        self.assertIsNone(result['physical_sample_rate_hz'])

    def test_recovers_inverse_address_order_and_pair_reversal(self):
        reference = dtm()
        raw = synthetic_capture(reference, order='strided_2', ratio=.125)
        result = analyze(raw, reference, seeds=(10,), orders=('memory', 'contiguous_2'),
                         pairings=('01_23', '23_01'), refine=False)
        good = [h for h in result['hypotheses'] if h['known_reference_crc_valid_on_both_lanes']]
        self.assertEqual({h['word_order'] for h in good}, {'contiguous_2'})
        self.assertEqual({h['pairing'] for h in good}, {'01_23', '23_01'})
        self.assertAlmostEqual(good[0]['within_word_delay_over_stride_candidate'],
                               -good[1]['within_word_delay_over_stride_candidate'], delta=.002)

    def test_decimated_valid_packet_does_not_uniquely_identify_rate_or_order(self):
        reference = dtm()
        raw = synthetic_capture(reference, ratio=.125)
        result = analyze(raw, reference, seeds=(5, 10), orders=('memory', 'strided_2'),
                         pairings=('01_23',), refine=False)
        self.assertEqual(result['qualified_hypothesis_count'], 2)
        self.assertTrue(result['multiple_compatible_rate_order_models'])
        self.assertEqual(result['nominal_word_rate_families_hz'], [5e6, 10e6])
        self.assertFalse(result['physical_iq_layout_verified'])

    def test_high_correlation_does_not_accept_damaged_crc_or_wrong_payload(self):
        reference = advertising('A')
        damaged = reference.wire_bits().copy()
        damaged[-1] ^= 1
        for raw in (synthetic_capture(reference, wire_bits_override=damaged),
                    synthetic_capture(advertising('B'))):
            result = fit_pair(*pair_lanes(words_from_bytes(raw)), reference, seeds=(10,), refine=False)
            self.assertGreater(result['first_lane']['score'], .8)
            self.assertFalse(result['known_reference_crc_valid_on_both_lanes'])

    def test_no_decode_from_tone_am_envelope_frozen_noise_or_shuffle(self):
        reference = dtm()
        n = np.arange(8192)
        carrier = np.exp(2j * np.pi * .1 * n)
        envelope = 20 + 40 * ((n % 6250) < 2080)
        rng = np.random.default_rng(18)
        cases = [encode_pair(65 * carrier, 65 * carrier),
                 encode_pair(envelope * carrier, envelope * carrier),
                 bytes([48, 56, 48, 56]) * 8192,
                 encode_pair(rng.normal(size=8192) * 20 + 1j * rng.normal(size=8192) * 20,
                             rng.normal(size=8192) * 20 + 1j * rng.normal(size=8192) * 20)]
        words = words_from_bytes(synthetic_capture(reference))
        cases.append(words[rng.permutation(len(words))].astype(np.int8).tobytes())
        cases.append(synthetic_capture(reference, order='reverse_words'))
        for raw in cases:
            result = analyze(raw, reference, seeds=(10,), orders=('memory',), pairings=('01_23',), refine=False)
            self.assertEqual(result['qualified_hypothesis_count'], 0)

    def test_search_bounds_and_partial_word_rejection(self):
        reference = dtm()
        raw = synthetic_capture(reference)
        for invalid in ((), (float('nan'),), (3,), tuple(range(4, 26))):
            with self.assertRaises(ValueError):
                analyze(raw, reference, seeds=invalid)
        with self.assertRaises(ValueError):
            analyze(raw + b'1', reference)


if __name__ == '__main__':
    unittest.main()
