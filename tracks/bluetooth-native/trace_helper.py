# SPDX-License-Identifier: GPL-2.0-only
"""GDB-only bounded observations at two reviewed hardware breakpoints.

Loaded with GDB source, never as an inferior script. The archived preservation
mode reads fields only; explicit import mode writes the measured ASIC word and
its vendor-derived flag. No inferior function calls. Both requested observation
breakpoints use hardware. The coordinator owns setup and recovery.
"""
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from helper_candidate import CANDIDATE_SHA256, ORIGINAL_SHA256

SITES = ((0x4ad316, 8, 'after_asic_initialization'),
         (0x4a3916, 0x18, 'before_capability_configuration'))
IMPORT_SITES = ((0x4a3916, 0x18, 'before_capability_configuration'),
                (0x4afd42, 0x38, 'after_event3_initialization'))
IMPORT_CALLER_RETURN = 0x4afd42


def publish_json(path, value):
    # Publish only a closed, complete file; fail instead of replacing an earlier record.
    temporary = path.with_name(path.name + '.pending')
    try:
        with temporary.open('x') as output:
            output.write(json.dumps(value, indent=2) + '\n')
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def process_start(pid):
    # The command name can contain spaces or parentheses.
    return int((Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()[19])


def snapshot(read, rbp, slot, maps, expected_word=0x32900015, expected_flag=None):
    pointer = struct.unpack('<Q', bytes(read(rbp - slot, 8)))[0]
    if pointer == 0 or pointer & 7:
        raise ValueError('Invalid or unaligned adapter pointer')
    spans = []
    for line in maps.splitlines():
        fields = line.split()
        lo, hi = (int(n, 16) for n in fields[0].split('-'))
        if fields[1].startswith('rw'):
            spans.append((lo, hi))
    for address, size in ((pointer + 0x20, 8), (pointer + 0x2ec6d, 1)):
        if not any(lo <= address and address + size <= hi for lo, hi in spans):
            raise ValueError('Adapter field is outside a writable process mapping')
    word = struct.unpack('<Q', bytes(read(pointer + 0x20, 8)))[0]
    flag = bytes(read(pointer + 0x2ec6d, 1))[0]
    if word != expected_word or flag not in (0, 1):
        raise ValueError(f'Unreviewed ASIC-derived state: {word:#x}, flag {flag}')
    wanted = int((word & 0xffff) >= 0x11) if expected_flag is None else expected_flag
    if flag != wanted:
        raise ValueError('Observed LE flag differs from the reviewed ASIC decision')
    return dict(adapter_pointer=hex(pointer), asic_word=f'0x{word:08x}', le_flag=flag)


def validate_pair(first, second):
    if first != second:
        raise ValueError('ASIC-derived fields or adapter pointer changed between observations')


def observe_import(pid):
    from observe_asic import observe
    return observe(pid, 9)  # Original helper only; includes module/device/lock/hash guards.


def import_fields(write, state, asic):
    if asic.get('error') or asic.get('asic_version_register_word') != '0x32900015':
        raise ValueError('Import requires the reviewed measured ASIC revision')
    if not asic.get('vendor_asic_gate_allows_le'):
        raise ValueError('Import cannot bypass the vendor revision decision')
    if state['asic_word'] != '0x32900003' or state['le_flag'] != 0:
        raise ValueError('Original helper initial state differs from reviewed values')
    pointer = int(state['adapter_pointer'], 16)
    write(pointer + 0x20, struct.pack('<Q', int(asic['asic_version_register_word'], 16)))
    write(pointer + 0x2ec6d, bytes([int(asic['vendor_asic_gate_allows_le'])]))


def run_gdb(mode='preserve'):
    import fcntl
    import gdb
    import subprocess
    trial = Path(os.environ['RTBT_TRACE_TRIAL']).resolve()
    if mode not in ('preserve', 'import'):
        raise ValueError('Unknown reviewed observation mode')
    importing = mode == 'import'
    expected_sha = ORIGINAL_SHA256 if importing else CANDIDATE_SHA256
    sites = IMPORT_SITES if importing else SITES
    report = dict(evidence_class='bounded-live-helper-state-observation',
                  adapter_field_writes=importing, inferior_function_calls=False,
                  requested_breakpoint_type='hardware', observations=[], detached=False)
    report['mode'] = 'measured-state-import' if importing else 'state-preserving-candidate'
    breakpoints = []
    inferior = None
    try:
        common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(HERE.parent.parent),
            '-C', str(HERE), 'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
        expected, inherited = (common / 'rt3290-hardware.lock').stat(), os.fstat(9)
        if (expected.st_dev, expected.st_ino) != (inherited.st_dev, inherited.st_ino):
            raise ValueError('Missing inherited common hardware lock')
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        filename = Path(gdb.current_progspace().filename)
        if hashlib.sha256(filename.read_bytes()).hexdigest() != expected_sha:
            raise ValueError('Debugger target is not the explicitly selected reviewed image')
        for command in ('set pagination off', 'set confirm off', 'set startup-with-shell off',
                        'set disable-randomization off', 'set print thread-events off'):
            gdb.execute(command)
        gdb.execute('starti')
        inferior = gdb.selected_inferior()
        pid, start = inferior.pid, process_start(inferior.pid)
        if hashlib.sha256((Path('/proc') / str(pid) / 'exe').read_bytes()).hexdigest() != expected_sha:
            raise ValueError('Running helper identity differs')
        identity = dict(helper_pid=pid, process_start_ticks=start, helper_sha256=expected_sha)
        report.update(identity)
        publish_json(trial / 'helper-identity.json', identity)
        for address, _, _ in sites:
            breakpoints.append(gdb.Breakpoint(f'*{address:#x}', type=gdb.BP_HARDWARE_BREAKPOINT, internal=True))
        observed = []
        first_stop_time = None
        for index, (address, slot, label) in enumerate(sites):
            gdb.execute('continue')
            if int(gdb.parse_and_eval('$pc')) != address or process_start(pid) != start:
                raise ValueError('Unexpected debugger stop or helper identity change')
            rbp = int(gdb.parse_and_eval('$rbp'))
            if first_stop_time is None:
                first_stop_time = time.monotonic()
            maps = (Path('/proc') / str(pid) / 'maps').read_text()
            if importing and index == 0:
                caller = struct.unpack('<Q', bytes(inferior.read_memory(rbp + 8, 8)))[0]
                if caller != IMPORT_CALLER_RETURN:
                    raise ValueError('State import is restricted to the reviewed event3 caller')
                report['initialization_caller_return'] = hex(caller)
                before = snapshot(inferior.read_memory, rbp, slot, maps, 0x32900003, 0)
                asic = observe_import(pid)
                publish_json(trial / 'asic-import-register.json', asic)
                report['before_import'] = before
                report['import_register_value'] = asic.get('asic_version_register_word')
                report['requested_field_writes'] = [dict(offset='0x20', bytes=8), dict(offset='0x2ec6d', bytes=1)]
                import_fields(inferior.write_memory, before, asic)
            state = snapshot(inferior.read_memory, rbp, slot, maps)
            observed.append(state)
            report['observations'].append(dict(stage=label, pc=hex(address), **state))
            breakpoints[index].delete()
            if index:
                validate_pair(observed[0], observed[1])
                if importing:
                    pointer = int(state['adapter_pointer'], 16)
                    running, pending = struct.unpack('<II', bytes(inferior.read_memory(pointer + 0x2eb90, 8)))
                    link = struct.unpack('<Q', bytes(inferior.read_memory(pointer + 0x2ebe0, 8)))[0]
                    report['post_initialization_scan_state'] = dict(field_0x2eb90=running, field_0x2eb94=pending, field_0x2ebe0=link)
                    if running != 0 or pending != 0 or link != 0:
                        raise ValueError('Fresh initialization did not leave reviewed idle scan state')
        gdb.execute('detach')
        report['first_stop_to_detach_seconds'] = time.monotonic() - first_stop_time
        report['detached'] = True
        report['state_import_verified' if importing else 'state_preserved'] = True
    except BaseException as error:
        report['error'] = str(error)
        # Terminate this exact trial inferior before resuming unknown initialization.
        if inferior is not None and inferior.pid:
            try:
                gdb.execute('signal SIGTERM')
            except BaseException as shutdown_error:
                report['shutdown_error'] = str(shutdown_error)
    finally:
        for breakpoint in breakpoints:
            if breakpoint.is_valid():
                breakpoint.delete()
        publish_json(trial / 'helper-state.json', report)
    if 'error' in report:
        gdb.execute('quit 1')


if __name__ == '__main__':
    run_gdb()
