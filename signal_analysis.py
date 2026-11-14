# SPDX-License-Identifier: GPL-2.0-only
"""Offline signal hypotheses, using existing captures. No hardware access.

Uses an UNVERIFIED interleaved signed-byte complex-sample interpretation.
Frequency axes are normalized: no sample rate or RF bandwidth is invented.
"""
import csv
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent


def moving_sum(x, window):
    cumulative = np.concatenate(([0], np.cumsum(x)))
    return cumulative[window:] - cumulative[:-window]


def repetition(x, lag):
    window = 8 * lag
    a, b = x[:-lag], x[lag:]
    cross = moving_sum(a * np.conj(b), window)
    denominator = np.sqrt(moving_sum(np.abs(a) ** 2, window) * moving_sum(np.abs(b) ** 2, window))
    score = np.abs(cross) / np.maximum(denominator, 1e-12)
    return {'lag': lag, 'window': window, 'maximum': float(score.max()),
            'median': float(np.median(score)), 'fraction_over_0_8': float(np.mean(score > .8))}


def spectrum(x):
    window = np.hanning(512)
    segments = np.lib.stride_tricks.sliding_window_view(x, 512)[::256]
    power = np.mean(np.abs(np.fft.fft(segments * window, axis=1)) ** 2, axis=0)
    power = np.fft.fftshift(power)
    return np.fft.fftshift(np.fft.fftfreq(512)), 10 * np.log10(np.maximum(power, 1e-12) / max(power.max(), 1e-12))


records = []
valid = []
inputs = []
for directory in sorted((ROOT / 'capture-runs').iterdir()):
    metadata = json.loads((directory / 'capture-probe.json').read_text())
    inputs.append((directory, metadata, 'capture-buffer-after.bin', False))
for directory in sorted((ROOT / 'locked-capture' / 'runs').iterdir()):
    status = json.loads((directory / 'result.json').read_text())
    if status.get('error') or not status.get('capture'):
        continue
    metadata = {'channel': status['channel'], 'receiver_enabled': True,
                'captures': [{'source_hypothesis': 'adc',
                              'start_bit_cleared': status['capture']['completed']}]}
    inputs.append((directory, metadata, 'after.bin', True))
for directory, metadata, filename, isolated in inputs:
    capture = metadata.get('captures', [{}])[0]
    raw = np.frombuffer((directory / filename).read_bytes(), dtype=np.int8).astype(float)
    lanes = raw.reshape(-1, 4)
    x = raw[::2] + 1j * raw[1::2]
    rec = {
        'run': directory.name, 'channel': metadata['channel'],
        'driver_quiesced_capture': isolated,
        'source_path': str((directory / filename).relative_to(ROOT)),
        'center_frequency_hz': (2407 + 5 * metadata['channel']) * 1_000_000,
        'source_hypothesis': capture.get('source_hypothesis'),
        'receiver_enabled': metadata['receiver_enabled'],
        'capture_completed': capture.get('start_bit_cleared'),
        'sample_rate_hz': None,
        'encoding': 'HYPOTHESIS: consecutive signed bytes are interleaved complex components; orientation unverified',
        'byte_count': len(raw), 'hypothesized_complex_count': len(x),
        'lane_stddev': np.std(lanes, axis=0).tolist(),
        'fraction_abs_byte_at_least_120': float(np.mean(np.abs(raw) >= 120)),
        'repetition_hypotheses': [repetition(x, lag) for lag in (8, 16, 32, 64, 128)],
        'protocol_decoded': False,
    }
    records.append(rec)
    if rec['capture_completed'] and rec['receiver_enabled'] and rec['source_hypothesis'] == 'adc':
        valid.append((rec, raw, x))

# Prefer the latest isolated capture per channel for the visual comparison.
isolated_by_channel = {rec['channel']: (rec, raw, x) for rec, raw, x in valid
                       if rec['driver_quiesced_capture']}
if isolated_by_channel:
    valid = [isolated_by_channel[channel] for channel in sorted(isolated_by_channel)]
fig, axes = plt.subplots(2, 2, figsize=(12, 7.5), layout='constrained')
colors = ['#206d9c', '#c15e24', '#39835d']
csv_rows = []
for (record, raw, x), color in zip(valid, colors):
    label = f"Channel {record['channel']}"
    axes[0, 0].plot(np.real(x[:512]), color=color, label=label, linewidth=.8, alpha=.8)
    centers, counts = np.unique(raw, return_counts=True)
    axes[0, 1].plot(centers, counts / len(raw), color=color, label=label, linewidth=1)
    frequency, power = spectrum(x - x.mean())
    axes[1, 0].plot(frequency, power, color=color, label=label)
    for f, p in zip(frequency, power):
        csv_rows.append([record['channel'], f, p])
    axes[1, 1].plot([r['lag'] for r in record['repetition_hypotheses']],
                    [r['maximum'] for r in record['repetition_hypotheses']],
                    marker='o', color=color, label=label)

axes[0, 0].set(title='Candidate component waveform', xlabel='Hypothesized sample index', ylabel='Signed-byte value')
axes[0, 1].set(title='Observed byte-level distribution', xlabel='Signed-byte value', ylabel='Fraction of bytes')
axes[1, 0].set(title='Candidate spectrum — sample clock unknown', xlabel='Normalized offset (cycles / hypothesized sample)', ylabel='Relative power (dB)', ylim=(-70, 3))
axes[1, 1].set(title='Repetition search — not protocol identification', xlabel='Lag (hypothesized samples)', ylabel='Maximum normalized correlation', ylim=(0, 1.05))
for ax in axes.flat:
    ax.grid(alpha=.18)
    ax.legend(frameon=False)
fig.suptitle('RT3290 receiver-dependent snapshots\nInterleaved complex-byte interpretation is unverified; no Hz scale or decoded protocol', fontsize=13)
fig.savefig(ROOT / 'waveform-spectrum.png', dpi=160)
plt.close(fig)
with (ROOT / 'candidate-spectrum.csv').open('w') as out:
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['channel', 'normalized_offset_cycles_per_hypothesized_sample', 'power_db_relative_to_peak'])
    writer.writerows(csv_rows)
(ROOT / 'signal-analysis.json').write_text(json.dumps(records, indent=2) + '\n')
for record in records:
    print('channel', record['channel'], 'source', record['source_hypothesis'],
          'completed', record['capture_completed'], 'repetition maxima',
          [(r['lag'], round(r['maximum'], 3)) for r in record['repetition_hypotheses']])
