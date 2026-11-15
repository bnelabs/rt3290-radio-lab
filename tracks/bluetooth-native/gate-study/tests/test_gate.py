# SPDX-License-Identifier: GPL-2.0-only
import os
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from emulate_gate import ADAPTER, ASIC_WORD, LE_FLAG, MMIO, Elf, GateMachine, ScopeViolation, scenario
from unicorn import UcError

ORIGINAL = Path(os.environ.get('RTBT_GATE_ORIGINAL', HERE / '.cache/rtbt-original'))
NEWER = Path(os.environ.get('RTBT_GATE_NEWER', HERE / '.cache/rtbt-firmware-2014'))


class GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = ORIGINAL.read_bytes()
        cls.newer = NEWER.read_bytes()
        cls.elf = Elf(cls.data)

    def test_independent_table_selection_and_le_response(self):
        for flag in (0, 1):
            with self.subTest(flag=flag):
                result = scenario(self.data, 'original', flag, 'tables-only')
                state = result['initialized']
                label = 'CoreV40' if flag else 'CoreV21'
                table = self.elf.code(label + 'SupportedCommands')
                features = self.elf.code(label + 'SupportedFeatures')
                self.assertEqual(bytes.fromhex(state['supported_commands']), table)
                self.assertEqual(bytes.fromhex(state['lmp_features']), features)
                self.assertEqual(state['hci_version'], 6 if flag else 4)
                self.assertEqual(bool(table[25] & 4), bool(flag))
                self.assertEqual(bool(table[26] & 12), bool(flag))
                if flag:
                    self.assertEqual(result['dispatch']['return_status'], 0)
                    self.assertEqual(result['dispatch']['events'][0]['return_parameters'], '00 01 00 00 00 00 00 00 00')
                else:
                    self.assertEqual(result['dispatch']['return_status'], 0x0c)
                    self.assertEqual(result['dispatch']['events'], [])

    def test_original_initialization_erases_both_seeded_flags(self):
        for image in (self.data, self.newer):
            for flag in (0, 1):
                result = scenario(image, 'original', flag, 'BT_Initialise')
                self.assertEqual(result['initialized']['le_flag'], 0)
                self.assertEqual(result['initialized']['asic_word'], '0x32900003')
                self.assertEqual(result['dispatch']['return_status'], 0x0c)
                self.assertNotIn('HCI_LE_Read_Local_Supported_Features_Command', result['executed_entries'])

    def test_single_instruction_change_preserves_flag_but_not_asic_word(self):
        result = scenario(self.data, 'keep-le', 1, 'BT_Initialise', 0x3290001d)
        self.assertEqual(result['initialized']['le_flag'], 1)
        self.assertEqual(result['initialized']['asic_word'], '0x32900003')
        self.assertEqual(len(result['patches']), 1)

    def test_state_preserving_change_does_not_force_le_for_disabled_input(self):
        for flag in (0, 1):
            result = scenario(self.data, 'keep-asic-and-le', flag, 'BT_Initialise', 0x3290001d)
            self.assertEqual(result['initialized']['le_flag'], flag)
            self.assertEqual(result['initialized']['asic_word'], '0x3290001d')
            self.assertEqual(result['dispatch']['return_status'], 0 if flag else 0x0c)

    def test_asic_gate_boundary_is_preserved(self):
        for image in (self.data, self.newer):
            for asic in (0x32900002, 0x32900003, 0x32900010, 0x32900011, 0x3290001d):
                with self.subTest(helper=image[-16:], asic=hex(asic)):
                    result = scenario(image, 'keep-asic-and-le', 0, 'BthInitializeAdapter', asic)
                    enabled = (asic & 0xffff) > 0x10
                    self.assertEqual(result['initialized']['le_flag'], int(enabled))
                    self.assertEqual(result['initialized']['asic_word'], hex(asic))
                    self.assertEqual(result['dispatch']['return_status'], 0 if enabled else 0x0c)

    def test_event3_direct_call_cannot_inherit_the_kernel_asic_decision(self):
        for image in (self.data, self.newer):
            for variant in ('original', 'keep-asic-and-le'):
                with self.subTest(variant=variant, helper=image[-16:]):
                    result = scenario(image, variant, 0, 'event3-zeroed-helper', asic=0)
                    self.assertEqual(result['executed_entries'][:3], [
                        'RtbtCoreThread:event-dispatch', 'RtbtCoreThread:INIT_COREINIT_EVENT', 'BT_Initialise'])
                    self.assertNotIn('BthInitializeAdapter', result['executed_entries'])
                    self.assertNotIn('BthInitializeAsic', result['executed_entries'])
                    snapshots = result['event_path']['snapshots']
                    self.assertEqual([s['pc'] for s in snapshots], ['0x4afd3d', '0x4a3916', '0x4afd42'])
                    final_word = '0x32900003' if variant == 'original' else '0x0'
                    self.assertEqual([s['asic_word'] for s in snapshots], ['0x0', final_word, final_word])
                    self.assertEqual([s['le_flag'] for s in snapshots], [0, 0, 0])
                    self.assertFalse(result['event_path']['kernel_state_transferred'])
                    self.assertEqual(result['initialized']['hci_version'], 4)
                    self.assertEqual(result['dispatch']['return_status'], 0x0c)
                    self.assertEqual(result['dispatch']['events'], [])

    def test_event_model_rejects_injected_asic_state_or_flag(self):
        for asic, flag in ((0x32900015, 0), (0, 1), (0x32900015, 1)):
            with self.subTest(asic=asic, flag=flag), self.assertRaises(ValueError):
                scenario(self.data, 'keep-asic-and-le', flag, 'event3-zeroed-helper', asic=asic)
        machine = GateMachine(self.data, asic=0, initialization='zeroed-event-adapter')
        machine.put(ADAPTER + ASIC_WORD, struct.pack('<Q', 0x32900015))
        with self.assertRaises(ValueError):
            machine.event3_initialize()

    def test_event_branch_stops_before_kernel_sync_and_stubs_allocations(self):
        result = scenario(self.data, 'original', 0, 'event3-zeroed-helper', asic=0)
        allocations = [c for c in result['stubs'] if c['name'] == 'ral_mem_alloc']
        self.assertEqual([c['arguments'][:2] for c in allocations], [['0x200', '0x1'], ['0x3f', '0x1']])
        self.assertEqual(result['event_path']['stop_before_sync_ioctl'], '0x4afd42')
        self.assertFalse(any(c['name'] in ('RT_PCI_IO_READ32', 'RT_PCI_IO_WRITE32') for c in result['stubs']))

    def test_enabled_setup_still_attempts_three_register_writes(self):
        result = scenario(self.data, 'original', 1, 'tables-only')
        writes = [(c['omitted_register_offset'], c['omitted_value']) for c in result['stubs'] if c['name'] == 'RT_PCI_IO_WRITE32']
        self.assertEqual(writes, [('0x90c', 0), ('0x910', 0), ('0x924', 1)])

    def test_disabled_le_setup_leaves_old_feature_storage_untouched(self):
        machine = GateMachine(self.data, flag=0)
        machine.put(ADAPTER + 0x2ea80, b'\xa5' * 8)
        machine.call('LECFG_Initialise', ADAPTER)
        self.assertEqual(bytes(machine.uc.mem_read(ADAPTER + 0x2ea80, 8)), b'\xa5' * 8)
        self.assertEqual(machine.dispatch()['return_status'], 0x0c)

    def test_length_and_opcode_validation_after_le_gate(self):
        for flag, expected in ((0, 0x0c), (1, 0x12)):
            machine = GateMachine(self.data, flag=flag)
            machine.call('BTCFG_Initialise', ADAPTER)
            machine.call('LECFG_Initialise', ADAPTER)
            self.assertEqual(machine.dispatch(length=1)['return_status'], expected)
        self.assertEqual(machine.dispatch(opcode=0x2020)['return_status'], 1)

    def test_changed_helper_bytes_are_firmware_only(self):
        self.assertEqual(self.data[:0xf4320], self.newer[:0xf4320])
        self.assertEqual(self.data[0xfe31b:], self.newer[0xfe31b:])
        self.assertEqual(sum(a != b for a, b in zip(self.data, self.newer)), 39797)

    def test_reject_unpinned_binary(self):
        changed = bytearray(self.data)
        changed[0xa38f6] ^= 1
        with self.assertRaises(ValueError):
            GateMachine(changed)

    def test_guest_cannot_access_mock_mmio_directly(self):
        machine = GateMachine(self.data)
        with self.assertRaises(UcError):
            machine.uc.mem_read(MMIO, 4)

    def test_no_execution_outside_approved_functions(self):
        machine = GateMachine(self.data)
        with self.assertRaises(ScopeViolation):
            machine.call('main')

    def test_missing_hardware_stub_fails_closed(self):
        machine = GateMachine(self.data, flag=1)
        machine.stubs.pop(machine.elf.symbol('RT_PCI_IO_WRITE32')[0])
        with self.assertRaises(ScopeViolation):
            machine.call('LECFG_Initialise', ADAPTER)


if __name__ == '__main__':
    unittest.main()
