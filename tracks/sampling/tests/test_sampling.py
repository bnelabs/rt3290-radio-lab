# SPDX-License-Identifier: GPL-2.0-only
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sampling_models import (address_scores, complex_correlation, encode_pair,
                             lag_scan, pair_lanes, resource_scenarios, shifted,
                             surrogate_scores, synthetic_models, word_orders,
                             words_from_bytes)
from fit_reference import fit_reference
from reference_waveform import CHIP_RATE, OFFSETS, REFERENCE_RATE, waveforms


class LayoutDiscriminatorTests(unittest.TestCase):
    def test_reject_partial_words(self):
        for raw in (b'', b'123'):
            with self.assertRaises(ValueError):
                words_from_bytes(raw)

    def test_signed_lane_definition(self):
        a, b = pair_lanes(words_from_bytes(bytes([255, 128, 127, 0])))
        self.assertEqual(a[0], -1 - 128j)
        self.assertEqual(b[0], 127)

    def test_lag_sign_and_nonwrapping_edges(self):
        rng = np.random.default_rng(11)
        a = rng.normal(size=8192) + 1j * rng.normal(size=8192)
        b = np.roll(a, 3)
        self.assertEqual(lag_scan(a, b)['best']['lag_words'], 3)
        aa, bb = shifted(a, b, 3)
        self.assertEqual(len(aa), len(a) - 3)
        np.testing.assert_array_equal(aa, bb)
        with self.assertRaises(ValueError):
            shifted(a, b, len(a))

    def test_gain_phase_and_dc_invariance(self):
        rng = np.random.default_rng(3)
        a = rng.normal(size=512) + 1j * rng.normal(size=512)
        value = complex_correlation(a, 2j * a + 100 - 45j)
        self.assertAlmostEqual(abs(value), 1)
        self.assertAlmostEqual(np.angle(value), np.pi / 2)
        self.assertIsNone(complex_correlation(np.ones(100), np.ones(100)))

    def test_every_address_order_is_bijective(self):
        orders = word_orders(8192)
        for name, order in orders.items():
            with self.subTest(order=name):
                np.testing.assert_array_equal(np.sort(order), np.arange(8192))
        np.testing.assert_array_equal(orders['strided_2'][orders['contiguous_2']], np.arange(8192))

    def test_controls_separate_order_from_within_word_dependence(self):
        words = words_from_bytes(synthetic_models()['same_word_shared_component'])
        control = surrogate_scores(words)
        within = abs(complex_correlation(*pair_lanes(words)))
        for entry in control['whole_word_shuffle']:
            self.assertAlmostEqual(entry['within'], within)
            self.assertLess(entry['boundary'], .05)
        for family in ('independent_lane_shuffle', 'lane_circular_shift'):
            self.assertTrue(all(entry['within'] < .05 for entry in control[family]))

    def test_gapped_and_shared_models_both_create_asymmetry(self):
        models = synthetic_models()
        for name in ('gapped_time_pairs_delta1_stride4', 'same_word_shared_component'):
            score = address_scores(words_from_bytes(models[name]))['memory']
            self.assertGreater(score['within_word'], .7)
            self.assertGreater(score['within_word'] - score['boundary_ab'], .5)
        uniform = address_scores(words_from_bytes(models['uniform_filtered_noise']))['memory']
        self.assertLess(abs(uniform['within_word'] - uniform['boundary_ab']), .03)

    def test_recovers_synthetic_memory_interleave(self):
        scores = address_scores(words_from_bytes(synthetic_models()['address_scrambled_uniform']))
        self.assertGreater(scores['contiguous_2']['balanced_edge_score'], .7)
        # Scrambling doubles the word stride; the Gaussian filter retains R(3).
        self.assertLess(scores['memory']['balanced_edge_score'], .15)
        self.assertGreater(scores['contiguous_2']['balanced_edge_score'] -
                           scores['memory']['balanced_edge_score'], .6)
        self.assertEqual(max(scores, key=lambda k: scores[k]['balanced_edge_score']), 'contiguous_2')

    def test_frozen_data_has_no_valid_score(self):
        words = words_from_bytes(synthetic_models()['frozen'])
        self.assertIsNone(lag_scan(*pair_lanes(words))['best'])
        self.assertTrue(all(v['balanced_edge_score'] is None for v in address_scores(words).values()))

    def test_resource_arithmetic_has_no_claimed_clock(self):
        case = next(r for r in resource_scenarios() if r['assumed_complex_rate_hz'] == 20_000_000)
        self.assertEqual(case['required_payload_bytes_per_second'], 40_000_000)
        self.assertAlmostEqual(case['buffer_duration_seconds'], .0008192)
        self.assertEqual(case['storage_bytes_per_minute'], 2_400_000_000)


def reference_inputs(ratio=.5, orientation=1, noise=0, word_rate=20e6):
    rng = np.random.default_rng(44)
    n = np.arange(8192)
    inputs = []
    for f in (137e3, 383e3, 911e3):
        # Constant LO offset and lane phase cancel in the differential fit.
        phase = orientation * 2 * np.pi * (f + 31e3) / word_rate
        a = 55 * np.exp(1j * (.7 + phase * n))
        b = 55 * np.exp(1j * (.7 + .4 + phase * (n + ratio)))
        a += noise * (rng.normal(size=len(n)) + 1j * rng.normal(size=len(n)))
        b += noise * (rng.normal(size=len(n)) + 1j * rng.normal(size=len(n)))
        inputs.append((f, encode_pair(a, b)))
    return inputs


class KnownReferenceTests(unittest.TestCase):
    def test_reference_files_have_timed_unique_marker_and_looping_tones(self):
        signals, chips = waveforms()
        self.assertEqual(len(signals['marker_bpsk']), 2047 * REFERENCE_RATE // CHIP_RATE)
        windows = {np.asarray(chips[i:i + 64], dtype=np.int8).tobytes()
                   for i in range(len(chips) - 63)}
        self.assertEqual(len(windows), len(chips) - 63)
        for f in OFFSETS:
            tone = signals[f'tone_{f}']
            self.assertAlmostEqual(abs(tone[-1] * np.exp(2j * np.pi * f / REFERENCE_RATE) - tone[0]), 0)
            self.assertAlmostEqual(float(np.max(abs(tone))), .4)

    def test_uniform_gapped_duplicate_and_spectral_inversion(self):
        for ratio in (.5, .125, 0, -.5):
            for sign in (-1, 1):
                with self.subTest(ratio=ratio, sign=sign):
                    result = fit_reference(reference_inputs(ratio, sign, noise=.3))
                    self.assertAlmostEqual(result['candidate_word_rate_hz'] / 20e6, 1, delta=.003)
                    self.assertAlmostEqual(result['candidate_within_word_delay_over_word_stride'], ratio, delta=.003)
                    self.assertEqual(result['spectral_orientation_sign_candidate'], sign)
                    self.assertIsNone(result['physical_sample_rate_hz'])
                    self.assertFalse(result['physical_layout_verified'])

    def test_rejects_frozen_and_noise(self):
        models = synthetic_models()
        for name in ('frozen', 'independent_white_pairs'):
            with self.assertRaises(ValueError):
                fit_reference([(f, models[name]) for f in (137e3, 383e3, 911e3)])

    def test_rejects_insufficient_distinct_offsets_and_ambiguous_bound(self):
        inputs = reference_inputs()
        for invalid in (inputs[:2], [inputs[0]] * 3):
            with self.assertRaises(ValueError):
                fit_reference(invalid)
        with self.assertRaises(ValueError):
            fit_reference(inputs, maximum_interval_s=10e-6)

    def test_rejects_inconsistent_lane_rates(self):
        n = np.arange(8192)
        inputs = [(f, encode_pair(55 * np.exp(2j * np.pi * f * n / 20e6),
                                 55 * np.exp(2j * np.pi * f * n / 21e6)))
                  for f in (137e3, 383e3, 911e3)]
        with self.assertRaises(ValueError):
            fit_reference(inputs)


if __name__ == '__main__':
    unittest.main()
