# SPDX-License-Identifier: MIT
"""Evidence-gate checks, including corrupt frames with otherwise valid FCS."""
import json
import io
from pathlib import Path
import socket
import struct
import tempfile
import unittest

import experiment as e
from capture_existing import capture_records


class AirtimeTests(unittest.TestCase):
    def test_known_airtimes(self):
        # 83-octet PSDU is 664 bits: long 1 Mbps = 192 + 664 us.
        self.assertEqual(e.airtime_us(83, 2), 856)
        self.assertEqual(e.airtime_us(83, 4), 524)
        self.assertEqual(e.airtime_us(83, 11), 313)
        self.assertEqual(e.airtime_us(83, 22), 253)
        self.assertEqual(e.airtime_us(83, 11, True), 217)
        self.assertEqual(e.airtime_us(83, 22, True), 157)

    def test_tone_capacity_boundaries(self):
        # Within a 248 us advertising tone, short 2 Mbps has room for 38
        # *total PSDU octets*, not 38 bytes of our application message.
        self.assertEqual(e.airtime_us(38, 4, True), 248)
        self.assertGreater(e.airtime_us(39, 4, True), 248)
        plan = e.make_plan()
        self.assertEqual(plan['psdu_octets_including_fcs'], 83)
        fits = [(t['rate_mbps'], t['short_preamble']) for t in plan['airtime']
                if t['fits_assumed_248us_tone']]
        self.assertEqual(fits, [(5.5, True), (11.0, True)])

    def test_invalid_inputs(self):
        for args in [(83, 2, True), (0, 2), (83, 12)]:
            with self.assertRaises(ValueError):
                e.airtime_us(*args)
        for kwargs in [{'nonce_hex': 'abcd'}, {'count': 0}, {'count': 4097},
                       {'message': b'x' * 513}]:
            with self.assertRaises(ValueError):
                e.make_plan(**kwargs)


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.plan = e.make_plan()
        self.frame = bytes.fromhex(self.plan['frames_hex'][0])

    def reject(self, raw, reason):
        with self.assertRaisesRegex(ValueError, '^' + reason + '$'):
            e.validate_record(raw, self.plan)

    def refcs(self, frame):
        return frame[:-4] + e.crc(frame[:-4])

    def test_crc_check_vector(self):
        self.assertEqual(e.crc(b'123456789').hex(), '2639f4cb')

    def test_roundtrip_all_sequences(self):
        for n, frame in enumerate(self.plan['frames_hex']):
            sequence, metadata = e.validate_record(e.wrap(bytes.fromhex(frame)), self.plan)
            self.assertEqual(sequence, n)
            self.assertIsNone(metadata['tsft_us'])
            self.assertEqual(metadata['frequency_mhz'], 2437)

    def test_bad_fcs_and_missing_fcs(self):
        self.reject(e.wrap(self.frame, flags=0x50), 'driver_bad_fcs')
        self.reject(e.wrap(self.frame[:-4], flags=0), 'fcs_not_available')
        self.reject(e.wrap(self.frame[:-1] + bytes([self.frame[-1] ^ 1])), 'fcs_mismatch')

    def test_bad_application_crc_with_good_fcs(self):
        bad = bytearray(self.frame)
        bad[-5] ^= 1
        self.reject(e.wrap(self.refcs(bad)), 'application_crc_mismatch')

    def test_stripped_fcs_is_explicit_and_separate(self):
        raw = e.wrap(self.frame[:-4], flags=0)
        self.reject(raw, 'fcs_not_available')
        sequence, meta = e.validate_record(raw, self.plan, allow_stripped_fcs=True)
        self.assertEqual(sequence, 0)
        self.assertEqual(meta['fcs_evidence'], 'driver_flag_clear_only')
        bad = bytearray(self.frame[:-4])
        bad[-1] ^= 1
        with self.assertRaisesRegex(ValueError, '^application_crc_mismatch$'):
            e.validate_record(e.wrap(bad, flags=0), self.plan, True)
        with self.assertRaisesRegex(ValueError, '^driver_bad_fcs$'):
            e.validate_record(e.wrap(self.frame[:-4], flags=0x40), self.plan, True)

    def test_wrong_known_content_with_good_crcs(self):
        self.reject(e.wrap(e.make_frame(b'WRONG', bytes.fromhex(e.DEMO_NONCE), 0)),
                    'wrong_known_message')
        self.reject(e.wrap(e.make_frame(b'RT3290-BACKSCATTER', b'\x00' * 16, 0)),
                    'wrong_run_nonce')
        self.reject(e.wrap(e.make_frame(b'RT3290-BACKSCATTER', bytes.fromhex(e.DEMO_NONCE), 16)),
                    'sequence_out_of_contract')

    def test_header_contract(self):
        for offset, bit, reason in [(1, 0x40, 'unsupported_frame_control'),
                                    (0, 0x80, 'unsupported_frame_control'),
                                    (22, 1, 'fragment_unsupported'),
                                    (23, 1, 'sequence_out_of_contract'),
                                    (10, 1, 'wrong_laboratory_addresses'),
                                    (24, 1, 'wrong_llc')]:
            bad = bytearray(self.frame)
            bad[offset] ^= bit
            self.reject(e.wrap(self.refcs(bad)), reason)

    def test_metadata_gate(self):
        self.reject(e.wrap(self.frame, frequency=2412), 'frequency_missing_or_wrong')
        self.reject(e.wrap(self.frame, rate=12), 'legacy_b_rate_missing_or_wrong')
        self.reject(e.wrap(self.frame, flags=0x30), 'padded_frame_unsupported')
        self.reject(e.wrap(self.frame, flags=0x12), 'short_preamble_at_1mbps')

    def test_extended_bitmap_and_tsft_alignment(self):
        # Extra presence word ends at byte 12; TSFT requires padding to 16.
        header = struct.pack('<BBHII', 0, 0, 31, 0x8000002f, 0)
        header += b'\x00' * 4 + struct.pack('<QBBHHb', 1234, 0x10, 2, 2437, 0xa0, -61)
        seq, meta = e.validate_record(header + self.frame, self.plan)
        self.assertEqual(seq, 0)
        self.assertEqual(meta['tsft_us'], 1234)
        self.assertEqual(meta['signal_dbm'], -61)

    def test_no_metadata_defaults(self):
        raw = struct.pack('<BBHI', 0, 0, 8, 0) + self.frame
        self.reject(raw, 'fcs_not_available')
        for raw in [b'', b'\x00' * 7, struct.pack('<BBHI', 0, 0, 8, 0x80000000)]:
            with self.assertRaises(ValueError):
                e.radiotap(raw)


class CaptureTests(unittest.TestCase):
    def test_coordinator_recorder_offline_with_unix_sockets(self):
        # A local Unix datagram pair exercises retention/PCAP framing without
        # opening a packet socket or touching any network interface.
        plan = e.make_plan(count=1)
        raw = e.wrap(bytes.fromhex(plan['frames_hex'][0]))
        unrelated = bytearray(raw)
        unrelated[15 + 10] ^= 1
        stream = io.BytesIO()
        receiver, sender = socket.socketpair(type=socket.SOCK_DGRAM)
        with receiver, sender:
            sender.send(unrelated)
            sender.send(raw)
            statistics = capture_records(receiver, stream, .5, limit=1)
        self.assertEqual(statistics['inspected_records'], 2)
        self.assertEqual(statistics['kept_laboratory_source_records'], 1)
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'local.pcap'
            path.write_bytes(stream.getvalue())
            self.assertEqual(e.check(path, plan)['accepted_recomputed_fcs_count'], 1)

    def test_demo_counts_and_rejection_reasons(self):
        with tempfile.TemporaryDirectory() as name:
            result = e.demo(Path(name))
            self.assertEqual(result['records'], 25)
            self.assertEqual(result['accepted_unique_count'], 16)
            self.assertEqual(result['missing_sequences'], [])
            self.assertEqual(len(result['rejected_or_duplicate']), 9)
            self.assertEqual(sum(result['rejected_or_duplicate'].values()), 9)
            self.assertIsNone(result['rf_provenance_verified'])
            self.assertEqual(json.loads((Path(name) / 'offline.json').read_text()), result)
            self.assertEqual(result['accepted_recomputed_fcs_count'], 16)
            stripped = json.loads((Path(name) / 'stripped-fcs-offline.json').read_text())
            self.assertEqual(stripped['accepted_unique_count'], 16)
            self.assertEqual(stripped['accepted_recomputed_fcs_count'], 0)
            self.assertEqual(stripped['accepted_driver_status_only_count'], 16)
            self.assertEqual(stripped['rejected_or_duplicate'], {'application_crc_mismatch': 1})

    def test_partial_capture_and_duplicates(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'partial.pcap'
            plan = e.make_plan(count=2)
            raw = e.wrap(bytes.fromhex(plan['frames_hex'][0]))
            e.write_pcap(path, [raw, raw])
            result = e.check(path, plan)
            self.assertEqual(result['accepted_unique_count'], 1)
            self.assertEqual(result['missing_sequences'], [1])
            self.assertEqual(result['rejected_or_duplicate'], {'duplicate_sequence': 1})

    def test_big_endian_nanoseconds(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'big.pcap'
            plan = e.make_plan(count=1)
            raw = e.wrap(bytes.fromhex(plan['frames_hex'][0]))
            path.write_bytes(struct.pack('>IHHIIII', 0xa1b23c4d, 2, 4, 0, 0, 65535, 127)
                             + struct.pack('>IIII', 1, 123456789, len(raw), len(raw)) + raw)
            self.assertEqual(e.check(path, plan)['accepted_unique_count'], 1)

    def test_capture_container_failures(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'bad.pcap'
            header = struct.pack('<IHHIIII', 0xa1b2c3d4, 2, 4, 0, 0, 65535, 127)
            for data in [b'', b'pcapng', header + b'\x00',
                         header + struct.pack('<IIII', 0, 0, 5, 6) + b'abcde',
                         header + struct.pack('<IIII', 0, 0, 5, 5) + b'abc']:
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    list(e.pcap_records(path))


if __name__ == '__main__':
    unittest.main()
