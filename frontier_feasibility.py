# SPDX-License-Identifier: GPL-2.0-only
"""Offline engineering models for frontier radio experiments, not measurements.

No root, network, sysfs, radio configuration, or kernel-module operations.
Unknown sample clock, IQ packing, and physical passband stay explicitly unknown.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
C = 299_792_458
BUFFER_BYTES = 32_768
RAW_TESTED_CHANNELS = (1, 6, 11)


def channel_plan(protocol, channel, center_mhz):
    candidates = []
    for wifi_channel in range(1, 14):
        wifi_center = 2407 + 5 * wifi_channel
        offset = center_mhz - wifi_center
        candidates.append({
            'wifi_channel': wifi_channel, 'wifi_center_mhz': wifi_center,
            'protocol_offset_mhz': offset,
            'entire_nominal_2mhz_channel_inside_20mhz_window': abs(offset) + 1 <= 10,
            'raw_wrapper_accepts_channel': wifi_channel in RAW_TESTED_CHANNELS,
        })
    best = min(candidates, key=lambda item: abs(item['protocol_offset_mhz']))
    usable_raw = [item for item in candidates
                  if item['raw_wrapper_accepts_channel']
                  and item['entire_nominal_2mhz_channel_inside_20mhz_window']]
    return {
        'protocol': protocol, 'protocol_channel': channel,
        'protocol_center_mhz': center_mhz, 'nearest_wifi_center': best,
        'currently_accepted_raw_channels_with_nominal_fit': [i['wifi_channel'] for i in usable_raw],
        'physical_passband_verified': False, 'protocol_reception_demonstrated': False,
    }


def calculate():
    corpus = []
    for path in sorted((ROOT / 'locked-capture/runs').glob('*/result.json')):
        status = json.loads(path.read_text())
        after = path.with_name('after.bin').read_bytes()
        if len(after) != BUFFER_BYTES:
            raise ValueError(f'Unexpected capture size: {path.parent.name}')
        corpus.append({
            'path': str(path.relative_to(ROOT)), 'buffer_bytes': len(after),
            'capture_completed': bool(status.get('capture', {}).get('completed')),
        })
    # Eight-bit I plus eight-bit Q is a hypothesis, not an established format.
    assumed_complex_samples = BUFFER_BYTES // 2
    wavelength = C / 2.45e9
    cases = []
    for sample_rate in (20_000_000, 40_000_000, 80_000_000):
        duration = assumed_complex_samples / sample_rate
        cases.append({
            'assumed_sample_rate_hz': sample_rate,
            'hypothetical_duration_us': duration * 1e6,
            'ordinary_fft_frequency_bin_hz': 1 / duration,
            'monostatic_velocity_bin_m_s': wavelength / (2 * duration),
            'sample_rate_measured': False,
        })
    # Legacy non-connectable advertisement: preamble + AA + header + AdvA/AdvData + CRC.
    air_times = {
        'ble_1m_legacy_adv_6byte_payload_us': (1 + 4 + 2 + 6 + 3) * 8,
        'ble_1m_legacy_adv_37byte_payload_us': (1 + 4 + 2 + 37 + 3) * 8,
        'ieee802154_250k_5byte_ack_psdu_us': (4 + 1 + 1 + 5) * 8 / .25,
        'ieee802154_250k_127byte_psdu_us': (4 + 1 + 1 + 127) * 8 / .25,
    }
    plans = [channel_plan('BLE primary advertising', ch, freq)
             for ch, freq in ((37, 2402), (38, 2426), (39, 2480))]
    plans += [channel_plan('2.4 GHz IEEE 802.15.4', ch, 2405 + 5 * (ch - 11))
              for ch in range(11, 27)]
    return {
        'schema': 'rt3290-frontier-feasibility-v1',
        'meaning': 'Conditional engineering calculations and recorded-corpus inventory; no new RF experiment.',
        'unknowns': {
            'sample_rate_hz': None, 'iq_encoding_verified': False,
            'physical_passband_hz': None, 'continuous_raw_streaming': False,
            'phase_coherence_between_captures_verified': False,
        },
        'assumptions': {
            'bytes_per_complex_sample': 2,
            'channel_window': 'Ideal rectangular 20 MHz window with an entire nominal 2 MHz target channel inside; not a measured RF filter.',
            'actual_modulation_sidelobes': 'Not bounded by the nominal 2 MHz channel model.',
            'range_model': 'Ordinary monostatic delay resolution c/(2B); not estimation accuracy or a demonstrated radar.',
            'doppler_model': 'Ordinary coherent FFT bin spacing 1/T; not a universal estimator accuracy bound.',
        },
        'corpus': corpus,
        'snapshot_hypotheses': cases,
        'protocol_airtime_examples': air_times,
        'channel_plan': plans,
        'radar_models': [{
            'assumed_effective_bandwidth_hz': bandwidth,
            'monostatic_delay_resolution_m': C / (2 * bandwidth),
            'bistatic_total_path_length_resolution_m': C / bandwidth,
            'effective_bandwidth_measured': False,
        } for bandwidth in (20_000_000, 40_000_000)],
        'reference_geometry': {
            'carrier_hz': 2.45e9, 'wavelength_m': wavelength,
            'half_wavelength_m': wavelength / 2,
            'round_trip_delay_for_10cm_ns': .2 / C * 1e9,
            'monostatic_1m_s_doppler_hz': 2 / wavelength,
            'one_doppler_cycle_for_1m_s_ms': wavelength / 2 * 1e3,
        },
        'references_file': 'frontier-references.json',
    }


def plot_models(result, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(12, 5.8), layout='constrained')
    labels = ['Snapshot IF 20 MS/s', 'Snapshot IF 40 MS/s', 'Snapshot IF 80 MS/s',
              'BLE legacy advert, max', '802.15.4 short ACK', '802.15.4 max frame']
    times = [i['hypothetical_duration_us'] for i in result['snapshot_hypotheses']]
    times += [result['protocol_airtime_examples'][key] for key in (
        'ble_1m_legacy_adv_37byte_payload_us', 'ieee802154_250k_5byte_ack_psdu_us',
        'ieee802154_250k_127byte_psdu_us')]
    axes[0].barh(labels, times, color=['#346c8a'] * 3 + ['#a46833'] * 3)
    axes[0].invert_yaxis()
    axes[0].set(xlabel='Duration (microseconds, log scale)', xscale='log', xlim=(100, 10000),
                title='32 KiB buffer IF two bytes per complex sample')
    for index, value in enumerate(times):
        axes[0].text(value * 1.04, index, f'{value:,.1f}', va='center', fontsize=9)
    axes[0].grid(axis='x', alpha=.18)
    widths = [20, 40, 1690]
    resolution = [C / (2 * b * 1e6) for b in widths]
    names = ['IF 20 MHz usable', 'IF 40 MHz usable', 'WiTrack paper: 1.69 GHz']
    axes[1].barh(names, resolution, color=['#346c8a', '#346c8a', '#817b78'])
    axes[1].invert_yaxis()
    axes[1].set(xlabel='Ordinary monostatic delay resolution (m, log scale)',
                xscale='log', xlim=(.04, 18), title='c / (2B) — resolution differs from accuracy')
    for index, value in enumerate(resolution):
        axes[1].text(value * 1.07, index, f'{value:.3f} m', va='center', fontsize=9)
    axes[1].grid(axis='x', alpha=.18)
    fig.suptitle('Conditional engineering models — not measured RT3290 performance\n'
                 'Sample clock, IQ format and effective bandwidth remain unknown', fontsize=12)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'results/frontier-feasibility.json')
    parser.add_argument('--plot', action='store_true', help='Also render frontier-limits.png using matplotlib')
    args = parser.parse_args()
    result = calculate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    if args.plot:
        plot_models(result, ROOT / 'frontier-limits.png')
    print(f'Inventoried {len(result["corpus"])} recorded captures; wrote conditional models to {args.output.name}.')
    print('No protocol decoding, radar image, calibrated sample rate, or new hardware result is claimed.')


if __name__ == '__main__':
    main()
