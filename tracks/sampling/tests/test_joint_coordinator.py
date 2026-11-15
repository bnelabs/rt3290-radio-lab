# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from joint_coordinator import (ASIC_REGISTER, ASIC_WORD, BT_CONTROL_REGISTER,
                               Configuration, DTM_END_H4, DTM_START_H4,
                               InertBackend, run_joint,
                               validate_disabled_readback)


def operations(result):
    return [e['operation'] for e in result['events']]


class JointLifecycleTests(unittest.TestCase):
    def test_normal_sequence_prepare_idle_one_on_then_bt_off_before_v5_unload(self):
        result = run_joint(InertBackend())
        self.assertTrue(result['success'])
        self.assertTrue(result['recovered'])
        self.assertFalse(result['hardware_actions_performed'])
        self.assertEqual([c['label'] for c in result['captures']], ['ON'])
        order = operations(result)
        required = ['verify_inherited_lock', 'baseline', 'wifi_prepare_bound',
                    'capture_prepare_idle', 'bluetooth_start_idle_bridge', 'borrow_existing_control_fd',
                    'capture_worker_ready', 'arm_stop_watchdog', 'dtm_start', 'capture_ON',
                    'test_end', 'hci_close', 'helper_exit', 'read_disabled_control',
                    'close_borrowed_descriptor', 'wait_capture_returned',
                    'bluetooth_module_shutdown', 'capture_module_unload', 'wifi_rebind',
                    'verify_baseline', 'parent_lock_retained']
        self.assertEqual(sorted(required, key=order.index), required)
        self.assertTrue(result['source_disable_readback']['BT_EN_clear'])
        self.assertFalse(result['source_disable_readback']['physical_RF_silence_verified'])

    def test_partial_transmit_start_failure_still_attempts_all_source_cleanup(self):
        result = run_joint(InertBackend(fault='dtm_start'))
        self.assertFalse(result['success'])
        self.assertTrue(result['recovered'])
        order = operations(result)
        for stage in ('test_end', 'hci_close', 'read_disabled_control', 'helper_exit',
                      'bluetooth_module_shutdown', 'wifi_rebind'):
            self.assertIn(stage, order)
        self.assertNotIn('capture_ON', order)

    def test_late_helper_mutation_is_observed_by_postexit_proof(self):
        class MutatesDuringExit(InertBackend):
            def helper_exit(self):
                super().helper_exit()
                self.bt_en=1
        result=run_joint(MutatesDuringExit())
        self.assertTrue(result['manual_recovery_required'])
        self.assertIsNone(result['source_disable_readback'])
        self.assertNotIn('capture_module_unload',operations(result))
        self.assertNotIn('wifi_rebind',operations(result))
        self.assertLess(operations(result).index('helper_exit'),operations(result).index('read_disabled_control'))

    def test_failed_helper_exit_never_accepts_earlier_en_zero(self):
        result=run_joint(InertBackend(fault='helper_exit'))
        self.assertNotIn('read_disabled_control',operations(result))
        self.assertIsNone(result['source_disable_readback'])
        self.assertNotIn('capture_module_unload',operations(result))

    def test_unreleased_ready_worker_EOF_joins_before_module_shutdown(self):
        result=run_joint(InertBackend(fault='dtm_start'))
        order=operations(result)
        self.assertIn('capture_worker_EOF_abort',order)
        self.assertLess(order.index('capture_worker_ready'),order.index('arm_stop_watchdog'))
        self.assertLess(order.index('capture_worker_EOF_abort'),order.index('bluetooth_module_shutdown'))
        self.assertLess(order.index('capture_worker_EOF_abort'),order.index('capture_module_unload'))
        self.assertNotIn('capture_ON',order)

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
        self.assertEqual(watchdog_stop['simulated_time_ms'], 50)
        self.assertEqual(close['simulated_time_ms'], 50)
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
        result = run_joint(InertBackend(fault='wifi_prepare_bound'))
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
        self.assertEqual(DTM_START_H4.hex(), '011e2003110000')
        self.assertEqual(DTM_END_H4.hex(), '011f2000')
        for configuration in (Configuration(rf_channel=12), Configuration(payload_length=16),
                              Configuration(wifi_channel=4), Configuration(source_window_ms=500)):
            with self.assertRaises(ValueError):
                run_joint(InertBackend(), configuration)

    def test_every_fault_boundary_preserves_stop_and_restore_order(self):
        boundaries = ['wifi_prepare_bound','capture_prepare_idle','bluetooth_start_idle_bridge',
                      'borrow_existing_control_fd','capture_worker_ready','arm_stop_watchdog','dtm_start',
                      'capture_returned_ON','test_end','cancel_watchdog','hci_close',
                      'read_disabled_control','helper_exit','close_borrowed_descriptor',
                      'wait_capture_returned','bluetooth_module_shutdown','capture_module_unload',
                      'wifi_rebind','verify_baseline']
        for boundary in boundaries:
            with self.subTest(boundary=boundary):
                result=run_joint(InertBackend(fault=boundary))
                self.assertFalse(result['success'])
                order=operations(result)
                if 'bluetooth_start_idle_bridge' in order:
                    self.assertIn('test_end',order);self.assertIn('hci_close',order)
                if 'capture_module_unload' in order and 'bluetooth_start_idle_bridge' in order:
                    self.assertIsNotNone(result['source_disable_readback'])
                    self.assertLess(order.index('bluetooth_module_shutdown'),order.index('capture_module_unload'))
                if 'wifi_rebind' in order and 'capture_prepare_idle' in order:
                    self.assertLess(order.index('capture_module_unload'),order.index('wifi_rebind'))
                self.assertEqual(order[-1],'parent_lock_retained')


class SourceAndProofTests(unittest.TestCase):
    def test_prepare_failure_never_starts_bt_and_unloads_before_resume(self):
        result = run_joint(InertBackend(fault='capture_prepare_idle'))
        self.assertTrue(result['recovered'])
        order = operations(result)
        self.assertNotIn('bluetooth_start_idle_bridge', order)
        self.assertLess(order.index('capture_module_unload'), order.index('wifi_rebind'))

    def test_off_control_uses_one_trigger_and_no_dtm_command(self):
        result = run_joint(InertBackend(), Configuration(control_off=True))
        self.assertTrue(result['success'])
        self.assertEqual([c['label'] for c in result['captures']], ['OFF'])
        self.assertNotIn('dtm_start', operations(result))
        self.assertNotIn('arm_stop_watchdog', operations(result))
        self.assertIn('test_end', operations(result))

    def test_trigger_failure_returns_without_restore_then_bt_stop_before_unload(self):
        class FailedTrigger(InertBackend):
            def capture(self,label):
                self.event('capture_' + label, PHY_restore=False)
                raise RuntimeError('actual trigger returned failure; module still loaded')
        result = run_joint(FailedTrigger())
        self.assertTrue(result['recovered'])
        self.assertFalse(result['success'])
        order = operations(result)
        self.assertLess(order.index('read_disabled_control'), order.index('capture_module_unload'))
        self.assertLess(order.index('bluetooth_module_shutdown'), order.index('capture_module_unload'))
        self.assertLess(order.index('capture_module_unload'), order.index('wifi_rebind'))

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

    def test_execute_requires_explicit_bundle_and_output_before_live_adapter(self):
        tool = Path(__file__).resolve().parents[1] / 'joint_coordinator.py'
        result = subprocess.run([sys.executable, str(tool), '--execute'], text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--execute requires --bundle and NEW --output', result.stderr)

    def test_default_plan_bound_channel6_and_deferred_one_shot(self):
        tool = Path(__file__).resolve().parents[1] / 'joint_coordinator.py'
        result = subprocess.run([sys.executable, str(tool)], text=True, capture_output=True, check=True)
        plan = json.loads(result.stdout)
        self.assertTrue(plan['wifi_stays_bound'])
        self.assertTrue(plan['v5_prepare_before_BT'])
        self.assertTrue(plan['warm_worker_before_source_arm'])
        self.assertTrue(plan['EOF_aborts_without_trigger_open'])
        self.assertEqual(plan['captures_per_lifecycle'], 1)
        self.assertEqual(plan['DTM_start_H4'], '011e2003110000')
        self.assertFalse(plan['source_commands_sent'])


if __name__ == '__main__':
    unittest.main()
