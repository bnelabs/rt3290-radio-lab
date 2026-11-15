# SPDX-License-Identifier: GPL-2.0-only
"""Reconcile preserved RF probes and advertised PHY capabilities, offline only."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import sys

TRACK = Path(__file__).resolve().parent
ROOT = TRACK.parents[1]
sys.path.insert(0, str(ROOT))
from snapshot_format import decode_snapshot, validate_probe_header


def require(value, message):
    if not value:
        raise ValueError(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unpack_tuning(packed):
    if packed is None:
        return None
    return {'rf8': packed & 255, 'rf9': (packed >> 8) & 255,
            'rf11': (packed >> 16) & 255, 'r_field': (packed >> 16) & 3}


def nominal_tuple(mhz):
    """Existing helper's integer label encoding, never a physical tuning law."""
    if not isinstance(mhz, int) or not 0 <= mhz <= 2559:
        return None
    return {'rf8': mhz // 10, 'rf9': mhz % 10, 'rf11': 0x4a, 'r_field': 2}


def parse_phy(phy):
    cap = phy['capabilities']
    require(cap.get('exit_code') == 0, 'PHY capability command failed')
    raw = cap['stdout']
    frequencies = []
    for mhz, channel, flags in re.findall(
            r'^\s*\* (\d+(?:\.\d+)?) MHz \[(\d+)\](.*)$', raw, re.M):
        frequencies.append({'frequency_mhz': float(mhz), 'channel': int(channel),
                            'disabled': 'disabled' in flags,
                            'radar_detection': 'radar detection' in flags,
                            'driver_flags': flags.strip()})
    require(frequencies, 'No advertised frequencies parsed')
    modes = raw.split('Supported interface modes:', 1)[1].split('Band 1:', 1)[0]
    return {'phy': phy['phy'], 'driver_module': phy['driver_module'],
            'evidence_class': 'read_only_driver_advertisement',
            'monitor_advertised': bool(re.search(r'^\s*\* monitor\s*$', modes, re.M)),
            'ht20_ht40_advertised': 'HT20/HT40' in raw,
            'vht_advertised': 'VHT Capabilities' in raw,
            'su_beamformee_advertised': 'SU Beamformee' in raw,
            'mu_beamformee_advertised': 'MU Beamformee' in raw,
            'vht_160_or_80p80_advertised': False if 'neither 160 nor 80+80' in raw else None,
            'frequencies': frequencies, 'physical_receive_passband_hz': None,
            'raw_iq_interface_verified': False}


def reconcile_trial(path, root=ROOT):
    record = json.loads(path.read_text())
    nominal = record['nominal_probe_mhz']
    selected = record.get('probe', record.get('failed_probe_diagnostics', {}))
    packed_json = selected.get('selected_rf8_rf9_rf11')
    header = None
    snapshot = path.with_name('snapshot.bin')
    status = path.with_name('last-status.bin')
    if snapshot.exists():
        header, before, after = decode_snapshot(snapshot.read_bytes())
        require(before == path.with_name('before.bin').read_bytes(), 'Before buffer mismatch')
        require(after == path.with_name('after.bin').read_bytes(), 'After buffer mismatch')
        cap = record['capture']
        require(cap['after_sha256'] == hashlib.sha256(after).hexdigest(), 'After hash mismatch')
        require(cap['changed_bytes'] == sum(a != b for a, b in zip(before, after)),
                'Changed-byte count mismatch')
        require(header[10] == 1 and bool(header[12]), 'Incomplete saved snapshot')
        require(bool(cap['completed']) == bool(header[10]) and
                bool(cap['stop_verified']) == bool(header[12]), 'Capture JSON mismatch')
        evidence = 'recorded_snapshot'
    elif status.exists():
        raw = status.read_bytes()
        require(len(raw) == 196, 'Truncated failed-probe status')
        values = struct.unpack('<49I', raw)
        header = values[1:]
        diag = record['failed_probe_diagnostics']
        require(values[0] == diag['kernel_error_code'] == 5, 'Failed-probe error mismatch')
        require(not header[10] and not header[12], 'Failed status claims completion')
        require(bool(diag['capture_completed']) == bool(header[10]) and
                bool(diag['stop_verified']) == bool(header[12]), 'Status JSON mismatch')
        require(bool(record.get('error')), 'Status has no recorded error')
        evidence = 'recorded_failure_header'
    else:
        require(bool(record.get('error')) and not record.get('capture'),
                'Trial has neither header nor recorded error')
        require(not selected, 'Registers claimed without a preserved header')
        evidence = 'recorded_error_without_register_header'
    if header is not None:
        validate_probe_header(header)
        require(header[32] == nominal, 'Nominal label mismatch')
        require(unpack_tuning(header[33]) == nominal_tuple(nominal), 'Tuple mismatch')
        require(header[33] == int(packed_json, 16), 'Readback JSON mismatch')
        require(header[41] == int(selected['restored_rf8_rf9_rf11'], 16), 'Restore JSON mismatch')
        require(bool(header[42]) == selected['register_restore_verified'], 'Restore flag mismatch')
        require(header[35] == int(selected['rf3_after_calibration'], 16), 'RF3 JSON mismatch')
        require((not bool(header[35] & 128)) == selected['calibration_request_self_cleared'],
                'Calibration JSON mismatch')
        require(not header[19] & ~header[18], 'New PCI status bits')
    recovery = record['recovery']
    recovered = (recovery.get('helper_unloaded') is True and recovery.get('driver_rebound') is True
                 and recovery.get('management_restored') is True
                 and recovery.get('capture_module_present') is False)
    require(recovered, 'Stock driver recovery was not recorded')
    require(record['actual_receive_frequency_hz'] is None and
            record['out_of_band_reception_demonstrated'] is False,
            'Uncalibrated evidence incorrectly claims reception')
    return {
        'trial': path.parent.name, 'result_path': str(path.relative_to(root)),
        'started': record['started'], 'nominal_mhz_hypothesis': nominal,
        'requested_tuple_from_helper_model': nominal_tuple(nominal),
        'observed_tuple': unpack_tuning(header[33]) if header else None,
        'evidence_class': evidence, 'helper_module_sha256': record['module_sha256'],
        'snapshot_completed': bool(header and header[10]),
        'stop_verified': bool(header[12]) if header else None,
        'rf3_after_calibration': header[35] if header else None,
        'calibration_request_self_cleared': not bool(header[35] & 128) if header else None,
        'register_restore_verified': bool(header[42]) if header else None,
        'restored_tuple': unpack_tuning(header[41]) if header else None,
        'new_pci_status_bits': header[19] & ~header[18] if header else None,
        'mac_during_capture': header[46] if header else None,
        'dma_during_capture': header[47] if header else None,
        'stock_rebind_recovered': recovered,
        'error_class': 'helper_io_error' if record.get('error') else None,
        'actual_receive_frequency_hz': None, 'sample_clock_hz': None,
        'rf_pll_lock_verified': None, 'physical_iq_layout': None,
        'protocol_decode_verified': False,
    }


def make_targets(trials):
    targets = []
    labels = [(433, 'sub-GHz hypothesis'), (868, 'sub-GHz hypothesis'),
              (978, 'UAT frequency; FAA installation source'),
              (1090, '1090ES frequency; FAA installation source'),
              (1575, 'integer probe label; GPS L1 is 1575.42 MHz, per NIST'),
              (2200, 'satellite-interest probe label; no service identified'),
              (2300, 'lower-edge hypothesis'), (2390, 'lower-edge hypothesis'),
              (2402, 'in-band candidate'), (2426, 'in-band candidate'),
              (2437, 'stock channel-six control'), (2480, 'in-band candidate'),
              (2500, 'upper-edge hypothesis'), (2550, 'upper-edge hypothesis'),
              (5180, '5 GHz Wi-Fi channel 36 on the USB PHY'),
              (5825, '5 GHz Wi-Fi channel 165 on the USB PHY')]
    for mhz, purpose in labels:
        group = [t for t in trials if t['nominal_mhz_hypothesis'] == mhz]
        targets.append({
            'target_label_mhz': mhz, 'purpose': purpose,
            'rt3290_existing_helper_label_tuple': nominal_tuple(mhz),
            'within_stock_rt3290_channel_table': mhz == 2437,
            'trials': len(group), 'completed_snapshots': sum(t['snapshot_completed'] for t in group),
            'failure_count': sum(t['error_class'] is not None for t in group),
            'observed_tuple_count': sum(t['observed_tuple'] is not None for t in group),
            'constraints': (
                ['Current helper zeroes RF9 high bits and uses an 8-bit RF8: label does not fit.',
                 'No RT3290-specific 5 GHz divider/analog path established.',
                 'Separate USB PHY advertises this Wi-Fi channel; raw I/Q is unverified.'] if mhz > 5000 else
                ['No trials exist; tuple is a software hypothesis only.',
                 'No validated divider, RF lock, analog passband or antenna response here.'] if not group else
                ['Register readback and snapshot outcomes do not measure RF frequency.',
                 'No validated RF lock, analog passband, I/Q clock or protocol decode.']),
            'actual_receive_frequency_hz': None, 'measured_receive_bandwidth_hz': None,
            'new_band_reception_demonstrated': False,
            'next_gate': 'independent_known_source_and_frequency_measurement',
        })
    return targets


def build_outputs():
    trials = [reconcile_trial(p) for p in sorted((ROOT / 'rf-probe-runs').glob('*/result.json'))]
    require(len(trials) == 21, 'Expected original 21-trial corpus')
    paths = list((ROOT / 'rf-probe-runs').glob('*/*'))
    paths += [ROOT / p for p in ('snapshot_format.py', 'locked-capture/rt3290_capture.c',
                               'locked-capture/supervise_capture.py', 'hardware/rf-probe-kernel-log.txt',
                               'hardware/streams-baseline.json')]
    paths += [TRACK / name for name in ('analyze_spectrum.py', 'sources.json', 'inventory-readonly.json')]
    inputs = [{'path': str(p.relative_to(ROOT)), 'bytes': p.stat().st_size, 'sha256': sha256(p)}
              for p in sorted(paths) if p.is_file()]
    groups = []
    for nominal in sorted({t['nominal_mhz_hypothesis'] for t in trials}):
        group = [t for t in trials if t['nominal_mhz_hypothesis'] == nominal]
        groups.append({'nominal_mhz_hypothesis': nominal, 'trials': len(group),
                       'snapshots': sum(t['snapshot_completed'] for t in group),
                       'headers': sum(t['observed_tuple'] is not None for t in group)})
    inventory = json.loads((TRACK / 'inventory-readonly.json').read_text())
    result = {'schema': 'rt3290-spectrum-reconciliation-v1',
              'analysis_base_commit': 'af1870cddc0ea3c090f2a6d25e50953137b3542e',
              'reproduce': 'python3 tracks/spectrum/analyze_spectrum.py --check',
              'hardware_access': False, 'input_files': inputs,
              'counts': {'trials': len(trials), 'completed_snapshots': sum(t['snapshot_completed'] for t in trials),
                         'failure_headers': sum(t['evidence_class'] == 'recorded_failure_header' for t in trials),
                         'errors_without_headers': sum(t['observed_tuple'] is None for t in trials),
                         'recovered': sum(t['stock_rebind_recovered'] for t in trials)},
              'by_nominal_label': groups,
              'module_build_groups': dict(Counter(t['helper_module_sha256'] for t in trials)),
              'trials': trials}
    constraints = {
        'schema': 'rt3290-spectrum-target-constraints-v1',
        'evidence_meaning': 'Targets are labels; only observed tuples and snapshot outcomes are established.',
        'rt3290_register_constraints': {
            'source_refs': ['linux-rt2800lib', 'linux-rt2800-header', 'vendor-rt3290', 'vendor-filter'],
            'n_low_register': 8, 'k_register': 9, 'k_mask': 15,
            'r_register': 11, 'r_mask': 3, 'all_observed_rf11': 74,
            'existing_probe_writes_rf11': False,
            'rf9_high_n_bits': 'Vendor comment mentions N<11:8>; current helper writes zero. Range unverified.',
            'divider_encoding_to_physical_ratio': None, 'measured_reference_clock_hz': None,
            'nominal_label_formula': '10 * RF8 + RF9, with RF9 high bits zero and RF11=0x4a',
            'formula_validated_outside_channel_table': False,
            'stock_channel_count': 14,
            'rf3_vcocal_request_mask': 128, 'vcocal_request_is_lock_indicator': False,
            'cmb_ctrl_address': 32, 'cmb_xtal_ready_mask': 4194304, 'cmb_pll_ld_mask': 8388608,
            'cmb_status_observed_in_probe_headers': False,
            'cmb_status_role_from_source': 'WLAN enable readiness; RF synthesizer lock role unproven',
            'receive_filter_controls': ['RF30 RX_H20M mask 0x04', 'BBP4 bandwidth mask 0x18',
                                        'Vendor RF31 bits 7:3 rx_agc_fc; generic header labels are not chip-universal'],
            'vendor_filter_calibration': 'RT3290 branch uses RF36 internal loopback and BBP158/159 test tones; this is not antenna passband calibration and was not executed.',
            'physical_filter_response_hz': None, 'antenna_response': None,
        },
        'inventory_observed_at': inventory['observed_at'],
        'usb_identity': inventory['usb_wifi_identity'],
        'phys': [parse_phy(phy) for phy in inventory['phys']], 'targets': make_targets(trials),
    }
    csv_io = io.StringIO(newline='')
    names = ['trial', 'nominal_mhz_hypothesis', 'requested_rf8', 'requested_rf9', 'observed_rf8',
             'observed_rf9', 'observed_rf11', 'snapshot_completed', 'stop_verified',
             'register_restore_verified', 'stock_rebind_recovered', 'helper_module_sha256']
    writer = csv.DictWriter(csv_io, fieldnames=names, lineterminator='\n')
    writer.writeheader()
    for trial in trials:
        row = {name: trial[name] for name in names if name in trial}
        for kind, key, fields in [('requested', 'requested_tuple_from_helper_model', ('rf8', 'rf9')),
                                  ('observed', 'observed_tuple', ('rf8', 'rf9', 'rf11'))]:
            for field in fields:
                row[f'{kind}_{field}'] = trial[key][field] if trial[key] is not None else None
        writer.writerow(row)
    return {'trials.json': json.dumps(result, indent=2) + '\n',
            'target-constraints.json': json.dumps(constraints, indent=2) + '\n',
            'trials.csv': csv_io.getvalue()}


def check_sources():
    for source in json.loads((TRACK / 'sources.json').read_text())['files']:
        cached = TRACK / '.cache' / source['name']
        require(cached.stat().st_size == source['bytes'] and sha256(cached) == source['sha256'],
                f'Source hash mismatch: {cached.name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Compare committed outputs without writing')
    parser.add_argument('--check-sources', action='store_true', help='Also verify optional local source cache')
    args = parser.parse_args()
    if args.check_sources:
        check_sources()
    for name, content in build_outputs().items():
        destination = TRACK / 'results' / name
        if args.check:
            require(destination.read_text() == content, f'Stale output: {destination}')
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content)
    print('Reconciled 21 recorded trials; no RF frequency or reception inferred.')


if __name__ == '__main__':
    main()
