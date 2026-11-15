# SPDX-License-Identifier: GPL-2.0-only
"""Offline evidence and false-positive checks; never import a live supervisor."""
import copy
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_spectrum import ROOT, TRACK, build_outputs, nominal_tuple, parse_phy, reconcile_trial
from check_reference import fit_reference


class CorpusChecks(unittest.TestCase):
    def test_preserved_corpus_and_device_split(self):
        outputs = build_outputs()
        trials = json.loads(outputs['trials.json'])
        self.assertEqual(trials['counts'], {'trials': 21, 'completed_snapshots': 15,
                                          'failure_headers': 4, 'errors_without_headers': 2,
                                          'recovered': 21})
        self.assertEqual(len(trials['module_build_groups']), 3)
        self.assertTrue(all(t['actual_receive_frequency_hz'] is None for t in trials['trials']))
        for trial in trials['trials']:
            if trial['observed_tuple'] is not None:
                self.assertEqual(trial['observed_tuple']['rf11'], 0x4a)
                self.assertTrue(trial['calibration_request_self_cleared'])
        phys = json.loads(outputs['target-constraints.json'])['phys']
        usb = next(p for p in phys if p['driver_module'] == 'rtw_8821au')
        internal = next(p for p in phys if p['driver_module'] == 'rt2800pci')
        self.assertEqual(len(usb['frequencies']), 39)
        self.assertEqual(sum(f['frequency_mhz'] > 5000 for f in usb['frequencies']), 25)
        self.assertEqual(len(internal['frequencies']), 14)
        self.assertFalse(any(f['frequency_mhz'] > 5000 for f in internal['frequencies']))

    def test_decimal_frequency_and_disabled_flags(self):
        phy = {'phy': 'fixture', 'driver_module': 'fixture', 'capabilities': {'exit_code': 0,
               'stdout': 'Supported interface modes:\n * monitor\nBand 1:\n * 5180.0 MHz [36] (23.0 dBm)\n * 2484.0 MHz [14] (disabled)'}}
        result = parse_phy(phy)
        self.assertEqual(result['frequencies'][0]['frequency_mhz'], 5180.0)
        self.assertTrue(result['frequencies'][1]['disabled'])
        self.assertTrue(result['monitor_advertised'])

    def test_label_encoding_bounds(self):
        self.assertEqual(nominal_tuple(433), {'rf8': 43, 'rf9': 3, 'rf11': 74, 'r_field': 2})
        self.assertIsNone(nominal_tuple(5180))
        self.assertIsNone(nominal_tuple(1575.42))

    def test_early_failure_does_not_invent_readback(self):
        path = ROOT / 'rf-probe-runs/1794689234866754181/result.json'
        result = reconcile_trial(path)
        self.assertEqual(result['requested_tuple_from_helper_model']['rf8'], 250)
        self.assertIsNone(result['observed_tuple'])
        self.assertIsNone(result['stop_verified'])

    def test_corrupted_register_header_is_rejected(self):
        (TRACK / '.scratch').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TRACK / '.scratch') as temporary:
            root = Path(temporary)
            destination = root / 'rf-probe-runs/1794689571111489357'
            shutil.copytree(ROOT / 'rf-probe-runs/1794689571111489357', destination)
            status = destination / 'last-status.bin'
            words = list(struct.unpack('<49I', status.read_bytes()))
            words[34] ^= 1  # header[33], selected RF8/RF9/RF11
            status.write_bytes(struct.pack('<49I', *words))
            with self.assertRaisesRegex(ValueError, 'readback'):
                reconcile_trial(destination / 'result.json', root)


class ReferenceChecks(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((TRACK / 'examples/synthetic-reference.json').read_text())

    def test_synthetic_affine_fit_keeps_physical_values_unknown(self):
        result = fit_reference(self.data)
        self.assertAlmostEqual(result['candidate_sample_rate_hz'], 20_000_000)
        self.assertAlmostEqual(result['candidate_zero_offset_source_hz'], 2_200_000_000)
        self.assertIsNone(result['actual_receive_frequency_hz'])
        self.assertEqual(result['evidence_class'], 'synthetic')
        self.assertFalse(result['physical_iq_layout_verified'])

    def test_conjugated_candidate_orientation(self):
        for row in self.data['points']:
            row['peak_cycles_per_candidate_sample'] *= -1
        self.assertEqual(fit_reference(self.data)['candidate_frequency_orientation'], -1)

    def test_fixed_internal_tone_rejected(self):
        for row in self.data['points']:
            row['peak_cycles_per_candidate_sample'] = 0.025
        with self.assertRaisesRegex(ValueError, 'does not move'):
            fit_reference(self.data)

    def test_absent_source_off_difference_rejected(self):
        self.data['points'][1]['on_off_power_ratio'] = 1
        with self.assertRaisesRegex(ValueError, 'source-off'):
            fit_reference(self.data)

    def test_wrong_peak_or_wrapped_response_rejected(self):
        self.data['points'][1]['peak_cycles_per_candidate_sample'] = 0.1
        with self.assertRaisesRegex(ValueError, 'inconsistent'):
            fit_reference(self.data)

    def test_unproven_external_evidence_rejected(self):
        self.data['evidence_class'] = 'external_known_source'
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            fit_reference(self.data)

    def test_nan_and_duplicate_sources_rejected(self):
        data = copy.deepcopy(self.data)
        data['points'][0]['source_hz'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'Non-finite'):
            fit_reference(data)
        self.data['points'][0]['source_hz'] = self.data['points'][1]['source_hz']
        with self.assertRaisesRegex(ValueError, 'distinct'):
            fit_reference(self.data)


if __name__ == '__main__':
    (TRACK / '.scratch').mkdir(exist_ok=True)
    unittest.main()
