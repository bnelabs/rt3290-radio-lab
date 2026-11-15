# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assess import channel_case, timing_case


class ConditionalModels(unittest.TestCase):
    def test_exact_center_and_edge(self):
        self.assertEqual(channel_case(6, 37)['nominal_offset_mhz'], 0)
        self.assertTrue(channel_case(6, 46)['fits_ideal_window'])
        self.assertFalse(channel_case(6, 47)['fits_ideal_window'])
        self.assertFalse(channel_case(6, 80)['fits_ideal_window'])
        self.assertIsNone(channel_case(6, 37)['physical_receive_passband_hz'])

    def test_short_frame_and_lane_counterexample(self):
        case = timing_case(2, 40_000_000, 1_000_000, 4)
        self.assertEqual(case['frame_bits'], 105)
        self.assertEqual(case['frame_airtime_us'], 105)
        self.assertAlmostEqual(case['assumed_buffer_duration_us'], 409.6)
        self.assertAlmostEqual(case['ideal_full_frame_phase_fraction_at_1ms_period'], .2846)
        self.assertFalse(timing_case(2, 40_000_000, 250_000, 4)['entire_frame_and_guard_fits'])
        self.assertFalse(timing_case(4, 80_000_000, 1_000_000, 4)['entire_frame_and_guard_fits'])
        self.assertTrue(timing_case(2, 80_000_000, 2_000_000, 32)['entire_frame_and_guard_fits'])


if __name__ == '__main__':
    unittest.main()
