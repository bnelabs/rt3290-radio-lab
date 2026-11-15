#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare/build v5 + stop-readback module + pinned bridge OFFLINE, never load."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BRIDGE_REV = 'fcc35ab08b83a0b4830c4bcebbb8b7ed7b53ba2a'
NATIVE_REV = '356a601'
HELPER_SHA = '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b'
KERNEL = '6.8.0-149-generic'
V4_SHA = 'bd74934c36cbf0116fb2d357c48d2232ab74d60ab6e1246bc8931bea4b522c22'
RUNTIME_FILES = ('joint_coordinator.py','joint_live.py','prepare_v5_build.py',
                 'prepare_joint_build.py','bt-stop-force-read.patch')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--seal-runtime',type=Path,help='Pin current coordinator source in an already-built unchanged bundle; no rebuild')
    parser.add_argument('--clone-runtime',type=Path,help='Copy an unchanged build bundle, retaining identical binaries and pinning new runtime')
    args = parser.parse_args()
    if args.seal_runtime is not None or args.clone_runtime is not None:
        if args.build:parser.error('--seal-runtime does not rebuild')
        if args.seal_runtime is not None and args.clone_runtime is not None:parser.error('Choose seal OR clone')
        bundle=(args.seal_runtime or args.clone_runtime).resolve()
        if not bundle.is_relative_to(HERE/'.cache'):parser.error('Bundle must be in this track cache')
        path=bundle/'bundle.json';report=json.loads(path.read_text())
        if report.get('built') is not True:parser.error('Successful offline build required')
        for name,expected in report['bundle_files_sha256'].items():
            target=(bundle/name).resolve()
            if not target.is_relative_to(bundle) or sha(target)!=expected:raise ValueError('Built bundle changed: '+name)
        for name,expected in report['source_sha256'].items():
            if sha(ROOT/name)!=expected:raise ValueError('Capture source changed; rebuild required: '+name)
        if args.clone_runtime is not None:
            previous=sha(path)
            copied=Path(tempfile.mkdtemp(prefix='deferred-v5-runtime-',dir=HERE/'.cache'))
            # Copy only verified build inputs. Root-created, unlisted Python
            # caches are not build evidence and may intentionally be unreadable.
            for name in report['bundle_files_sha256']:
                dest=copied/name;dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(bundle/name,dest)
            bundle=copied;path=bundle/'bundle.json'
            report['bundle']=str(bundle)
            report['runtime_parent_bundle_sha256']=previous
        report['runtime_source_sha256']={name:sha(HERE/name) for name in RUNTIME_FILES}
        path.write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report,indent=2));return
    cache = HERE / '.cache'
    cache.mkdir(exist_ok=True)
    bundle = Path(tempfile.mkdtemp(prefix='deferred-v5-', dir=cache))
    capture = bundle / 'capture'
    capture.mkdir()
    inputs = {}
    original = ROOT/'locked-capture/rt3290_capture.c'
    if sha(original) != V4_SHA:
        raise ValueError('Pinned ADC v4 source changed')
    shutil.copyfile(original, capture/'rt3290_capture.c')
    subprocess.run(['patch','--batch','--forward','-p1','-d',str(capture)],
                   input=(HERE/'deferred-v5.patch').read_bytes(),capture_output=True,check=True)
    (capture/'rt3290_capture.c').rename(capture/'rt3290_capture_v5.c')
    if sha(capture/'rt3290_capture_v5.c') != sha(HERE/'rt3290_capture_v5.c'):
        raise ValueError('Patched v4 does not match reviewed v5 source')
    for source in (original,HERE/'deferred-v5.patch',HERE/'rt3290_capture_v5.c'):
        inputs[str(source.relative_to(ROOT))] = sha(source)
    for source, dest in [(HERE/'deferred_trigger.h', capture/'deferred_trigger.h'),
                         (ROOT/'locked-capture/offsets.h', capture/'offsets.h'),
                         (ROOT/'locked-capture/btf-offsets.json', capture/'btf-offsets.json')]:
        shutil.copyfile(source, dest)
        inputs[str(source.relative_to(ROOT))] = sha(source)
    (capture/'Makefile').write_text('obj-m += rt3290_capture_v5.o\n')
    bridge = bundle/'bridge'
    bridge.mkdir()
    for name in ('build.py','launch.py','preload.c','policy.h','report.py'):
        raw = subprocess.check_output(['git','-C',str(ROOT),'show',BRIDGE_REV+':tracks/bluetooth-bridge/'+name])
        (bridge/name).write_bytes(raw)
    # The existing read-only baseline tool is source-pinned; no execution here.
    preflight = subprocess.check_output(['git','-C',str(ROOT),'show',NATIVE_REV+':tracks/bluetooth-native/preflight.py'])
    (bundle/'preflight.py').write_bytes(preflight)
    helper = HERE/'.cache/phase2/rtbth-dkms/tools/rtbt'
    if sha(helper) != HELPER_SHA:
        raise ValueError('Pinned original helper hash mismatch')
    shutil.copyfile(helper, bundle/'rtbt')
    (bundle/'rtbt').chmod(0o500)
    report = dict(schema='rt3290-deferred-v5-build-v1', bundle=str(bundle), kernel=KERNEL,
                  source_sha256=inputs, bridge_revision=BRIDGE_REV,
                  preflight_source_revision=subprocess.check_output(['git','-C',str(ROOT),'rev-parse',NATIVE_REV],text=True).strip(),
                  built=False, hardware_accessed=False, native_helper_executed=False,
                  module_installed_or_loaded=False, debugger_used=False)
    if args.build:
        built = subprocess.run(['make','-C','/lib/modules/'+KERNEL+'/build','M='+str(capture),'modules'],text=True,capture_output=True)
        (bundle/'capture-build.log').write_text(built.stdout+built.stderr)
        report['capture_build_exit_code'] = built.returncode
        if built.returncode:
            raise RuntimeError(built.stderr)
        bt = subprocess.run([sys.executable,str(HERE/'prepare_joint_build.py'),'--build'],text=True,capture_output=True,check=True)
        (bundle/'bt-build.json').write_text(bt.stdout)
        subprocess.run([sys.executable,str(bridge/'build.py')],capture_output=True,check=True)
        report['built'] = True
        report['capture_module_sha256'] = sha(capture/'rt3290_capture_v5.ko')
    report['bundle_files_sha256'] = {str(p.relative_to(bundle)):sha(p) for p in sorted(bundle.rglob('*'))
                                    if p.is_file() and not p.name.startswith('.')}
    (bundle/'bundle.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
