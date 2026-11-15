# SPDX-License-Identifier: GPL-2.0-only
"""Offline discriminators. Byte pairs, address orders and times are hypotheses."""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from waveform_layout import coherence

LAGS = tuple(sorted(set(range(-64, 65)) | {
    sign * lag for sign in (-1, 1) for lag in (128, 256, 512, 1024, 2048, 4096)}))
SEED = 329015


def words_from_bytes(raw):
    if not raw or len(raw) % 4:
        raise ValueError('A nonempty whole number of little-endian words is required')
    return np.frombuffer(raw, dtype=np.int8).astype(float).reshape(-1, 4)


def pair_lanes(words, pairing='01_23'):
    left, right = pairing.split('_')
    return (words[:, int(left[0])] + 1j * words[:, int(left[1])],
            words[:, int(right[0])] + 1j * words[:, int(right[1])])


def complex_correlation(a, b):
    a, b = np.asarray(a) - np.mean(a), np.asarray(b) - np.mean(b)
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return np.vdot(a, b) / norm if norm > 1e-12 else None


def shifted(a, b, lag):
    """Compare a[n] with b[n+lag], discarding edges (never wrapping)."""
    if abs(lag) >= min(len(a), len(b)) - 1:
        raise ValueError('Lag leaves fewer than two observations')
    if lag < 0:
        return a[-lag:], b[:lag]
    if lag > 0:
        return a[:-lag], b[lag:]
    return a, b


def correlation_record(a, b):
    value = complex_correlation(a, b)
    return {'magnitude': float(abs(value)) if value is not None else None,
            'phase_radians': float(np.angle(value)) if value is not None else None}


def lag_scan(a, b, lags=LAGS):
    records = [{'lag_words': lag, **correlation_record(*shifted(a, b, lag))}
               for lag in lags]
    valid = [r for r in records if r['magnitude'] is not None]
    best = max(valid, key=lambda r: r['magnitude']) if valid else None
    return {'best': best, 'curve': records}


def word_orders(count):
    """Explicit bijections; these do not change byte order inside a word."""
    indices = np.arange(count)
    orders = {'memory': indices, 'reverse_words': indices[::-1]}
    for banks in (2, 4, 8, 16):
        if count % banks == 0:
            orders[f'strided_{banks}'] = indices.reshape(-1, banks).T.ravel()
            orders[f'contiguous_{banks}'] = indices.reshape(banks, -1).T.ravel()
    for size in (16, 32, 64, 128, 256, 512):
        if count % size == 0:
            blocks = indices.reshape(-1, size)
            orders[f'block_{size}_even_then_odd'] = np.concatenate(
                (blocks[:, ::2], blocks[:, 1::2]), axis=1).ravel()
            orders[f'block_{size}_reverse'] = blocks[:, ::-1].ravel()
    bits = count.bit_length() - 1
    if 2 ** bits == count:
        orders['bit_reversed_word_address'] = np.array([
            int(f'{i:0{bits}b}'[::-1], 2) for i in indices])
    return orders


def address_scores(words):
    a, b = pair_lanes(words)
    within = coherence(a, b)
    scores = {}
    for name, order in word_orders(len(words)).items():
        aa, bb = a[order], b[order]
        forward = coherence(bb[:-1], aa[1:])
        reverse_pair = coherence(aa[:-1], bb[1:])
        scores[name] = {
            'within_word': within,
            'boundary_ab': forward, 'boundary_ba': reverse_pair,
            'balanced_edge_score': min(within, max(forward, reverse_pair))
            if None not in (within, forward, reverse_pair) else None}
    return scores


def block_diagnostics(words, block_words=256):
    a, b = pair_lanes(words)
    # Fixed blocks remove slow changes in mean, gain, or precision as an explanation.
    records = []
    for start in range(0, len(a) - block_words + 1, block_words):
        aa, bb = a[start:start + block_words], b[start:start + block_words]
        records.append({'start_word': start, 'within': coherence(aa, bb),
                        'boundary_ab': coherence(bb[:-1], aa[1:]),
                        'boundary_ba': coherence(aa[:-1], bb[1:])})
    valid = [r for r in records if None not in
             (r['within'], r['boundary_ab'], r['boundary_ba'])]
    return {'block_words': block_words, 'valid_blocks': len(valid),
            'within_exceeds_both_boundaries': sum(
                r['within'] > max(r['boundary_ab'], r['boundary_ba']) for r in valid),
            'records': records}


def surrogate_scores(words, repeats=8):
    rng = np.random.default_rng(SEED)
    scores = {'whole_word_shuffle': [], 'independent_lane_shuffle': [],
              'lane_circular_shift': []}
    a, b = pair_lanes(words)
    for _ in range(repeats):
        order = rng.permutation(len(words))
        aa, bb = a[order], b[order]
        scores['whole_word_shuffle'].append({
            'within': coherence(aa, bb), 'boundary': coherence(bb[:-1], aa[1:])})
        scores['independent_lane_shuffle'].append({
            'within': coherence(a, b[rng.permutation(len(b))])})
        offset = int(rng.integers(128, len(b) - 128))
        scores['lane_circular_shift'].append({
            'shift_words': offset, 'within': coherence(a, np.roll(b, offset))})
    return scores


def encode_pair(a, b):
    """Synthetic signed-byte layout, clipping explicitly at the byte limits."""
    values = np.column_stack((a.real, a.imag, b.real, b.imag))
    return np.clip(np.rint(values), -127, 127).astype(np.int8).tobytes()


def synthetic_models(count=8192):
    rng = np.random.default_rng(SEED)
    noise = lambda n: rng.normal(size=n) + 1j * rng.normal(size=n)
    kernel = np.exp(-np.arange(-5, 6, dtype=float) ** 2 / 2)
    signal = np.convolve(noise(4 * count + 20), kernel, mode='valid')
    signal = signal / np.std(signal) * 25
    a = noise(count) * 25
    b = .75 * a + np.sqrt(1 - .75 ** 2) * noise(count) * 25
    uniform_a, uniform_b = signal[:2 * count:2], signal[1:2 * count:2]
    # A deliberately scrambled address order with a recoverable inverse.
    uniform_words = words_from_bytes(encode_pair(uniform_a, uniform_b))
    scramble = word_orders(count)['strided_2']
    return {
        'uniform_filtered_noise': encode_pair(uniform_a, uniform_b),
        'gapped_time_pairs_delta1_stride4': encode_pair(signal[:4 * count:4], signal[1:4 * count:4]),
        'same_word_shared_component': encode_pair(a, b),
        'address_scrambled_uniform': uniform_words[scramble].astype(np.int8).tobytes(),
        'independent_white_pairs': encode_pair(noise(count) * 25, noise(count) * 25),
        'frozen': bytes([48, 56, 48, 56]) * count,
    }


def resource_scenarios(buffer_bytes=32768):
    """Conditional arithmetic, never a measured RT3290 clock/throughput."""
    return [{'assumed_complex_rate_hz': rate, 'assumed_bytes_per_complex': 2,
             'required_payload_bytes_per_second': 2 * rate,
             'buffer_duration_seconds': buffer_bytes / (2 * rate),
             'minimum_buffers_per_second': 2 * rate / buffer_bytes,
             'storage_bytes_per_minute': 2 * rate * 60,
             'float32_iq_bytes_per_second': 8 * rate}
            for rate in (5_000_000, 10_000_000, 20_000_000, 40_000_000, 80_000_000)]
