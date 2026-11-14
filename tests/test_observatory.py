# SPDX-License-Identifier: GPL-2.0-only
import struct
import unittest

from radio_observatory import alert_for, channel_summary, packet_metadata, survey_values


class ObservatoryTests(unittest.TestCase):
    def test_aligned_radiotap_and_beacon(self):
        presence = sum(1 << bit for bit in (0, 1, 2, 3, 5))
        radio = struct.pack('<BBHIQBBHHb', 0, 0, 23, presence, 12345, 0x40, 12, 2437, 0x00c0, -61)
        result = packet_metadata(radio + struct.pack('<H', 0x0880))
        self.assertEqual(result, {'kind': 'beacon', 'bad_fcs': True, 'retry': True, 'signal_dbm': -61,
                                  'rate_mbps': 6.0, 'frame_octets': 2, 'padded': False})

    def test_extended_presence_words(self):
        radio = struct.pack('<BBHII', 0, 0, 14, (1 << 31) | (1 << 1) | (1 << 5), 0) + bytes([0, 201])
        result = packet_metadata(radio + struct.pack('<H', 0x0008))
        self.assertEqual(result['kind'], 'data')
        self.assertEqual(result['signal_dbm'], -55)

    def test_truncated_and_foreign_protocol(self):
        self.assertIsNone(packet_metadata(b'\0' * 5))
        self.assertIsNone(packet_metadata(struct.pack('<BBHIH', 0, 0, 40, 0, 0)))
        self.assertIsNone(packet_metadata(struct.pack('<BBHIH', 0, 0, 8, 0, 1)))

    def test_selects_correct_frequency(self):
        text = ('Survey data from m\n frequency: 2412 MHz\n channel active time: 400 ms\n channel busy time: 100 ms\n'
                'Survey data from m\n frequency: 2437 MHz\n channel active time: 500 ms\n channel busy time: 40 ms\n')
        self.assertEqual(survey_values(text, 2437), {'active_ms': 500, 'busy_ms': 40})

    def test_invalid_measurements_do_not_alert_or_rank(self):
        invalid = {'valid': False, 'channel': 1, 'busy_percent': None}
        valid = {'valid': True, 'channel': 6, 'busy_percent': 15, 'utc': 'test', 'packet_counts': {}}
        self.assertIsNone(alert_for(invalid, 0))
        self.assertIsNone(alert_for(valid, 20))
        self.assertIsNotNone(alert_for(valid, 10))
        self.assertEqual(channel_summary([invalid, valid])[0]['channel'], 6)


if __name__ == '__main__':
    unittest.main()
