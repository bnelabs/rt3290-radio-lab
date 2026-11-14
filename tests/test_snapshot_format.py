# SPDX-License-Identifier: GPL-2.0-only
from pathlib import Path
import struct
import unittest

from snapshot_format import decode_snapshot, validate_probe_header

ROOT = Path(__file__).resolve().parents[1]


def probe_header():
    words = [0] * 48
    words[:3] = [0x52333239, 4, 32768]
    words[15] = 3  # PCI I/O + memory, no bus mastering.
    words[16] = words[17] = words[41] = 0x4a07f3
    words[32] = 1090
    words[33] = 0x4a006d
    words[37], words[38], words[44] = 0x0f, 0x07, 0x0f
    words[39] = words[45] = 0x00050f0a
    words[40] = 0x00050f00
    words[42], words[46], words[47] = 1, 8, 0
    return words


class SnapshotTests(unittest.TestCase):
    def test_existing_recorded_format_and_buffers(self):
        directory = ROOT / 'locked-capture/runs/1794686799839262844'
        words, before, after = decode_snapshot((directory / 'snapshot.bin').read_bytes())
        self.assertEqual(words[1], 3)
        self.assertEqual(before, (directory / 'before.bin').read_bytes())
        self.assertEqual(after, (directory / 'after.bin').read_bytes())

    def test_new_format_preserves_buffer_boundaries(self):
        header = probe_header()
        raw = struct.pack('<48I', *header) + b'A' * 32768 + b'B' * 32768
        words, before, after = decode_snapshot(raw)
        self.assertEqual(before, b'A' * 32768)
        self.assertEqual(after, b'B' * 32768)
        self.assertTrue(all(validate_probe_header(words).values()))

    def test_rejects_truncation_and_unknown_format(self):
        for raw in [b'', b'\0' * 12,
                    struct.pack('<3I', 0x52333239, 5, 32768),
                    struct.pack('<48I', *probe_header()) + b'A' * 32768]:
            with self.subTest(length=len(raw)):
                with self.assertRaises(ValueError):
                    decode_snapshot(raw)

    def test_rejects_tx_dma_or_restore_failures(self):
        for index, value in [(15, 7), (38, 0x0f), (40, 0x00050f0a),
                             (46, 12), (47, 5), (41, 0x4a006d),
                             (42, 0), (44, 7), (45, 0), (33, 0x4a07f3)]:
            with self.subTest(index=index):
                words = probe_header()
                words[index] = value
                with self.assertRaises(ValueError):
                    validate_probe_header(words)

    def test_rejects_unapproved_frequency_and_changed_divider(self):
        for index, value in [(32, 5200), (17, 0x4807f3)]:
            words = probe_header()
            words[index] = value
            with self.assertRaises(ValueError):
                validate_probe_header(words)


if __name__ == '__main__':
    unittest.main()
