# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from joint_coordinator import (ASIC_REGISTER, ASIC_WORD, BT_CONTROL_REGISTER,
                               Configuration, DTM_END_H4, DTM_START_H4,
                               InertBackend, current_source_gate, run_joint,
                               validate_disabled_readback)


def operations(result):
    return [e['operation'] for e in result['events']]


class JointLifecycleTests(unittest.TestCase):
    def test_normal_sequence_off_on_then_all_shutdown_before_rebind(self):
        result = run_joint(InertBackend())
        self.assertTrue(result['success'])
        self.assertTrue(result['recovered'])
        self.assertFalse(result['hardware_actions_performed'])
        self.assertEqual([c['label'] for c in result['captures']], ['OFF', 'ON'])
        order = operations(result)
        required = ['verify_inherited_lock', 'baseline', 'wifi_prepare_unbound',
                    'bluetooth_start_idle_bridge', 'borrow_existing_control_fd',
                    'capture_OFF', 'arm_stop_watchdog', 'dtm_start', 'capture_ON',
                    'test_end', 'hci_close', 'helper_exit', 'read_disabled_control',
                    'close_borrowed_descriptor', 'wait_capture_returned',
                    'capture_module_unload', 'bluetooth_module_shutdown', 'wifi_rebind',
                    'verify_baseline', 'parent_lock_retained']
        self.assertEqual(sorted(required, key=order.index), required)
        self.assertTrue(result['source_disable_readback']['BT_EN_clear'])
        self.assertFalse(result['source_disable_readback']['physical_RF_silence_verified'])

    def test_partial_transmit_start_failure_still_attempts_all_source_cleanup(self):
        result = run_joint(InertBackend(fault='dtm_start'))
        self.assertFalse(result['success'])
        self.assertTrue(result['recovered'])
        order = operations(result)
        for stage in ('test_end', 'hci_close', 'helper_exit', 'read_disabled_control',
                      'bluetooth_module_shutdown', 'wifi_rebind'):
            self.assertIn(stage, order)
        self.assertNotIn('capture_ON', order)

    def test_stop_error_does_not_skip_hci_close_and_source_readback(self):
        result = run_joint(InertBackend(fault='test_end'))
        self.assertFalse(result['success'])
        self.assertTrue(result['recovered'])
        self.assertIn('hci_close', operations(result))
        self.assertIn('read_disabled_control', operations(result))
        self.assertTrue(result['source_disable_readback']['BT_EN_clear'])

    def test_failed_hci_close_cannot_be_replaced_by_module_or_enable_state(self):
        result = run_joint(InertBackend(fault='hci_close'))
        self.assertTrue(result['manual_recovery_required'])
        self.assertIsNone(result['source_disable_readback'])
        self.assertNotIn('wifi_rebind', operations(result))

    def test_bad_control_or_legacy_shadow_gate_prevents_rebind(self):
        for control in (1, 5, 0xffffffff):
            with self.subTest(control=control):
                result = run_joint(InertBackend(control=control))
                self.assertTrue(result['manual_recovery_required'])
                self.assertNotIn('wifi_rebind', operations(result))

        class OriginalGatedIoctl(InertBackend):
            def read_disabled_control(self):
                self.event('read_disabled_control', physical_read=False, reason='cached BT_EN=0')
                return {ASIC_REGISTER: 0xffffffff, BT_CONTROL_REGISTER: 0xffffffff}

        result = run_joint(OriginalGatedIoctl())
        self.assertIsNone(result['source_disable_readback'])
        self.assertNotIn('wifi_rebind', operations(result))

    def test_stuck_capture_keeps_capture_module_and_wifi_unrebound(self):
        result = run_joint(InertBackend(stuck_capture=True))
        self.assertTrue(result['manual_recovery_required'])
        order = operations(result)
        self.assertIn('test_end', order)
        self.assertIn('hci_close', order)
        self.assertNotIn('capture_module_unload', order)
        self.assertNotIn('wifi_rebind', order)
        self.assertEqual(order[-1], 'parent_lock_retained')

    def test_watchdog_closes_function_while_capture_is_slow(self):
        backend = InertBackend(capture_ms=100)
        result = run_joint(backend)
        self.assertTrue(result['success'])
        watchdog_stop = next(e for e in result['events'] if e['operation'] == 'test_end' and e['reason'] == 'watchdog')
        close = next(e for e in result['events'] if e['operation'] == 'hci_close')
        self.assertEqual(watchdog_stop['simulated_time_ms'], 150)
        self.assertEqual(close['simulated_time_ms'], 150)
        on_return = next(e for e in result['events'] if e['operation'] == 'capture_returned_ON')
        self.assertGreater(on_return['simulated_time_ms'], close['simulated_time_ms'])

    def test_helper_observer_worker_and_module_failures_each_withhold_rebind(self):
        for fault in ('helper_exit', 'close_borrowed_descriptor', 'cancel_watchdog',
                      'bluetooth_module_shutdown', 'capture_module_unload'):
            with self.subTest(fault=fault):
                result = run_joint(InertBackend(fault=fault))
                self.assertTrue(result['manual_recovery_required'])
                self.assertNotIn('wifi_rebind', operations(result))

    def test_capture_preparation_failure_before_bt_needs_no_fake_bt_stop_proof(self):
        result = run_joint(InertBackend(fault='wifi_prepare_unbound'))
        self.assertTrue(result['recovered'])
        self.assertFalse(result['success'])
        self.assertNotIn('bluetooth_start_idle_bridge', operations(result))
        self.assertIsNone(result['source_disable_readback'])

    def test_invalid_lock_prevents_even_baseline_collection(self):
        result = run_joint(InertBackend(fault='verify_inherited_lock'))
        self.assertEqual(operations(result), ['verify_inherited_lock'])
        self.assertFalse(result['inherited_lock_verified'])

    def test_interrupt_recovery_runs_same_shutdown_order(self):
        class Interrupted(InertBackend):
            def dtm_start(self, frame):
                super().dtm_start(frame)
                raise KeyboardInterrupt('inert interruption after start')
        result = run_joint(Interrupted())
        self.assertTrue(result['recovered'])
        self.assertIn('test_end', operations(result))
        self.assertEqual(result['errors'][0]['stage'], 'experiment')

    def test_no_unreviewed_rf_packet_or_capture_configuration(self):
        self.assertEqual(DTM_START_H4.hex(), '011e20030c0000')
        self.assertEqual(DTM_END_H4.hex(), '011f2000')
        for configuration in (Configuration(rf_channel=17), Configuration(payload_length=16),
                              Configuration(wifi_channel=6), Configuration(source_window_ms=500)):
            with self.assertRaises(ValueError):
                run_joint(InertBackend(), configuration)


class SourceAndProofTests(unittest.TestCase):
    def test_current_v4_hard_blockers_have_exact_pinned_lines(self):
        gate = current_source_gate()
        self.assertFalse(gate['ready_for_requested_native_sequence'])
        self.assertEqual([r['line'] for r in gate['blockers']], [193, 197, 220, 233, 26, 175])
        self.assertTrue(all(r['sha256'] == r['reviewed_sha256'] for r in gate['sources']))

    def test_stop_proof_requires_identity_and_en_zero_but_not_rf_en_zero(self):
        good = validate_disabled_readback({ASIC_REGISTER: ASIC_WORD, BT_CONTROL_REGISTER: 4})
        self.assertTrue(good['BT_EN_clear'])
        self.assertTrue(good['BT_RF_EN_set'])
        for reads in ({BT_CONTROL_REGISTER: 0},
                      {ASIC_REGISTER: 0, BT_CONTROL_REGISTER: 0},
                      {ASIC_REGISTER: ASIC_WORD, BT_CONTROL_REGISTER: 1},
                      {ASIC_REGISTER: ASIC_WORD, BT_CONTROL_REGISTER: 0xffffffff},
                      {ASIC_REGISTER: ASIC_WORD, BT_CONTROL_REGISTER: False}):
            with self.assertRaises(ValueError):
                validate_disabled_readback(reads)

    def test_execute_refuses_from_source_before_any_device_backend(self):
        tool = Path(__file__).resolve().parents[1] / 'joint_coordinator.py'
        result = subprocess.run([sys.executable, str(tool), '--execute'], text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        self.assertEqual(report['mode'], 'execution_refused_before_lock_device_or_sysfs_access')
        self.assertFalse(report['source_commands_sent'])


if __name__ == '__main__':
    unittest.main()
