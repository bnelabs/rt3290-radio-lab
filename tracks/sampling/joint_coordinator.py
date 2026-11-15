#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""One-owner BT/ADC lifecycle with inert recovery execution and source gates.

Default: print plan and exact blockers, without device/process/lock inventory.
--simulate: execute the lifecycle against the in-memory backend only.
--execute: currently refuses BEFORE hardware access because the existing ADC v4
cannot capture in the requested unbound-Wi-Fi stage. No pretend live backend.
"""
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V4_SOURCE_SHA256 = 'bd74934c36cbf0116fb2d357c48d2232ab74d60ab6e1246bc8931bea4b522c22'
SUPERVISOR_SHA256 = '77aa83a6287dbb44b2dd428087c2f5d68b22dc043d6bf449d298beffe1bb7f35'
BT_EN = 1
ASIC_REGISTER = 0x300
BT_CONTROL_REGISTER = 0x3c0
ASIC_WORD = 0x32900015
DTM_START_H4 = bytes.fromhex('011e20030c0000')  # RF index 12, length 0, pattern 0.
DTM_END_H4 = bytes.fromhex('011f2000')


@dataclass(frozen=True)
class Configuration:
    wifi_channel: int = 4
    rf_channel: int = 12
    payload_length: int = 0
    payload_pattern: int = 0
    source_window_ms: int = 50
    captures: tuple = ('OFF', 'ON')

    def validate(self):
        if self != Configuration():
            raise ValueError('Only fixed channel4 / RF12 / length0 / PRBS9 / 50ms / OFF+ON plan is reviewed')


def current_source_gate():
    """Read repository sources only. A digest mismatch is an additional blocker."""
    records, blockers = [], []
    rules = (
        ('locked-capture/rt3290_capture.c', V4_SOURCE_SHA256, (
            ('!pdev->dev.driver || strcmp(pdev->dev.driver->name, "rt2800pci")',
             'ADC v4 returns -ENODEV when Wi-Fi .0 is unbound.'),
            ('hw = pci_get_drvdata(pdev);',
             'ADC v4 dereferences the bound stock driver hw/priv; standalone MMIO is not implemented.'),
            ('if (!monitor || !monitor->ieee80211_ptr ||',
             'ADC v4 requires an up rt3290lab monitor on the bound driver wiphy.'),
            ('!test_bit(0, flags) || !test_bit(3, flags) ||',
             'ADC v4 requires PRESENT/STARTED/ENABLED_RADIO before it performs its own stop/suspend.'),
        )),
        ('locked-capture/supervise_capture.py', SUPERVISOR_SHA256, (
            ("choices=(1, 6, 11)", 'The existing supervisor rejects channel4.'),
            ("Path('/sys/bus/pci/drivers/rt2800pci/bind').write_text(PCI_ID)",
             'The existing supervisor rebinds .0 inside finally; an outer STOP arrives too late.'),
        )),
    )
    for path, expected, needles in rules:
        raw = (ROOT / path).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        lines = raw.decode().splitlines()
        records.append({'path': path, 'sha256': digest, 'reviewed_sha256': expected})
        if digest != expected:
            blockers.append({'path': path, 'line': None, 'reason': 'Source changed; pinned review no longer applies'})
        for needle, reason in needles:
            found = [i for i, line in enumerate(lines, 1) if needle in line]
            if not found:
                blockers.append({'path': path, 'line': None, 'reason': 'Expected reviewed boundary missing: ' + reason})
            else:
                blockers.append({'path': path, 'line': found[0], 'reason': reason})
    return {'ready_for_requested_native_sequence': False, 'sources': records, 'blockers': blockers,
            'additional_stop_gate': 'Original rtbth READ32 is shadow-BT_EN gated and returns 0xffffffff after HCI close; use reviewed fixed forced-readback candidate, never infer stop from PCI enable count.',
            'scope': 'repository source inspection only; no hardware inventory or runtime helper execution'}


def validate_disabled_readback(reads):
    """Require a valid ASIC identity plus fresh BT_EN=0, never PCI enable count."""
    if set(reads) != {ASIC_REGISTER, BT_CONTROL_REGISTER}:
        raise ValueError('Exactly READ32 0x300 and 0x3c0 are required')
    if any(type(v) is not int or not 0 <= v <= 0xffffffff for v in reads.values()):
        raise ValueError('Expected exact unsigned u32 readbacks')
    if reads[ASIC_REGISTER] != ASIC_WORD:
        raise ValueError('ASIC identity read failed; zero/ones control read is not credible')
    control = reads[BT_CONTROL_REGISTER]
    if control == 0xffffffff or control & BT_EN:
        raise ValueError('Bluetooth function-enable is not verified clear')
    return {'bt_fun_ctrl': f'0x{control:08x}', 'BT_EN_clear': True,
            'BT_RF_EN_set': bool(control & 4), 'physical_RF_silence_verified': False,
            'PCI_enable_count_used_as_stop_proof': False}


class StageFailure(RuntimeError):
    pass


class CaptureStillRunning(StageFailure):
    pass


def run_joint(backend, configuration=Configuration()):
    """Execute one lifecycle; the backend owns bounded operations and lock identity.

    No operation opens/replaces/unlocks the parent's FD9. A live backend must be
    implemented/reviewed after the ADC hard gate is removed; only InertBackend
    is supplied here. Error paths are executable now and never assume STOP
    completion, module absence, or a PCI enable refcount is physical stop proof.
    """
    configuration.validate()
    report = {'schema': 'rt3290-joint-lifecycle-v1', 'backend': backend.evidence_kind,
              'hardware_actions_performed': backend.hardware_actions,
              'success': False, 'recovered': False, 'errors': [], 'manual_recovery_required': False,
              'source_enabled_command_is_RF_proof': False, 'dtm_callback_status_is_weak': True,
              'absolute_clock_calibrated': False, 'physical_layout_verified': False,
              'captures': [], 'events': backend.events}
    wifi_touched = bt_touched = capture_pending = lock_verified = False
    baseline = None
    stop_proof = None
    helper_exited = observer_closed = capture_idle = watchdog_quiesced = False
    bt_module_removed = capture_module_removed = False

    def attempt(name, function):
        try:
            return True, function()
        except BaseException as error:
            report['errors'].append({'stage': name, 'error': type(error).__name__ + ': ' + str(error)})
            return False, None

    try:
        backend.verify_inherited_lock(9)
        lock_verified = True
        baseline = backend.baseline()
        wifi_touched = True  # Set BEFORE mutation: partial stage failures still need recovery.
        backend.wifi_prepare_unbound(configuration.wifi_channel)
        bt_touched = True
        backend.bluetooth_start_idle_bridge()
        backend.borrow_existing_control_fd()
        capture_pending = True
        report['captures'].append(backend.capture('OFF'))
        capture_pending = False
        # Deadline is armed before any possibly successful transmit command.
        backend.arm_stop_watchdog(configuration.source_window_ms)
        backend.dtm_start(DTM_START_H4)
        capture_pending = True
        report['captures'].append(backend.capture('ON'))
        capture_pending = False
    except BaseException as error:
        report['errors'].append({'stage': 'experiment', 'error': type(error).__name__ + ': ' + str(error)})
    finally:
        if bt_touched:
            # Each independent cleanup is attempted even after STOP or close failure.
            attempt('test_end', lambda: backend.test_end(DTM_END_H4, reason='finally'))
            watchdog_quiesced, _ = attempt('cancel_watchdog', backend.cancel_stop_watchdog)
            attempt('hci_close', backend.hci_close)
            helper_exited, _ = attempt('helper_exit', backend.helper_exit)
            if helper_exited:
                ok, reads = attempt('source_disabled_read32', backend.read_disabled_control)
                if ok:
                    ok, stop_proof = attempt('source_disabled_validation', lambda: validate_disabled_readback(reads))
            observer_closed, _ = attempt('close_borrowed_descriptor', backend.close_borrowed_descriptor)
        else:
            helper_exited = observer_closed = bt_module_removed = watchdog_quiesced = True
        if wifi_touched:
            capture_idle, _ = attempt('wait_capture_returned', backend.wait_capture_returned)
            if capture_idle:
                capture_module_removed, _ = attempt('capture_module_unload', backend.capture_module_unload)
            if bt_touched and helper_exited and observer_closed and capture_idle and watchdog_quiesced:
                bt_module_removed, _ = attempt('bluetooth_module_shutdown', backend.bluetooth_module_shutdown)
            safe_to_rebind = (capture_idle and capture_module_removed and bt_module_removed and watchdog_quiesced
                              and (not bt_touched or stop_proof is not None))
            if safe_to_rebind:
                rebound, _ = attempt('wifi_rebind', backend.wifi_rebind)
                if rebound:
                    restored, _ = attempt('baseline_verification', lambda: backend.verify_baseline(baseline))
                    report['recovered'] = restored
            else:
                report['manual_recovery_required'] = True
                report['errors'].append({'stage': 'wifi_rebind', 'error': 'Withheld: no verified BT_EN=0 / quiescent capture / helper/module shutdown'})
        elif baseline is not None:
            restored, _ = attempt('baseline_verification', lambda: backend.verify_baseline(baseline))
            report['recovered'] = restored
        if wifi_touched and not report['recovered']:
            report['manual_recovery_required'] = True
        report['source_disable_readback'] = stop_proof
        report['capture_operation_returned'] = capture_idle
        report['capture_pending_at_exception'] = capture_pending
        report['success'] = not report['errors'] and report['recovered'] and len(report['captures']) == 2
        report['inherited_lock_verified'] = lock_verified
        if lock_verified:
            backend.note_parent_lock_retained()
    return report


class InertBackend:
    """In-memory operations and deterministic deadline; no subprocess/device APIs."""
    evidence_kind = 'inert_simulation_not_native_helper_or_hardware'
    hardware_actions = False

    def __init__(self, fault=None, capture_ms=10, stuck_capture=False, control=4):
        self.fault, self.capture_ms, self.stuck_capture = fault, capture_ms, stuck_capture
        self.control = control
        self.events = []
        self.now = 0
        self.deadline = None
        self.wifi_bound = True
        self.bt_module = self.helper = self.observer = self.capture_active = self.source_on = False
        self.bt_en = 0

    def event(self, name, **values):
        self.events.append({'operation': name, 'simulated_time_ms': self.now, **values})
        if name == self.fault:
            raise StageFailure('injected failure after operation boundary: ' + name)

    def verify_inherited_lock(self, fd):
        self.event('verify_inherited_lock', descriptor=fd, reopens=0, actual_lock_opened=False)

    def baseline(self):
        self.event('baseline')
        return {'wifi_bound': True, 'bt_module': False, 'helper': False, 'bt_en': 0, 'USB': 'unchanged-fixture'}

    def wifi_prepare_unbound(self, channel):
        self.wifi_bound = False
        self.event('wifi_prepare_unbound', channel=channel, BT_idle=self.bt_en == 0)

    def bluetooth_start_idle_bridge(self):
        self.bt_module, self.helper, self.bt_en = True, True, 1
        self.event('bluetooth_start_idle_bridge', capture_stage='wifi_unbound_prepared')

    def borrow_existing_control_fd(self):
        self.observer = True
        self.event('borrow_existing_control_fd', device_reopened=False)

    def arm_stop_watchdog(self, milliseconds):
        self.deadline = self.now + milliseconds
        self.event('arm_stop_watchdog', deadline_ms=self.deadline)

    def dtm_start(self, frame):
        if frame != DTM_START_H4:
            raise StageFailure('Unreviewed source command')
        self.source_on = True
        self.event('dtm_start', H4=frame.hex(), RF_transmission_verified=False)

    def advance(self, milliseconds):
        target = self.now + milliseconds
        if self.deadline is not None and self.now <= self.deadline <= target:
            self.now, self.deadline = self.deadline, None
            try:
                self.test_end(DTM_END_H4, reason='watchdog')
            except StageFailure:
                self.events.append({'operation': 'watchdog_stop_failed', 'simulated_time_ms': self.now})
            # Callback success is weak: the deadline also requests the source-backed
            # HCI-close path. A real worker must serialize command/close ownership.
            try:
                self.hci_close()
            except StageFailure:
                self.events.append({'operation': 'watchdog_hci_close_failed', 'simulated_time_ms': self.now})
        self.now = target

    def capture(self, label):
        self.capture_active = True
        self.event('capture_' + label, actual_ADC_data=False)
        self.advance(self.capture_ms)
        if self.stuck_capture:
            raise CaptureStillRunning('inert capture did not return')
        self.capture_active = False
        self.event('capture_returned_' + label)
        return {'label': label, 'evidence_kind': 'inert_stage_fixture', 'CRC_decode_claimed': False}

    def test_end(self, frame, reason):
        if frame != DTM_END_H4:
            raise StageFailure('Unreviewed stop command')
        self.event('test_end', H4=frame.hex(), reason=reason, callback_success_is_weak=True)
        # A callback status zero does not prove physical transmission stopped.

    def cancel_stop_watchdog(self):
        self.deadline = None
        self.event('cancel_watchdog')

    def hci_close(self):
        self.event('hci_close', source_path='rtbt_hps_close -> BthShutdown -> BthDisableBtFunc')
        self.bt_en = 0
        self.source_on = False

    def helper_exit(self):
        self.event('helper_exit', forced=False)
        self.helper = False

    def read_disabled_control(self):
        self.event('read_disabled_control', fixed_addresses=[ASIC_REGISTER, BT_CONTROL_REGISTER], hardware_read=False)
        if not self.observer:
            raise StageFailure('No borrowed existing descriptor')
        return {ASIC_REGISTER: ASIC_WORD, BT_CONTROL_REGISTER: self.control | self.bt_en}

    def close_borrowed_descriptor(self):
        self.event('close_borrowed_descriptor')
        self.observer = False

    def wait_capture_returned(self):
        self.event('wait_capture_returned')
        if self.capture_active:
            raise CaptureStillRunning('Capture is still active; do not unload or rebind')

    def capture_module_unload(self):
        self.event('capture_module_unload', forced=False)

    def bluetooth_module_shutdown(self):
        if self.helper or self.observer:
            raise StageFailure('Live helper/descriptor prevents ordinary module shutdown')
        self.event('bluetooth_module_shutdown', forced=False)
        self.bt_module = False

    def wifi_rebind(self):
        if self.bt_en or self.source_on or self.capture_active or self.helper or self.bt_module:
            raise StageFailure('Unsafe Wi-Fi rebind order')
        self.event('wifi_rebind')
        self.wifi_bound = True

    def verify_baseline(self, baseline):
        self.event('verify_baseline', USB_events='inert-unchanged', complete_baseline=True)
        if not self.wifi_bound or self.bt_module or self.helper or self.bt_en or self.source_on:
            raise StageFailure('Baseline not recovered')

    def note_parent_lock_retained(self):
        self.events.append({'operation': 'parent_lock_retained', 'simulated_time_ms': self.now,
                            'lock_reopened_or_unlocked': False})


def plan():
    return {'mode': 'plan_default_no_hardware', 'configuration': Configuration().__dict__,
            'native_gate': current_source_gate(), 'DTM_start_H4': DTM_START_H4.hex(),
            'DTM_end_H4': DTM_END_H4.hex(), 'advertised_RF_center_MHz': 2426,
            'WiFi_channel_nominal_MHz': 2427, 'source_commands_sent': False,
            'required_lock': 'inherited common Git hardware lock on FD9; never reopen or release it',
            'required_stop_proof': 'HCI close path, helper exit, fresh fixed READ32 ASIC0x300 and BT_FUN_CTRL0x3c0 EN0, observer close, ordinary module removal, then WiFi rebind',
            'PCI_enable_count_is_not_RF_stop_proof': True,
            'physical_clock_or_RF_uniqueness_claimed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--simulate', action='store_true')
    mode.add_argument('--execute', action='store_true')
    parser.add_argument('--fault', help='Inert operation name to fail after its boundary')
    parser.add_argument('--capture-ms', type=int, default=10)
    parser.add_argument('--stuck-capture', action='store_true')
    parser.add_argument('--bt-control', type=lambda value: int(value, 0), default=4)
    args = parser.parse_args()
    if not args.simulate:
        if args.fault or args.stuck_capture or args.capture_ms != 10 or args.bt_control != 4:
            parser.error('Fixture options require --simulate')
        result = plan()
        if args.execute:
            result['mode'] = 'execution_refused_before_lock_device_or_sysfs_access'
        print(json.dumps(result, indent=2, allow_nan=False))
        return 2 if args.execute else 0
    if not 0 <= args.capture_ms <= 1000:
        parser.error('Inert capture duration must be 0..1000 ms')
    backend = InertBackend(args.fault, args.capture_ms, args.stuck_capture, args.bt_control)
    result = run_joint(backend)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
