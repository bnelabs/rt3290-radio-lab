#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Offline reproduction, provenance and focused checks; never queries hardware."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import feedback
import fixtures
import measure

TRACK = Path(__file__).resolve().parent
ROOT = TRACK.parents[1]
TRACK_BASE = "af1870cddc0ea3c090f2a6d25e50953137b3542e"


def run(*args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError('Check failed: ' + ' '.join(args) + '\n' + result.stdout + result.stderr)
    return result.stdout + result.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='write results/verification.json inside this track')
    args = parser.parse_args()
    checks = {}
    checks['unit_tests'] = run(sys.executable, '-m', 'unittest', 'discover', '-s', 'tracks/sensing/tests', '-v')
    checks['coordinator_shell_syntax_only'] = run('bash', '-n', 'tracks/sensing/coordinator_capture.sh')
    fixture = TRACK / 'tests/synthetic-feedback.pcapng'
    expected_fixture = fixtures.pcapng([fixtures.packet(), fixtures.packet(corrupt=True), fixtures.packet(fcs=False),
                                       fixtures.packet(bad_flag=True), fixtures.packet(fragment=1),
                                       fixtures.packet(body=b'\x15\x00\x08\x80\x00\x20')])
    if fixture.read_bytes() != expected_fixture:
        raise ValueError('Synthetic fixture differs from generator')
    for source, result, kind in [
        ('tests/synthetic-feedback.pcapng', 'feedback-synthetic.json', 'synthetic_fixture'),
        ('.cache/11ac_SU_3x1_40.pcapng', 'feedback-recorded.json', 'third_party_recording'),
    ]:
        path = TRACK / source
        if path.exists():
            if feedback.analyze(path, kind) != json.loads((TRACK / 'results' / result).read_text()):
                raise ValueError('Feedback result changed: ' + result)
            checks[result] = 'exact reproduction including input/tool SHA-256'
        else:
            checks[result] = 'external corpus unavailable; result not independently replayed in this invocation'
    for label in ('rt3290', 'usb'):
        rows = [json.loads(x) for x in (TRACK / f'results/{label}-readonly.jsonl').read_text().splitlines()]
        if not all(row['tool_sha256'] == measure.TOOL_SHA256 for row in rows):
            raise ValueError('Snapshot collector provenance changed')
        if measure.difference(*rows) != json.loads((TRACK / f'results/{label}-difference.json').read_text()):
            raise ValueError('Measurement difference changed')
        checks[label + '_difference'] = 'exact offline reproduction'
    historical = json.loads(run(sys.executable, 'tracks/sensing/replay_recorded.py'))
    if historical != json.loads((TRACK / 'results/historical-observatory.json').read_text()):
        raise ValueError('Historical summary changed')
    checks['historical_replay'] = 'exact reproduction including input/tool SHA-256'
    pins = json.loads((TRACK / 'sources.json').read_text())['files']
    checked = 0
    for row in pins:
        source = TRACK / '.cache' / row['cache_name']
        if source.exists():
            data = source.read_bytes()
            if len(data) != row['bytes'] or hashlib.sha256(data).hexdigest() != row['sha256']:
                raise ValueError('Pinned source changed: ' + row['id'])
            checked += 1
    checks['cached_primary_sources'] = {'verified': checked, 'pinned': len(pins)}
    checks['preserved_evidence'] = run(sys.executable, 'tools/verify_evidence.py')
    checks['diff_check'] = run('git', 'diff', '--check')
    tracked_changes = run('git', 'diff', '--name-only', TRACK_BASE).splitlines()
    if any(not path.startswith('tracks/sensing/') for path in tracked_changes):
        raise ValueError('Changed a path outside the sensing track')
    checks['track_scope'] = 'tracked changes confined to tracks/sensing/'
    manifest = ROOT / 'evidence-manifest.json'
    checks['shared_manifest_sha256'] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    baseline_manifest = subprocess.check_output(['git', 'show', TRACK_BASE + ':evidence-manifest.json'], cwd=ROOT)
    if manifest.read_bytes() != baseline_manifest:
        raise ValueError('Shared evidence manifest differs from track base')
    tools = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(TRACK.glob('*.py'))}
    tools['coordinator_capture.sh'] = hashlib.sha256((TRACK / 'coordinator_capture.sh').read_bytes()).hexdigest()
    result = dict(base_revision=TRACK_BASE, schema='sensing-verification-v1', evidence_kind='offline_verification', checks=checks,
                  tool_sha256=tools, live_capture_performed=False, live_coordinator_script_executed=False,
                  final_hardware_state_evidence='results/final-state.json',
                  note='Final state is separately recorded read-only inventory. This verifier never accesses hardware or the network.')
    output = json.dumps(result, indent=2, sort_keys=True) + '\n'
    if args.write:
        (TRACK / 'results/verification.json').write_text(output)
    print(output, end='')


if __name__ == '__main__':
    main()
