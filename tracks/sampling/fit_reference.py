# SPDX-License-Identifier: GPL-2.0-only
"""Offline three-CW differential phase fitter; never controls a radio."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from sampling_models import complex_correlation, pair_lanes, words_from_bytes


def fit_reference(captures, maximum_interval_s=200e-9):
    """Fit word stride and within-word delay from (known RF offset Hz, raw bytes).

    A common stable receiver LO, constant lane response and a delay bound are
    assumptions. Output is a candidate; independent marker validation is required.
    """
    captures = sorted(captures, key=lambda item: item[0])
    frequencies = np.array([f for f, _ in captures], dtype=float)
    if (len(captures) < 3 or not np.all(np.isfinite(frequencies))
            or np.any(np.diff(frequencies) <= 0)
            or not np.isfinite(maximum_interval_s) or maximum_interval_s <= 0):
        raise ValueError('At least three distinct finite offsets and a positive delay bound are required')
    if np.max(np.diff(frequencies)) * maximum_interval_s >= .5:
        raise ValueError('Phase unwrap is ambiguous within the stated delay bound')
    observations = []
    for frequency, raw in captures:
        a, b = pair_lanes(words_from_bytes(raw))
        if len(a) < 1024:
            raise ValueError('At least 1024 words per tone are required')
        phases = []
        quality = []
        for x in (a, b):
            values = [complex_correlation(x[:-k], x[k:]) for k in (1, 2, 4, 8)]
            if any(v is None or abs(v) < .98 for v in values):
                raise ValueError('Tone coherence gate failed; no rate estimate')
            phase = np.angle(values[0])
            residual = max(abs(np.angle(v * np.exp(-1j * k * phase)))
                           for k, v in zip((1, 2, 4, 8), values))
            if residual > .03:
                raise ValueError('Single-tone phase progression gate failed')
            phases.append(float(phase))
            quality.append(min(float(abs(v)) for v in values))
        cross = complex_correlation(a, b)
        if cross is None or abs(cross) < .98:
            raise ValueError('Inter-lane tone coherence gate failed')
        observations.append({'known_rf_offset_hz': frequency,
                             'input_sha256': hashlib.sha256(raw).hexdigest(),
                             'word_phase_a': phases[0], 'word_phase_b': phases[1],
                             'pair_phase': float(np.angle(cross)), 'minimum_coherence': min(quality)})
    centered_f = frequencies - np.mean(frequencies)
    estimates = {}
    for key in ('word_phase_a', 'word_phase_b', 'pair_phase'):
        phase = np.unwrap([r[key] for r in observations])
        slope, intercept = np.polyfit(centered_f, phase, 1)
        error = float(np.max(abs(phase - (slope * centered_f + intercept))))
        interval = float(slope / (2 * np.pi))
        if error > .01 or abs(interval) > maximum_interval_s:
            raise ValueError('Phase slope exceeds residual or assumed delay bound')
        estimates[key] = {'signed_interval_seconds': interval,
                          'maximum_phase_residual_radians': error}
    stride_a, stride_b = (estimates[k]['signed_interval_seconds'] for k in
                          ('word_phase_a', 'word_phase_b'))
    stride = (stride_a + stride_b) / 2
    if abs(stride) < 1e-9 or abs(stride_a - stride_b) > abs(stride) * .02:
        raise ValueError('Lane word strides disagree or no identifiable stride')
    delay = estimates['pair_phase']['signed_interval_seconds']
    return {'schema': 'rt3290-known-reference-fit-v1', 'evidence_kind': 'caller_supplied_reference',
            'candidate_word_rate_hz': 1 / abs(stride),
            'candidate_within_word_delay_over_word_stride': delay / stride,
            'spectral_orientation_sign_candidate': 1 if stride > 0 else -1,
            'assumed_maximum_absolute_interval_seconds': maximum_interval_s,
            'physical_sample_rate_hz': None, 'physical_layout_verified': False,
            'requires_independent_marker_and_reference_clock_validation': True,
            'estimates': estimates, 'observations': observations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', action='append', required=True, metavar='OFFSET_HZ=PATH')
    parser.add_argument('--maximum-interval-ns', type=float, default=200)
    args = parser.parse_args()
    try:
        captures = []
        for item in args.capture:
            frequency, path = item.split('=', 1)
            captures.append((float(frequency), Path(path).read_bytes()))
        result = fit_reference(captures, args.maximum_interval_ns * 1e-9)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
