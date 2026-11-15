# SPDX-License-Identifier: MIT
"""Summarize existing aggregate evidence read-only; never call live collectors."""
from collections import Counter
import json
from pathlib import Path

from experiment import HERE, save, sha256


def main():
    root = HERE.parents[1]
    names = ['hardware/streams-baseline.json', 'sessions/packet-health-and-rates.json',
             'monitor-test.json', 'radio_observatory.py']
    inputs = {name: sha256((root / name).read_bytes()) for name in names}
    baseline = json.loads((root / names[0]).read_text())
    session = json.loads((root / names[1]).read_text())
    phy = next(p for p in baseline['phys'] if p['driver_module'] == 'rt2800pci')
    counts, rates = Counter(), Counter()
    for observation in session['observations']:
        counts.update(observation['packet_counts'])
        rates.update(observation['valid_legacy_rate_histogram_mbps'])
    save(HERE / 'results' / 'recorded-summary.json', {
        'schema': 'rt3290-backscatter-recorded-summary-v1',
        'kind': 'reanalysis_of_existing_aggregate_evidence', 'inputs_sha256': inputs,
        'tool_sha256': sha256(Path(__file__).read_bytes()),
        'reproduce': 'python3 tracks/backscatter/summarize_recorded.py',
        'baseline_observed_at': baseline['observed_at'], 'pci': baseline['pci']['wifi'],
        'internal_adapter_state': baseline['internal_adapter_state'],
        'rt3290_phy': phy['phy'],
        'baseline_advertises_1mbps': '* 1.0 Mbps' in phy['capabilities']['stdout'],
        'baseline_advertises_monitor': '* monitor' in phy['capabilities']['stdout'],
        'observation_windows': len(session['observations']), 'counts': dict(counts),
        'driver_fcs_flag_clear_rate_histogram_mbps': dict(rates),
        'known_backscatter_packets_verified': 0,
        'limits': [
            'Root collector labels absence of the bad-FCS flag as valid_fcs_records.',
            'Aggregate records omit frame bodies and do not permit FCS recomputation or known-message checks.',
            'Reported packet RSSI is not continuous RSSI sampling or CSI.',
            'These are earlier observations, not new hardware inventory or live reception.']})


if __name__ == '__main__':
    main()
