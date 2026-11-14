# SPDX-License-Identifier: GPL-2.0-only
"""Summarize actual probe results without inferring RF reception or sample Hz."""
from collections import Counter
import json
import math
from pathlib import Path
import statistics

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent


def main():
    records = []
    for path in sorted((ROOT / 'rf-probe-runs').glob('*/result.json')):
        data = json.loads(path.read_text())
        capture = data.get('capture', {})
        diag = data.get('failed_probe_diagnostics', {})
        recovery = data['recovery']
        item = {
            'source': str(path.relative_to(ROOT)),
            'nominal_frequency_hypothesis_mhz': data['nominal_probe_mhz'],
            'actual_receive_frequency_hz': None,
            'capture_completed': bool(capture.get('completed')),
            'helper_error': data.get('error'),
            'diagnostics_preserved': bool(diag),
            'calibration_request_self_cleared': data.get('probe', diag).get('calibration_request_self_cleared'),
            'calibration_bit_is_not_rf_lock': True,
            'selected_tuning_readback': data.get('probe', diag).get('selected_rf8_rf9_rf11'),
            'register_restore_verified': data.get('probe', diag).get('register_restore_verified'),
            'stock_driver_recovered': bool(recovery.get('helper_unloaded') and recovery.get('driver_rebound')
                                           and recovery.get('management_restored') and not recovery.get('capture_module_present')),
            'sample_clock_hz': None, 'iq_encoding_verified': False,
            'new_band_signal_identified': False,
        }
        if capture.get('completed'):
            raw = path.with_name('after.bin').read_bytes()
            counts = Counter(raw)
            signed = [value if value < 128 else value - 256 for value in raw]
            item['buffer_statistics'] = {
                'bytes': len(raw), 'distinct_byte_values': len(counts),
                'signed_byte_standard_deviation': statistics.pstdev(signed),
                'byte_entropy_bits': -sum((n / len(raw)) * math.log2(n / len(raw)) for n in counts.values()),
                'fraction_low_three_bits_zero': sum(n for value, n in counts.items() if value & 7 == 0) / len(raw),
                'meaning': 'Device-memory byte statistics; not calibrated signal power or evidence of protocol reception.',
            }
        records.append(item)
    if not records:
        raise SystemExit('No preserved RF probes.')
    groups = []
    for nominal in sorted(set(r['nominal_frequency_hypothesis_mhz'] for r in records)):
        selected = [r for r in records if r['nominal_frequency_hypothesis_mhz'] == nominal]
        groups.append({
            'nominal_frequency_hypothesis_mhz': nominal, 'trials': len(selected),
            'completed_snapshots': sum(r['capture_completed'] for r in selected),
            'helper_errors': sum(bool(r['helper_error']) for r in selected),
            'known_calibration_self_clears': sum(r['calibration_request_self_cleared'] is True for r in selected),
            'stock_driver_recovered_all_trials': all(r['stock_driver_recovered'] for r in selected),
            'actual_receive_frequency_hz': None, 'new_band_signal_identified': False,
        })
    result = {'schema': 'rt3290-rf-probes-v1',
              'meaning': 'Actual hardware register/capture outcomes. Nominal frequencies are extrapolated setting labels.',
              'trials': records, 'by_nominal_setting': groups,
              'trial_count': len(records), 'completed_snapshot_count': sum(r['capture_completed'] for r in records),
              'new_band_reception_demonstrated': False}
    (ROOT / 'results/rf-probe-analysis.json').write_text(json.dumps(result, indent=2) + '\n')
    fig, ax = plt.subplots(figsize=(11.5, 5.5), layout='constrained')
    labels = [str(g['nominal_frequency_hypothesis_mhz']) for g in groups]
    completed = [100 * g['completed_snapshots'] / g['trials'] for g in groups]
    ax.bar(labels, completed, color='#346c8a', label='Completed memory snapshot')
    ax.bar(labels, [100 - p for p in completed], bottom=completed, color='#bc783c', label='Helper I/O error; stock rebind recovered')
    for i, group in enumerate(groups):
        ax.text(i, 103, f'{group["completed_snapshots"]}/{group["trials"]}', ha='center', fontsize=9)
    ax.set(ylim=(0, 125), yticks=[0, 25, 50, 75, 100], ylabel='Fraction of trials (%)',
           xlabel='Nominal MHz hypotheses from RF8/RF9 — actual RF frequency unverified',
           title='RT3290 tuning probes: snapshot completion does not prove reception\n'
                 'Labels above bars show completed / total trials; no out-of-band signal identified')
    ax.legend(loc='upper center', bbox_to_anchor=(.5, 1.02), ncol=2, frameon=False, fontsize=9)
    ax.grid(axis='y', alpha=.15)
    fig.savefig(ROOT / 'rf-probe-results.png', dpi=160)
    plt.close(fig)
    print(json.dumps(groups, indent=2))
    print(f'{result["trial_count"]} trials, {result["completed_snapshot_count"]} completed snapshots; no calibrated new-band reception.')


if __name__ == '__main__':
    main()
