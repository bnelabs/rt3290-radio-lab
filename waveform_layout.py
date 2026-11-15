# SPDX-License-Identifier: GPL-2.0-only
"""Offline byte-layout hypotheses and conservative legacy OFDM training search.

Every stream is a hypothesis, including the signed-byte interpretation. A
training candidate is not a decoded packet or a measurement of sample rate.
"""
from itertools import permutations

import numpy as np

# Standard legacy L-LTF signs on subcarriers -26..26, including null DC.
# Cross-checked with gr-ieee802-11 lib/equalizer/base.cc; see LAYOUT_RESEARCH.md.
LTF_SIGNS = np.array([
    1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 1, 1, -1, -1,
    1, 1, -1, 1, -1, 1, 1, 1, 1, 0, 1, -1, -1, 1, 1, -1, 1,
    -1, 1, -1, -1, -1, -1, -1, 1, 1, -1, -1, 1, -1, 1, -1,
    1, 1, 1, 1,
], dtype=float)
SYMBOL_LENGTHS = (32, 64, 128, 256, 512)
REPEAT_THRESHOLD = .8
TEMPLATE_THRESHOLD = .65


def layouts(raw):
    """Twelve word permutations plus separate low/high halfword streams.

    Order the first pair to remove equivalent global I/Q exchanges only.
    Pair order within the word is retained, including reversed sample order.
    Both spectral orientations are searched separately by training_search.
    This bounded family is not an exhaustive search of possible encodings.
    """
    if not raw or len(raw) % 4:
        raise ValueError('Expected a nonempty whole number of 32-bit words')
    words = np.frombuffer(raw, dtype=np.int8).astype(float).reshape(-1, 4)
    streams = {}
    for order in permutations(range(4)):
        if order[0] > order[1]:
            continue
        values = words[:, order].reshape(-1)
        streams['word_' + ''.join(map(str, order))] = values[::2] + 1j * values[1::2]
    streams['halfword_01'] = words[:, 0] + 1j * words[:, 1]
    streams['halfword_23'] = words[:, 2] + 1j * words[:, 3]
    return streams


def coherence(a, b):
    a, b = np.asarray(a) - np.mean(a), np.asarray(b) - np.mean(b)
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.clip(abs(np.vdot(a, b)) / denominator, 0, 1)) if denominator > 1e-12 else None


def word_statistics(raw):
    words = np.frombuffer(raw, dtype=np.int8).astype(float).reshape(-1, 4)
    first, second = words[:, 0] + 1j * words[:, 1], words[:, 2] + 1j * words[:, 3]
    low_bits = (np.frombuffer(raw, dtype=np.uint8) & 7) != 0
    active_words = low_bits.reshape(-1, 4).any(axis=1)
    changes = np.diff(np.concatenate(([False], active_words, [False])).astype(int))
    starts, stops = np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)
    return {
        'distinct_byte_values': len(set(raw)),
        'fraction_low_three_bits_zero': float(np.mean((np.frombuffer(raw, dtype=np.uint8) & 7) == 0)),
        'lane_standard_deviations': np.std(words, axis=0).tolist(),
        'within_word_pair_coherence': coherence(first, second),
        'across_word_pair_coherence': coherence(second[:-1], first[1:]),
        'first_halfword_lag_one_coherence': coherence(first[:-1], first[1:]),
        'second_halfword_lag_one_coherence': coherence(second[:-1], second[1:]),
        'nonzero_low_bit_word_spans': [
            {'start_byte': int(a * 4), 'stop_byte_exclusive': int(b * 4)}
            for a, b in zip(starts, stops)],
    }


def moving_sum(values, window):
    cumulative = np.concatenate(([0], np.cumsum(values)))
    return cumulative[window:] - cumulative[:-window]


def repetition_trace(x, lag, window):
    """Locally centered normalized correlation; constant buffers score zero."""
    if lag <= 0 or window < 2:
        raise ValueError('Positive lag and window >= 2 required')
    if len(x) < lag + window:
        return np.array([]), np.array([], dtype=complex)
    a, b = x[:-lag], x[lag:]
    sa, sb = moving_sum(a, window), moving_sum(b, window)
    cross = moving_sum(np.conj(a) * b, window) - np.conj(sa) * sb / window
    ea = np.maximum(0, moving_sum(abs(a) ** 2, window) - abs(sa) ** 2 / window)
    eb = np.maximum(0, moving_sum(abs(b) ** 2, window) - abs(sb) ** 2 / window)
    denominator = np.sqrt(ea * eb)
    valid = denominator > max(float(np.max(denominator)) * 1e-10, 1e-10)
    scores = np.divide(abs(cross), denominator, out=np.zeros_like(denominator), where=valid)
    return np.clip(scores, 0, 1), cross


def long_training_symbol(length=64):
    if length not in SYMBOL_LENGTHS:
        raise ValueError('Unsupported symbol-length hypothesis')
    # Construct the standard waveform independently from its frequency signs.
    bins = np.zeros(512, dtype=complex)
    bins[np.arange(-26, 27) % 512] = LTF_SIGNS
    return np.fft.ifft(bins)[::512 // length] * 512 / np.sqrt(52)


def training_search(x):
    """Search repeated L-LTF pairs under five symbol-length hypotheses.

    CFO is inferred from each repeated pair, within its phase-wrap interval.
    The direct template match tolerates global gain/phase, not arbitrary
    multipath, fractional resampling, larger CFO, or other packet formats.
    """
    hypotheses, candidates = [], []
    # Exact frozen/short-period controls can yield thousands of identical
    # windows. Evaluate every distinct phase once, preserving the full count.
    period = next((p for p in (1, 2, 4) if len(x) > p and np.array_equal(x[p:], x[:-p])), None)
    for length in SYMBOL_LENGTHS:
        scores, cross = repetition_trace(x, length, length)
        indices = np.flatnonzero(scores >= REPEAT_THRESHOLD)
        eligible_windows = len(indices)
        if period:
            indices = indices[:period]
        template = long_training_symbol(length)
        template -= template.mean()
        template_norm = np.linalg.norm(template)
        strongest = 0.
        passing = []
        for start in range(0, len(indices), 128):
            offsets = indices[start:start + 128]
            cfo = np.angle(cross[offsets]) / length
            times = np.arange(2 * length)
            pair = x[offsets[:, None] + times] * np.exp(-1j * cfo[:, None] * times)
            pair = pair.reshape(-1, 2, length)
            pair -= pair.mean(axis=2, keepdims=True)
            norms = np.linalg.norm(pair, axis=2) * template_norm
            for conjugated in (False, True):
                reference = np.conj(template) if conjugated else template
                products = np.sum(pair * np.conj(reference), axis=2)
                matches = np.divide(abs(products), norms, out=np.zeros_like(norms), where=norms > 1e-12)
                minima = np.min(matches, axis=1)
                strongest = max(strongest, float(minima.max()))
                for index in np.flatnonzero(minima >= TEMPLATE_THRESHOLD):
                    offset = offsets[index]
                    passing.append({'offset_hypothesized_samples': int(offset),
                                    'symbol_length_hypothesis': length,
                                    'repeat_score': float(scores[offset]),
                                    'minimum_template_score': float(minima[index]),
                                    'conjugated_template': conjugated,
                                    'cfo_cycles_per_hypothesized_sample': float(cfo[index] / (2 * np.pi))})
        # Keep separated peaks, avoiding many reports of the same training pair.
        accepted = []
        for candidate in sorted(passing, key=lambda c: c['minimum_template_score'], reverse=True):
            if all(abs(candidate['offset_hypothesized_samples'] - c['offset_hypothesized_samples']) >= length
                   for c in accepted):
                accepted.append(candidate)
        candidates.extend(accepted)
        hypotheses.append({'symbol_length_hypothesis': length,
                           'maximum_repeat_score': float(scores.max()) if len(scores) else None,
                           'repeat_windows_over_threshold': eligible_windows,
                           'repeat_windows_tested_against_template': int(len(indices)),
                           'maximum_gated_template_score': strongest,
                           'candidate_count': len(accepted)})
    return {'hypotheses': hypotheses, 'candidates': candidates,
            'sample_rate_hz': None, 'packet_decoded': False}
