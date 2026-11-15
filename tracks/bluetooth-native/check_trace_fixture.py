#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the real GDB observation driver on an inert compiled C fixture."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = r'''
#include <stdint.h>
static unsigned char adapter[0x2ecc0] __attribute__((aligned(8)));
__attribute__((noinline)) static void phases(void *p) {
    __asm__ volatile(".globl fixture_first\nfixture_first:\nnop" : : "m"(p));
    __asm__ volatile(".globl fixture_second\nfixture_second:\nnop" : : "m"(p));
}
int main(void) {
    *(uint64_t *)(adapter + 0x20) = 0x32900015;
    adapter[0x2ec6d] = 1;
    phases(adapter);
    __asm__ volatile(".globl fixture_return\nfixture_return:\nnop");
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rejected-flag', action='store_true', help='Check termination before continuing an inconsistent state.')
    parser.add_argument('--import-state', action='store_true', help='Test bounded data import with a mock register read.')
    args = parser.parse_args()
    common = Path(subprocess.check_output(['git', '-C', str(HERE), 'rev-parse',
        '--path-format=absolute', '--git-common-dir'], text=True).strip())
    lock = os.open(common / 'rt3290-hardware.lock', os.O_RDWR)
    os.dup2(lock, 9)
    fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with tempfile.TemporaryDirectory(prefix='trace-fixture-', dir=HERE / '.cache') as directory:
            trial = Path(directory)
            source, program = trial / 'fixture.c', trial / 'fixture'
            source_text = SOURCE.replace('adapter[0x2ec6d] = 1;', 'adapter[0x2ec6d] = 0;') if args.rejected_flag else SOURCE
            if args.import_state:
                source_text = SOURCE.replace('0x32900015', '0x32900003').replace('adapter[0x2ec6d] = 1;', 'adapter[0x2ec6d] = 0;')
            source.write_text(source_text)
            subprocess.run(['cc', '-O0', '-fno-omit-frame-pointer', '-no-pie', '-o', str(program), str(source)], check=True)
            symbols = {}
            for line in subprocess.check_output(['nm', '-n', str(program)], text=True).splitlines():
                fields = line.split()
                if len(fields) == 3 and fields[2] in ('fixture_first', 'fixture_second', 'fixture_return'):
                    symbols[fields[2]] = int(fields[0], 16)
            assert symbols['fixture_first'] != symbols['fixture_second']
            digest = hashlib.sha256(program.read_bytes()).hexdigest()
            script = trial / 'fixture-driver.py'
            # Overrides apply only to the inert fixture inside this debugger process.
            driver = ('import sys\n'
                + 'sys.path.insert(0, ' + repr(str(HERE)) + ')\n'
                + 'import trace_helper as trace\n'
                + 'trace.CANDIDATE_SHA256 = ' + repr(digest) + '\n'
                + 'trace.SITES = ' + repr(((symbols['fixture_first'], 8, 'fixture_first'),
                                          (symbols['fixture_second'], 8, 'fixture_second'))) + '\n'
                )
            if args.import_state:
                driver += ('trace.ORIGINAL_SHA256 = ' + repr(digest) + '\n'
                    + 'trace.IMPORT_SITES = trace.SITES\n'
                    + 'trace.IMPORT_CALLER_RETURN = ' + repr(symbols['fixture_return']) + '\n'
                    + "trace.observe_import = lambda pid: dict(asic_version_register_word='0x32900015', vendor_asic_gate_allows_le=True)\n"
                    + "trace.run_gdb(mode='import')\n")
            else:
                driver += 'trace.run_gdb()\n'
            script.write_text(driver)
            environment = dict(os.environ, RTBT_TRACE_TRIAL=str(trial))
            result = subprocess.run(['gdb', '-nx', '-nh', '--batch',
                '-iex', 'set auto-load safe-path /nonexistent', '-iex', 'set auto-load python-scripts off',
                '-iex', 'set debuginfod enabled off', '-ex', 'source ' + str(script), '--args', str(program)],
                env=environment, pass_fds=(9,), text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=15)
            state = json.loads((trial / 'helper-state.json').read_text())
            if args.rejected_flag:
                assert result.returncode != 0, result.stdout
                assert 'Observed LE flag differs' in state.get('error', ''), state
                assert not state.get('state_preserved') and not state['detached'], state
                assert not (Path('/proc') / str(state['helper_pid'])).exists(), state
            else:
                assert result.returncode == 0, result.stdout
                assert state.get('state_import_verified' if args.import_state else 'state_preserved') and state['detached'] and 'error' not in state, state
                assert len(state['observations']) == 2
            report = dict(passed=True, helper_executed=False, radio_hardware_accessed=False,
                          target='inert C fixture', rejected_flag_case=args.rejected_flag,
                          mocked_state_import_case=args.import_state,
                          source_sha256=hashlib.sha256(source_text.encode()).hexdigest(),
                          debugger_output=result.stdout, observation=state)
            name = 'trace-fixture-import.json' if args.import_state else ('trace-fixture-rejection.json' if args.rejected_flag else 'trace-fixture-verification.json')
            (HERE / '.cache' / name).write_text(json.dumps(report, indent=2) + '\n')
            print('Passed: ' + ('inconsistent flag rejected and exact fixture process terminated.' if args.rejected_flag else 'two real hardware breakpoints, bounded reads, identity checks and detach on inert C fixture.'))
    finally:
        os.close(9)
        if lock != 9:
            os.close(lock)


if __name__ == '__main__':
    main()
