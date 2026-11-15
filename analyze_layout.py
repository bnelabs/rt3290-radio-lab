# SPDX-License-Identifier: GPL-2.0-only
"""Reproducible layout/training experiments on preserved buffers; no hardware."""
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from waveform_layout import (REPEAT_THRESHOLD, SYMBOL_LENGTHS, TEMPLATE_THRESHOLD,
                             layouts, long_training_symbol, training_search, word_statistics)

ROOT = Path(__file__).resolve().parent
SEED = 3290
SHUFFLES = 3


def inputs():
    for directory in sorted((ROOT / 'capture-runs').iterdir()):
        metadata = json.loads((directory / 'capture-probe.json').read_text())
        capture = metadata['captures'][0]
        yield directory / 'capture-buffer-after.bin', {
            'corpus': 'legacy', 'channel': metadata['channel'],
            'completed_receiver_adc_capture': bool(metadata['receiver_enabled']
                and capture.get('start_bit_cleared') and capture.get('source_hypothesis') == 'adc'),
            'adc_bits_requested': None,
        }
    for corpus in ('locked-capture/runs', 'rf-probe-runs'):
        for path in sorted((ROOT / corpus).glob('*/result.json')):
            metadata = json.loads(path.read_text())
            if not metadata.get('capture', {}).get('completed'):
                continue
            yield path.with_name('after.bin'), {
                'corpus': corpus, 'channel': metadata['channel'],
                'nominal_probe_mhz': metadata.get('nominal_probe_mhz'),
                'completed_receiver_adc_capture': True,
                'adc_bits_requested': metadata.get('adc_bits_requested'),
            }


def search_layouts(raw):
    result = {}
    for name, stream in layouts(raw).items():
        search = training_search(stream)
        result[name] = {
            'hypothesized_complex_count': len(stream),
            'maximum_repeat_score': max(h['maximum_repeat_score'] for h in search['hypotheses']
                                        if h['maximum_repeat_score'] is not None),
            **search,
        }
    return result


def synthetic_controls():
    rng = np.random.default_rng(SEED)
    symbol = long_training_symbol()
    known = np.concatenate((np.zeros(128), symbol[32:], symbol, symbol, np.zeros(128)))
    known *= np.exp(1j * (.6 + .009 * np.arange(len(known))))
    noise = lambda size: rng.normal(size=size) + 1j * rng.normal(size=size)
    signals = {'injected_ltf_with_noise_and_cfo': known + .04 * noise(len(known)),
               'white_noise': noise(4096), 'frozen_buffer': np.full(4096, 48 + 56j),
               'single_tone': np.exp(.17j * np.arange(4096)),
               'arbitrary_repeated_symbol': np.tile(noise(64), 64)}
    return {name: training_search(signal) for name, signal in signals.items()}


def main():
    records = []
    for path, metadata in inputs():
        raw = path.read_bytes()
        result = search_layouts(raw)
        rng = np.random.default_rng(SEED)  # Same documented permutation family per buffer.
        words = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 4)
        nulls = []
        for _ in range(SHUFFLES):
            shuffled = words[rng.permutation(len(words))].tobytes()
            searched = search_layouts(shuffled)
            nulls.append({'maximum_repeat_score_across_search': max(r['maximum_repeat_score'] for r in searched.values()),
                          'training_candidate_count': sum(len(r['candidates']) for r in searched.values())})
        records.append({
            'source_path': str(path.relative_to(ROOT)),
            'source_sha256': hashlib.sha256(raw).hexdigest(), **metadata,
            'word_statistics': word_statistics(raw), 'layout_hypotheses': result,
            'shuffled_word_controls': nulls,
            'training_candidate_count': sum(len(r['candidates']) for r in result.values()),
            'iq_encoding_verified': False, 'sample_rate_hz': None, 'packet_decoded': False,
        })
        print(f"Searched {path.relative_to(ROOT)}: {records[-1]['training_candidate_count']} candidates", flush=True)
    controls = synthetic_controls()
    if not controls['injected_ltf_with_noise_and_cfo']['candidates']:
        raise RuntimeError('Synthetic positive control failed')
    if any(value['candidates'] for name, value in controls.items() if not name.startswith('injected')):
        raise RuntimeError('Synthetic negative control failed')
    active = [r for r in records if r['completed_receiver_adc_capture']]
    output = {
        'schema': 'rt3290-layout-research-v1',
        'meaning': 'Bounded signed-byte layout and repeated legacy OFDM training hypotheses; not a packet decoder.',
        'analysis_source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                                   for name in ('analyze_layout.py', 'waveform_layout.py')},
        'search': {'layout_count': len(records[0]['layout_hypotheses']), 'symbol_length_hypotheses': SYMBOL_LENGTHS,
                   'repeat_threshold': REPEAT_THRESHOLD, 'minimum_two_symbol_template_score': TEMPLATE_THRESHOLD,
                   'spectral_orientations': 2, 'shuffle_seed': SEED, 'shuffles_per_buffer': SHUFFLES,
                   'null_control_limit': 'Word shuffling preserves within-word structure; three surrogates are diagnostic, not a calibrated false-positive rate.',
                   'detection_limit': 'Requires repeated legacy L-LTF, adequate SNR, tested integer/half-rate timing, small CFO and a direct-template match. Multipath or unknown packing may prevent detection.'},
        'buffer_count': len(records), 'completed_receiver_adc_buffer_count': len(active),
        'training_candidate_count': sum(r['training_candidate_count'] for r in records),
        'sample_rate_hz': None, 'iq_encoding_verified': False, 'packet_decoded': False,
        'synthetic_controls': controls, 'records': records,
    }
    target = ROOT / 'results/layout-analysis.json'
    target.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')
    plot(records, controls)
    print(json.dumps({key: output[key] for key in ('buffer_count', 'completed_receiver_adc_buffer_count', 'training_candidate_count')}, indent=2))


def plot(records, controls):
    active = [r for r in records if r['completed_receiver_adc_capture']]
    fig, axes = plt.subplots(2, 2, figsize=(12, 9), layout='constrained')
    ax = axes[0, 0]
    for name, color in [('legacy', '#a96c31'), ('locked-capture/runs', '#26728b'), ('rf-probe-runs', '#638b47')]:
        selected = [r['word_statistics'] for r in active if r['corpus'] == name]
        ax.scatter([s['within_word_pair_coherence'] for s in selected],
                   [s['across_word_pair_coherence'] for s in selected], label=name, color=color, s=28)
    ax.plot([0, 1], [0, 1], '--', color='0.6', linewidth=1)
    ax.set(title='Pair correlation depends on the word boundary',
           xlabel='Within-word pair coherence', ylabel='Across-word pair coherence', xlim=(0, 1), ylim=(0, 1))
    ax.legend(frameon=False, fontsize=8)
    ax = axes[0, 1]
    original = [max(h['maximum_repeat_score'] for h in r['layout_hypotheses'].values()) for r in active]
    shuffled = [max(n['maximum_repeat_score_across_search'] for n in r['shuffled_word_controls']) for r in active]
    ax.scatter(shuffled, original, color='#26728b', s=28)
    ax.plot([0, 1], [0, 1], '--', color='0.6', linewidth=1)
    ax.axhline(REPEAT_THRESHOLD, color='#aa5533', linewidth=1)
    ax.set(title='Repetition alone cannot identify a protocol', xlabel='Maximum over three shuffled-word searches',
           ylabel='Maximum over original layout/length search', xlim=(0, 1), ylim=(0, 1))
    ax = axes[1, 0]
    latest = [r for r in active if r['corpus'] == 'locked-capture/runs'][-3:]
    for i, record in enumerate(latest):
        values = np.frombuffer((ROOT / record['source_path']).read_bytes(), dtype=np.int8)
        levels, counts = np.unique(values, return_counts=True)
        mode = 'forced eight-bit' if record['adc_bits_requested'] else 'native'
        ax.plot(levels, counts / len(values), label=f'{i + 1}: {mode}, {len(levels)} levels', linewidth=1)
    ax.set(title='Fresh native / eight-bit / native controls', xlabel='Signed byte value', ylabel='Fraction of bytes')
    ax.legend(frameon=False, fontsize=8)
    ax = axes[1, 1]
    names = ['injected_ltf_with_noise_and_cfo', 'single_tone', 'arbitrary_repeated_symbol', 'white_noise', 'frozen_buffer']
    matched = [max(h['maximum_gated_template_score'] for h in controls[name]['hypotheses']) for name in names]
    ax.barh(['Injected L-LTF', 'Single tone', 'Repeated random symbol', 'White noise', 'Frozen data'], matched, color='#26728b')
    ax.axvline(TEMPLATE_THRESHOLD, color='#aa5533', linewidth=1)
    ax.set(title='Synthetic controls for the training search', xlabel='Best gated match to both long symbols', xlim=(0, 1.05))
    for ax in axes.flat:
        ax.grid(alpha=.15)
    fig.suptitle('RT3290 sample-layout investigation\nSigned-byte streams and symbol lengths are hypotheses; no calibrated sample clock or packet decode', fontsize=13)
    fig.savefig(ROOT / 'layout-results.png', dpi=160)
    plt.close(fig)


if __name__ == '__main__':
    main()
