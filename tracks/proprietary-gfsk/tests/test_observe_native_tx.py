# SPDX-License-Identifier: GPL-2.0-only
from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import observe_native_tx as observer


def fixture():
    # Synthetic ELF load metadata, process maps and memory; never a real PID.
    raw = bytearray(128)
    raw[:6] = b'\x7fELF\x02\x01'
    struct.pack_into('<HH', raw, 16, 2, 62)
    struct.pack_into('<Q', raw, 32, 64)
    struct.pack_into('<HH', raw, 54, 56, 1)
    struct.pack_into('<II6Q', raw, 64, 1, 6, 0xf3000, 0x6f3000, 0, 0xf000, 0x10000, 4096)
    pointer = 0x7b1300000000
    image = (8, 2, 12345)
    maps = [(pointer, pointer + 0x40000, 'rw-p', 0, (0, 0, 0), ''),
            (0x702000, 0x703000, 'rw-p', 0, (0, 0, 0), ''),
            (0x6f4000, 0x702000, 'rw-p', 0xf4000, image, '/ignored/helper')]
    memory = {pointer + 0x20: struct.pack('<Q', 0x32900015), pointer + 0x28: bytes([0xa0, 1, 1]),
              pointer + 0x2eb40: bytes([3, 3, 3]), pointer + 0x2ec6d: bytes([1, 0]),
              observer.GLOBAL: struct.pack('<Q', 0x6f4188), 0x6f4188: bytes.fromhex('0412233445')}
    return pointer, image, maps, bytes(raw), memory


class ObserverTests(unittest.TestCase):
    def test_plan_cannot_observe_or_publish(self):
        stream = io.StringIO()
        with patch.object(observer, 'observe', side_effect=AssertionError('target access')), \
             patch.object(observer, 'publish_new', side_effect=AssertionError('output write')), redirect_stdout(stream):
            self.assertEqual(observer.main(['--bridge-state', '/unused', '--output', '/unused']), 0)
        plan = json.loads(stream.getvalue())
        self.assertEqual(plan['mode'], 'PLAN')
        self.assertFalse(plan['target_access'])

    def test_guarded_snapshot_exact_reads_and_redaction(self):
        pointer, image, maps, raw, memory = fixture()
        requests = []
        def read(address, size):
            requests.append((address, size))
            return memory[address][:size]
        result = observer.snapshot(read, maps, pointer, image, raw)
        self.assertEqual(result['selected_codes_raw']['advertising'], 0x34)
        self.assertIsNone(result['measured_power_dbm'])
        self.assertEqual(sum(n for _, n in requests), 29)
        self.assertEqual(max(n for _, n in requests), 8)
        text = json.dumps(result)
        self.assertNotIn(hex(pointer), text)
        self.assertNotIn('12345', text)
        self.assertNotIn('/ignored/helper', text)

    def test_unknown_table_and_invalid_mapping_refuse_before_table_read(self):
        pointer, image, maps, raw, memory = fixture()
        memory[observer.GLOBAL] = struct.pack('<Q', 0xdeadbeef)
        with self.assertRaisesRegex(ValueError, 'no location or length'):
            observer.snapshot(lambda a, n: memory[a], maps, pointer, image, raw)
        memory[observer.GLOBAL] = struct.pack('<Q', 0x6f4188)
        for bad_maps in (maps[:-1], maps[:2] + [(0x6f4000, 0x702000, 'rw-p', 0xf4000, (8, 2, 999), '')],
                         maps[:2] + [(0x6f4000, 0x702000, 'rw-p', 0xf3000, image, '')]):
            with self.assertRaises(ValueError):
                observer.snapshot(lambda a, n: memory[a], bad_maps, pointer, image, raw)

    def test_class2_bound_and_short_read(self):
        pointer, image, maps, raw, memory = fixture()
        memory[observer.GLOBAL] = struct.pack('<Q', 0x6f418d)
        memory[0x6f418d] = bytes.fromhex('040c1c2c')
        result = observer.snapshot(lambda a, n: memory[a], maps, pointer, image, raw)
        self.assertEqual(result['power_table_class'], 'class2')
        memory[pointer + 0x2eb40] = bytes([3, 4, 3])
        with self.assertRaisesRegex(ValueError, 'index'):
            observer.snapshot(lambda a, n: memory[a], maps, pointer, image, raw)
        memory[pointer + 0x20] = b''
        with self.assertRaisesRegex(ValueError, 'Short'):
            observer.snapshot(lambda a, n: memory[a], maps, pointer, image, raw)

    def test_existing_exclusive_flock_required(self):
        observer.require_lock_record('pos: 0\nlock:\t1: FLOCK ADVISORY WRITE 42 08:02:12345 0 EOF\n', (8, 2, 12345))
        for text in ('pos: 0\n', 'lock: 1: FLOCK ADVISORY READ 42 08:02:12345 0 EOF',
                     'lock: 1: FLOCK ADVISORY WRITE 42 08:02:12346 0 EOF'):
            with self.assertRaises(ValueError):
                observer.require_lock_record(text, (8, 2, 12345))

    def test_bridge_identity_both_stages(self):
        state = {'state_import_verified': True, 'debugger_used': False, 'helper_sha256': observer.ELF_SHA256,
                 'helper_code_changed': False, 'firmware_changed': False, 'imported_field_bytes_per_epoch': 9,
                 'completed_import_epochs': 1, 'preload_sha256': 'a' * 64, 'helper_pid': 42, 'process_start_ticks': 123,
                 'observations': [{'stage': stage, 'asic_word': '0x32900015', 'le_flag': 1,
                                   'adapter_pointer': '0x7b1300000000'} for stage in
                                  ('imported_before_capability_selection', 'verified_after_initialization_before_SYNC')]}
        self.assertEqual(observer.bridge_identity(state), (42, 123, 0x7b1300000000))
        for field, value in [('helper_sha256', 'bad'), ('state_import_verified', False), ('debugger_used', True)]:
            bad = copy.deepcopy(state)
            bad[field] = value
            with self.assertRaises(ValueError):
                observer.bridge_identity(bad)
        bad = copy.deepcopy(state)
        bad['observations'][1]['adapter_pointer'] = '0x7b1300000008'
        with self.assertRaises(ValueError):
            observer.bridge_identity(bad)

    def test_stat_command_parentheses_and_non_pie(self):
        tail = ['S'] + ['0'] * 18 + ['54321']
        self.assertEqual(observer.start_ticks('42 (a tricky ) name) ' + ' '.join(tail)), 54321)
        _, _, _, raw, _ = fixture()
        pie = bytearray(raw)
        struct.pack_into('<H', pie, 16, 3)
        with self.assertRaises(ValueError):
            observer.elf_offset(pie, observer.GLOBAL, 8, file_backed=False)


if __name__ == '__main__':
    unittest.main()
