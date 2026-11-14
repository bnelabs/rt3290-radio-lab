# SPDX-License-Identifier: GPL-2.0-only
"""Summarize experimental captures without assuming I/Q format or rate."""
from collections import Counter
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parent


def correlation(x, y):
    mx, my = statistics.mean(x), statistics.mean(y)
    vx = sum((v - mx) ** 2 for v in x)
    vy = sum((v - my) ** 2 for v in y)
    if not vx or not vy:
        return None
    return sum((v - mx) * (w - my) for v, w in zip(x, y)) / math.sqrt(vx * vy)


summaries = []
for directory in sorted((ROOT / 'capture-runs').iterdir()):
    meta = json.loads((directory / 'capture-probe.json').read_text())
    if not meta.get('captures'):
        continue
    capture = meta['captures'][0]
    raw = (directory / 'capture-buffer-after.bin').read_bytes()
    before = (directory / 'capture-buffer-before.bin').read_bytes()
    assert len(raw) == len(before) == 32768
    assert sum(a != b for a, b in zip(raw, before)) == capture['changed_bytes']
    lanes = [[value - 256 if value > 127 else value for value in raw[i::4]]
             for i in range(4)]
    summaries.append({
        'run': directory.name,
        'channel': meta['channel'],
        'receiver_enabled': meta['receiver_enabled'],
        'source_hypothesis': capture['source_hypothesis'],
        'capture_completed': capture['start_bit_cleared'],
        'changed_bytes': capture['changed_bytes'],
        'stable_before_trigger': meta['before_stable_without_trigger'],
        'stable_after_stop': meta['after_stable_without_trigger'],
        'unique_bytes': len(set(raw)),
        'fraction_low_three_bits_zero': sum((v & 7) == 0 for v in raw) / len(raw),
        'signed_byte_lane_stddev': [statistics.pstdev(lane) for lane in lanes],
        'lane_0_2_correlation': correlation(lanes[0], lanes[2]),
        'lane_0_1_correlation': correlation(lanes[0], lanes[1]),
        'most_common_bytes': Counter(raw).most_common(8),
        'monitor_removed': meta['monitor_removed'],
        'management_restored': meta['management_restored'],
    })
(ROOT / 'capture-analysis.json').write_text(json.dumps(summaries, indent=2) + '\n')
for s in summaries:
    print(f"channel={s['channel']} rx={s['receiver_enabled']} source={s['source_hypothesis']} "
          f"completed={s['capture_completed']} changed={s['changed_bytes']} "
          f"lane0_std={s['signed_byte_lane_stddev'][0]:.3f}")
