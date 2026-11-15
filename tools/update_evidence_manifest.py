# SPDX-License-Identifier: GPL-2.0-only
"""Refresh preserved-corpus hashes after reviewing new experiments."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
previous = json.loads((ROOT / 'evidence-manifest.json').read_text())
paths = {ROOT / item['path'] for item in previous['files']}
if (ROOT / 'layout-results.png').exists():
    paths.add(ROOT / 'layout-results.png')
for name in ['capture-runs', 'locked-capture/runs', 'rf-probe-runs', 'hardware', 'sessions', 'results']:
    paths.update(p for p in (ROOT / name).rglob('*') if p.is_file())
previous['files'] = [{'path': str(p.relative_to(ROOT)), 'bytes': p.stat().st_size,
                      'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(paths)]
previous['corpus_counts'] = {
    'legacy_control': len(list((ROOT / 'capture-runs').glob('*/capture-probe.json'))),
    'isolated': len(list((ROOT / 'locked-capture/runs').glob('*/result.json'))),
    'observatory_sessions': len(list((ROOT / 'sessions').glob('*.json'))),
    'rf_probe_trials': len(list((ROOT / 'rf-probe-runs').glob('*/result.json'))),
}
(ROOT / 'evidence-manifest.json').write_text(json.dumps(previous, indent=2) + '\n')
print(previous['corpus_counts'], len(previous['files']), 'evidence files')
