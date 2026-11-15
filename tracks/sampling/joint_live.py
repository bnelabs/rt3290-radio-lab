# SPDX-License-Identifier: GPL-2.0-only
"""Coordinator-only live adapter. Imported ONLY by explicit --execute.

No operation runs at import. Offline bundle validation reads ordinary files.
No debugger, new hardware lock, driver-resume callback or forced removal.
"""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import select
import socket
import stat
import struct
import subprocess
import threading
import time

from joint_coordinator import (ASIC_REGISTER, BT_CONTROL_REGISTER, DTM_END_H4,
                               CaptureStillRunning, StageFailure, validate_disabled_readback)
from prepare_v5_build import BRIDGE_REV, HELPER_SHA, HERE, KERNEL, ROOT, RUNTIME_FILES

WIFI = Path('/sys/bus/pci/devices/0000:02:00.0')
BT = Path('/sys/bus/pci/devices/0000:02:00.1')
CONTROL = Path('/sys/kernel/rt3290_capture_v5')
READ32 = 0xc0046b02
CAPTURE_CHILD = '\n'.join([
    'import os,sys,time,json',
    'from pathlib import Path',
    'control=int(sys.argv[2]);ready=int(sys.argv[3])',
    "def emit(phase,**values): print(json.dumps(dict(phase=phase,monotonic_ns=time.monotonic_ns(),**values)),flush=True)",
    "emit('child_ready')",
    "os.write(ready,b'R');os.close(ready)",
    "message=b''",
    'while bytes([10]) not in message and len(message)<64:',
    '    part=os.read(control,64-len(message))',
    '    if not part:',
    "        emit('child_EOF_abort');raise SystemExit(0)",
    '    message+=part',
    'os.close(control)',
    "if not message.startswith(b'GO ') or not message.endswith(bytes([10])) or not message[3:-1].isdigit() or len(message[3:-1])>20: raise SystemExit('invalid one-shot release')",
    'deadline=int(message[3:-1])',
    "emit('child_before_write',deadline_monotonic_ns=deadline)",
    "if deadline and time.monotonic_ns()>=deadline:",
    "    emit('child_expired_before_open');raise SystemExit('source deadline expired before trigger')",
    'try:',
    '    Path(sys.argv[1]).write_bytes(bytes([49,10]))',
    'finally:',
    "    emit('child_after_write')",
])
REBIND_CHILD = '\n'.join([
    'import sys',
    'from pathlib import Path',
    'device=Path(sys.argv[1]);driver=Path(sys.argv[2])',
    "if (device/'driver').exists(): (driver/'unbind').write_bytes(device.name.encode('ascii'))",
    "(driver/'bind').write_bytes(device.name.encode('ascii'))",
])


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked_bundle(path):
    """Ordinary-file checks only; no root, sockets, devices, sysfs or helper run."""
    bundle = path.resolve()
    if not bundle.is_relative_to(HERE / '.cache'):
        raise ValueError('Build bundle must be in this track ignored cache')
    report = json.loads((bundle/'bundle.json').read_text())
    if not report['built'] or report['kernel'] != KERNEL or report['bridge_revision'] != BRIDGE_REV:
        raise ValueError('Expected successful pinned v5/bridge build')
    if set(report.get('runtime_source_sha256',{})) != set(RUNTIME_FILES):
        raise ValueError('Build bundle needs final --seal-runtime with all coordinator source pins')
    for name,expected in report['runtime_source_sha256'].items():
        if sha(HERE/name)!=expected:raise ValueError('Pinned coordinator runtime changed: '+name)
    for name, expected in report['bundle_files_sha256'].items():
        target = (bundle/name).resolve()
        if not target.is_relative_to(bundle) or sha(target) != expected:
            raise ValueError('Bundle file changed: '+name)
    for name, expected in report['source_sha256'].items():
        if sha(ROOT/name) != expected:
            raise ValueError('Reviewed capture source changed: '+name)
    if sha(bundle/'rtbt') != HELPER_SHA:
        raise ValueError('Original helper identity mismatch')
    bt_report = json.loads((bundle/'bt-build.json').read_text())
    if (bt_report['exit_code'] != 0 or bt_report['revision'] != 'dea896a66a21c713d4a0b77a0ebc45a891234f21'
            or bt_report['compat'] is not True
            or bt_report['stop_readback_patch_sha256'] != sha(HERE/'bt-stop-force-read.patch')):
        raise ValueError('BT candidate must include the exact fixed forced-read patch')
    bt_module = (Path(bt_report['build_directory'])/'rtbth.ko').resolve()
    if not bt_module.is_relative_to(HERE/'.cache') or sha(bt_module) != bt_report['module_sha256']:
        raise ValueError('BT module hash/path changed')
    # Verify executable bridge sources against the immutable git object, not
    # merely a jointly editable bundle manifest. The shim marker is checked by
    # the pinned launcher again before it executes the sealed original helper.
    for name in ('build.py','launch.py','preload.c','policy.h','report.py'):
        original = subprocess.check_output(['git','-c','safe.directory='+str(ROOT),'-C',str(ROOT),'show',BRIDGE_REV+':tracks/bluetooth-bridge/'+name])
        if (bundle/'bridge'/name).read_bytes() != original:
            raise ValueError('Pinned bridge source changed: '+name)
    bridge = json.loads((bundle/'bridge/.cache/bridge.json').read_text())
    if (bridge['fixture_build'] is not False or bridge['original_helper_sha256'] != HELPER_SHA
            or sha(bundle/'bridge/.cache/bridge.so') != bridge['library_sha256']):
        raise ValueError('Expected production bridge build')
    return bundle, report, bt_module


def decode_v5(raw):
    if len(raw) != 192 + 65536:
        raise ValueError('Exact v5 snapshot length required')
    header = struct.unpack_from('<48I',raw)
    if header[:3] != (0x52333239,5,32768) or header[32] != 1:
        raise ValueError('Expected one consumed v5 trigger')
    return header,raw[192:192+32768],raw[192+32768:]


def guard_reasons(dma,irq,mac):
    return ([name for name,active in [('DMA_enable',dma&5),('DMA_busy',dma&10),
                                      ('IRQ_mask',irq),('MAC_RX_TX',mac&12)] if active])


def guard_diagnostics(header):
    if header[20]!=1:return dict(available=False,reason='historical helper has no fresh guard readbacks')
    result=dict(available=True,layout_version=1,validity_mask=header[47],stages={},
                kernel_store_entry_ns=(header[29]|(header[30]<<32)) or None)
    for name,first,bit in [('postwake_before_clear',35,1),('final_prepared_BT_idle',39,2),('trigger_entry',43,4)]:
        observed=bool(header[47]&bit)
        values=header[first:first+4]
        result['stages'][name]=dict(observed=observed,**(dict(zip(('dma','irq','mac','cap'),values)) if observed else {}))
        if observed:result['stages'][name]['unsafe_reasons']=guard_reasons(*values[:3])
    return result


def parse_guard_text(raw):
    result={key:int(value,0) for key,value in (field.split('=',1) for field in raw.split())}
    required={'version','state','dma','irq','mac','cap','reason','pci_command','flags','pbf','wlan','sample_ns'}
    if set(result)!=required or result['version']!=1:raise ValueError('Unexpected fixed read-only guard ABI')
    return result


def validate_off_evidence(report,bundle_sha):
    if (report.get('schema')!='rt3290-deferred-joint-v5' or report.get('backend')!='coordinator_explicit_live_deferred_v5'
            or report.get('hardware_actions_performed') is not True or report.get('success') is not True
            or report.get('recovered') is not True or report.get('manual_recovery_required') is not False
            or report.get('configuration',{}).get('control_off') is not True
            or report.get('build_bundle_manifest_sha256')!=bundle_sha
            or report.get('source_disable_readback',{}).get('BT_EN_clear') is not True
            or [c.get('label') for c in report.get('captures',[])]!=['OFF']):
        raise ValueError('ON requires a successful recovered LIVE OFF control from this exact build bundle')


def compare_rfkill(records):
    """Ignore only the ephemeral phy suffix; preserve physical parent and flags."""
    return sorted((r['type'],r['device_path'].partition('/ieee80211/')[0]
                   if r['type']=='wlan' else r['device_path'],r['soft'],r['hard']) for r in records)


class LiveBackend:
    evidence_kind = 'coordinator_explicit_live_deferred_v5'
    hardware_actions = True

    def __init__(self,bundle,output,off_evidence=None,control_off=False):
        # Validate all ordinary build inputs before any hardware inventory.
        self.bundle,self.build,self.bt_module = checked_bundle(bundle)
        if not control_off:
            if off_evidence is None:raise ValueError('Successful separate OFF control required before ON')
            validate_off_evidence(json.loads(off_evidence.read_text()),sha(self.bundle/'bundle.json'))
        if os.geteuid()!=0 or platform.machine()!='x86_64' or platform.release()!=KERNEL:
            raise ValueError('Reviewed ABI requires root / x86-64 / '+KERNEL)
        self.output=output.resolve()
        self.output.mkdir(mode=0o700,parents=False,exist_ok=False)
        self.events=[];self.helper=None;self.capture_worker=None;self.hci=None;self.sock=None
        self.observer=None;self.helper_identity=None;self.watchdog=None
        self.hci_lock=threading.RLock();self.cancel=threading.Event();self.watchdog_errors=[]
        self.node_created=False;self.core_attempted=False;self.bt_attempted=False
        self.v5_attempted=False;self.stop_proof=None;self.network_monitor=None
        self.baseline_record=None
        self.deadline_fired=threading.Event()
        self.pending_kernel=[];self.kernel_sequence=0
        self.capture_control_fd=None;self.capture_released=False;self.capture_label=None

    def event(self,name,**values):
        row=dict(operation=name,monotonic_ns=time.monotonic_ns(),**values)
        self.events.append(row)
        with (self.output/'events.jsonl').open('a') as out:out.write(json.dumps(row)+'\n')

    def command(self,*args,timeout=10):
        if args[0] in ('insmod','rmmod','modprobe','hciconfig'):
            return self.kernel_command(args,timeout)
        result=subprocess.run(args,capture_output=True,text=True,timeout=timeout,env={**os.environ,'LC_ALL':'C'},pass_fds=(9,))
        self.event('command',argv=list(args),returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)
        if result.returncode:raise StageFailure('Command failed: '+repr(args))
        return result.stdout.strip()

    def kernel_command(self,args,timeout):
        # subprocess.run's kill+communicate after timeout can itself block on a
        # task stuck in an uninterruptible kernel operation. Keep a separate
        # process, NEVER treat timeout/kill as proof that its operation returned.
        if any(argv==args and process.poll() is None for process,argv in self.pending_kernel):
            raise StageFailure('Same kernel operation is still active; do not start another')
        self.kernel_sequence+=1
        stdout=self.output/f'kernel-command-{self.kernel_sequence}.stdout'
        stderr=self.output/f'kernel-command-{self.kernel_sequence}.stderr'
        with stdout.open('wb') as out,stderr.open('wb') as err:
            process=subprocess.Popen(args,stdout=out,stderr=err,env={**os.environ,'LC_ALL':'C'},pass_fds=(9,))
        try:code=process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            self.pending_kernel.append((process,args))
            self.event('kernel_command_still_active',argv=list(args),pid=process.pid,timeout_is_completion=False)
            raise StageFailure('Kernel operation still active; preserve modules and parent lock') from error
        self.event('command',argv=list(args),returncode=code,stdout=stdout.read_text(),stderr=stderr.read_text())
        if code:raise StageFailure('Command failed: '+repr(args))
        return stdout.read_text().strip()

    def verify_inherited_lock(self,fd):
        common=Path(subprocess.check_output(['git','-c','safe.directory='+str(ROOT),'-C',str(ROOT),'rev-parse','--path-format=absolute','--git-common-dir'],text=True).strip())
        expected,inherited=(common/'rt3290-hardware.lock').stat(),os.fstat(fd)
        if (expected.st_dev,expected.st_ino)!=(inherited.st_dev,inherited.st_ino):raise StageFailure('FD9 is not the inherited common lock')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB) # SAME inherited file description, no open/unlock.
        self.event('verify_inherited_lock',fd=fd,reopened=False)

    def inventory(self):
        result=json.loads(self.command('python3',str(self.bundle/'preflight.py'),timeout=30))
        result['v5_module']=Path('/sys/module/rt3290_capture_v5').exists()
        result['aux_modules']={m:Path('/sys/module',m).exists() for m in ('ecc','ecdh_generic')}
        result['addresses']=json.loads(self.command('ip','-j','address','show'))
        result['routes']=json.loads(self.command('ip','-j','route','show'))
        result['rfkill_devices']=[dict(device_path=str((p/'device').resolve()),
                                      **{k:(p/k).read_text().strip() for k in ('type','name','soft','hard')})
                                   for p in sorted(Path('/sys/class/rfkill').glob('rfkill*'))]
        # Keep actual PCI/USB interface path and available USB identity, rather
        # than normalizing device names or accepting a replacement adapter.
        physical={}
        for p in Path('/sys/class/net').iterdir():
            if not (p/'device').is_symlink():continue
            device=(p/'device').resolve()
            usb=next((a for a in (device,*device.parents) if (a/'idVendor').is_file() and (a/'idProduct').is_file()),None)
            physical[p.name]=dict(device_path=str(device),USB_identity={k:(usb/k).read_text().strip()
                for k in ('idVendor','idProduct','serial') if usb is not None and (usb/k).is_file()})
        result['physical_network_devices']=physical
        return result

    def baseline(self):
        p=self.inventory();self.baseline_record=p
        (self.output/'before.json').write_text(json.dumps(p,indent=2)+'\n')
        wifi=next(x for x in p['pci'] if x['bdf']=='0000:02:00.0')
        bt=next(x for x in p['pci'] if x['bdf']=='0000:02:00.1')
        if wifi['driver']!='rt2800pci' or bt['driver'] is not None or bt['enable']!='0':raise StageFailure('Unexpected PCI baseline')
        if p['v5_module'] or p['modules']['rt3290_capture'] or p['modules']['rtbth'] or p['modules']['bluetooth'] or p['hci_controllers'] or p['rtbth_node_exists']:
            raise StageFailure('Temporary radio state already exists')
        if p['bluetooth_service_active']['stdout']!='inactive' or p['internal_wifi_state']['stdout']!='30 (disconnected)\nyes':raise StageFailure('Need disconnected managed internal WiFi and inactive BT service')
        if p['secure_boot'].get('stdout')!='SecureBoot disabled':raise StageFailure('Secure Boot baseline differs')
        if not any(r.get('dst')=='default' and r.get('dev')!='wlo1' for r in p['routes']):raise StageFailure('Independent default network route required')
        if Path('/sys/class/net/rt3290lab').exists():raise StageFailure('Monitor name already owned')
        if re.search(r'^\s*192\s',Path('/proc/devices').read_text(),re.M):raise StageFailure('Character major 192 already allocated')
        raw=self.command('bpftool','btf','dump','file','/sys/kernel/btf/rt2x00lib','format','raw')
        dev=raw.split("STRUCT 'rt2x00_dev'",1)[1].split('\n[',1)[0]
        for name,offset in json.loads((self.bundle/'capture/btf-offsets.json').read_text()).items():
            block=raw.split("STRUCT 'rt2x00_ops'",1)[1].split('\n[',1)[0] if name=='ops_hw' else dev
            field='hw' if name=='ops_hw' else name
            found=re.search(r"'"+field+r"' type_id=\d+ bits_offset=(\d+)",block)
            if not found or int(found[1])//8!=offset:raise StageFailure('Live BTF offset differs: '+name)
        flags=raw.split("ENUM 'rt2x00_state_flags'",1)[1].split('\n[',1)[0]
        for name,value in [('DEVICE_STATE_PRESENT',0),('DEVICE_STATE_INITIALIZED',2),('DEVICE_STATE_STARTED',3),('DEVICE_STATE_ENABLED_RADIO',4),('DEVICE_STATE_SCANNING',5)]:
            if not re.search("'"+name+"' val="+str(value)+r'\b',flags):raise StageFailure('Live BTF flag differs')
        self.event('baseline',running_BTF_validated=True)
        return p

    def wifi_prepare_bound(self,channel):
        if channel!=6:raise ValueError('Fixed channel6 only')
        # Continuous event log begins BEFORE monitor/stock-driver mutations.
        self.network_monitor=subprocess.Popen(['ip','-ts','monitor','link','address','route'],stdout=(self.output/'network-events.log').open('wb'),stderr=subprocess.STDOUT,pass_fds=(9,))
        self.command('nmcli','device','set','wlo1','managed','no')
        self.command('ip','link','set','wlo1','down')
        phy=Path('/sys/class/net/wlo1/phy80211').resolve().name
        self.command('iw','phy',phy,'interface','add','rt3290lab','type','monitor')
        self.command('ip','link','set','rt3290lab','up')
        self.command('iw','dev','rt3290lab','set','channel','6','HT20')
        for interface in (WIFI/'net').iterdir():
            if interface.name!='rt3290lab' and int((interface/'flags').read_text(),16)&1:raise StageFailure('Another internal WiFi interface is up')
        self.event('wifi_prepare_bound',driver=(WIFI/'driver').resolve().name,channel=6)

    @staticmethod
    def capture_status():
        return {k:int(v) for k,v in re.findall(r'(\w+)=(-?\d+)',(CONTROL/'status').read_text())}

    def capture_prepare_idle(self):
        self.v5_attempted=True
        self.command('insmod',str(self.bundle/'capture/rt3290_capture_v5.ko'),timeout=20)
        status=self.capture_status()
        # Save diagnostics BEFORE asserting READY: failed preparation will be
        # unloaded/rebound later and its header would otherwise be lost.
        raw=Path('/sys/kernel/debug/rt3290_capture_v5/snapshot').read_bytes()
        (self.output/'prepared-snapshot.bin').write_bytes(raw)
        header=struct.unpack_from('<48I',raw)
        self.event('capture_prepare_idle',status=status,wifi_stays_bound=True,
                   prepared_header=list(header),guard_diagnostics=guard_diagnostics(header),actual_ADC_capture=False)
        if status!=dict(state=2,error=0,attempts=0,completed=0,stop_verified=0):raise StageFailure('v5 preparation failed; do not start Bluetooth')
        self.record_guard('prepared_BT_idle',strict_prepare=True)

    def record_guard(self,stage,strict_prepare=False):
        try:
            raw=(CONTROL/'guard').read_text()
            values=parse_guard_text(raw)
        except (OSError,ValueError) as error:
            self.event('read_only_guard',stage=stage,error=str(error),register_writes=False)
            if strict_prepare:raise StageFailure('Cannot verify idle prepared controls') from error
            return
        self.event('read_only_guard',stage=stage,registers=values,register_writes=False,
                   unsafe_reasons=guard_reasons(values['dma'],values['irq'],values['mac']))
        if strict_prepare and values['reason']:
            raise StageFailure('Prepared controls already unsafe BEFORE Bluetooth startup')

    def bluetooth_start_idle_bridge(self):
        # Replace stock-radio-active preflight with the EXPLICIT v5 prepared stage.
        if (WIFI/'driver').resolve().name!='rt2800pci' or self.capture_status()['state']!=2:raise StageFailure('Need bound v5-prepared capture stage')
        self.core_attempted=True;self.command('modprobe','bluetooth')
        self.bt_attempted=True;self.command('insmod',str(self.bt_module))
        if not re.search(r'^\s*192\s+rtbth_us_char$',Path('/proc/devices').read_text(),re.M):raise StageFailure('Unexpected character major registration')
        os.mknod('/dev/rtbth',stat.S_IFCHR|0o600,os.makedev(192,0));self.node_created=True
        log=(self.output/'rtbt.log').open('wb')
        self.helper=subprocess.Popen(['python3',str(self.bundle/'bridge/launch.py'),'--execute','--helper',str(self.bundle/'rtbt'),'--build-report',str(self.bundle/'bt-build.json'),'--log',str(self.output/'bridge.jsonl')],stdout=log,stderr=subprocess.STDOUT,pass_fds=(9,))
        log.close()
        deadline=time.monotonic()+6
        while time.monotonic()<deadline:
            controllers=[p.name for p in Path('/sys/class/bluetooth').glob('hci*') if BT.name in (p/'device').resolve().parts]
            if len(controllers)==1:self.hci=controllers[0];break
            if self.helper.poll() is not None:raise StageFailure('Bridge helper exited during startup')
            time.sleep(.05)
        if self.hci is None:raise StageFailure('No .1 HCI appeared')
        # Retain the existing descriptor BEFORE the HCI-up initialization epoch,
        # so an import/initialization rejection still has a shutdown read path.
        self.wait_existing_control_fd_ready()
        self.borrow_existing_control_fd()
        # Restrict unblock to the new controller's own rfkill descendants.
        for p in (Path('/sys/class/bluetooth')/self.hci).resolve().rglob('rfkill*'):
            if (p/'type').is_file() and (p/'type').read_text().strip()=='bluetooth':
                if (p/'hard').read_text().strip()!='0':raise StageFailure('New HCI is hard blocked')
                self.command('rfkill','unblock',str(int(p.name.removeprefix('rfkill'))))
        self.command('hciconfig',self.hci,'up',timeout=8)
        normalized=json.loads(self.command('python3',str(self.bundle/'bridge/report.py'),str(self.output/'bridge.jsonl')))
        if not normalized['state_import_verified'] or normalized['debugger_used'] is not False or normalized['helper_pid']!=self.helper.pid:raise StageFailure('Native bridge initialization not verified')
        self.helper_identity=normalized
        (self.output/'helper-state.json').write_text(json.dumps(normalized,indent=2)+'\n')
        self.sock=socket.socket(socket.AF_BLUETOOTH,socket.SOCK_RAW,socket.BTPROTO_HCI)
        self.sock.setsockopt(0,2,struct.pack('@IIIH2x',1<<4,(1<<14)|(1<<15),0,0))
        self.sock.bind((int(self.hci[3:]),))
        self.event('bluetooth_start_idle_bridge',capture_stage='bound_v5_prepared',debugger_used=False)
        self.record_guard('after_BT_initialization')

    def wait_existing_control_fd_ready(self):
        # Sysfs HCI publication can precede completion of the helper's open(2).
        # Only poll identity/readiness here; duplicate once after it is ready.
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            if self.helper.poll() is not None:raise StageFailure('Helper exited before control descriptor readiness')
            process=Path('/proc')/str(self.helper.pid)
            try:
                if sha(process/'exe')==HELPER_SHA:
                    fds=[p for p in (process/'fd').iterdir() if p.resolve()==Path('/dev/rtbth')]
                    if len(fds)>1:raise StageFailure('Multiple helper control descriptors')
                    if len(fds)==1:return
            except (FileNotFoundError,ProcessLookupError):pass
            time.sleep(.02)
        raise StageFailure('Original helper/control descriptor not ready before bounded deadline')

    def borrow_existing_control_fd(self):
        if self.observer is not None:
            if self.helper_identity is not None:
                if self.helper_identity['process_start_ticks']!=self.borrowed_start_ticks:
                    raise StageFailure('Imported epoch process identity differs from retained FD')
            return
        pid=self.helper.pid;process=Path('/proc')/str(pid)
        if sha(process/'exe')!=HELPER_SHA:raise StageFailure('Running helper executable mismatch')
        ticks=int((process/'stat').read_text().rsplit(')',1)[1].split()[19])
        if self.helper_identity is not None and ticks!=self.helper_identity['process_start_ticks']:raise StageFailure('Helper process identity changed')
        fds=[int(p.name) for p in (process/'fd').iterdir() if p.resolve()==Path('/dev/rtbth')]
        if len(fds)!=1:raise StageFailure('Need exactly one existing helper control FD')
        pidfd=os.pidfd_open(pid)
        try:
            libc=ctypes.CDLL(None,use_errno=True);libc.syscall.restype=ctypes.c_long
            duplicate=libc.syscall(ctypes.c_long(438),ctypes.c_int(pidfd),ctypes.c_int(fds[0]),ctypes.c_uint(0))
            if duplicate<0:raise OSError(ctypes.get_errno(),'pidfd_getfd failed')
            self.observer=duplicate
        finally:os.close(pidfd)
        info=os.fstat(self.observer)
        if not stat.S_ISCHR(info.st_mode) or info.st_rdev!=os.makedev(192,0):raise StageFailure('Borrowed descriptor is wrong device')
        self.borrowed_start_ticks=ticks
        self.event('borrow_existing_control_fd',helper_pid=pid,process_start_ticks=ticks,device_reopened=False)

    def hci_command(self,frame):
        with self.hci_lock:
            if self.sock is None:raise StageFailure('Raw HCI transport is closed')
            self.sock.sendall(frame)
            deadline=time.monotonic()+.4
            opcode=frame[1:3]
            while time.monotonic()<deadline:
                self.sock.settimeout(max(.001,deadline-time.monotonic()))
                event=self.sock.recv(260)
                if len(event)<3 or event[0]!=4 or event[2]!=len(event)-3:continue
                if event[1]==14 and len(event)>=7 and event[4:6]==opcode:
                    self.event('HCI_CommandComplete',opcode=opcode.hex(),frame=event.hex(),status_is_RF_proof=False)
                    if event[6]:raise StageFailure('HCI command rejected')
                    return
                if event[1]==15 and len(event)==7 and event[5:7]==opcode and event[3]:raise StageFailure('HCI CommandStatus rejected')
            raise TimeoutError('No matching HCI command completion')

    def arm_stop_watchdog(self,milliseconds):
        self.source_deadline_ns=time.monotonic_ns()+milliseconds*1_000_000
        def worker():
            if self.cancel.wait(milliseconds/1000):return
            self.deadline_fired.set()
            for name,fn in [('watchdog_TestEnd',lambda:self.test_end(DTM_END_H4,reason='watchdog')),('watchdog_HCIdown',self.hci_close)]:
                try:fn()
                except BaseException as error:
                    self.watchdog_errors.append(str(error));self.event(name,error=str(error))
        self.watchdog=threading.Thread(target=worker,name='rt3290-source-deadline',daemon=False)
        self.watchdog.start();self.event('arm_stop_watchdog',scheduled_ms=milliseconds,deadline_monotonic_ns=self.source_deadline_ns,physical_RF_bound_verified=False)

    def dtm_start(self,frame):
        self.hci_command(frame);self.event('dtm_start',H4=frame.hex(),RF_transmission_verified=False)

    def prepare_capture_worker(self,label):
        if self.capture_worker is not None:raise StageFailure('Only one prepared worker per lifecycle')
        self.capture_label=label
        control_read,control_write=os.pipe();self.capture_control_fd=control_write
        ready_read=ready_write=None
        log=None
        try:
            log=(self.output/'capture-worker.log').open('wb')
            self.event('capture_worker_spawn_requested',source_armed=False,label=label)
            ready_read,ready_write=os.pipe()
            try:
                self.capture_worker=subprocess.Popen(['python3','-c',CAPTURE_CHILD,str(CONTROL/'trigger'),str(control_read),str(ready_write)],
                    stdout=log,stderr=subprocess.STDOUT,pass_fds=(9,control_read,ready_write))
            finally:
                os.close(control_read);control_read=None
                if ready_write is not None:os.close(ready_write);ready_write=None
                log.close()
            readable,_,_=select.select([ready_read],[],[],2)
            if not readable or os.read(ready_read,1)!=b'R':raise StageFailure('Trigger worker not ready before source arming')
            if self.capture_worker.poll() is not None:raise StageFailure('Trigger worker exited after ready signal')
            self.event('capture_worker_ready',pid=self.capture_worker.pid,source_armed=False,trigger_opened=False)
        finally:
            if control_read is not None:os.close(control_read)
            if ready_read is not None:os.close(ready_read)
            if ready_write is not None:os.close(ready_write)
            if log is not None and not log.closed:log.close()

    def close_capture_gate(self):
        gate,self.capture_control_fd=self.capture_control_fd,None
        if gate is not None:
            os.close(gate)
            self.event('capture_gate_closed',release_sent=self.capture_released)

    def capture(self,label):
        if self.capture_worker is None or self.capture_label!=label or self.capture_control_fd is None:
            raise StageFailure('One ready trigger worker is required before source arming')
        if label=='ON' and (self.deadline_fired.is_set() or time.monotonic_ns()>=self.source_deadline_ns):
            raise StageFailure('Source deadline already fired before release; no capture/retry')
        deadline=self.source_deadline_ns if label=='ON' else 0
        self.event('capture_'+label,pid=self.capture_worker.pid,trigger_attempt=1,deadline_monotonic_ns=deadline)
        message=b'GO '+str(deadline).encode('ascii')+bytes([10])
        self.capture_released=True
        try:
            if os.write(self.capture_control_fd,message)!=len(message):raise StageFailure('Short one-shot release')
        finally:self.close_capture_gate()
        try:rc=self.capture_worker.wait(timeout=3)
        except subprocess.TimeoutExpired as error:raise CaptureStillRunning('Trigger worker still active') from error
        raw=Path('/sys/kernel/debug/rt3290_capture_v5/snapshot').read_bytes()
        (self.output/'snapshot.bin').write_bytes(raw)
        header,before,after=decode_v5(raw)
        (self.output/'before.bin').write_bytes(before);(self.output/'after.bin').write_bytes(after)
        kernel_entry=(header[29]|(header[30]<<32)) if header[20]==1 else 0
        within_window=label=='OFF' or bool(kernel_entry and kernel_entry<deadline)
        status=self.capture_status();self.event('capture_returned_'+label,returncode=rc,status=status,header=list(header),
            guard_diagnostics=guard_diagnostics(header),new_PCI_status_bits=header[19]&~header[18],
            kernel_entry_within_scheduled_source_window=within_window,
            after_contains_completed_ADC_capture=bool(header[10]))
        if rc or not header[10] or not header[12] or header[19]&~header[18] or not within_window:
            raise StageFailure(f'v5 rejected: errno={header[34]} completed={header[10]} stop={header[12]} newPCI=0x{header[19]&~header[18]:x} within_window={within_window}; see guard_diagnostics')
        return dict(label=label,header=list(header),after_sha256=hashlib.sha256(after).hexdigest(),CRC_decode_claimed=False)

    def test_end(self,frame,reason):
        if self.sock is None:
            self.event('test_end',reason=reason,transport_closed=True,callback_success_is_weak=True)
            return
        self.hci_command(frame);self.event('test_end',reason=reason,callback_success_is_weak=True)

    def cancel_stop_watchdog(self):
        self.cancel.set()
        if self.watchdog:
            self.watchdog.join(timeout=12)
            if self.watchdog.is_alive():raise StageFailure('Watchdog not joined')
        self.event('cancel_watchdog',worker_joined=True,worker_errors=self.watchdog_errors)

    def hci_close(self):
        with self.hci_lock:
            if self.sock is not None:self.sock.close();self.sock=None
            # A socket close alone DOES NOT call the controller's close callback.
            if self.hci is not None and Path('/sys/class/bluetooth',self.hci).exists():self.command('hciconfig',self.hci,'down',timeout=8)
            self.event('hci_close',controller_down_requested=True)

    def read_disabled_control(self):
        if any(process.poll() is None for process,argv in self.pending_kernel):
            raise StageFailure('Kernel control worker still active; final stop proof withheld')
        if self.observer is None:raise StageFailure('No existing retained descriptor for fixed reads')
        reads={}
        for address in (ASIC_REGISTER,BT_CONTROL_REGISTER):
            request=bytearray(struct.pack('<QI4x',address,0xffffffff))
            fcntl.ioctl(self.observer,READ32,request,True)
            returned,value=struct.unpack('<QI4x',request)
            if returned!=address:raise StageFailure('READ32 address mismatch')
            reads[address]=value
        self.stop_proof=validate_disabled_readback(reads)
        self.event('read_disabled_control',reads={hex(k):hex(v) for k,v in reads.items()},fresh_forced_read=True)
        return reads

    def helper_exit(self):
        if self.helper is not None and self.helper.poll() is None:
            self.helper.send_signal(signal.SIGINT)
            try:self.helper.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.helper.terminate()
                try:self.helper.wait(timeout=2)
                except subprocess.TimeoutExpired as error:raise StageFailure('Helper did not exit; no force unload') from error
        self.event('helper_exit',exited=True,force_kill=False)

    def close_borrowed_descriptor(self):
        if self.observer is not None:os.close(self.observer);self.observer=None
        self.event('close_borrowed_descriptor')

    def wait_capture_returned(self):
        self.close_capture_gate() # EOF aborts an unreleased ready worker WITHOUT opening sysfs.
        if self.capture_worker is not None:
            try:self.capture_worker.wait(timeout=3)
            except subprocess.TimeoutExpired as error:raise CaptureStillRunning('Preserve v5 and bound-suspended WiFi; worker active') from error
        pending=[(process.pid,argv) for process,argv in self.pending_kernel if process.poll() is None]
        if pending:raise StageFailure('Kernel command workers remain active: '+repr(pending))
        self.event('wait_capture_returned')

    def bluetooth_module_shutdown(self):
        if self.bt_attempted and Path('/sys/module/rtbth').exists():self.command('rmmod','rtbth')
        if self.node_created and not Path('/sys/module/rtbth').exists():Path('/dev/rtbth').unlink();self.node_created=False
        if self.core_attempted and Path('/sys/module/bluetooth').exists():self.command('rmmod','bluetooth')
        for module in ('ecdh_generic','ecc'):
            if not self.baseline_record['aux_modules'][module] and Path('/sys/module',module).exists():self.command('rmmod',module)
        self.event('bluetooth_module_shutdown')
        self.record_guard('after_BT_modules_off')

    def capture_module_unload(self):
        if Path('/sys/module/rtbth').exists():raise StageFailure('BT module must be off before v5 unload')
        if self.v5_attempted and Path('/sys/module/rt3290_capture_v5').exists():self.command('rmmod','rt3290_capture_v5')
        self.event('capture_module_unload',PHY_restore=False)

    def wifi_rebind(self):
        if Path('/sys/module/rtbth').exists() or Path('/sys/module/rt3290_capture_v5').exists():raise StageFailure('Temporary module still loaded')
        self.kernel_command(('python3','-c',REBIND_CHILD,str(WIFI),'/sys/bus/pci/drivers/rt2800pci'),timeout=15)
        self.command('nmcli','device','set','wlo1','managed','yes')
        self.event('wifi_rebind',first_stock_resume_after_BT_shutdown=True)

    def verify_baseline(self,before):
        after=self.inventory();(self.output/'after.json').write_text(json.dumps(after,indent=2)+'\n')
        keys=('pci','modules','hci_controllers','internal_wifi_state','network_devices','rtbth_node_exists','bluetooth_service_active','v5_module','aux_modules','routes','physical_network_devices')
        checks={k:before[k]==after[k] for k in keys}
        checks['rfkill_physical']=compare_rfkill(before['rfkill_devices'])==compare_rfkill(after['rfkill_devices'])
        # Address lifetimes count down; compare network addresses, not their timers.
        def addresses(p):return sorted((i['ifname'],a['family'],a['local'],a.get('prefixlen')) for i in p['addresses'] for a in i.get('addr_info',[]))
        checks['addresses']=addresses(before)==addresses(after)
        self.event('verify_baseline',checks=checks,endpoint_equality_is_continuity_proof=False)
        if not all(checks.values()):raise StageFailure('Baseline differs; retain parent lock and inspect')

    def note_parent_lock_retained(self):self.event('parent_lock_retained',reopened_or_unlocked=False)

    def save_report(self,result):
        if self.network_monitor is not None:
            try:
                if self.network_monitor.poll() is None:self.network_monitor.send_signal(signal.SIGINT)
                self.network_monitor.wait(timeout=2)
            except (OSError,subprocess.TimeoutExpired) as error:
                result['errors'].append(dict(stage='network_monitor',error=str(error)))
                result['manual_recovery_required']=True;result['success']=False
        result['output']=str(self.output)
        result['build_bundle_manifest_sha256']=sha(self.bundle/'bundle.json')
        (self.output/'result.json').write_text(json.dumps(result,indent=2)+'\n')
