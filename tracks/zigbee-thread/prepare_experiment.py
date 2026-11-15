# SPDX-License-Identifier: GPL-2.0-only
"""Print a coordinator experiment plan. Does not open devices or run commands."""
import json
import hashlib
from pathlib import Path
from phy802154 import make_ppdu, snapshot_budget, validate_ppdu


def plan():
    ack = bytes.fromhex('00000000a7050200ffc0ba')
    data = make_ppdu(bytes.fromhex('418801cdabffff40e85a'))
    return {
        'schema': 'zigbee-thread-coordinator-plan-v1',
        'status': 'proposed; no hardware actions executed by this track',
        'hardware_action_taken': False,
        'receiver': {'stock_wifi_channel': 6, 'nominal_center_hz': 2437000000,
                     'actual_center_hz': None, 'actual_passband_hz': None,
                     'capture_command_for_coordinator': 'sudo python3 locked-capture/supervise_capture.py --channel 6 --adc-bits 0'},
        'owned_transmitter': {'protocol_channel': 17, 'nominal_center_hz': 2435000000,
                             'nominal_baseband_offset_hz': -2000000,
                             'board_identity_and_firmware_revision': None,
                             'setup_cli': ['diag start', 'diag channel 17', 'diag power -20',
                                           'diag frame -b 0 -r 0 0200ffc0ba'],
                             'bounded_trigger_cli': 'diag send async 64',
                             'cleanup_cli': ['diag repeat stop', 'diag radio sleep', 'diag stop'],
                             'requires_conventional_receiver_to_verify_actual_psdu_and_fcs': True},
        'known_frames': {'first_ack': {**validate_ppdu(ack, ack[6:]), 'ppdu_hex': ack.hex()},
                         'second_data': {**validate_ppdu(data, data[6:]), 'ppdu_hex': data.hex()}},
        'maximum_transmitter_frames_in_initial_burst': 64,
        'nominal_ack_airtime_sum_us_excluding_gaps': 64 * 352,
        'gates_before_a_reception_claim': [
            'Record calibrated clock, I/Q mapping, chronology, carrier orientation and passband with independent known-waveform evidence.',
            'Demonstrate enough contiguous capture time for SHR, PHR and full PSDU plus guard and half-sine tail.',
            'Verify actual reference-transmitter packet bytes/FCS and actual timing on a separate conventional receiver.',
            'Schedule finite TX burst around the capture; current supervisor exposes no external armed trigger. No overlap means inconclusive.',
            'Require full SHR/SFD/PHR, FCS and exact expected PSDU after calibrated demodulation.',
            'Check helper unload, stock-driver rebind, managed/disconnected internal NIC and unchanged active USB connection while holding common hardware lock.',
        ],
        'conditional_budgets': [snapshot_budget(bytes_per_complex=p, assumed_rate_hz=r)
                                for p in (2, 4) for r in (20_000_000, 40_000_000)],
        'thread_network_created': False,
        'radio_tuning_or_transmission_performed': False,
        'source_sha256': {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                          for name in ('prepare_experiment.py', 'phy802154.py')},
    }


if __name__ == '__main__':
    print(json.dumps(plan(), indent=2))
