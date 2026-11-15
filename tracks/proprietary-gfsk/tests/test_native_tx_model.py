# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_tx_model import advertising_start_clock, calibration_reference, physical_power_location, power_tables


class NativeTxModels(unittest.TestCase):
    def test_new_format_independent_literal_word_vector(self):
        result = power_tables(1, word_a4=0x1000, word_d0=0x1204, word_d2=0x3423, word_9c=0xff45)
        self.assertEqual(result['selected_table_hex'], '0412233445')
        self.assertEqual(result['index3_code_raw'], 0x34)
        self.assertIsNone(result['physical_power_dbm'])

    def test_blank_format_and_zero_read_distinction(self):
        self.assertEqual(power_tables(1)['index3_code_raw'], 0x2c)
        self.assertEqual(power_tables(0)['index3_code_raw'], 0x28)
        result = power_tables(1, word_a4=0, word_d0=0, word_d2=0, word_9c=0)
        self.assertEqual(result['selected_table_hex'], '0000000000')
        self.assertEqual(result['selected_class'], 1)
        self.assertIsNone(result['physical_power_dbm'])  # Zero code does not prove a disabled PA.

    def test_class2_branch_uses_its_own_table(self):
        self.assertEqual(power_tables(0, word_d0=0x26)['selected_table_hex'], '060e1e2e')
        new = power_tables(1, word_a4=0x2000, word_d0=0x1204, word_d2=0x3423, word_9c=0x45)
        self.assertEqual(new['class1_hex'], '0412233445')
        self.assertEqual(new['selected_table_hex'], '040c1c2c')

    def test_reference_clamp_boundaries(self):
        for source, expected in ((0xaff, 0xcec), (0xb00, 0xb00), (0xe00, 0xe00),
                                 (0xe01, 0xcec), (0xffff, 0xcec), (0, 0xcec)):
            self.assertEqual(calibration_reference(source), expected)

    def test_clock_wrap_and_physical_not_logical_index(self):
        self.assertEqual(advertising_start_clock(0x1234567), 0x1234568)
        self.assertEqual(advertising_start_clock(0xffffffd), 0)
        self.assertEqual(advertising_start_clock(0xffffffff), 0)
        self.assertEqual(physical_power_location(12), 0xe724)
        self.assertEqual(physical_power_location(14), 0xe7a4)
        with self.assertRaises(ValueError):
            physical_power_location(24)  # A logical-link ID is not a physical-link index.

    def test_inputs_remain_bounded(self):
        for version in (-1, 256):
            with self.assertRaises(ValueError):
                power_tables(version)
        for word in (-1, 65536):
            with self.assertRaises(ValueError):
                power_tables(1, word_d0=word)


if __name__ == '__main__':
    unittest.main()
