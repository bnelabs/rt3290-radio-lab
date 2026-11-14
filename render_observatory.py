# SPDX-License-Identifier: GPL-2.0-only
"""Plot real CCA and packet-health measurements; does not access hardware."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from radio_observatory import channel_summary

parser = argparse.ArgumentParser()
parser.add_argument('--survey', type=Path, required=True)
parser.add_argument('--watch', type=Path, required=True)
parser.add_argument('--output', type=Path, default=Path('observatory-results.png'))
args = parser.parse_args()
survey, watch = [json.loads(path.read_text()) for path in (args.survey, args.watch)]
rows = channel_summary(survey['observations'])
observations = watch['observations']
origin = datetime.fromisoformat(observations[0]['utc'])
elapsed = [(datetime.fromisoformat(x['utc']) - origin).total_seconds() for x in observations]
fig, axes = plt.subplots(2, 2, figsize=(12, 7.5), layout='constrained')
axes[0, 0].bar([x['channel'] for x in rows], [x['median_busy_percent'] for x in rows], color='#286d98')
axes[0, 0].set(title='Measured channel occupancy', xlabel='2.4 GHz Wi-Fi channel', ylabel='Median CCA busy (%)', xticks=list(range(1, 14)))
axes[0, 1].plot(elapsed, [x['busy_percent'] if x['valid'] else np.nan for x in observations], color='#286d98', marker='.')
axes[0, 1].axhline(watch['threshold_percent'], color='#c5662d', linestyle='--', label='Configured activity threshold')
axes[0, 1].set(title='Short-window activity trace', xlabel='Seconds after first window', ylabel='CCA busy (%)')
axes[0, 1].legend(frameon=False)
width = max(.03, watch['dwell_seconds'] * .7)
good = [x['packet_counts'].get('valid_fcs_records', 0) for x in observations]
bad = [x['packet_counts'].get('bad_fcs', 0) for x in observations]
axes[1, 0].bar(elapsed, good, width=width, label='CRC-valid records', color='#39835d')
axes[1, 0].bar(elapsed, bad, bottom=good, width=width, label='Failed-CRC records', color='#b96a3d')
axes[1, 0].set(title='Observed receive health — not link-loss rate', xlabel='Seconds after first window', ylabel='Records in observation window')
axes[1, 0].legend(frameon=False)
axes[1, 1].plot(elapsed, [x['packet_rssi_median_dbm'] if x['packet_rssi_median_dbm'] is not None else np.nan for x in observations], color='#745c9c', marker='.')
axes[1, 1].set(title='Driver-reported packet signal level', xlabel='Seconds after first window', ylabel='Median packet RSSI (dBm)')
for ax in axes.flat:
    ax.grid(axis='y', alpha=.2)
fig.suptitle('RT3290 passive radio observatory\nMeasured occupancy and aggregate packet health; no identities, payloads, or source attribution', fontsize=13)
fig.savefig(args.output, dpi=160)
print(args.output)
