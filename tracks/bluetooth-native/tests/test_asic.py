# SPDX-License-Identifier: GPL-2.0-only
import contextlib
import io
from pathlib import Path
import stat
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from observe_asic import READ32, REGISTER, interpret, main, observe, read_borrowed_version, read_version


class AsicReadTests(unittest.TestCase):
    def test_family_revision_and_gate_boundary(self):
        for revision, expected in [(2, False), (3, False), (0x10, False), (0x11, True), (0x1d, True)]:
            with self.subTest(revision=revision):
                result = interpret(0x32900000 | revision)
                self.assertEqual(result['vendor_asic_gate_allows_le'], expected)
                self.assertFalse(result['le_radio_functionality_verified'])

    def test_invalid_words_and_unknown_family_rejected(self):
        for word in (0, 0xffffffff, 0x12340011):
            with self.assertRaises(ValueError):
                interpret(word)

    def test_exact_read_only_ioctl_and_layout(self):
        def ioctl(fd, request, argument, mutate):
            self.assertEqual((fd, request, mutate), (7, READ32, True))
            self.assertEqual(len(argument), 16)
            self.assertEqual(struct.unpack('<QI4x', argument), (REGISTER, 0xffffffff))
            struct.pack_into('<I', argument, 8, 0x3290001d)
        with patch('observe_asic.fcntl.ioctl', side_effect=ioctl) as call:
            self.assertEqual(read_version(7), 0x3290001d)
        self.assertEqual(call.call_count, 1)

    def test_borrowed_descriptors_closed_after_read_error(self):
        info = types.SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=192 << 8)
        with patch('observe_asic.os.pidfd_open', return_value=6), \
             patch('observe_asic.duplicate_descriptor', return_value=7), \
             patch('observe_asic.os.fstat', return_value=info), \
             patch('observe_asic.read_version', side_effect=OSError('fixture')), \
             patch('observe_asic.os.close') as close:
            with self.assertRaises(OSError):
                read_borrowed_version(123, 3)
        self.assertEqual([c.args[0] for c in close.call_args_list], [7, 6])

    def test_wrong_character_device_rejected_before_ioctl(self):
        info = types.SimpleNamespace(st_mode=stat.S_IFREG, st_rdev=0)
        with patch('observe_asic.os.pidfd_open', return_value=6), \
             patch('observe_asic.duplicate_descriptor', return_value=7), \
             patch('observe_asic.os.fstat', return_value=info), \
             patch('observe_asic.os.close'), patch('observe_asic.read_version') as read:
            with self.assertRaises(ValueError):
                read_borrowed_version(123, 3)
            read.assert_not_called()

    def test_duplication_error_closes_pidfd(self):
        with patch('observe_asic.os.pidfd_open', return_value=6), \
             patch('observe_asic.duplicate_descriptor', side_effect=PermissionError('fixture')), \
             patch('observe_asic.os.close') as close:
            with self.assertRaises(PermissionError):
                read_borrowed_version(123, 3)
        close.assert_called_once_with(6)

    def test_wrong_lock_file_stops_before_device_access(self):
        with tempfile.TemporaryDirectory() as name:
            common = Path(name)
            (common / 'rt3290-hardware.lock').touch()
            with (common / 'other-lock').open('w') as other, \
                 patch('observe_asic.os.geteuid', return_value=0), \
                 patch('observe_asic.platform.machine', return_value='x86_64'), \
                 patch('observe_asic.subprocess.check_output', return_value=str(common)), \
                 patch('observe_asic.read_borrowed_version') as read:
                with self.assertRaisesRegex(ValueError, 'common hardware lock'):
                    observe(123, other.fileno())
                read.assert_not_called()

    def test_plan_uses_no_process_descriptor_or_device(self):
        with patch('sys.argv', ['observe_asic.py']), \
             patch('observe_asic.os.pidfd_open', side_effect=AssertionError('Unexpected access')), \
             patch('observe_asic.observe', side_effect=AssertionError('Unexpected observation')), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            main()
        self.assertIn('"execute": false', output.getvalue())


if __name__ == '__main__':
    unittest.main()
