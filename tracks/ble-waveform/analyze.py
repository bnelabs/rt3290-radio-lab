# SPDX-License-Identifier: GPL-2.0-only
"""Reproduce BLE first-pass evidence entirely offline, writing only this track."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

import numpy as np

TRACK = Path(__file__).resolve().parent
ROOT = TRACK.parents[1]
sys.path.insert(0, str(ROOT))
from snapshot_format import decode_snapshot, validate_probe_header
from waveform_layout import layouts
from ble import crc24, encode, decode_at, scan_bits, whitening
from gfsk import synthesize, demodulate

RATES = (20_000_000, 40_000_000, 80_000_000)
CHANNELS = {2402: 37, 2426: 38, 2480: 39}
CFO_GRID = (-150000, -75000, 0, 75000, 150000)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def provenance():
    paths = [TRACK / p for p in ('ble.py', 'gfsk.py', 'analyze.py', 'receive.py', 'known-vectors.json', 'references.json', 'tests/test_ble.py', 'requirements.txt')]
    paths += [ROOT / 'snapshot_format.py', ROOT / 'waveform_layout.py']
    return {'python': platform.python_version(), 'numpy': np.__version__,
            'baseline_commit': 'af1870cddc0ea3c090f2a6d25e50953137b3542e',
            'tool_sha256': {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in paths},
            'command': 'python tracks/ble-waveform/analyze.py --output tracks/ble-waveform/results/first-pass.json',
            'hardware_access': False}


def synthetic_results(vector):
    pdu = bytes.fromhex(vector['pdu_hex'])
    published = list(map(int, vector['complete_packet_bits']))
    assert encode(pdu, 38) == published
    assert crc24(pdu).hex() == vector['crc_hex']
    assert decode_at(published, 38)['pdu_hex'] == pdu.hex()
    for channel, expected in vector['whitening_first_64'].items():
        assert ''.join(map(str, whitening([0] * 64, int(channel)))) == expected
    corrupted = []
    for bit in range(len(published)):
        damaged = published.copy(); damaged[bit] ^= 1
        corrupted.append(not scan_bits(damaged, 38)['valid_frames'])
    trials = []
    # Same packet content independently verified above; other channel encodings
    # are generated locally. These are not independent RF measurements.
    for channel in (37, 38, 39):
        for snr in (None, 18, 12, 6, 0, -6):
            for cfo in (-120000, 0, 120000):
                for seed in range(3):
                    x = synthesize(encode(pdu, channel), sps=8, cfo_hz=cfo,
                                   snr_db=snr, seed=seed, timing_samples=5,
                                   conjugate=bool(seed % 2))
                    found = demodulate(x, 8, channel)
                    trials.append({'channel': channel, 'snr_db_per_complex_sample': snr,
                                   'cfo_hz': cfo, 'seed': seed, 'conjugated': bool(seed % 2),
                                   'timing_samples': 5, 'sps': 8,
                                   'expected_pdu_recovered': any(f['pdu_hex'] == pdu.hex() for f in found['valid_frames']),
                                   'unexpected_frame_count': sum(f['pdu_hex'] != pdu.hex() for f in found['valid_frames'])})
    grouped = []
    for snr in (None, 18, 12, 6, 0, -6):
        group = [r for r in trials if r['snr_db_per_complex_sample'] == snr]
        grouped.append({'snr_db_per_complex_sample': snr, 'trials': len(group),
                        'expected_pdu_recovered': sum(r['expected_pdu_recovered'] for r in group),
                        'unexpected_frame_count': sum(r['unexpected_frame_count'] for r in group)})
    negatives = []
    rng = np.random.default_rng(3290)
    for seed in range(20):
        x = rng.normal(size=4096) + 1j * rng.normal(size=4096)
        negatives.append({'kind': 'complex_awgn', 'trial': seed,
                          'valid_frame_count': len(demodulate(x, 8, 38)['valid_frames'])})
    damaged = published.copy(); damaged[100] ^= 1
    for name, x, channel in (
            ('bad_crc_gfsk', synthesize(damaged), 38),
            ('wrong_channel', synthesize(published), 37),
            ('constant', np.ones(4096), 38),
            ('zero', np.zeros(4096), 38),
            ('four_sample_repetition', np.tile([1, 1j, -1, -1j], 1024), 38)):
        negatives.append({'kind': name, 'valid_frame_count': len(demodulate(x, 8, channel)['valid_frames'])})
    # Ensure the corpus-sized receiver path can find a complete fixture at every
    # rate when enough samples fit. Byte packing is not claimed by this control.
    capacity_controls = []
    for samples in (8192, 16384):
        for rate in RATES:
            sps = rate // 1_000_000
            packet = synthesize(published, sps=sps, snr_db=18, seed=rate)
            x = rng.normal(size=samples) * .01 + 1j * rng.normal(size=samples) * .01
            fits = len(packet) + 7 <= samples
            if fits:
                x[7:7 + len(packet)] += packet
            result = demodulate(x, sps, 38)
            recovered = any(f['pdu_hex'] == pdu.hex() for f in result['valid_frames'])
            assert recovered == fits
            capacity_controls.append({'samples': samples, 'assumed_rate_hz': rate,
                                      'reference_with_guards_fits': fits,
                                      'reference_inserted': fits, 'recovered': recovered})
    assert all(corrupted) and all(r['valid_frame_count'] == 0 for r in negatives)
    return {'evidence_type': 'published bits plus synthetic-only waveforms',
            'published_complete_packet_matches': True, 'published_crc_matches': True,
            'published_whitening_channels_match': [37, 38, 39],
            'single_bit_corruptions_rejected': sum(corrupted), 'single_bit_corruptions_tested': len(corrupted),
            'model': {'symbol_rate_hz': 1_000_000, 'bt': .5, 'h': .5, 'sps': 8,
                      'awgn_snr_definition': 'unit signal power / mean complex noise power per sample',
                      'gaussian_half_span_symbols': 2, 'clock_drift_ppm': 0,
                      'multipath': False, 'cfo_grid_hz': list(CFO_GRID)},
            'grouped_trials': grouped, 'trials': trials, 'negative_controls': negatives,
            'corpus_sized_insertion_controls': capacity_controls}


def corpus_results():
    records = []
    for meta in sorted((ROOT / 'rf-probe-runs').glob('*/result.json')):
        metadata = json.loads(meta.read_text())
        nominal = metadata['nominal_probe_mhz']
        if nominal not in CHANNELS:
            continue
        record = {'metadata_path': str(meta.relative_to(ROOT)), 'metadata_sha256': digest(meta.read_bytes()),
                  'nominal_frequency_hypothesis_mhz': nominal, 'assumed_channel_index': CHANNELS[nominal],
                  'actual_receive_frequency_hz': None, 'sample_rate_hz': None,
                  'iq_encoding': None, 'time_ordering': None, 'gain': None, 'receive_passband_hz': None,
                  'capture_completed': bool(metadata.get('capture', {}).get('completed')),
                  'rt3290_ble_reception_established': False}
        if not record['capture_completed']:
            record['not_searched_reason'] = 'No completed after-buffer; hardware trial failed'
            records.append(record)
            continue
        raw_path, snapshot_path = meta.with_name('after.bin'), meta.with_name('snapshot.bin')
        raw, snapshot = raw_path.read_bytes(), snapshot_path.read_bytes()
        header, _, after = decode_snapshot(snapshot)
        validate_probe_header(header)
        assert header[32] == nominal and after == raw
        assert digest(raw) == metadata['capture']['after_sha256']
        record.update({'input_path': str(raw_path.relative_to(ROOT)), 'input_bytes': len(raw),
                       'input_sha256': digest(raw), 'snapshot_sha256': digest(snapshot),
                       'hypotheses': []})
        for layout, x in layouts(raw).items():
            for rate in RATES:
                found = demodulate(x, rate // 1_000_000, CHANNELS[nominal])
                record['hypotheses'].append(dict(found, layout=layout,
                    assumed_sample_rate_hz=rate, assumed_samples=len(x),
                    assumed_duration_us=len(x) / rate * 1e6,
                    minimum_supported_frame_fits=len(x) / rate >= 128e-6,
                    maximum_supported_frame_fits=len(x) / rate >= 376e-6))
        # Multiple rates/layouts/timing/CFO paths are not independent trials.
        record['valid_frame_hypothesis_count'] = sum(r['valid_frame_hypothesis_count'] for r in record['hypotheses'])
        records.append(record)
    summary = {'nominal_trials': len(records), 'completed_buffers_searched': sum(r['capture_completed'] for r in records),
               'layout_rate_hypotheses': sum(len(r.get('hypotheses', [])) for r in records),
               'demodulation_attempts': sum(h['demodulation_attempts'] for r in records for h in r.get('hypotheses', [])),
               'exact_sync_candidates': sum(h['sync_candidates'] for r in records for h in r.get('hypotheses', [])),
               'crc_valid_frame_hypotheses': sum(r.get('valid_frame_hypothesis_count', 0) for r in records)}
    return {'evidence_type': 'recorded device memory, interpreted under unverified hypotheses',
            'assumed_rates_hz': list(RATES), 'layout_source': 'waveform_layout.layouts (12 signed-byte word permutations + 2 halfword lanes)',
            'chronology': 'linear file order only; no circular unwrap, lane delay, reversal or unknown pointer units inferred',
            'cfo_grid_hz': list(CFO_GRID), 'summary': summary, 'records': records,
            'negative_result_means': 'No accepted frames in this bounded search; does not establish absence of BLE or a hardware capability limit.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=TRACK / 'results/first-pass.json')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(TRACK):
        parser.error('Output must remain under tracks/ble-waveform')
    vector = json.loads((TRACK / 'known-vectors.json').read_text())
    result = {'schema': 'rt3290-ble-waveform-first-pass-v1', 'provenance': provenance(),
              'synthetic': synthetic_results(vector), 'corpus': corpus_results()}
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'synthetic': result['synthetic']['grouped_trials'],
                      'corpus': result['corpus']['summary']}, indent=2))


if __name__ == '__main__':
    main()
