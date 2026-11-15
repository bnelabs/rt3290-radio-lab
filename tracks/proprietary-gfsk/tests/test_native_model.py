# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_model import (ADV_ACCESS_ADDRESS, DTM_ACCESS_ADDRESS, air_address_for_ble_sync,
                          dtm_channel_to_logical, nrf_to_dtm_channel, parse_le_rxbi,
                          projected_esb_header, sync_air_bits, whitening_mask)


class NativeModels(unittest.TestCase):
    def test_dtm_sync_independent_core_vector(self):
        # Bluetooth Core 6.0 Vol 6 Part F 4.1.2: synchronization in transmission order.
        self.assertEqual(sync_air_bits(DTM_ACCESS_ADDRESS), '10010100100000100110111010001110')
        self.assertEqual(air_address_for_ble_sync(DTM_ACCESS_ADDRESS).hex(), '94826e8e')
        self.assertEqual(air_address_for_ble_sync(ADV_ACCESS_ADDRESS).hex(), '6b7d9171')
        self.assertNotEqual(air_address_for_ble_sync(DTM_ACCESS_ADDRESS), bytes.fromhex('71764129'))

    def test_whitening_independent_core37_vector(self):
        # Core 6.0 Vol 6 Part C 4.1 first 64 chronological bits for channel index 37.
        self.assertEqual(whitening_mask(37, 64),
                         '1011000101001011111010101000010110111100111001010110011000001101')
        for channel, length in ((40, 1), (-1, 1), (0, 1025)):
            with self.assertRaises(ValueError):
                whitening_mask(channel, length)

    def test_all_40_native_channel_centers(self):
        indices = [dtm_channel_to_logical(i) for i in range(40)]
        self.assertEqual(sorted(indices), list(range(40)))
        self.assertEqual([indices[i] for i in (0, 12, 39)], [37, 38, 39])
        for channel in range(40):
            self.assertEqual(nrf_to_dtm_channel(2 + 2 * channel), channel)
        self.assertIsNone(nrf_to_dtm_channel(37))  # Original Wi-Fi-side proposed 2437 MHz.
        self.assertIsNone(nrf_to_dtm_channel(0))
        self.assertIsNone(nrf_to_dtm_channel(82))
        with self.assertRaises(ValueError):
            dtm_channel_to_logical(40)

    def test_descriptor_frozen_little_endian_words(self):
        # Manually specified independent words: not assembled by a mirror encoder.
        fields = parse_le_rxbi(bytes.fromhex('23a12583260d5505efcdabf9d5a53412'))
        expected = {'length_reported': 0x123, 'packet_type': 0xa, 'adv_tag': True,
                    'crc_error_reported': True, 'advertising': True, 'ch_sel_raw': 0,
                    'queue_select': 1, 'channel_raw': 38, 'logical_link_index': 13,
                    'intraslot_counter_raw': 0x555, 'bt_clock_raw': 0x9abcdef,
                    'rssi_raw': 0xd5, 'lna_raw': 1, 'baseband_ack_raw': 0xa, 'pdu_header_raw': 0x1234}
        self.assertEqual(fields, expected)
        for length in (0, 15, 17, 2048):
            with self.assertRaises(ValueError):
                parse_le_rxbi(bytes(length))

    def test_matching_sync_does_not_fix_header_or_tail(self):
        case = projected_esb_header(bytes.fromhex('94826e8e'), bytes.fromhex('0011aa55'))
        self.assertTrue(case['sync_matches'])
        self.assertEqual(case['hypothetical_ble_header_hex'], '0801')
        self.assertEqual(case['low_header_type_nibble'], 8)  # Not legacy scan type 0..6.
        self.assertEqual(case['hypothetical_legacy_scan_length'], 1)  # Below AdvA minimum.
        for length in range(33):
            result = projected_esb_header(bytes.fromhex('94826e8e'), bytes(length))
            self.assertEqual(result['esb_bits_after_sync_mod_8'], 1)
        with self.assertRaises(ValueError):
            projected_esb_header(bytes.fromhex('c2a739d46b'), b'1234')

    def test_normal_ble_dewhitening_changes_esb_interpretation(self):
        plain = projected_esb_header(bytes.fromhex('6b7d9171'), bytes.fromhex('0011aa55'),
                                     access_address=ADV_ACCESS_ADDRESS)
        whitened = projected_esb_header(bytes.fromhex('6b7d9171'), bytes.fromhex('0011aa55'),
                                        access_address=ADV_ACCESS_ADDRESS, whiten_channel=37)
        self.assertTrue(whitened['sync_matches'])
        self.assertNotEqual(plain['hypothetical_ble_header_hex'], whitened['hypothetical_ble_header_hex'])
        self.assertFalse(whitened['physical_demodulation_or_dma_delivery_proven'])


if __name__ == '__main__':
    unittest.main()
