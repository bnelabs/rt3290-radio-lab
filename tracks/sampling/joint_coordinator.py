#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""One-owner deferred v5 BT/ADC lifecycle. Default PLAN performs no HW access.

--simulate executes inert fault/recovery paths. --execute requires a verified
OFFLINE build bundle, root, inherited common-lock FD9 and a new private output.
Wi-Fi stays bound; v5 prepares while BT is idle. One trigger per lifecycle.
"""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ASIC_REGISTER, BT_CONTROL_REGISTER, ASIC_WORD = 0x300, 0x3c0, 0x32900015
BT_EN = 1
DTM_START_H4 = bytes.fromhex('011e2003110000')
DTM_END_H4 = bytes.fromhex('011f2000')

@dataclass(frozen=True)
class Configuration:
    wifi_channel: int = 6
    rf_channel: int = 17
    payload_length: int = 0
    payload_pattern: int = 0
    source_window_ms: int = 50
    control_off: bool = False

    def validate(self):
        if self != Configuration(control_off=self.control_off) or type(self.control_off) is not bool:
            raise ValueError('Only channel6 / DTM17 / length0 / pattern0 / scheduled50ms is reviewed')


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
    configuration.validate()
    report = dict(schema='rt3290-deferred-joint-v5', backend=backend.evidence_kind,
                  configuration=configuration.__dict__,
                  hardware_actions_performed=backend.hardware_actions, events=backend.events,
                  success=False, recovered=False, errors=[], manual_recovery_required=False,
                  captures=[], source_disable_readback=None, inherited_lock_verified=False,
                  dtm_callback_status_is_weak=True, physical_RF_silence_verified=False,
                  absolute_clock_calibrated=False, physical_layout_verified=False,
                  scheduled_deadline_is_measured_RF_bound=False)
    wifi_touched = capture_touched = bt_touched = False
    baseline = None
    stop_proof = None
    def attempt(name, function):
        try:
            return True, function()
        except BaseException as error:
            report['errors'].append(dict(stage=name,error=type(error).__name__+': '+str(error)))
            return False, None
    try:
        backend.verify_inherited_lock(9)
        report['inherited_lock_verified'] = True
        baseline = backend.baseline()
        wifi_touched = True
        backend.wifi_prepare_bound(configuration.wifi_channel)
        capture_touched = True  # Before insmod: a partial prepare still needs ordered cleanup.
        backend.capture_prepare_idle()
        bt_touched = True
        backend.bluetooth_start_idle_bridge()
        backend.borrow_existing_control_fd()
        label='OFF' if configuration.control_off else 'ON'
        backend.prepare_capture_worker(label)
        if not configuration.control_off:
            backend.arm_stop_watchdog(configuration.source_window_ms)
            backend.dtm_start(DTM_START_H4)
        report['captures'].append(backend.capture(label))
    except BaseException as error:
        report['errors'].append(dict(stage='experiment',error=type(error).__name__+': '+str(error)))
    finally:
        if bt_touched:
            attempt('test_end',lambda:backend.test_end(DTM_END_H4,reason='finally'))
            worker_joined, _ = attempt('cancel_watchdog',backend.cancel_stop_watchdog)
            attempt('hci_close',backend.hci_close)
            helper_exited, _ = attempt('helper_exit',backend.helper_exit)
            if helper_exited:
                ok, reads = attempt('source_disabled_read32',backend.read_disabled_control)
                if ok:
                    _, stop_proof = attempt('source_disabled_validation',lambda:validate_disabled_readback(reads))
            observer_closed, _ = attempt('close_borrowed_descriptor',backend.close_borrowed_descriptor)
        else:
            worker_joined = helper_exited = observer_closed = True
        capture_idle, _ = attempt('wait_capture_returned',backend.wait_capture_returned) if capture_touched else (True,None)
        shutdown_safe = (worker_joined and helper_exited and observer_closed and capture_idle
                         and (not bt_touched or stop_proof is not None))
        bt_removed = not bt_touched
        if bt_touched and shutdown_safe:
            bt_removed, _ = attempt('bluetooth_module_shutdown',backend.bluetooth_module_shutdown)
        capture_removed = not capture_touched
        # BT shutdown and fresh EN0 are required BEFORE v5 unload, even on capture failure.
        if capture_touched and shutdown_safe and bt_removed:
            capture_removed, _ = attempt('capture_module_unload',backend.capture_module_unload)
        if wifi_touched and shutdown_safe and bt_removed and capture_removed:
            rebound, _ = attempt('wifi_rebind',backend.wifi_rebind)
            if rebound:
                report['recovered'], _ = attempt('baseline_verification',lambda:backend.verify_baseline(baseline))
        elif baseline is not None and not wifi_touched:
            report['recovered'], _ = attempt('baseline_verification',lambda:backend.verify_baseline(baseline))
        if wifi_touched and not report['recovered']:
            report['manual_recovery_required'] = True
            report['errors'].append(dict(stage='wifi_rebind',error='Withheld: BT stop/helper/worker/module or v5 capture shutdown incomplete'))
        report['source_disable_readback'] = stop_proof
        report['capture_operation_returned'] = capture_idle
        report['success'] = not report['errors'] and report['recovered'] and len(report['captures'])==1
        if report['inherited_lock_verified']:
            backend.note_parent_lock_retained()
    return report


class InertBackend:
    evidence_kind = 'inert_simulation_not_hardware'
    hardware_actions = False
    def __init__(self,fault=None,capture_ms=10,stuck_capture=False,control=4):
        self.fault,self.capture_ms,self.stuck_capture,self.control=fault,capture_ms,stuck_capture,control
        self.events=[]; self.now=0; self.deadline=None
        self.wifi_bound=True; self.driver_suspended=False
        self.bt_module=self.helper=self.observer=self.capture_active=self.source_on=self.capture_module=False
        self.bt_en=self.attempts=0
        self.worker_waiting=False
    def event(self,name,**values):
        self.events.append(dict(operation=name,simulated_time_ms=self.now,**values))
        if name==self.fault: raise StageFailure('injected failure at '+name)
    def verify_inherited_lock(self,fd):
        self.event('verify_inherited_lock',descriptor=fd,reopens=0,actual_lock_opened=False)
    def baseline(self):
        self.event('baseline'); return dict(wifi_bound=True,bt_en=0)
    def wifi_prepare_bound(self,channel):
        self.event('wifi_prepare_bound',channel=channel,BT_idle=self.bt_en==0,monitor_up=True,wifi_bound=True)
    def capture_prepare_idle(self):
        if self.bt_en or self.source_on or not self.wifi_bound: raise StageFailure('prepare requires bound WiFi and BT idle')
        self.capture_module=self.driver_suspended=True
        self.event('capture_prepare_idle',native_stop_suspend=True,PHY_restore=False)
    def bluetooth_start_idle_bridge(self):
        if not self.driver_suspended: raise StageFailure('v5 must already be prepared')
        self.bt_module=self.helper=True;self.bt_en=1
        self.event('bluetooth_start_idle_bridge',capture_stage='bound_v5_prepared')
    def borrow_existing_control_fd(self):
        self.observer=True;self.event('borrow_existing_control_fd',device_reopened=False)
    def arm_stop_watchdog(self,milliseconds):
        self.deadline=self.now+milliseconds;self.event('arm_stop_watchdog',deadline_ms=self.deadline)
    def prepare_capture_worker(self,label):
        self.worker_waiting=True
        self.event('capture_worker_ready',label=label,source_armed=False,trigger_opened=False)
    def dtm_start(self,frame):
        if frame!=DTM_START_H4:raise StageFailure('unreviewed source command')
        self.source_on=True;self.event('dtm_start',H4=frame.hex(),RF_transmission_verified=False)
    def advance(self,milliseconds):
        target=self.now+milliseconds
        if self.deadline is not None and self.now<=self.deadline<=target:
            self.now,self.deadline=self.deadline,None
            try:self.test_end(DTM_END_H4,reason='watchdog')
            except StageFailure:self.events.append(dict(operation='watchdog_stop_failed',simulated_time_ms=self.now))
            try:self.hci_close()
            except StageFailure:self.events.append(dict(operation='watchdog_hci_close_failed',simulated_time_ms=self.now))
        self.now=target
    def capture(self,label):
        if self.attempts:raise StageFailure('one trigger only')
        if not self.worker_waiting:raise StageFailure('ready worker required')
        self.worker_waiting=False
        self.attempts+=1;self.capture_active=True
        self.event('capture_'+label,trigger_attempt=1,actual_ADC_data=False,PHY_restore=False)
        self.advance(self.capture_ms)
        if self.stuck_capture:raise CaptureStillRunning('inert capture did not return')
        self.capture_active=False;self.event('capture_returned_'+label,PHY_restore=False)
        return dict(label=label,evidence_kind='inert_fixture',CRC_decode_claimed=False)
    def test_end(self,frame,reason):
        if frame!=DTM_END_H4:raise StageFailure('unreviewed stop')
        self.event('test_end',reason=reason,callback_success_is_weak=True)
    def cancel_stop_watchdog(self):
        self.deadline=None;self.event('cancel_watchdog')
    def hci_close(self):
        self.event('hci_close',source_path='rtbt_hps_close -> BthShutdown -> BthDisableBtFunc')
        self.bt_en=0;self.source_on=False
    def read_disabled_control(self):
        self.event('read_disabled_control',fixed_addresses=[0x300,0x3c0],hardware_read=False)
        if not self.observer:raise StageFailure('no borrowed descriptor')
        return {ASIC_REGISTER:ASIC_WORD,BT_CONTROL_REGISTER:self.control|self.bt_en}
    def helper_exit(self):
        self.event('helper_exit',forced=False);self.helper=False
    def close_borrowed_descriptor(self):
        self.event('close_borrowed_descriptor');self.observer=False
    def wait_capture_returned(self):
        if self.worker_waiting:
            self.worker_waiting=False;self.event('capture_worker_EOF_abort',trigger_opened=False)
        self.event('wait_capture_returned')
        if self.capture_active:raise CaptureStillRunning('capture active; preserve v5 and suspended WiFi')
    def bluetooth_module_shutdown(self):
        if self.helper or self.observer or self.bt_en:raise StageFailure('BT still active')
        self.event('bluetooth_module_shutdown',forced=False);self.bt_module=False
    def capture_module_unload(self):
        if self.bt_module or self.bt_en or self.capture_active:raise StageFailure('BT/capture still active')
        self.event('capture_module_unload',PHY_restore=False);self.capture_module=False
    def wifi_rebind(self):
        if self.bt_module or self.bt_en or self.source_on or self.capture_module or self.capture_active:raise StageFailure('unsafe resume')
        self.event('wifi_rebind',first_PHY_restore_after_BT=True);self.driver_suspended=False
    def verify_baseline(self,baseline):
        self.event('verify_baseline',USB_events='inert_fixture')
        if self.bt_en or self.driver_suspended or self.bt_module:raise StageFailure('baseline not recovered')
    def note_parent_lock_retained(self):
        self.events.append(dict(operation='parent_lock_retained',simulated_time_ms=self.now,lock_reopened_or_unlocked=False))


def plan():
    return dict(mode='plan_default_no_hardware',configuration=Configuration().__dict__,
                WiFi_channel_nominal_MHz=2437,DTM_nominal_MHz=2436,DTM_start_H4=DTM_START_H4.hex(),
                DTM_end_H4=DTM_END_H4.hex(),wifi_stays_bound=True,v5_prepare_before_BT=True,
                trigger='/sys/kernel/rt3290_capture_v5/trigger',trigger_value='1\n',
                captures_per_lifecycle=1,OFF_control='separate full lifecycle with --control-off',
                warm_worker_before_source_arm=True,EOF_aborts_without_trigger_open=True,
                shutdown_order=['TestEnd','watchdog_join','HCIdown','helper_exit','forced_ASIC_and_BT_EN0_read',
                                'observer_close','capture_worker_return','BT_modules_off','v5_unload','stock_rebind'],
                source_commands_sent=False,debugger_used=False,
                required_lock='inherited common Git hardware lock FD9; never reopen or unlock',
                simultaneous_BT_ADC_hardware_verified=False,physical_clock_or_RF_uniqueness_claimed=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--simulate',action='store_true');mode.add_argument('--execute',action='store_true')
    parser.add_argument('--control-off',action='store_true')
    parser.add_argument('--bundle',type=Path);parser.add_argument('--output',type=Path)
    parser.add_argument('--off-evidence',type=Path,help='Successful live OFF result from the same build, required before ON')
    parser.add_argument('--fault');parser.add_argument('--capture-ms',type=int,default=10)
    parser.add_argument('--stuck-capture',action='store_true');parser.add_argument('--bt-control',type=lambda s:int(s,0),default=4)
    args=parser.parse_args()
    fixture=bool(args.fault or args.stuck_capture or args.capture_ms!=10 or args.bt_control!=4)
    if fixture and not args.simulate:parser.error('Fixture options require --simulate')
    config=Configuration(control_off=args.control_off)
    if args.simulate:
        if not 0<=args.capture_ms<=1000:parser.error('Inert duration must be 0..1000ms')
        backend=InertBackend(args.fault,args.capture_ms,args.stuck_capture,args.bt_control)
    elif args.execute:
        if args.bundle is None or args.output is None:parser.error('--execute requires --bundle and NEW --output')
        if not args.control_off and args.off_evidence is None:parser.error('ON requires --off-evidence from the successful separate OFF lifecycle')
        from joint_live import LiveBackend
        backend=LiveBackend(args.bundle,args.output,args.off_evidence,control_off=args.control_off)
    else:
        print(json.dumps(plan(),indent=2));return 0
    result=run_joint(backend,config)
    if args.execute:backend.save_report(result)
    print(json.dumps(result,indent=2))
    return 0 if result['success'] else 1

if __name__=='__main__':raise SystemExit(main())
