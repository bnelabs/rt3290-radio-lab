# SPDX-License-Identifier: GPL-2.0-only
"""Read-only corpus integrity/eligibility inspection; no uncalibrated RF search."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

TRACK = Path(__file__).resolve().parent
ROOT = TRACK.parents[1]
sys.path.insert(0, str(ROOT))
from snapshot_format import decode_snapshot
from phy802154 import snapshot_budget


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inspect(root=ROOT):
    records = []
    excluded = []
    for path in sorted((root / 'capture-runs').glob('*/capture-probe.json')):
        meta = json.loads(path.read_text())
        capture = meta['captures'][0]
        raw = path.with_name('capture-buffer-after.bin').read_bytes()
        if sha(raw) != capture['after_sha256']:
            raise ValueError(f'Preserved buffer hash mismatch: {path}')
        eligible = bool(meta['receiver_enabled'] and capture.get('start_bit_cleared')
                        and capture.get('source_hypothesis') == 'adc')
        records.append(_record(root, path, path.with_name('capture-buffer-after.bin'), raw,
                       eligible, meta['channel'], None, None, 'legacy'))
    for corpus in ('locked-capture/runs', 'rf-probe-runs'):
        for path in sorted((root / corpus).glob('*/result.json')):
            meta = json.loads(path.read_text())
            if not meta.get('capture', {}).get('completed'):
                excluded.append({'metadata_path': str(path.relative_to(root)),
                                 'metadata_sha256': sha(path.read_bytes()),
                                 'reason': 'No completed snapshot; failed trial, not negative RF evidence'})
                continue
            raw = path.with_name('after.bin').read_bytes()
            snapshot_path = path.with_name('snapshot.bin')
            header, before, after = decode_snapshot(snapshot_path.read_bytes())
            if (after != raw or before != path.with_name('before.bin').read_bytes()
                    or not header[10] or sha(raw) != meta['capture']['after_sha256']):
                raise ValueError(f'Snapshot or recorded hash mismatch: {path}')
            records.append({**_record(root, path, path.with_name('after.bin'), raw,
                           True, meta['channel'], meta.get('nominal_probe_mhz'),
                           meta.get('adc_bits_requested'), corpus),
                           'snapshot_path': str(snapshot_path.relative_to(root)),
                           'snapshot_sha256': sha(snapshot_path.read_bytes())})
    return {
        'schema': 'zigbee-thread-corpus-eligibility-v1',
        'meaning': 'Recorded memory integrity and conditional duration only; no RF demodulation attempted.',
        'reproduce': 'python3 tracks/zigbee-thread/inspect_corpus.py --output tracks/zigbee-thread/results/corpus-inspection.json',
        'source_sha256': {name: sha((TRACK / name).read_bytes())
                          for name in ('inspect_corpus.py', 'phy802154.py')},
        'shared_decoder_sha256': sha((root / 'snapshot_format.py').read_bytes()),
        'recorded_base_commit': 'af1870cddc0ea3c090f2a6d25e50953137b3542e',
        'buffer_count': len(records),
        'completed_receiver_adc_buffer_count': sum(r['completed_receiver_adc_buffer'] for r in records),
        'failed_trials_excluded': excluded,
        'sample_rate_hz': None, 'iq_layout': None, 'chronology': None,
        'gain': None, 'receive_passband_hz': None,
        'decoded_rt3290_packets': None,
        'reason_no_rf_decode_attempt': 'No calibrated sample clock, I/Q packing, chronology, passband, or known-signal capture exists. Arbitrary byte-to-chip slicing cannot test reception.',
        'conditional_snapshot_budgets': [snapshot_budget(bytes_per_complex=packing, assumed_rate_hz=rate)
                                       for packing in (2, 4)
                                       for rate in (4_000_000, 8_000_000, 16_000_000, 20_000_000, 40_000_000)],
        'records': records,
    }


def _record(root, meta_path, path, raw, eligible, channel, nominal, adc, corpus):
    if len(raw) != 32768:
        raise ValueError(f'Unexpected memory-buffer size: {path}')
    levels = Counter(raw)
    return {'source_path': str(path.relative_to(root)), 'sha256': sha(raw),
            'metadata_path': str(meta_path.relative_to(root)),
            'metadata_sha256': sha(meta_path.read_bytes()), 'bytes': len(raw),
            'corpus': corpus, 'completed_receiver_adc_buffer': eligible,
            'recorded_wifi_channel': channel, 'nominal_probe_mhz_hypothesis': nominal,
            'adc_bits_requested': adc, 'distinct_raw_byte_values': len(levels),
            'fraction_low_three_bits_zero': sum(c for b, c in levels.items() if b & 7 == 0) / len(raw),
            'actual_receive_frequency_hz': None, 'known_transmitted_content': None,
            'full_ppdu_opportunity_established': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = inspect()
    encoded = json.dumps(result, indent=2) + '\n'
    if args.output:
        # Track-owned output only. Recorded corpus files are always read-only.
        destination = args.output.resolve()
        if not destination.is_relative_to(TRACK):
            parser.error('Output must be inside tracks/zigbee-thread/')
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(encoded)
    print(json.dumps({k: result[k] for k in ('buffer_count', 'completed_receiver_adc_buffer_count',
                                          'decoded_rt3290_packets', 'sample_rate_hz')}, indent=2))


if __name__ == '__main__':
    main()
