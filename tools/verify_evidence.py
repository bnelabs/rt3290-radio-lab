# SPDX-License-Identifier: GPL-2.0-only
"""Verify preserved research evidence without network or hardware access."""
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from snapshot_format import decode_snapshot, validate_probe_header


def require(condition, message):
    if not condition:
        raise SystemExit(message)


manifest = json.loads((ROOT / 'evidence-manifest.json').read_text())
for entry in manifest['files']:
    raw = (ROOT / entry['path']).read_bytes()
    require(len(raw) == entry['bytes'], f"Length mismatch: {entry['path']}")
    require(hashlib.sha256(raw).hexdigest() == entry['sha256'], f"Hash mismatch: {entry['path']}")

legacy = 0
for directory in sorted((ROOT / 'capture-runs').iterdir()):
    status = json.loads((directory / 'capture-probe.json').read_text())
    before = (directory / 'capture-buffer-before.bin').read_bytes()
    after = (directory / 'capture-buffer-after.bin').read_bytes()
    record = status['captures'][0]
    require(len(before) == len(after) == 32768, f'Invalid buffer size: {directory.name}')
    require(hashlib.sha256(before).hexdigest() == status['before_sha256'], 'Before-buffer hash mismatch')
    require(hashlib.sha256(after).hexdigest() == record['after_sha256'], 'After-buffer hash mismatch')
    require(sum(a != b for a, b in zip(before, after)) == record['changed_bytes'], 'Legacy byte delta mismatch')
    legacy += 1

isolated = 0
for directory in sorted((ROOT / 'locked-capture' / 'runs').iterdir()):
    status = json.loads((directory / 'result.json').read_text())
    raw = (directory / 'snapshot.bin').read_bytes()
    prefix = struct.unpack_from('<3I', raw)
    require(prefix[0] == 0x52333239 and prefix[2] == 32768, 'Invalid snapshot header')
    require(prefix[1] in (1, 2, 3, 4), 'Unknown snapshot format')
    header_size = {1: 64, 2: 96, 3: 128, 4: 192}[prefix[1]]
    require(len(raw) == header_size + 65536, 'Invalid snapshot size')
    words = struct.unpack_from('<' + str(header_size // 4) + 'I', raw)
    before, after = raw[header_size:header_size + 32768], raw[header_size + 32768:]
    require(before == (directory / 'before.bin').read_bytes(), 'Embedded before-buffer mismatch')
    require(after == (directory / 'after.bin').read_bytes(), 'Embedded after-buffer mismatch')
    capture = status['capture']
    require(hashlib.sha256(after).hexdigest() == capture['after_sha256'], 'Isolated capture hash mismatch')
    require(sum(a != b for a, b in zip(before, after)) == capture['changed_bytes'], 'Isolated byte delta mismatch')
    require(words[10] == words[12] == words[13] == 1, 'Incomplete capture/stop/rebind metadata')
    require(not words[15] & 4, 'PCI bus mastering was enabled during capture')
    require(capture['completed'] and capture['stop_verified'], 'Capture did not complete cleanly')
    if prefix[1] >= 2:
        require(words[16] == words[17], 'Tuning changed across shutdown/wake')
        require(not words[19] & ~words[18], 'New PCI status bits recorded')
    if prefix[1] >= 3:
        require(words[29] in (0, 8), 'Unexpected precision experiment mode')
        require(not (words[25] ^ words[26]) & 0x3f, 'Precision write changed unrelated BBP3 bits')
        if words[29] == 8:
            require(not words[26] & 0xc0, 'Forced precision did not read back')
    recovery = status['recovery']
    require(recovery['helper_unloaded'] and recovery['driver_rebound'] and recovery['management_restored'], 'Recovery failed')
    require(not recovery['capture_module_present'], 'Helper left loaded')
    isolated += 1
expected = manifest.get('corpus_counts', {'legacy_control': 4, 'isolated': 4})
require((legacy, isolated) == (expected['legacy_control'], expected['isolated']), 'Recorded corpus run count changed; review the manifest')
sessions = 0
for path in sorted((ROOT / 'sessions').glob('*.json')):
    session = json.loads(path.read_text())
    require(session['schema'] == 'rt3290-observatory-v1', 'Unknown observatory format')
    require(session['management_restored'], 'Observatory cleanup not verified')
    for item in session['observations']:
        if item['valid']:
            require(item['active_ms'] > 0 and 0 <= item['busy_ms'] <= item['active_ms'], 'Invalid CCA delta')
        if 'valid_fcs_records' in item['packet_counts']:
            counts = item['packet_counts']
            require(counts.get('received_records', 0) == counts.get('valid_fcs_records', 0) + counts.get('bad_fcs', 0) + counts.get('unparsed_records', 0), 'Frame count accounting mismatch')
    sessions += 1
if 'observatory_sessions' in expected:
    require(sessions == expected['observatory_sessions'], 'Observatory session count changed')
probes = 0
completed_probes = 0
for path in sorted((ROOT / 'rf-probe-runs').glob('*/result.json')):
    record = json.loads(path.read_text())
    recovery = record['recovery']
    require(recovery.get('helper_unloaded') and recovery.get('driver_rebound') and
            recovery.get('management_restored') and not recovery.get('capture_module_present'),
            'RF probe recovery failed')
    require(record['actual_receive_frequency_hz'] is None and
            record['out_of_band_reception_demonstrated'] is False,
            'Uncalibrated tuning probe falsely labeled as RF reception')
    if 'capture' in record:
        words, before, after = decode_snapshot(path.with_name('snapshot.bin').read_bytes())
        validate_probe_header(words)
        require(words[32] == record['nominal_probe_mhz'], 'Probe frequency label mismatch')
        require(before == path.with_name('before.bin').read_bytes() and
                after == path.with_name('after.bin').read_bytes(), 'Probe buffer mismatch')
        require(words[12] == words[13] == 1, 'Probe stop/rebind metadata missing')
        require(not words[19] & ~words[18], 'New PCI status bits in probe')
        require(hashlib.sha256(after).hexdigest() == record['capture']['after_sha256'], 'Probe hash mismatch')
        require(sum(a != b for a, b in zip(before, after)) == record['capture']['changed_bytes'], 'Probe byte delta mismatch')
        require(bool(words[10]) == record['capture']['completed'], 'Probe completion mismatch')
        completed_probes += bool(words[10])
    else:
        require(bool(record.get('error')), 'Probe has neither snapshot nor error evidence')
        diagnostic_path = path.with_name('last-status.bin')
        if diagnostic_path.exists():
            status_raw = diagnostic_path.read_bytes()
            require(len(status_raw) == 196, 'Invalid failed-probe status size')
            status = struct.unpack('<49I', status_raw)
            words = status[1:]
            validate_probe_header(words)
            diagnostic = record['failed_probe_diagnostics']
            require(status[0] == diagnostic['kernel_error_code'] and status[0] > 0,
                    'Failed probe error-code mismatch')
            require(words[32] == record['nominal_probe_mhz'], 'Failed probe target mismatch')
            require(bool(words[10]) == diagnostic['capture_completed'] and
                    bool(words[12]) == diagnostic['stop_verified'], 'Failed probe state mismatch')
            require(words[33] == int(diagnostic['selected_rf8_rf9_rf11'], 16), 'Failed probe readback mismatch')
            require(words[41] == int(diagnostic['restored_rf8_rf9_rf11'], 16), 'Failed probe restoration mismatch')
            require(bool(words[42]) == diagnostic['register_restore_verified'], 'Failed probe restore flag mismatch')
            require(not words[19] & ~words[18], 'New PCI error bits in failed probe')
    probes += 1
if 'rf_probe_trials' in expected:
    require(probes == expected['rf_probe_trials'], 'RF probe trial count changed')
print(f"Verified {len(manifest['files'])} evidence files, {legacy} legacy/control runs, and {isolated} isolated captures.")
if sessions:
    print(f'Verified {sessions} passive observatory sessions.')
if probes:
    print(f'Verified {probes} RF tuning probes ({completed_probes} completed snapshots); no new-band reception inferred.')
