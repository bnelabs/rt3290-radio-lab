# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic accounting/timing faults plus immutable recorded-session checks."""
import copy
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

TRACK = Path(__file__).resolve().parents[1]
ROOT = TRACK.parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('session_quality', TRACK / 'session_quality.py')
quality = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quality)
import radio_observatory as original

POLICY = 'Frame-type and retry counts exclude bad-FCS records; RSSI includes parsed radio records regardless of FCS.'


def observation(channel=6, active=500, busy=50, end='2026-11-14T00:00:01+00:00'):
    valid = active > 0 and 0 <= busy <= active
    return {'channel': channel, 'utc': end, 'elapsed_seconds': active / 1000 if active > 0 else .5,
            'active_ms': active, 'busy_ms': busy, 'valid': valid,
            'busy_percent': round(100 * busy / active, 3) if valid else None,
            'packet_counts': {}}


def session(items=None, channels=None, rounds=1):
    return {'schema': 'rt3290-observatory-v1', 'channels': channels or [6],
            'rounds': rounds, 'dwell_seconds': .5, 'management_restored': True,
            'packet_count_policy': POLICY, 'observations': items or [observation()], 'alerts': []}


def codes(report):
    return {x['code'] for x in report['issues']}


class CounterTests(unittest.TestCase):
    def test_counter_snapshots_and_no_invented_wrap(self):
        before = {'active_ms': 1000, 'busy_ms': 100}
        result = quality.counter_interval(before, {'active_ms': 1500, 'busy_ms': 175})
        self.assertEqual(result['busy_percent'], 15)
        for after in ({'active_ms': 1000, 'busy_ms': 100},  # no progress
                      {'active_ms': 10, 'busy_ms': 1},     # reset
                      {'active_ms': 1500, 'busy_ms': 99},  # one counter reset
                      {'active_ms': 1500, 'busy_ms': 601}):
            self.assertFalse(quality.counter_interval(before, after)['valid'])
        self.assertFalse(quality.counter_interval({'active_ms': True, 'busy_ms': 0}, before)['valid'])
        self.assertFalse(quality.counter_interval({'active_ms': 10, 'busy_ms': 30}, {'active_ms': 100, 'busy_ms': 50})['valid'])

    def test_invalid_saved_deltas_are_excluded(self):
        for active, busy in ((0, 0), (-1, 0), (500, -1), (500, 501)):
            with self.subTest(active=active, busy=busy):
                report = quality.audit_session(session([observation(active=active, busy=busy)]))
                self.assertIn('invalid_counter_interval', codes(report))
                self.assertEqual(report['channels'], [])

    def test_saved_ratio_and_validity_are_rechecked(self):
        s = session()
        s['observations'][0]['busy_percent'] = 10.001
        s['observations'][0]['valid'] = False
        report = quality.audit_session(s)
        self.assertIn('stored_busy_percent_mismatch', codes(report))
        self.assertIn('valid_flag_mismatch', codes(report))
        self.assertEqual(report['channels'][0]['pooled_busy_percent'], 10)
        s = session(channels=[1])
        s['observations'][0]['channel'] = True
        self.assertIn('unexpected_channel', codes(quality.audit_session(s)))

    def test_pooled_ratio_is_not_average_of_percentages(self):
        s = session([observation(active=100, busy=50), observation(active=900, busy=90, end='2026-11-14T00:00:02+00:00')], rounds=2)
        row = quality.audit_session(s)['channels'][0]
        self.assertEqual(row['median_busy_percent'], 30)
        self.assertEqual(row['pooled_busy_percent'], 14)

    def test_original_observe_arithmetic_without_entering_radio_context(self):
        for after, valid in (({'active_ms': 1500, 'busy_ms': 175}, True),
                             ({'active_ms': 10, 'busy_ms': 1}, False)):
            radio = original.PassiveRadio()
            radio.current_channel = 6
            radio.sock = Mock()
            radio.read_survey = Mock(side_effect=[{'active_ms': 1000, 'busy_ms': 100}, after])
            with patch.object(original.select, 'select', return_value=([], [], [])), patch.object(original.time, 'monotonic', side_effect=[10, 11, 11.01]):
                obs = radio.observe(6, .5)
            self.assertEqual(obs['valid'], valid)
            self.assertEqual(obs['busy_percent'], 15 if valid else None)
            radio.sock.recv.assert_not_called()


class PacketTests(unittest.TestCase):
    def test_accepted_bad_and_unparsed_partition(self):
        s = session()
        s['observations'][0]['packet_counts'] = {'received_records': 10, 'bad_fcs': 3,
            'valid_fcs_records': 5, 'unparsed_records': 2, 'beacon': 4, 'data': 1, 'retry': 2}
        s['observations'][0]['valid_legacy_rate_histogram_mbps'] = {'1.0': 4, '12.0': 1}
        report = quality.audit_session(s)
        self.assertEqual(report['error_count'], 0)
        self.assertEqual(report['packets']['bad_fcs_fraction_of_parsed_records'], .375)
        self.assertIsNone(report['packets']['independent_fcs_verification'])
        for key in ('valid_fcs_records', 'beacon', 'retry'):
            broken = copy.deepcopy(s)
            broken['observations'][0]['packet_counts'][key] += 10
            self.assertGreater(quality.audit_session(broken)['error_count'], 0)

    def test_legacy_headers_are_never_reinterpreted_as_accepted(self):
        s = session()
        s['packet_count_policy'] = 'Historical initial pass: type/retry counts include failed-FCS headers.'
        s['observations'][0]['packet_counts'] = {'received_records': 5, 'bad_fcs': 5, 'beacon': 5, 'retry': 5}
        report = quality.audit_session(s)
        self.assertEqual(report['error_count'], 0)
        self.assertIsNone(report['packets']['accepted_beacons'])
        self.assertIsNone(report['packets']['accepted_without_bad_fcs_flag_records'])
        self.assertIn('historical_or_unknown_fcs_policy', codes(report))

    def test_rate_and_airtime_missing_is_unknown_not_zero(self):
        report = quality.audit_session(session())
        self.assertIsNone(report['packets']['beacon_octet_airtime_lower_bound_us'])
        self.assertIsNone(report['packets']['legacy_rate_histogram_mbps'])
        s = session()
        s['observations'][0]['valid_legacy_rate_histogram_mbps'] = {'NaN': 1}
        s['observations'][0]['observed_beacon_octet_airtime_lower_bound_us'] = -1
        self.assertIn('invalid_legacy_rate_histogram', codes(quality.audit_session(s)))
        self.assertIn('invalid_beacon_octet_airtime', codes(quality.audit_session(s)))
        s['observations'][0]['valid_legacy_rate_histogram_mbps'] = {'5.6': 0}
        s['observations'][0]['observed_beacon_octet_airtime_lower_bound_us'] = 100
        self.assertIn('invalid_legacy_rate_histogram', codes(quality.audit_session(s)))
        self.assertIn('invalid_beacon_octet_airtime', codes(quality.audit_session(s)))

    def test_original_collector_excludes_bad_headers_and_counts_unparsed(self):
        # These are synthetic radiotap/header accounting fixtures, not decoded frames.
        def frame(flags):
            return struct.pack('<BBHIBB', 0, 0, 10, (1 << 1) | (1 << 2), flags, 2) + struct.pack('<H', 0x0880) + bytes(34)
        radio = original.PassiveRadio()
        radio.current_channel = 6
        radio.sock = Mock()
        radio.sock.recv.side_effect = [frame(0x10), frame(0x50), b'bad']
        radio.read_survey = Mock(side_effect=[{'active_ms': 100, 'busy_ms': 20}, {'active_ms': 300, 'busy_ms': 40}])
        tick = iter(i / 100 for i in range(1000))
        with patch.object(original.time, 'monotonic', side_effect=lambda: next(tick)), patch.object(original.select, 'select', side_effect=[([], [], [])] + [([radio.sock], [], [])] * 3 + [([], [], [])] * 20):
            result = radio.observe(6, .2)
        self.assertEqual(result['packet_counts'], {'received_records': 3, 'valid_fcs_records': 1,
            'bad_fcs': 1, 'beacon': 1, 'retry': 1, 'unparsed_records': 1})
        self.assertEqual(result['valid_legacy_rate_histogram_mbps'], {'1.0': 1})
        self.assertEqual(result['observed_beacon_octet_airtime_lower_bound_us'], 288)


class TimingTests(unittest.TestCase):
    def test_rotated_sweeps_expose_sequential_skew_and_rank_reversal(self):
        s = session([observation(1, busy=10, end='2026-11-14T00:00:01+00:00'),
                     observation(6, busy=100, end='2026-11-14T00:00:02+00:00'),
                     observation(6, busy=5, end='2026-11-14T00:00:03+00:00'),
                     observation(1, busy=100, end='2026-11-14T00:00:04+00:00')], channels=[1, 6], rounds=2)
        report = quality.audit_session(s)
        self.assertEqual(report['error_count'], 0)
        self.assertEqual([r['ranking'][0]['channel'] for r in report['sweeps']], [1, 6])
        self.assertEqual(report['sweeps'][0]['end_timestamp_skew_seconds'], 1)
        self.assertEqual(report['timing']['outside_windows_proxy_seconds'], 1.5)
        self.assertIn('sequential_channel_comparison', codes(report))

    def test_wall_clock_and_counter_disagreement_are_visible(self):
        s = session([observation(), observation(end='2026-11-14T00:00:00+00:00')], rounds=2)
        s['observations'][1]['elapsed_seconds'] = .1
        report = quality.audit_session(s)
        self.assertIn('utc_overlap_or_clock_step', codes(report))
        self.assertIn('active_wall_disagreement', codes(report))
        self.assertIn('elapsed_dwell_disagreement', codes(report))
        self.assertIsNone(report['timing']['utc_span_proxy_seconds'])
        self.assertIsNone(report['channels'][0]['utc_span_proxy_seconds'])

    def test_followup_has_no_invented_capture_start_or_burst_onset(self):
        s = session()
        s.update(alert_to_followup_launch_seconds=.082, followup_capture_elapsed_seconds=.69,
                 alerts=[{'channel': 6}], followup_capture={'capture': {'completed': True}},
                 pipeline_test_threshold=False)
        result = quality.audit_session(s)['followup']
        self.assertEqual(result['alert_to_supervisor_return_seconds'], .772)
        self.assertIsNone(result['capture_start_delay_seconds'])
        self.assertIsNone(result['burst_onset_delay_seconds'])
        del s['followup_capture_elapsed_seconds']
        self.assertIsNone(quality.audit_session(s)['followup']['alert_to_supervisor_return_seconds'])
        s['threshold_percent'] = 0
        self.assertIn('zero_threshold_pipeline_test', codes(quality.audit_session(s)))

    def test_comparison_reports_mismatched_design_and_percentage_points(self):
        before = quality.audit_session(session())
        s = session([observation(busy=100)])
        s['dwell_seconds'] = 1
        after = quality.audit_session(s)
        report = quality.compare_reports(before, after)
        self.assertEqual(report['design_mismatches'], ['declared_dwell_seconds'])
        self.assertEqual(report['comparison'][0]['median_delta_percentage_points'], 10)


class CorpusAndCliTests(unittest.TestCase):
    def test_coordinator_recipe_defaults_to_plan_without_hardware_commands(self):
        result = subprocess.run(['bash', str(TRACK / 'coordinator-passive.sh')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Coordinator slot:', result.stdout)
        self.assertIn('shared hardware lock', result.stdout)
        self.assertEqual(subprocess.run(['bash', '-n', str(TRACK / 'coordinator-passive.sh')], capture_output=True).returncode, 0)

    def test_entire_recorded_corpus_checks_and_known_totals(self):
        reports = {}
        for path in (ROOT / 'sessions').glob('*.json'):
            reports[path.stem] = quality.audit_session(json.loads(path.read_text()))
            self.assertEqual(reports[path.stem]['error_count'], 0, path)
        self.assertEqual(sum(r['window_count'] for r in reports.values()), 82)
        packets = reports['packet-health-and-rates']['packets']
        self.assertEqual(packets['received_records'], 85)
        self.assertEqual(packets['accepted_without_bad_fcs_flag_records'], 19)
        self.assertEqual(packets['bad_fcs_flagged_records'], 66)
        self.assertEqual(packets['accepted_beacons'], 7)
        self.assertEqual(packets['beacon_octet_airtime_lower_bound_us'], 20984)
        self.assertEqual(reports['immediate-trigger']['followup']['alert_to_supervisor_return_seconds'], .772)
        self.assertIsNone(reports['band-survey']['packets']['accepted_beacons'])

    def test_saved_reports_reproduce_exactly(self):
        for filename, inputs, extra in (
            ('corpus-quality.json', sorted((ROOT / 'sessions').glob('*.json')), []),
            ('survey-comparison.json', [ROOT / 'sessions/survey-initial.json', ROOT / 'sessions/band-survey.json'], ['--compare'])):
            result = subprocess.run([sys.executable, str(TRACK / 'session_quality.py'),
                                     *map(str, inputs), *extra], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, (TRACK / 'results' / filename).read_bytes())

    def test_cli_never_overwrites_inputs_and_nonfinite_inputs_fail(self):
        with tempfile.TemporaryDirectory(dir=TRACK) as temp:
            source, dest = Path(temp) / 'in.json', Path(temp) / 'out.json'
            source.write_text(json.dumps(session()))
            cmd = [sys.executable, str(TRACK / 'session_quality.py'), str(source)]
            result = subprocess.run(cmd + ['--output', str(dest)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            saved = dest.read_bytes()
            self.assertEqual(subprocess.run(cmd + ['--output', str(dest)], capture_output=True).returncode, 2)
            self.assertEqual(dest.read_bytes(), saved)
            original_bytes = source.read_bytes()
            self.assertEqual(subprocess.run(cmd + ['--output', str(source)], capture_output=True).returncode, 2)
            self.assertEqual(source.read_bytes(), original_bytes)
            self.assertEqual(subprocess.run(cmd + ['--wall-tolerance-ms', 'nan'], capture_output=True).returncode, 2)
            broken = session()
            broken['observations'][0]['busy_ms'] = 501
            source.write_text(json.dumps(broken))
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertGreater(json.loads(result.stdout)['sessions'][0]['error_count'], 0)


if __name__ == '__main__':
    unittest.main()
