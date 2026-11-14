# SPDX-License-Identifier: GPL-2.0-only
"""Show observed effects of the reversible BBP3 receive-precision experiment."""
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
trials = []
for directory in sorted((ROOT / 'locked-capture/runs').iterdir()):
    record = json.loads((directory / 'result.json').read_text())
    capture = record.get('capture', {})
    if 'bbp3_selected' not in capture or not capture.get('completed'):
        continue
    data = (directory / 'after.bin').read_bytes()
    values = np.frombuffer(data, dtype=np.int8).astype(int)
    trials.append(({'run': directory.name, 'adc_bits_requested': record['adc_bits_requested'],
                    'bbp3_before': capture['bbp3_before'], 'bbp3_selected': capture['bbp3_selected'],
                    'distinct_byte_values': len(set(data)),
                    'fraction_low_three_bits_zero': sum((v & 7) == 0 for v in data) / len(data),
                    'sample_clock_hz': None, 'physical_iq_encoding_verified': False}, values))
if len(trials) < 3:
    raise SystemExit('Need native / forced-eight-bit / native control evidence.')
fig, axes = plt.subplots(1, 2, figsize=(12, 4.7), layout='constrained')
colors = ['#39835d', '#b66b30', '#206d9c']
for (record, values), color in zip(trials[-3:], colors):
    label = f"{'Forced eight-bit' if record['adc_bits_requested'] else 'Native'}: {record['distinct_byte_values']} observed levels"
    centers, counts = np.unique(values, return_counts=True)
    axes[0].plot(centers, counts / len(values), color=color, label=label)
    axes[1].plot(values[:256], color=color, label=label, alpha=.7, linewidth=.8)
axes[0].set(title='Observed byte distribution', xlabel='Signed-byte value', ylabel='Fraction of bytes')
axes[1].set(title='Recorded bytes — not calibrated voltage', xlabel='Byte index', ylabel='Signed-byte value')
for ax in axes:
    ax.grid(alpha=.2)
    ax.legend(frameon=False, fontsize=8)
fig.suptitle('Reversible receiver precision experiment\nBBP3: stock mode → cleared mode bits → stock driver restored; sample clock/IQ mapping remain unknown')
fig.savefig(ROOT / 'precision-results.png', dpi=160)
(ROOT / 'precision-analysis.json').write_text(json.dumps([r for r, _ in trials], indent=2) + '\n')
print(json.dumps([r for r, _ in trials], indent=2))
