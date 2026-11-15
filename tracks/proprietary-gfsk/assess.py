# SPDX-License-Identifier: GPL-2.0-only
"""Offline corpus inventory and conditional ESB timing/passband calculations."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

from esb import decode_at, encode

TRACK = Path(__file__).resolve().parent
ROOT = TRACK.parents[1]
sys.path.insert(0, str(ROOT))
from snapshot_format import decode_snapshot


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def timing_case(bytes_per_sample, sample_rate, bitrate, payload_bytes, guard_us=20):
    samples = 32768 // bytes_per_sample
    duration_us = samples / sample_rate * 1e6
    frame_bits = 8 + 5 * 8 + 9 + payload_bytes * 8 + 16
    frame_us = frame_bits / bitrate * 1e6
    return {'assumed_bytes_per_complex_sample': bytes_per_sample,
            'assumed_sample_rate_hz': sample_rate, 'assumed_bitrate': bitrate,
            'assumed_contiguous_complex_samples': samples, 'payload_bytes': payload_bytes,
            'frame_bits': frame_bits, 'frame_airtime_us': frame_us,
            'assumed_buffer_duration_us': duration_us, 'assumed_guard_total_us': guard_us,
            'entire_frame_and_guard_fits': frame_us + guard_us <= duration_us,
            'ideal_full_frame_phase_fraction_at_1ms_period': max(0, min(1, (duration_us - frame_us - guard_us) / 1000)),
            'sample_clock_or_layout_measured': False}


def channel_case(wifi_channel, nrf_channel, target_width_mhz=2):
    offset = 2400 + nrf_channel - (2407 + 5 * wifi_channel)
    return {'stock_wifi_channel': wifi_channel, 'nominal_stock_center_mhz': 2407 + 5 * wifi_channel,
            'nrf_rf_ch': nrf_channel, 'nrf_nominal_center_mhz': 2400 + nrf_channel,
            'nominal_offset_mhz': offset, 'assumed_target_width_mhz': target_width_mhz,
            'assumed_ideal_receive_width_mhz': 20,
            'fits_ideal_window': abs(offset) + target_width_mhz / 2 <= 10,
            'physical_receive_passband_hz': None, 'actual_center_measured_hz': None}


def calculate():
    inventory = []
    for base in ('locked-capture/runs', 'rf-probe-runs'):
        for path in sorted((ROOT / base).glob('*/result.json')):
            data = json.loads(path.read_text())
            after = path.with_name('after.bin')
            entry = {'result_path': str(path.relative_to(ROOT)), 'result_sha256': digest(path),
                     'channel': data.get('channel'), 'nominal_probe_mhz': data.get('nominal_probe_mhz'),
                     'capture_completed': bool(data.get('capture', {}).get('completed')),
                     'receiver_iq_or_protocol_validated': False}
            if after.exists():
                snapshot = path.with_name('snapshot.bin')
                _, _, parsed_after = decode_snapshot(snapshot.read_bytes())
                if parsed_after != after.read_bytes() or len(parsed_after) != 32768:
                    raise ValueError(f'Snapshot/after mismatch: {path}')
                if data['capture'].get('after_sha256') != digest(after):
                    raise ValueError(f'Recorded hash mismatch: {path}')
                entry.update(after_path=str(after.relative_to(ROOT)), after_sha256=digest(after),
                             after_bytes=after.stat().st_size, snapshot_sha256=digest(snapshot))
            inventory.append(entry)
    address = bytes.fromhex('c2a739d46b')
    payload = bytes.fromhex('0011aa55')
    bits = encode(address, payload, 0, True, 16)
    # This is a generated hard-bit fixture, not a recording or an RF waveform.
    (TRACK / 'synthetic-short-frame.bits').write_text(bits + '\n')
    source_paths = sorted(TRACK.glob('*.py')) + sorted((TRACK / 'tests').glob('*.py'))
    source_paths += [TRACK / p for p in ('vectors.json', 'references.json')]
    source_paths += [ROOT / p for p in ('snapshot_format.py', 'locked-capture/supervise_capture.py',
                                     'LAYOUT_RESEARCH.md', 'TUNING_PROBES.md')]
    return {'schema': 'rt3290-proprietary-esb-first-pass-v1',
            'evidence_kind': 'offline-independent-vectors-synthetic-hard-bits-and-conditional-calculations',
            'new_hardware_experiment': False, 'rt3290_esb_reception_demonstrated': False,
            'unknowns': {'sample_rate_hz': None, 'physical_iq_layout': None,
                         'time_ordering': None, 'gain': None, 'physical_passband_hz': None},
            'source_files_sha256': {str(p.relative_to(ROOT)): digest(p) for p in source_paths},
            'reproduce': 'python3 tracks/proprietary-gfsk/assess.py',
            'synthetic_short_frame': {'bits_file': 'synthetic-short-frame.bits',
                                      'file_sha256': digest(TRACK / 'synthetic-short-frame.bits'),
                                      'frame': asdict(decode_at(bits, 0, address, 16, payload))},
            'recorded_capture_inventory': inventory,
            'recorded_capture_count': len(inventory),
            'completed_recorded_capture_count': sum(r['capture_completed'] for r in inventory),
            'raw_recording_protocol_search_performed': False,
            'channel_cases': [channel_case(wifi, nrf) for wifi in (1, 6, 11) for nrf in (12, 37, 62, 2, 26, 80)],
            'timing_cases': [timing_case(bps, fs, bitrate, payload_length)
                             for bps in (2, 4) for fs in (20_000_000, 40_000_000, 80_000_000)
                             for bitrate in (250_000, 1_000_000, 2_000_000) for payload_length in (4, 32)],
            'assumptions': ['32768 bytes are an uninterrupted capture with no gaps or circular seam inside the frame.',
                            '2 bytes/sample means interleaved signed 8-bit I/Q, unverified.',
                            '4 bytes/sample means one complex stream per word, also unverified; does not assert lane timing.',
                            '20/40/80 MS/s are scenarios, not clock measurements.',
                            '20 MHz ideal rectangular receive window and 2 MHz nominal target width; not measured filters.',
                            '1 ms periodic packet starts and uniform capture phase; not synchronized by supervisor wall time.',
                            '10 us guard before plus 10 us after frame; no rate drift, multipath, clipping or interfering packets.']}


def main():
    result = calculate()
    (TRACK / 'results/assessment.json').write_text(json.dumps(result, indent=2) + '\n')
    print(f"Inventoried {result['recorded_capture_count']} records; {result['completed_recorded_capture_count']} complete snapshots.")
    print('Wrote conditional timing/channel models and a synthetic 105-bit frame. No raw recording was decoded.')


if __name__ == '__main__':
    main()
