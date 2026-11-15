#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Summarize preserved observatory data read-only; do not relabel it as sensing."""
import hashlib
import json
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[2]


def main():
    relative = 'sessions/packet-health-and-rates.json'
    data = (ROOT / relative).read_bytes()
    rows = json.loads(data)['observations']
    signals = [r['packet_rssi_median_dbm'] for r in rows if r['packet_rssi_median_dbm'] is not None]
    valid = [r for r in rows if r['valid'] and r['active_ms'] > 0 and 0 <= r['busy_ms'] <= r['active_ms']]
    active, busy = sum(r['active_ms'] for r in valid), sum(r['busy_ms'] for r in valid)
    print(json.dumps({
        'schema': 'sensing-historical-observatory-summary-v1',
        'evidence_kind': 'previously_recorded_driver_metadata',
        'input': relative, 'input_sha256': hashlib.sha256(data).hexdigest(),
        'upstream_collector': 'radio_observatory.py',
        'upstream_collector_sha256': hashlib.sha256((ROOT / 'radio_observatory.py').read_bytes()).hexdigest(),
        'tool_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'radio': 'RT3290 / rt2800pci (recorded session provenance; not inferred from RSSI)',
        'primary_frequencies_mhz': sorted(set(r['center_mhz'] for r in rows)),
        'observations': len(rows), 'valid_counter_windows': len(valid),
        'total_active_ms': active, 'total_busy_ms': busy,
        'weighted_busy_percent': 100 * busy / active if active else None,
        'median_of_window_rssi_medians_dbm': statistics.median(signals) if signals else None,
        'window_rssi_medians_range_dbm': [min(signals), max(signals)] if signals else None,
        'received_records': sum(r['packet_counts'].get('received_records', 0) for r in rows),
        'bad_fcs_flagged_records': sum(r['packet_counts'].get('bad_fcs', 0) for r in rows),
        'upstream_labeled_valid_fcs_records': sum(r['packet_counts'].get('valid_fcs_records', 0) for r in rows),
        'rssi_population': 'All parsed packets including bad-FCS-flagged records; no per-peer identity in stored aggregates',
        'fcs_validation': 'Upstream label means bad-FCS flag absent. No CRC recomputed here; packet bytes are unavailable.',
        'position_m': None, 'motion_label': None, 'phase_coherence': None, 'sample_rate_hz': None,
        'conclusion': 'Historical channel activity and mixed-packet RSSI only; no motion, CSI, multipath or location result.'
    }, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
