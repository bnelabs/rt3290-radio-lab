# SPDX-License-Identifier: GPL-2.0-only
"""Fit a known-tone response under an explicit candidate layout; no RF access.

An affine fit is a discriminating check, not proof of I/Q layout, RF PLL lock,
fundamental (rather than image) reception, or a protocol decode.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def fit_reference(data, max_residual=0.0001, min_on_off_ratio=10.0):
    if data.get('evidence_class') not in ('synthetic', 'external_known_source'):
        raise ValueError('Explicit evidence_class is required')
    if not data.get('candidate_layout'):
        raise ValueError('Label the candidate layout')
    tuning = data.get('fixed_tuner_tuple', {})
    if set(tuning) != {'rf8', 'rf9', 'rf11'} or not all(
            type(value) is int and 0 <= value <= 255 for value in tuning.values()):
        raise ValueError('An explicit fixed tuner tuple is required')
    if not math.isfinite(max_residual) or max_residual <= 0:
        raise ValueError('Positive residual threshold required')
    if not math.isfinite(min_on_off_ratio) or min_on_off_ratio <= 1:
        raise ValueError('On/off ratio threshold must exceed one')
    rows = data['points']
    if len(rows) < 3:
        raise ValueError('At least three known source frequencies are required')
    for row in rows:
        if not all(math.isfinite(row[key]) for key in
                   ('source_hz', 'peak_cycles_per_candidate_sample', 'on_off_power_ratio')):
            raise ValueError('Non-finite measurement')
        if row['source_hz'] <= 0 or not -0.5 < row['peak_cycles_per_candidate_sample'] < 0.5:
            raise ValueError('Frequency outside the unwrapped candidate interval')
        if row['on_off_power_ratio'] < min_on_off_ratio:
            raise ValueError('Peak did not pass the source-off control')
        if data['evidence_class'] == 'external_known_source':
            for key in ('on_snapshot_sha256', 'off_snapshot_sha256', 'source_measurement_sha256'):
                value = row.get(key, '')
                if len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
                    raise ValueError('External observations require input evidence SHA-256 values')
    x = [row['source_hz'] for row in rows]
    y = [row['peak_cycles_per_candidate_sample'] for row in rows]
    if len(set(x)) < 3:
        raise ValueError('Three distinct source frequencies are required')
    x_mean, y_mean = sum(x) / len(x), sum(y) / len(y)
    slope = sum((a - x_mean) * (b - y_mean) for a, b in zip(x, y)) / sum((a - x_mean)**2 for a in x)
    if slope == 0 or abs(slope * (max(x) - min(x))) <= 10 * max_residual:
        raise ValueError('Response does not move enough to distinguish a fixed internal tone')
    residual = max(abs(b - (y_mean + slope * (a - x_mean))) for a, b in zip(x, y))
    if residual > max_residual:
        raise ValueError('Nonlinear, wrapped, or inconsistent tone response')
    return {
        'schema': 'rt3290-candidate-reference-fit-v1', 'evidence_class': data['evidence_class'],
        'candidate_layout': data['candidate_layout'], 'affine_model_passed': True,
        'fixed_tuner_tuple': tuning,
        'candidate_sample_rate_hz': 1 / abs(slope),
        'candidate_zero_offset_source_hz': x_mean - y_mean / slope,
        'candidate_frequency_orientation': 1 if slope > 0 else -1,
        'maximum_residual_cycles_per_candidate_sample': residual,
        'thresholds': {'max_residual': max_residual, 'min_on_off_power_ratio': min_on_off_ratio},
        'physical_sample_clock_hz': None, 'actual_receive_frequency_hz': None,
        'physical_iq_layout_verified': False, 'protocol_decode_verified': False,
        'meaning': 'Conditional affine response only. Exclude images, harmonics, leakage and layout ambiguity independently.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--max-residual', type=float, default=0.0001)
    parser.add_argument('--min-on-off-ratio', type=float, default=10.0)
    args = parser.parse_args()
    result = fit_reference(json.loads(args.input.read_text()), args.max_residual, args.min_on_off_ratio)
    result['input_sha256'] = hashlib.sha256(args.input.read_bytes()).hexdigest()
    result['tool_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
