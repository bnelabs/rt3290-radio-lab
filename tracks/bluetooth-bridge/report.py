#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Normalize a complete bridge JSONL epoch; read-only unless --output is supplied."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from build import ORIGINAL_SHA256


def normalize(raw):
    # A concurrent reader may see the final line mid-write; never accept that epoch.
    if not raw.endswith(b'\n'):
        raise ValueError('Wait for a complete evidence record')
    rows = [json.loads(line) for line in raw.splitlines()]
    if not rows or rows[0].get('phase') != 'launcher_verified_sealed_images':
        raise ValueError('Missing verified launcher provenance')
    if rows[0].get('helper_sha256') != ORIGINAL_SHA256 or any(r.get('fixture_build') is not False for r in rows):
        raise ValueError('Expected original helper and production library evidence')
    if not re.fullmatch('[0-9a-f]{64}', rows[0].get('preload_sha256', '')):
        raise ValueError('Missing complete preload hash')
    if any(r.get('error') or r.get('phase') == 'rejected' for r in rows):
        raise ValueError('Bridge rejected this process; preserve its failure log')
    runtime = rows[1:]
    if not runtime or runtime[-1].get('phase') != 'SYNC_forwarded':
        raise ValueError('Initialization has not completed a verified SYNC epoch')
    last = runtime[-1]
    if not all((r['pid'], r['process_start_ticks']) == (last['pid'], last['process_start_ticks']) for r in runtime):
        raise ValueError('Mixed process identities')
    imports = last['imports']
    if not isinstance(imports, int) or imports < 1:
        raise ValueError('Missing completed import epoch')
    epoch = [r for r in runtime if r['imports'] == imports and r['phase'] in
             ('imported_before_capability_selection', 'verified_after_initialization_before_SYNC', 'SYNC_forwarded')]
    if [r['phase'] for r in epoch] != ['imported_before_capability_selection', 'verified_after_initialization_before_SYNC', 'SYNC_forwarded']:
        raise ValueError('Incomplete or duplicate import epoch')
    pointer = last['adapter_pointer']
    imported_index = runtime.index(epoch[0])
    before = runtime[imported_index - 1] if imported_index else {}
    if before.get('phase') != 'before_import' or before.get('asic_word') != '0x32900003' or before.get('le_flag') != 0 or before.get('adapter_pointer') != pointer:
        raise ValueError('Missing original field preimage observation')
    if not all(r['adapter_pointer'] == pointer and r['asic_word'] == '0x32900015' and r['le_flag'] == 1 for r in epoch):
        raise ValueError('Imported fields or pointer changed')
    scan = last['post_initialization_scan_state']
    if not last['state_import_verified'] or scan != dict(activity_flags=0, pending_state=0, scan_link='0x0'):
        raise ValueError('Post-initialization scan state is not idle')
    return dict(evidence_class='process-local-measured-state-import', debugger_used=False,
                adapter_field_writes=True, imported_field_bytes_per_epoch=9,
                helper_pid=last['pid'], process_start_ticks=last['process_start_ticks'],
                helper_sha256=ORIGINAL_SHA256, preload_sha256=rows[0]['preload_sha256'],
                state_import_verified=True, completed_import_epochs=imports,
                before_import=dict(adapter_pointer=pointer, asic_word='0x32900003', le_flag=0),
                observations=[dict(stage=r['phase'], adapter_pointer=pointer, asic_word=r['asic_word'], le_flag=r['le_flag']) for r in epoch[:2]],
                post_initialization_scan_state=dict(field_0x2eb90=0, field_0x2eb94=0, field_0x2ebe0=0),
                helper_code_changed=False, firmware_changed=False,
                original_log_sha256=hashlib.sha256(raw).hexdigest(),
                scope='software state import and initialization guards; RF functionality is not verified')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = json.dumps(normalize(args.input.read_bytes()), indent=2) + '\n'
    if args.output:
        with args.output.open('x') as destination:
            destination.write(result)
    else:
        print(result, end='')


if __name__ == '__main__':
    main()
