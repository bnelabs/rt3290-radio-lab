# SPDX-License-Identifier: GPL-2.0-only
import json
import os
import select
import shutil
import time
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from joint_coordinator import DTM_START_H4, DTM_END_H4, StageFailure
from joint_live import (CAPTURE_CHILD, REBIND_CHILD, LiveBackend, compare_rfkill,
                        decode_v5, guard_diagnostics, parse_guard_text, validate_off_evidence)


class ActualCTriggerTests(unittest.TestCase):
    def test_actual_kernel_trigger_core_fault_matrix_under_UBSan(self):
        with tempfile.TemporaryDirectory(prefix='trigger-host-',dir=HERE/'.cache') as directory:
            executable=Path(directory)/'trigger-test'
            build=['cc','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=undefined',
                   '-I',str(HERE),str(HERE/'tests/deferred_trigger_host.c'),'-o',str(executable)]
            subprocess.run(build,text=True,capture_output=True,check=True)
            result=subprocess.run([str(executable)],text=True,capture_output=True,check=True)
            self.assertIn('15 actual-C trigger/preparation cases passed',result.stdout)
            self.assertEqual(result.stderr,'')


class FakeHCI:
    def __init__(self,events):self.events=iter(events);self.sent=[]
    def sendall(self,frame):self.sent.append(frame)
    def settimeout(self,timeout):pass
    def recv(self,size):return next(self.events)
    def close(self):self.closed=True


def adapter():
    # Deliberately bypass constructor. Never inspect hardware or require root.
    result=object.__new__(LiveBackend)
    result.hci_lock=threading.RLock();result.events=[];result.pending_kernel=[]
    result.capture_control_fd=None;result.capture_released=False
    result.event=lambda name,**values:result.events.append(dict(operation=name,**values))
    return result


class LiveAdapterOfflineTests(unittest.TestCase):
    def test_runtime_clone_preserves_binaries_and_original_seal_ignoring_unlisted_cache(self):
        import hashlib
        with tempfile.TemporaryDirectory(prefix='clone-fixture-',dir=HERE/'.cache') as directory:
            source=Path(directory);binary=source/'ordinary-module-bytes';binary.write_bytes(b'unchanged-build-fixture')
            hidden=source/'unlisted-root-cache';hidden.mkdir();hidden.chmod(0)
            report=dict(built=True,bundle=str(source),source_sha256={},
                        bundle_files_sha256={binary.name:hashlib.sha256(binary.read_bytes()).hexdigest()})
            (source/'bundle.json').write_text(json.dumps(report))
            before=(source/'bundle.json').read_bytes();clone=None
            try:
                result=subprocess.run([sys.executable,str(HERE/'prepare_v5_build.py'),'--clone-runtime',str(source)],check=True,capture_output=True,text=True)
                copied=json.loads(result.stdout);clone=Path(copied['bundle'])
                self.assertEqual((clone/binary.name).read_bytes(),binary.read_bytes())
                self.assertEqual((source/'bundle.json').read_bytes(),before)
                self.assertEqual(copied['runtime_parent_bundle_sha256'],hashlib.sha256(before).hexdigest())
                self.assertFalse((clone/hidden.name).exists())
            finally:
                hidden.chmod(0o700)
                if clone is not None:shutil.rmtree(clone)
    def test_three_guard_phases_distinguish_unobserved_from_observed_zero(self):
        h=[0]*48
        self.assertFalse(guard_diagnostics(h)['available'])
        h[20]=1;h[47]=3;h[35:39]=[5,0,12,0x1400000];h[39:43]=[0,0,0,0x1400000]
        d=guard_diagnostics(h)
        self.assertEqual(d['stages']['postwake_before_clear']['unsafe_reasons'],['DMA_enable','MAC_RX_TX'])
        self.assertEqual(d['stages']['final_prepared_BT_idle']['unsafe_reasons'],[])
        self.assertFalse(d['stages']['trigger_entry']['observed'])
        self.assertNotIn('dma',d['stages']['trigger_entry'])
        h[47]=7;h[43:47]=[0,0,8,0x1400000]
        self.assertEqual(guard_diagnostics(h)['stages']['trigger_entry']['unsafe_reasons'],['MAC_RX_TX'])

    def test_fixed_readonly_guard_parser_preserves_hex_values_and_time(self):
        raw='version=1 state=2 dma=0x60 irq=0x0 mac=0x0 cap=0x1400000 reason=0x0 pci_command=0x3 flags=0x802 pbf=0x4e80 wlan=0x123 sample_ns=123456'
        p=parse_guard_text(raw)
        self.assertEqual(p['dma'],0x60);self.assertEqual(p['pci_command'],3);self.assertEqual(p['sample_ns'],123456)
        with self.assertRaises(ValueError):parse_guard_text(raw.replace('version=1','version=2'))

    def test_failed_preparation_snapshot_saved_before_READY_assertion(self):
        a=adapter();a.v5_attempted=False;a.bundle=Path('/ordinary-fake-bundle')
        a.command=lambda *args,**kw:None
        a.capture_status=lambda:dict(state=5,error=-16,attempts=0,completed=0,stop_verified=0)
        h=[0]*48;h[20]=1;h[47]=3;h[39:43]=[0,0,12,0];raw=struct.pack('<48I',*h)+bytes(65536)
        with tempfile.TemporaryDirectory(prefix='prepare-diagnostic-',dir=HERE/'.cache') as directory:
            a.output=Path(directory)
            with patch('joint_live.Path.read_bytes',return_value=raw):
                with self.assertRaises(StageFailure):a.capture_prepare_idle()
            self.assertEqual((a.output/'prepared-snapshot.bin').read_bytes(),raw)
        self.assertEqual(a.events[-1]['status']['error'],-16)
        self.assertEqual(a.events[-1]['guard_diagnostics']['stages']['final_prepared_BT_idle']['unsafe_reasons'],['MAC_RX_TX'])

    def test_dirty_idle_diagnostic_aborts_before_bluetooth_and_performs_no_write(self):
        a=adapter();raw='version=1 state=2 dma=0x60 irq=0x0 mac=0xc cap=0x1400000 reason=0x8 pci_command=0x3 flags=0x802 pbf=0x4e80 wlan=0x123 sample_ns=123456'
        with patch('joint_live.Path.read_text',return_value=raw),patch('joint_live.Path.write_bytes') as write:
            with self.assertRaises(StageFailure):a.record_guard('prepared_BT_idle',strict_prepare=True)
            write.assert_not_called()
        self.assertFalse(a.events[-1]['register_writes'])
    def test_phy_rename_requires_same_physical_parent_and_unchanged_flags(self):
        internal='/sys/devices/pci0000:00/0000:02:00.0/ieee80211/'
        usb='/sys/devices/pci0000:00/usb3/3-1/3-1:1.0/ieee80211/'
        before=[dict(type='wlan',device_path=internal+'phy4',name='phy4',soft='0',hard='0'),
                dict(type='wlan',device_path=usb+'phy3',name='phy3',soft='0',hard='0')]
        after=[{**before[0], 'device_path':internal+'phy5','name':'phy5'},before[1]]
        self.assertEqual(compare_rfkill(before),compare_rfkill(after))
        blocked=[after[0],{**after[1],'soft':'1'}]
        self.assertNotEqual(compare_rfkill(before),compare_rfkill(blocked))
        replaced=[after[0],{**after[1],'device_path':usb.replace('3-1','3-2')+'phy3'}]
        self.assertNotEqual(compare_rfkill(before),compare_rfkill(replaced))
        self.assertEqual(before[0]['name'],'phy4') # Preserve raw observations.

    def test_ON_requires_real_recovered_OFF_control_from_exact_build(self):
        good=dict(schema='rt3290-deferred-joint-v5',backend='coordinator_explicit_live_deferred_v5',
                  hardware_actions_performed=True,success=True,recovered=True,manual_recovery_required=False,
                  configuration=dict(control_off=True),build_bundle_manifest_sha256='a'*64,
                  source_disable_readback=dict(BT_EN_clear=True),captures=[dict(label='OFF')])
        validate_off_evidence(good,'a'*64)
        for key,value in [('backend','inert_simulation_not_hardware'),('recovered',False),('success',False),
                          ('configuration',dict(control_off=False)),('build_bundle_manifest_sha256','b'*64),
                          ('captures',[dict(label='ON')]),('source_disable_readback',dict(BT_EN_clear=False))]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):validate_off_evidence({**good,key:value},'a'*64)

    def child_ready(self,path):
        control_read,control_write=os.pipe();ready_read,ready_write=os.pipe()
        try:
            child=subprocess.Popen([sys.executable,'-c',CAPTURE_CHILD,str(path),str(control_read),str(ready_write)],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(control_read,ready_write))
        finally:os.close(control_read);os.close(ready_write)
        try:
            readable,_,_=select.select([ready_read],[],[],3)
            self.assertTrue(readable,'ordinary-file worker did not become ready')
            self.assertEqual(os.read(ready_read,1),b'R')
        finally:os.close(ready_read)
        return child,control_write

    def release_child(self,child,gate,deadline=0,message=None):
        if message is None:message=b'GO '+str(deadline).encode('ascii')+bytes([10])
        try:os.write(gate,message)
        finally:os.close(gate)
        stdout,stderr=child.communicate(timeout=3)
        return child.returncode,stdout,stderr

    def test_actual_child_ready_then_writes_exact_one_and_LF_to_ordinary_file(self):
        with tempfile.TemporaryDirectory(prefix='trigger-write-',dir=HERE/'.cache') as directory:
            path=Path(directory)/'ordinary-file-not-sysfs';child,gate=self.child_ready(path)
            self.assertFalse(path.exists())
            code,stdout,stderr=self.release_child(child,gate)
            self.assertEqual(code,0,stderr);self.assertEqual(path.read_bytes(),bytes([49,10]))
            rows=[json.loads(line) for line in stdout.splitlines()]
            self.assertEqual([r['phase'] for r in rows],['child_ready','child_before_write','child_after_write'])
            self.assertEqual(sorted(r['monotonic_ns'] for r in rows),[r['monotonic_ns'] for r in rows])

    def test_actual_ready_child_EOF_aborts_without_open(self):
        with tempfile.TemporaryDirectory(prefix='trigger-EOF-',dir=HERE/'.cache') as directory:
            path=Path(directory)/'must-not-exist';child,gate=self.child_ready(path)
            os.close(gate);stdout,stderr=child.communicate(timeout=3)
            self.assertEqual(child.returncode,0,stderr);self.assertFalse(path.exists())
            self.assertIn(b'child_EOF_abort',stdout);self.assertNotIn(b'child_before_write',stdout)

    def test_actual_warm_child_expired_deadline_never_opens_trigger(self):
        with tempfile.TemporaryDirectory(prefix='trigger-deadline-',dir=HERE/'.cache') as directory:
            path=Path(directory)/'must-not-exist';child,gate=self.child_ready(path)
            code,stdout,stderr=self.release_child(child,gate,deadline=1)
            self.assertNotEqual(code,0);self.assertIn(b'deadline expired',stderr)
            self.assertIn(b'child_expired_before_open',stdout);self.assertFalse(path.exists())

    def test_ready_wait_is_outside_deadline_and_release_records_actual_timing(self):
        with tempfile.TemporaryDirectory(prefix='trigger-warm-',dir=HERE/'.cache') as directory:
            path=Path(directory)/'ordinary';child,gate=self.child_ready(path)
            time.sleep(.06) # Deliberate idle wait exceeds the live 50ms budget, BEFORE arming.
            armed=time.monotonic_ns();deadline=armed+1_000_000_000
            code,stdout,stderr=self.release_child(child,gate,deadline=deadline)
            self.assertEqual(code,0,stderr)
            rows=[json.loads(line) for line in stdout.splitlines()]
            self.assertLess(rows[0]['monotonic_ns'],armed)
            self.assertGreaterEqual(rows[1]['monotonic_ns'],armed)
            self.assertLess(rows[1]['monotonic_ns'],deadline)
            self.assertEqual(path.read_bytes(),bytes([49,10]))

    def test_malformed_or_multiple_release_frames_do_not_open_trigger(self):
        for message in (b'GO '+bytes([10]),b'GO 0'+bytes([10])+b'GO 0'+bytes([10])):
            with tempfile.TemporaryDirectory(prefix='trigger-invalid-',dir=HERE/'.cache') as directory:
                path=Path(directory)/'must-not-exist';child,gate=self.child_ready(path)
                code,stdout,stderr=self.release_child(child,gate,message=message)
                self.assertNotEqual(code,0);self.assertFalse(path.exists())

    def test_partial_release_EOF_aborts_without_open(self):
        with tempfile.TemporaryDirectory(prefix='trigger-partial-',dir=HERE/'.cache') as directory:
            path=Path(directory)/'must-not-exist';child,gate=self.child_ready(path)
            code,stdout,stderr=self.release_child(child,gate,message=b'GO ')
            self.assertEqual(code,0,stderr);self.assertFalse(path.exists())
            self.assertIn(b'child_EOF_abort',stdout)

    def test_actual_adapter_prepares_ordinary_worker_then_EOF_joins_without_open(self):
        a=adapter();a.capture_worker=None
        real_popen=subprocess.Popen
        with tempfile.TemporaryDirectory(prefix='adapter-ready-',dir=HERE/'.cache') as directory:
            a.output=Path(directory)
            def ordinary_spawn(argv,**kwargs):
                self.assertEqual(argv[3],str(a.output/'trigger'))
                # The lock contract is tested separately. This ordinary-file
                # child inherits only its two real pipe FDs, never hardware FD9.
                kwargs['pass_fds']=(int(argv[4]),int(argv[5]))
                return real_popen(argv,**kwargs)
            with patch('joint_live.CONTROL',a.output),patch('joint_live.subprocess.Popen',side_effect=ordinary_spawn):
                a.prepare_capture_worker('OFF')
                self.assertFalse((a.output/'trigger').exists())
                a.wait_capture_returned()
            self.assertEqual(a.capture_worker.returncode,0)
            self.assertIsNone(a.capture_control_fd)
            self.assertFalse((a.output/'trigger').exists())
            self.assertIn('child_EOF_abort',(a.output/'capture-worker.log').read_text())

    def test_actual_rebind_child_writes_exact_BDF_to_ordinary_files(self):
        with tempfile.TemporaryDirectory(prefix='rebind-write-',dir=HERE/'.cache') as directory:
            root=Path(directory);device=root/'0000:02:00.0';device.mkdir();(device/'driver').mkdir()
            driver=root/'ordinary-driver-files';driver.mkdir()
            subprocess.run([sys.executable,'-c',REBIND_CHILD,str(device),str(driver)],check=True,capture_output=True)
            self.assertEqual((driver/'unbind').read_bytes(),b'0000:02:00.0')
            self.assertEqual((driver/'bind').read_bytes(),b'0000:02:00.0')

    def test_decode_v5_exact_length_version_and_one_trigger(self):
        h=[0]*48;h[:3]=[0x52333239,5,32768];h[32]=1
        raw=struct.pack('<48I',*h)+bytes(65536)
        header,before,after=decode_v5(raw)
        self.assertEqual(len(before),32768);self.assertEqual(len(after),32768)
        self.assertEqual(header[32],1)
        for version,attempts,length in [(4,1,65536),(5,0,65536),(5,2,65536),(5,1,65535)]:
            h[1]=version;h[32]=attempts
            with self.assertRaises(ValueError):decode_v5(struct.pack('<48I',*h)+bytes(length))

    def test_hci_parser_ignores_async_truncated_and_wrong_opcode(self):
        a=adapter()
        reply=bytes.fromhex('040e04011e2000')
        a.sock=FakeHCI([b'\x04',bytes.fromhex('043e0100'),bytes.fromhex('040e04011f2000'),reply])
        a.hci_command(DTM_START_H4)
        self.assertEqual(a.sock.sent,[DTM_START_H4])
        self.assertFalse(a.events[-1]['status_is_RF_proof'])

    def test_hci_rejections_raise_without_retry(self):
        for reply in (bytes.fromhex('040e04011e2012'),bytes.fromhex('040f0412011e20')):
            a=adapter();a.sock=FakeHCI([reply])
            with self.assertRaises(StageFailure):a.hci_command(DTM_START_H4)
            self.assertEqual(a.sock.sent,[DTM_START_H4])

    def test_socket_close_alone_is_not_controller_down(self):
        a=adapter();a.sock=FakeHCI([]);a.hci='hci9';commands=[]
        a.command=lambda *argv,**kwargs:commands.append(argv)
        with patch('joint_live.Path.exists',return_value=True):a.hci_close()
        self.assertIsNone(a.sock)
        self.assertEqual(commands,[('hciconfig','hci9','down')])

    def test_testend_transport_closed_does_not_claim_successful_reply(self):
        a=adapter();a.sock=None
        a.test_end(DTM_END_H4,'finally')
        self.assertTrue(a.events[-1]['transport_closed'])
        self.assertNotIn('frame',a.events[-1])

    def test_expired_source_deadline_prevents_trigger_worker(self):
        a=adapter();a.deadline_fired=threading.Event();a.deadline_fired.set()
        a.capture_worker=object();a.capture_label='ON';a.capture_control_fd=123
        with patch('joint_live.subprocess.Popen') as process:
            with self.assertRaises(StageFailure):a.capture('ON')
            process.assert_not_called()

    def test_stuck_sysfs_worker_is_not_killed_or_treated_as_returned(self):
        from unittest.mock import Mock
        from joint_coordinator import CaptureStillRunning
        a=adapter();a.capture_worker=Mock()
        a.capture_worker.wait.side_effect=subprocess.TimeoutExpired('inert worker',3)
        with self.assertRaises(CaptureStillRunning):a.wait_capture_returned()
        a.capture_worker.kill.assert_not_called();a.capture_worker.terminate.assert_not_called()

    def test_stuck_kernel_down_worker_withholds_modules_and_is_not_killed(self):
        from unittest.mock import Mock
        a=adapter();a.kernel_sequence=0;a.capture_worker=None
        child=Mock();child.pid=987;child.poll.return_value=None
        child.wait.side_effect=subprocess.TimeoutExpired('fake HCIdown',8)
        with tempfile.TemporaryDirectory(prefix='kernel-worker-',dir=HERE/'.cache') as directory:
            a.output=Path(directory)
            with patch('joint_live.subprocess.Popen',return_value=child) as spawn:
                with self.assertRaises(StageFailure):a.command('hciconfig','hci9','down',timeout=8)
                with self.assertRaises(StageFailure):a.command('hciconfig','hci9','down',timeout=8)
                self.assertEqual(spawn.call_count,1)
            with self.assertRaises(StageFailure):a.wait_capture_returned()
        child.kill.assert_not_called();child.terminate.assert_not_called()

    def test_pending_control_worker_cannot_produce_final_stop_proof(self):
        from unittest.mock import Mock
        a=adapter();child=Mock();child.poll.return_value=None
        a.pending_kernel=[(child,('hciconfig','hci9','down'))];a.observer=123
        with patch('joint_live.fcntl.ioctl') as ioctl:
            with self.assertRaises(StageFailure):a.read_disabled_control()
            ioctl.assert_not_called()

    def test_kernel_unload_has_no_MMIO_or_resume_call(self):
        # The actual-C fault test above validates trigger writes. This complements
        # it by checking the only lifecycle callback excluded from that core.
        source=(HERE/'rt3290_capture_v5.c').read_text()
        unload=source.split('static void __exit capture_exit(void)',1)[1].split('module_init',1)[0]
        for forbidden in ('write_reg(', 'writel(', 'readl(', 'rt2x00lib_', 'pci_set_master('):
            self.assertNotIn(forbidden,unload)
        self.assertIn('sysfs_remove_group',unload)


if __name__=='__main__':unittest.main()
