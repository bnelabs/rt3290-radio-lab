# SPDX-License-Identifier: GPL-2.0-only
"""Offline known-waveform matched filtering and bounded layout/rate hypotheses."""
import numpy as np

from bt_reference import GUARD_SYMBOLS, model_phase, model_phase_bits, validate_decisions
from sampling_models import encode_pair, pair_lanes, word_orders, words_from_bytes


def real_valid_correlation(values, template):
    """Locally centered normalized real correlation via FFT, with no wrap."""
    length = len(template)
    if length < 4 or len(values) < length:
        return np.empty(0)
    template = template - template.mean()
    energy = np.sum(template ** 2)
    cumulative = np.r_[0., np.cumsum(values)]
    cumulative2 = np.r_[0., np.cumsum(values ** 2)]
    sums = cumulative[length:] - cumulative[:-length]
    local_energy = np.maximum(0, cumulative2[length:] - cumulative2[:-length] - sums ** 2 / length)
    fft_size = 1 << (len(values) + length - 2).bit_length()
    product = np.fft.rfft(values, fft_size) * np.fft.rfft(template[::-1], fft_size)
    cross = np.fft.irfft(product, fft_size)[length - 1:len(values)]
    denominator = np.sqrt(energy * local_energy)
    return np.clip(np.divide(cross, denominator, out=np.zeros_like(cross),
                            where=denominator > max(1e-10, denominator.max(initial=0) * 1e-8)), -1, 1)


def template_frequency(reference, words_per_symbol):
    t, phase = model_phase(reference)
    times = np.arange(int(t[-1] * words_per_symbol) + 1) / words_per_symbol
    return np.diff(np.interp(times, t, phase))


def fit_lane(x, reference, words_per_symbol):
    trace = np.angle(x[1:] * np.conj(x[:-1]))
    template = template_frequency(reference, words_per_symbol)
    curve = real_valid_correlation(trace, template)
    if not len(curve):
        return None
    index = int(np.argmax(abs(curve)))
    score = float(abs(curve[index]))
    fraction = 0.
    if 0 < index < len(curve) - 1:
        left, center, right = abs(curve[index - 1:index + 2])
        denominator = left - 2 * center + right
        if denominator < -1e-12:
            fraction = float(np.clip(.5 * (left - right) / denominator, -.5, .5))
    observed = trace[index:index + len(template)]
    centered = template - template.mean()
    scale = float(np.dot(observed - observed.mean(), centered) / np.dot(centered, centered))
    dc = float(observed.mean() - scale * template.mean())
    # Decode measured symbol centers after fitting CFO and orientation; no bit correction.
    centers = (index + fraction + (GUARD_SYMBOLS + np.arange(len(reference.wire_bits())) + .5)
               * words_per_symbol - .5)
    decisions = (np.interp(centers, np.arange(len(trace)), trace) * np.sign(scale)
                 > dc * np.sign(scale)).astype(np.uint8)
    return {'score': score, 'start_word_candidate': index + fraction,
            'words_per_symbol_assumed': words_per_symbol, 'spectral_sign_candidate': 1 if scale > 0 else -1,
            'cfo_radians_per_word_candidate': dc,
            'deviation_scale_candidate': scale, 'decisions': validate_decisions(decisions, reference)}


def fit_pair(a, b, reference, seeds=(5., 10., 20., 40.), refine=True):
    seeds = tuple(float(v) for v in seeds)
    if not seeds or len(seeds) > 20 or not all(np.isfinite(v) and 4 <= v <= 80 for v in seeds):
        raise ValueError('At most 20 finite word/symbol seeds in 4..80 required')
    tried = {}
    def evaluate(sps):
        key = round(float(sps), 8)
        if key not in tried:
            tried[key] = fit_lane(a, reference, key)
        return tried[key]
    for sps in seeds:
        evaluate(sps)
    valid = [v for v in tried.values() if v is not None]
    if not valid:
        return None
    best = max(valid, key=lambda v: v['score'])
    # Refine only plausible waveform matches. Threshold is diagnostic, not decode acceptance.
    if refine and best['score'] >= .5:
        for radius, step in ((.01, .002), (.002, .0002)):
            seed = best['words_per_symbol_assumed']
            for multiplier in np.arange(1 - radius, 1 + radius + step / 2, step):
                sps = seed * multiplier
                if 4 <= sps <= 80:
                    evaluate(sps)
            best = max((v for v in tried.values() if v is not None), key=lambda v: v['score'])
    second = fit_lane(b, reference, best['words_per_symbol_assumed'])
    if second is None:
        return None
    accepted = all(lane['score'] >= .8 and all(lane['decisions'][k] for k in
                   ('framing_valid', 'crc_valid', 'known_pdu_match')) for lane in (best, second))
    return {'first_lane': best, 'second_lane': second, 'rate_hypotheses_tested': len(tried),
            'known_reference_crc_valid_on_both_lanes': bool(accepted),
            'nominal_word_rate_from_assumed_1m_symbol_rate_hz': best['words_per_symbol_assumed'] * 1e6,
            'within_word_delay_over_stride_candidate': best['start_word_candidate'] - second['start_word_candidate']
            if accepted else None}


def analyze(raw, reference, seeds=(5., 10., 20., 40.),
            orders=('memory', 'contiguous_2', 'strided_2'), pairings=('01_23', '23_01'), refine=True):
    if len(raw) > 32768 or len(raw) < 4096:
        raise ValueError('Expected 4096..32768 bytes of recorded or explicitly synthetic words')
    words = words_from_bytes(raw)
    available = word_orders(len(words))
    if len(orders) > 23 or len(pairings) > 6 or any(name not in available for name in orders):
        raise ValueError('Address model selection exceeds bounded family')
    allowed_pairs = {'01_23', '23_01', '02_13', '13_02', '03_12', '12_03'}
    if any(name not in allowed_pairs for name in pairings):
        raise ValueError('Unknown pairing')
    hypotheses = []
    for order in orders:
        ordered = words[available[order]]
        for pairing in pairings:
            fit = fit_pair(*pair_lanes(ordered, pairing), reference, seeds, refine)
            if fit is not None:
                hypotheses.append({'word_order': order, 'pairing': pairing, **fit})
    qualified = [h for h in hypotheses if h['known_reference_crc_valid_on_both_lanes']]
    # Descriptive 1% grouping merges small refinement differences, not rate aliases.
    families = []
    for value in sorted(h['nominal_word_rate_from_assumed_1m_symbol_rate_hz'] for h in qualified):
        if not families or value / np.median(families[-1]) > 1.01:
            families.append([value])
        else:
            families[-1].append(value)
    distinct_orders = sorted({h['word_order'] for h in qualified})
    return {'reference': reference.manifest(), 'hypotheses': hypotheses,
            'qualified_hypothesis_count': len(qualified),
            'crc_qualified_word_orders': distinct_orders,
            'nominal_word_rate_families_hz': [float(np.median(family)) for family in families],
            'multiple_compatible_rate_order_models': len(families) > 1 or len(distinct_orders) > 1,
            'rate_family_grouping_relative_tolerance': .01,
            'highest_correlation_does_not_select_physical_order': True,
            'physical_sample_rate_hz': None, 'physical_iq_layout_verified': False,
            'absolute_clock_calibrated': False, 'new_live_rf_reception_claimed': False,
            'calibration_limit': 'Candidate word/symbol ratio and relative lane delay; common clock, analog path, aliases and RF provenance remain unresolved.'}


def synthetic_capture(reference, word_rate=10e6, ratio=.5, count=8192, start_word=128,
                      cfo_hz=0, noise=.05, sign=1, order='memory', seed=180, wire_bits_override=None):
    """Known generated data with arbitrary start, fractional spacing and byte quantization."""
    t, phase = (model_phase(reference) if wire_bits_override is None else
                model_phase_bits(wire_bits_override))
    word_times = (np.arange(count) - start_word) * 1e6 / word_rate
    rng = np.random.default_rng(seed)
    lanes = []
    for offset in (0, ratio * 1e6 / word_rate):
        query = word_times + offset
        angle = np.interp(query, t, phase) + 2 * np.pi * cfo_hz * query / 1e6 + .37
        x = 65 * np.exp(sign * 1j * angle)
        x += noise * (rng.normal(size=count) + 1j * rng.normal(size=count))
        lanes.append(x)
    raw = encode_pair(*lanes)
    words = words_from_bytes(raw)
    return words[word_orders(count)[order]].astype(np.int8).tobytes()
