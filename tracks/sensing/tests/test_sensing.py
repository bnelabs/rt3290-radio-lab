# SPDX-License-Identifier: GPL-2.0-only
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

TRACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRACK))
import feedback
import fixtures
import measure


class FeedbackTest(unittest.TestCase):
    def test_known_synthetic_report_and_action_noack(self):
        result = feedback.inspect_packet(fixtures.packet())
        self.assertTrue(result['eligible_for_angle_decode'])
        self.assertTrue(result['fcs_verified'])
        self.assertEqual((result['nr'], result['nc'], result['reported_subcarrier_count']), (2, 1, 52))
        self.assertEqual(result['actual_action_body_bytes'], 45)
        self.assertEqual(result['reported_signal_dbm'], -55)
        self.assertTrue(feedback.inspect_packet(fixtures.packet(fc=0x00d0))['eligible_for_angle_decode'])

    def test_corruption_never_counts_as_valid(self):
        self.assertEqual(feedback.inspect_packet(fixtures.packet(corrupt=True))['reason'], 'fcs_mismatch')
        self.assertEqual(feedback.inspect_packet(fixtures.packet(bad_flag=True))['reason'], 'radiotap_bad_fcs')

    def test_fcs_absent_is_not_validated(self):
        result = feedback.inspect_packet(fixtures.packet(fcs=False))
        self.assertEqual(result['reason'], 'structural_candidate_fcs_unavailable')
        self.assertFalse(result['eligible_for_angle_decode'])
        self.assertIsNone(result['fcs_verified'])

    def test_protection_fragmentation_and_truncation(self):
        self.assertEqual(feedback.inspect_packet(fixtures.packet(fc=0x40e0))['reason'], 'protected_action')
        self.assertEqual(feedback.inspect_packet(fixtures.packet(fragment=1))['reason'], 'fragmented_action')
        self.assertEqual(feedback.inspect_packet(fixtures.packet(fc=0x04e0))['reason'], 'fragmented_action')
        self.assertEqual(feedback.inspect_packet(fixtures.packet(), False)['reason'], 'capture_truncated')

    def test_report_controls_and_length_rejection(self):
        for body, reason in [
            (b'\x15\x00\x08\x80\x00', 'report_length_mismatch'),
            (b'\x15\x00\x08\x83\x00', 'invalid_or_reserved_mimo_control'),
            (b'\x15\x00\x01\x80\x00', 'invalid_or_reserved_mimo_control'),
            (b'\x15\x00\x08\x88\x00', 'mu_report_unsupported'),
            (b'\x15\x00\x08\x90\x00', 'segmented_report_unsupported'),
            (b'\x15\x01\x08\x80\x00', 'not_vht_compressed_feedback'),
        ]:
            with self.subTest(reason=reason):
                self.assertEqual(feedback.inspect_packet(fixtures.packet(body=body))['reason'], reason)

    def test_radiotap_lengths_and_extended_presence_alignment(self):
        with self.assertRaises(ValueError):
            feedback.radiotap(b'\0' * 8)
        raw = fixtures.packet()
        # Add a second presence word; first TSFT shifts to an 8-byte boundary.
        expanded = bytearray(raw[:8] + b'\0' * 8 + raw[8:23])
        struct.pack_into('<H', expanded, 2, 31)
        struct.pack_into('<I', expanded, 4, 0x8000002f)
        result = feedback.inspect_packet(bytes(expanded) + raw[23:])
        self.assertTrue(result['eligible_for_angle_decode'])
        self.assertEqual(result['frequency_mhz'], 2412)

    def test_pcapng_little_big_endian_and_multiple_sections(self):
        for endian in ('<', '>'):
            data = fixtures.pcapng([fixtures.packet()], endian)
            self.assertEqual(len(list(feedback.enhanced_packets(data))), 1)
        joined = fixtures.pcapng([fixtures.packet()]) + fixtures.pcapng([fixtures.packet()], '>')
        self.assertEqual(len(list(feedback.enhanced_packets(joined))), 2)

    def test_pcapng_rejects_bad_framing(self):
        data = fixtures.pcapng([fixtures.packet()])
        for damaged in (data[:-1], data[:20], b'garbage' * 4):
            with self.assertRaises(ValueError):
                list(feedback.enhanced_packets(damaged))
        damaged = bytearray(data)
        struct.pack_into('<I', damaged, len(damaged) - 4, 12)
        with self.assertRaises(ValueError):
            list(feedback.enhanced_packets(damaged))

    def test_published_corpus_regression_when_downloaded(self):
        path = TRACK / '.cache/11ac_SU_3x1_40.pcapng'
        if not path.exists():
            self.skipTest('Optional pinned third-party corpus has not been downloaded')
        result = feedback.analyze(path, 'third_party_recording')
        self.assertEqual(result['input_sha256'], '5607cc198383ee33739a231976032880a725354455ffb860c3c2105428fe5109')
        self.assertEqual(result['counts'], {'fcs_and_report_shape_verified': 31, 'fragmented_action': 600})


class MeasurementTest(unittest.TestCase):
    def observations(self):
        first = dict(schema=measure.SCHEMA, evidence_kind='synthetic_fixture', boot_id_sha256='boot',
                     kernel_release='fixture', radio_label='internal', interface='fixture0',
                     device_path='fixture-device', driver='fixture-driver', monotonic_ns=1000000000,
                     info_stable_during_query=True,
                     info=dict(mode='monitor', phy='phy-test', channel=6, primary_frequency_mhz=2437,
                               width_mhz=20, center1_mhz=2437), stations=[],
                     survey=[dict(frequency_mhz=2437, active_ms=1000, busy_ms=200)])
        last = copy.deepcopy(first)
        last['monotonic_ns'] = 2000000000
        last['survey'][0].update(active_ms=2000, busy_ms=450)
        return first, last

    def test_signal_and_chains_are_separate(self):
        raw = 'Station 02:00:00:00:00:01 (on fixture0)\n signal: -53 [-54, -60] dBm\n signal avg: -55 [-55] dBm\n inactive time: 22 ms\n rx packets: 50\n associated at [boottime]: 12.4s\n'
        result = measure.parse_stations(raw)[0]
        self.assertEqual(result['reported_signal_dbm'], -53)
        self.assertEqual(result['reported_chain_signal_dbm'], [-54, -60])
        self.assertEqual(result['reported_signal_avg_dbm'], -55)
        self.assertNotIn('02:00:00', json.dumps(result))
        self.assertIsNone(measure.parse_stations('Station 02:00:00:00:00:01 (on fixture0)\n')[0]['reported_signal_dbm'])

    def test_current_channel_and_negative_noise(self):
        survey = measure.parse_survey('Survey data from fixture0\n frequency: 2437 MHz [in use]\n noise: -96 dBm\n channel active time: 1000 ms\n channel busy time: 200 ms\n extension channel busy time: 999 ms\n')
        self.assertEqual(survey[0]['busy_ms'], 200)
        self.assertEqual(survey[0]['noise_dbm'], -96)
        self.assertEqual(measure.parse_survey(''), [])
        self.assertIsNone(measure.parse_info('type managed\n wiphy 4\n')['primary_frequency_mhz'])

    def test_counter_difference(self):
        result = measure.difference(*self.observations())
        self.assertTrue(result['valid'])
        self.assertEqual(result['busy_percent'], 25)
        self.assertIsNone(result['motion_label'])

    def test_reset_missing_or_impossible_counters(self):
        for changes in (dict(active_ms=999), dict(busy_ms=199), dict(busy_ms=1501), dict(busy_ms=None), dict(active_ms=1000)):
            first, last = self.observations()
            last['survey'][0].update(changes)
            result = measure.difference(first, last)
            self.assertFalse(result['valid'])
            self.assertIsNone(result['busy_percent'])

    def test_historical_in_use_not_a_current_channel(self):
        first, last = self.observations()
        first['info']['primary_frequency_mhz'] = last['info']['primary_frequency_mhz'] = None
        result = measure.difference(first, last)
        self.assertFalse(result['valid'])
        self.assertIn('no_current_channel', result['reason'])

    def test_separate_devices_and_channel_changes(self):
        for key in ('boot_id_sha256', 'radio_label', 'interface', 'driver', 'device_path'):
            first, last = self.observations()
            last[key] = 'other'
            self.assertFalse(measure.difference(first, last)['valid'])
        first, last = self.observations()
        last['info']['primary_frequency_mhz'] = 5200
        self.assertEqual(measure.difference(first, last)['reason'], 'channel_or_mode_changed')

    def test_ambiguous_duplicate_survey_is_rejected(self):
        first, last = self.observations()
        last['survey'].append(last['survey'][0])
        self.assertFalse(measure.difference(first, last)['valid'])

    def test_no_association_or_no_rx_means_no_signal_change(self):
        first, last = self.observations()
        station = dict(peer_sha256='peer', associated_at_boottime_seconds=3, rx_packets=10, reported_signal_dbm=-60)
        first['stations'] = [station]
        last['stations'] = [dict(station, reported_signal_dbm=-50)]
        result = measure.difference(first, last)['station_differences'][0]
        self.assertIsNone(result['reported_signal_change_db'])
        last['stations'][0]['rx_packets'] = 11
        result = measure.difference(first, last)['station_differences'][0]
        self.assertEqual(result['reported_signal_change_db'], 10)
        last['stations'][0]['associated_at_boottime_seconds'] = 4
        self.assertIsNone(measure.difference(first, last)['station_differences'][0]['reported_signal_change_db'])

    def test_collector_only_issues_read_queries(self):
        with patch.object(measure, 'read_command') as read:
            read.return_value = ({'returncode': 0}, 'type managed\n wiphy 4\n')
            # Real sysfs is deliberately not required in offline verification.
            with patch.object(Path, 'exists', return_value=True), \
                 patch.object(Path, 'resolve', return_value=Path('/fixture/phy4')), \
                 patch.object(Path, 'read_bytes', return_value=b'fixture-boot'), \
                 patch.object(Path, 'read_text', return_value='down'):
                measure.collect('fixture0', 'synthetic-radio')
            self.assertEqual([call.args[0] for call in read.call_args_list], [
                ['iw', 'dev', 'fixture0', 'info'], ['iw', 'phy', 'phy4', 'info'],
                ['iw', 'dev', 'fixture0', 'station', 'dump'], ['iw', 'dev', 'fixture0', 'survey', 'dump'],
                ['iw', 'dev', 'fixture0', 'info']])


if __name__ == '__main__':
    unittest.main()
