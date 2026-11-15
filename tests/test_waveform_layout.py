# SPDX-License-Identifier: GPL-2.0-only
import unittest

import numpy as np

from waveform_layout import (layouts, long_training_symbol, repetition_trace,
                             training_search, word_statistics)


def injected_training(length=64, conjugated=False):
    rng = np.random.default_rng(3290 + length)
    symbol = long_training_symbol(length)
    if conjugated:
        symbol = np.conj(symbol)
    # Include the half-symbol guard interval and both long symbols.
    signal = np.concatenate((np.zeros(200), symbol[length // 2:], symbol, symbol, np.zeros(200)))
    signal *= np.exp(1j * (.7 + .012 * np.arange(len(signal))))
    return signal + .04 * (rng.normal(size=len(signal)) + 1j * rng.normal(size=len(signal)))


class WaveformLayoutTests(unittest.TestCase):
    def test_known_training_with_noise_phase_offset_and_spectral_inversion(self):
        for length in (32, 64, 128):
            for conjugated in (False, True):
                with self.subTest(length=length, conjugated=conjugated):
                    found = training_search(injected_training(length, conjugated))['candidates']
                    self.assertTrue(any(c['symbol_length_hypothesis'] == length
                                        and c['minimum_template_score'] > .95
                                        and c['conjugated_template'] == conjugated for c in found))

    def test_standard_symbol_has_expected_occupied_subcarriers(self):
        spectrum = np.fft.fft(long_training_symbol())
        self.assertEqual(np.count_nonzero(abs(spectrum) > 1e-8), 52)
        np.testing.assert_allclose(spectrum[[0, 27, 32, 37]], 0, atol=1e-12)
        self.assertGreater(spectrum[1].real, 0)
        self.assertLess(spectrum[2].real, 0)
        self.assertGreater(spectrum[-26].real, 0)

    def test_frozen_tone_noise_and_arbitrary_repetition_are_not_training(self):
        rng = np.random.default_rng(64)
        repeated = rng.normal(size=64) + 1j * rng.normal(size=64)
        controls = [np.ones(2048) * (48 + 56j), np.zeros(2048),
                    np.exp(.17j * np.arange(2048)),
                    rng.normal(size=2048) + 1j * rng.normal(size=2048),
                    np.tile(repeated, 32)]
        for index, signal in enumerate(controls):
            with self.subTest(control=index):
                self.assertEqual(training_search(signal)['candidates'], [])
        scores, _ = repetition_trace(controls[0], 64, 64)
        self.assertEqual(float(scores.max()), 0)

    def test_incomplete_training_and_short_inputs(self):
        self.assertEqual(training_search(np.zeros(20))['candidates'], [])
        self.assertEqual(training_search(long_training_symbol())['candidates'], [])
        for raw in (b'', b'123'):
            with self.assertRaises(ValueError):
                layouts(raw)

    def test_quantized_training_survives_each_word_packing_hypothesis(self):
        signal = injected_training()
        if len(signal) % 2:
            signal = np.append(signal, 0)
        components = np.column_stack((signal.real, signal.imag))
        words = np.rint(components.reshape(-1, 4) * 24).astype(np.int8)
        for name in layouts(words.tobytes()):
            if not name.startswith('word_'):
                continue
            order = tuple(map(int, name[5:]))
            packed = np.empty_like(words)
            packed[:, order] = words
            restored = layouts(packed.tobytes())[name]
            self.assertTrue(training_search(restored)['candidates'], name)

    def test_frozen_corpus_controls_do_not_report_finite_coherence(self):
        stats = word_statistics(bytes([48, 56, 48, 56]) * 128)
        self.assertIsNone(stats['within_word_pair_coherence'])
        self.assertIsNone(stats['across_word_pair_coherence'])

    def test_precision_regions_preserve_word_boundaries_and_exclusive_stop(self):
        raw = b'\0' * 8 + bytes([1, 2, 3, 4]) * 3 + b'\0' * 8
        self.assertEqual(word_statistics(raw)['nonzero_low_bit_word_spans'],
                         [{'start_byte': 8, 'stop_byte_exclusive': 20}])


if __name__ == '__main__':
    unittest.main()
