# SPDX-License-Identifier: GPL-2.0-only
"""Read the immutable layout corpus; write only sampling-track results."""
import argparse
import hashlib
import json
from pathlib import Path
import platform

import numpy as np

from sampling_models import (ROOT, LAGS, SEED, address_scores, block_diagnostics,
                             lag_scan, pair_lanes, resource_scenarios,
                             surrogate_scores, synthetic_models, words_from_bytes)

HERE = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def describe(raw, include_curves=True):
    words = words_from_bytes(raw)
    a, b = pair_lanes(words)
    scan = lag_scan(a, b)
    alternate = {}
    for pairing in ('01_23', '02_13', '03_12'):
        aa, bb = pair_lanes(words, pairing)
        for conjugate in (False, True):
            key = pairing + ('_second_conjugated' if conjugate else '')
            alternate[key] = lag_scan(aa, np.conj(bb) if conjugate else bb)['best']
    result = {
        'cross_lag': scan if include_curves else {'best': scan['best']},
        'alternate_pairing_best_lags': alternate,
        'lane_autocorrelation': {name: lag_scan(x, x, (1, 2, 4, 8, 16, 32, 64))['curve']
                                 for name, x in (('01', a), ('23', b))},
        'address_models': address_scores(words),
        'local_blocks': block_diagnostics(words),
    }
    return result


def median(values):
    return float(np.median([v for v in values if v is not None]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'results.json')
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(HERE):
        parser.error('Output must remain under tracks/sampling')
    index = ROOT / 'results/layout-analysis.json'
    corpus = json.loads(index.read_text())
    records = []
    for old in corpus['records']:
        path = ROOT / old['source_path']
        raw = path.read_bytes()
        if sha(path) != old['source_sha256'] or len(raw) != 32768:
            raise ValueError(f'Corpus hash/length mismatch: {old["source_path"]}')
        record = {key: old[key] for key in ('source_path', 'source_sha256', 'corpus',
                   'channel', 'completed_receiver_adc_capture', 'adc_bits_requested')}
        record.update(describe(raw))
        words = words_from_bytes(raw)
        record['controls'] = surrogate_scores(words)
        # Interpret a recorded CAP_CTRL pointer under alternative units, never adopt it.
        meta_path = path.with_name('result.json')
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            capture = meta['capture']
            pointer = int(capture['capture_final'], 16) & 0x1fff
            record['capture_metadata_path'] = str(meta_path.relative_to(ROOT))
            record['capture_metadata_sha256'] = sha(meta_path)
            record['pointer_field_raw'] = pointer
            record['trigger_offset_field_raw'] = (int(capture['capture_before'], 16) >> 16) & 0x1fff
            record['pointer_rotation_hypotheses'] = {}
            for unit in (1, 2, 4, 8):
                offset = (pointer * unit) % len(raw)
                rotated = words_from_bytes(raw[offset:] + raw[:offset])
                record['pointer_rotation_hypotheses'][str(unit)] = {
                    'assumed_bytes_per_pointer_unit': unit, 'rotation_bytes': offset,
                    **address_scores(rotated)['memory']}
            record['recorded_host_timing_us'] = {
                key: capture.get(key) for key in
                ('trigger_poll_microseconds', 'trigger_to_readout_microseconds')}
        records.append(record)
    active = [r for r in records if r['completed_receiver_adc_capture']]
    memory = [r['address_models']['memory'] for r in active]
    orders = list(memory and active[0]['address_models'])
    controls = {}
    for name in active[0]['controls']:
        entries = [v for r in active for v in r['controls'][name]]
        controls[name] = {'count': len(entries),
                          'median_within': median(v['within'] for v in entries),
                          'max_within': max(v['within'] for v in entries)}
        if name == 'whole_word_shuffle':
            controls[name]['median_boundary'] = median(v['boundary'] for v in entries)
    synthetic = {}
    for name, raw in synthetic_models().items():
        result = describe(raw, include_curves=False)
        # Keep generated inputs in memory and identify their exact bytes.
        synthetic[name] = {'input_sha256': hashlib.sha256(raw).hexdigest(),
                           'memory': result['address_models']['memory'],
                           'best_address_model': max(
                               ((k, v['balanced_edge_score']) for k, v in result['address_models'].items()
                                if v['balanced_edge_score'] is not None),
                               key=lambda x: x[1], default=None),
                           'best_lag': result['cross_lag']['best']}
    output = {
        'schema': 'rt3290-sampling-discriminator-v1',
        'evidence_kind': 'immutable_recorded_corpus_and_synthetic_controls',
        'base_commit': 'af1870cddc0ea3c090f2a6d25e50953137b3542e',
        'reproduction_command': 'tracks/sampling/.venv/bin/python tracks/sampling/analyze.py',
        'runtime': {'python': platform.python_version(), 'numpy': np.__version__},
        'source_sha256': {str(p.relative_to(ROOT)): sha(p) for p in
                          (Path(__file__).resolve(), HERE / 'sampling_models.py', ROOT / 'waveform_layout.py')},
        'input_index_sha256': sha(index), 'lags_words': LAGS,
        'parameters': {'seed': SEED, 'surrogates_per_family_per_buffer': 8,
                       'local_block_words': 256, 'signed_bytes_assumed': True,
                       'lag_definition': 'a[n] compared to b[n+lag]; no circular wrap',
                       'ranking_limit': 'Smoothness is descriptive; selecting a maximum is not physical validation.'},
        'physical_sample_rate_hz': None, 'physical_iq_layout': None,
        'pointer_unit_bytes': None, 'gain_db': None, 'receive_passband_hz': None,
        'continuous_acquisition_demonstrated': False,
        'summary': {
            'buffers': len(records), 'active_buffers': len(active),
            'active_cross_peak_at_zero': sum(r['cross_lag']['best']['lag_words'] == 0 for r in active),
            'median_within': median(r['within_word'] for r in memory),
            'median_boundary_ab': median(r['boundary_ab'] for r in memory),
            'median_boundary_ba': median(r['boundary_ba'] for r in memory),
            'address_model_median_best_boundary': {name: median(
                max(r['address_models'][name]['boundary_ab'], r['address_models'][name]['boundary_ba'])
                for r in active) for name in orders},
            'local_valid_blocks': sum(r['local_blocks']['valid_blocks'] for r in active),
            'local_within_exceeds_both_boundaries': sum(
                r['local_blocks']['within_exceeds_both_boundaries'] for r in active),
            'surrogates': controls,
        },
        'synthetic_models': synthetic,
        'continuous_acquisition_scenarios_assumptions_only': resource_scenarios(),
        'records': records,
    }
    args.output.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps(output['summary'], indent=2))


if __name__ == '__main__':
    main()
