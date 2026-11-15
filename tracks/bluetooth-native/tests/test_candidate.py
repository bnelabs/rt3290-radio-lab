# SPDX-License-Identifier: GPL-2.0-only
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helper_candidate import HERE, CANDIDATE_SHA256, PATCHES, build_image
from trace_helper import import_fields, process_start, publish_json, snapshot, validate_pair


class CandidateTests(unittest.TestCase):
    def test_unreviewed_input_rejected(self):
        with self.assertRaises(ValueError):
            build_image(b'unreviewed ELF')

    def test_pinned_image_changes_only_the_reviewed_instruction_spans(self):
        source = HERE / '.cache/loimu/tools/rtbt'
        if not source.exists():
            self.skipTest('Pinned cached helper unavailable')
        original = source.read_bytes()
        candidate = build_image(original)
        self.assertEqual(hashlib.sha256(candidate).hexdigest(), CANDIDATE_SHA256)
        allowed = {i for offset, before in PATCHES for i in range(offset, offset + len(before))}
        changed = {i for i, (a, b) in enumerate(zip(original, candidate)) if a != b}
        self.assertTrue(changed <= allowed)
        # One original immediate byte was already 0x90: 15 replaced bytes, 14 differences.
        self.assertEqual(len(changed), 14)
        for offset, before in PATCHES:
            self.assertEqual(candidate[offset:offset + len(before)], b'\x90' * len(before))
        self.assertEqual(len(original), len(candidate))
        self.assertEqual(original[0xf4320:0xfe31b], candidate[0xf4320:0xfe31b])


class StateTests(unittest.TestCase):
    def test_import_writes_only_measured_word_and_derived_flag(self):
        writes = []
        state = dict(adapter_pointer='0x100000', asic_word='0x32900003', le_flag=0)
        asic = dict(asic_version_register_word='0x32900015', vendor_asic_gate_allows_le=True)
        import_fields(lambda address, data: writes.append((address, data)), state, asic)
        self.assertEqual(writes, [(0x100020, struct.pack('<Q', 0x32900015)), (0x12ec6d, b'\x01')])

    def test_import_rejects_unreviewed_measurement_or_initial_state_before_writing(self):
        state = dict(adapter_pointer='0x100000', asic_word='0x32900003', le_flag=0)
        good = dict(asic_version_register_word='0x32900015', vendor_asic_gate_allows_le=True)
        cases = [(state, dict(good, asic_version_register_word='0x32900010')),
                 (state, dict(good, vendor_asic_gate_allows_le=False)),
                 (state, dict(good, error='ioctl failed')),
                 (dict(state, le_flag=1), good)]
        for initial, asic in cases:
            with self.subTest(initial=initial, asic=asic), self.assertRaises(ValueError):
                import_fields(lambda *_: self.fail('Unexpected field write'), initial, asic)

    def test_identity_publication_is_complete_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'identity.json'
            publish_json(target, {'helper_pid': 123})
            before = target.read_bytes()
            self.assertIn(b'123', before)
            self.assertFalse(target.with_name(target.name + '.pending').exists())
            with self.assertRaises(FileExistsError):
                publish_json(target, {'helper_pid': 456})
            self.assertEqual(target.read_bytes(), before)

    def fixture(self, word=0x32900015, flag=1, pointer=0x100000):
        self.reads = []
        values = {0x7ff8: struct.pack('<Q', pointer), pointer + 0x20: struct.pack('<Q', word),
                  pointer + 0x2ec6d: bytes([flag])}
        def read(address, size):
            self.reads.append((address, size))
            return values[address][:size]
        return read

    def test_narrow_valid_snapshot_and_frame_slot(self):
        value = snapshot(self.fixture(), 0x8000, 8, '00100000-00130000 rw-p 00000000 00:00 0 [heap]')
        self.assertEqual(value['asic_word'], '0x32900015')
        self.assertEqual(value['le_flag'], 1)
        self.assertEqual(self.reads, [(0x7ff8, 8), (0x100020, 8), (0x12ec6d, 1)])

    def test_unmapped_fields_rejected_before_field_reads(self):
        with self.assertRaises(ValueError):
            snapshot(self.fixture(), 0x8000, 8, '00100000-00101000 rw-p 00000000 00:00 0')
        self.assertEqual(self.reads, [(0x7ff8, 8)])

    def test_invalid_asic_or_flag_rejected(self):
        maps = '00100000-00130000 rw-p 00000000 00:00 0'
        for word, flag in [(0x32900003, 0), (0x32900015, 0), (0x32900015, 2), (0xffffffff, 1)]:
            with self.subTest(word=word, flag=flag), self.assertRaises(ValueError):
                snapshot(self.fixture(word, flag), 0x8000, 8, maps)

    def test_null_or_unaligned_pointer_rejected(self):
        for pointer in (0, 0x100001):
            with self.assertRaises(ValueError):
                snapshot(self.fixture(pointer=pointer), 0x8000, 8, '')
            self.assertEqual(self.reads, [(0x7ff8, 8)])

    def test_pair_requires_same_pointer_word_and_flag(self):
        first = dict(adapter_pointer='0x100000', asic_word='0x32900015', le_flag=1)
        validate_pair(first, dict(first))
        for key, value in [('adapter_pointer', '0x200000'), ('asic_word', '0x32900003'), ('le_flag', 0)]:
            with self.assertRaises(ValueError):
                validate_pair(first, dict(first, **{key: value}))

    def test_start_time_parser_handles_parentheses_and_spaces(self):
        with patch('trace_helper.Path.read_text', return_value='123 (helper name (x)) S ' + ' '.join(str(i) for i in range(4, 23))):
            self.assertEqual(process_start(123), 22)


if __name__ == '__main__':
    unittest.main()
