# SPDX-License-Identifier: GPL-2.0-only
"""Run a bounded, sequential RF-register exploration with stock controls.

These are nominal frequency hypotheses, not calibrated tuning or reception.
Requires passwordless/cached sudo for the existing one-shot supervisor.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parent
STAGES = {
    'near': [2437, 2390, 2402, 2426, 2480, 2500, 2437, 2550, 2437],
    'far': [2437, 2300, 2437, 2200, 2437, 1800, 2437, 1575, 2437,
            1090, 2437, 978, 2437, 868, 2437, 433, 2437, 100, 2437],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=STAGES, required=True)
    args = parser.parse_args()
    summary = {'stage': args.stage, 'started_utc': datetime.now(timezone.utc).isoformat(),
               'meaning': 'Register-setting hypotheses; no actual RF frequency or reception established.',
               'trials': []}
    target = ROOT / 'results' / f'rf-probe-batch-{args.stage}-{time.time_ns()}.json'
    for nominal in STAGES[args.stage]:
        known = set((ROOT / 'rf-probe-runs').glob('*/result.json'))
        child = subprocess.run(['sudo', '-n', 'python3', str(ROOT / 'locked-capture/supervise_capture.py'),
                                '--channel', '6', '--adc-bits', '8', '--probe-mhz', str(nominal)],
                               text=True, capture_output=True)
        paths = sorted(set((ROOT / 'rf-probe-runs').glob('*/result.json')) - known)
        record = json.loads(paths[0].read_text()) if len(paths) == 1 else {}
        item = {'nominal_probe_mhz': nominal, 'exit_code': child.returncode,
                'result_path': str(paths[0].relative_to(ROOT)) if len(paths) == 1 else None,
                'capture_completed': record.get('capture', {}).get('completed', False),
                'calibration_request_self_cleared': record.get('probe', {}).get('calibration_request_self_cleared'),
                'restore_verified': record.get('probe', {}).get('register_restore_verified', False)}
        if child.returncode:
            item['supervisor_error'] = child.stderr[-3000:]
            if not record:
                item['supervisor_output'] = child.stdout[-3000:]
        summary['trials'].append(item)
        target.write_text(json.dumps(summary, indent=2) + '\n')
        print(json.dumps(item), flush=True)
        recovery = record.get('recovery', {})
        # A bounded capture timeout is a negative experimental result, provided
        # stop, restore, rebind, and all isolation invariants passed. A failed
        # stock control or any cleanup/error condition always stops the batch.
        if (child.returncode not in (0, 1) or record.get('error') or
                (nominal == 2437 and not item['capture_completed']) or
                not record.get('capture', {}).get('stop_verified') or not item['restore_verified'] or
                not recovery.get('helper_unloaded') or not recovery.get('driver_rebound') or
                not recovery.get('management_restored') or recovery.get('capture_module_present') or
                record.get('capture', {}).get('new_pci_status_bits') != '0x0'):
            summary['stopped_after_failure'] = True
            target.write_text(json.dumps(summary, indent=2) + '\n')
            raise SystemExit('Probe batch stopped; inspect the preserved trial before continuing.')
    summary['finished_utc'] = datetime.now(timezone.utc).isoformat()
    summary['stopped_after_failure'] = False
    target.write_text(json.dumps(summary, indent=2) + '\n')
    print(f'Saved {target.name}', flush=True)


if __name__ == '__main__':
    main()
