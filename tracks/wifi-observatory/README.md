# Practical Wi-Fi measurements

Uses covered: Channel planning, activity, receive health, rates, follow-up capture and before/after comparison.

## First pass

Review the existing radio_observatory.py and practical evidence, then add a concrete useful offline improvement or measurement-quality tool within this track. Validate interval/counter arithmetic, FCS accounting, sequential-channel comparisons, timing and follow-up-capture delay with meaningful fixtures. Deliver a reproducible analysis or labeled-session workflow and explicit interpretation limits. Prepare any short passive live measurement for coordinator scheduling; this first pass may not change interfaces or tune the radio.

## Delivery

Follow [the shared rules](../../research/STREAM_RULES.md). Work in a dedicated
managed worktree on `research/stream-wifi-observatory`. Keep artifacts in this folder.
Commit and push, then open a draft PR targeting `research/capability-streams`.
Report primary sources, reproducible commands, concrete findings, verified
behavior, synthetic-only results, and the next live validation gate.

Hardware mutations are coordinated by the main task. This pass permits only
read-only inventory and offline work, including builds without installation.

## First-pass result — 2026-11-15

This track adds an offline session-quality auditor, [session_quality.py](session_quality.py),
without changing the shared acquisition code. It rechecks 82 saved windows in
five sessions. All saved counter intervals and post-fix packet partitions pass.
No new live acquisition, interface change, driver load, tuning, transmission,
or system installation was performed by this track.

The new result is a more qualified comparison: channel 1 rises by about **1.14
percentage points in median occupancy**, while its pooled counter ratio falls
by about **0.44 points**. Both describe the same sparse, unequal sessions. A
single before/after number is sensitive to the aggregation choice; it does not
establish an intervention effect.

### Reproduce without root, network or extra dependencies

Run from the repository root with Python 3.10 or newer; this pass used Python
3.14.7 and the standard library only:

```bash
python3 tracks/wifi-observatory/session_quality.py sessions/*.json
python3 tracks/wifi-observatory/session_quality.py \
  sessions/survey-initial.json sessions/band-survey.json --compare
python3 -m unittest discover -s tracks/wifi-observatory/tests -v
python3 -m unittest discover -s tests -p test_observatory.py -v
python3 tools/verify_evidence.py
bash tracks/wifi-observatory/coordinator-passive.sh --plan
```

The checked-in analyses are [corpus-quality.json](results/corpus-quality.json)
and [survey-comparison.json](results/survey-comparison.json). To create another
artifact, append `--output tracks/wifi-observatory/my-quality.json`; the CLI
refuses to overwrite any existing output, including an input session. Exit 0
means no accounting errors, 1 means the saved data contains accounting errors,
and 2 means invalid arguments/input structure or an output conflict. Warnings
remain in the JSON and do not change exit 0.

Each result records input bytes/SHA-256, auditor and acquisition-source hashes,
and all numeric tolerance parameters. Output is deterministic, with no wall
clock generation timestamp or machine-specific paths for repository files.
Tests reproduce both checked-in reports byte for byte. Six output decimals
support reproducibility; they do not imply physical measurement accuracy.

### Source-backed measurement semantics

Primary sources and downloaded-content hashes are in [sources.json](sources.json).
The Linux sources use the release tag `v6.8` plus SHA-256. These are review
sources, not a claim to have reconstructed Ubuntu's exact patched driver.
Third-party source copies remain ignored under `.sources/`. Optional retrieval
is `python3 tracks/wifi-observatory/check_sources.py --fetch`; subsequent
`check_sources.py` runs verify local copies offline. Changed unversioned
Radiotap pages fail their recorded hash check instead of silently substituting
new evidence. Normal analysis and tests do not require these downloads.

- [Linux cfg80211 survey_info](https://github.com/torvalds/linux/blob/v6.8/include/net/cfg80211.h#L1163-L1194)
  defines on-channel time and sensed-busy time. These support a busy/active
  fraction, rather than dBm, throughput, or the identity of an interferer.
- [rt2800_update_survey and rt2800_get_survey](https://github.com/torvalds/linux/blob/v6.8/drivers/net/wireless/ralink/rt2x00/rt2800lib.c#L12280-L12315)
  accumulate channel counters and return integer milliseconds, with active time
  derived from idle plus busy. `rt2800_config` saves the old channel's survey
  before switching. Use differences of same-channel counters, not the absolute
  values or differences between different channels. Integer-ms conversion and
  userspace read timing limit short-window precision.
- [Radiotap Flags](https://radiotap.org/fields/Flags.html) distinguishes FCS
  inclusion (`0x10`), padding (`0x20`) and failed FCS (`0x40`). Inspection of
  the local `packet_metadata` function shows it consumes the failure flag but
  does not recompute a checksum. Therefore this auditor calls the existing
  `valid_fcs_records` count **accepted without a bad-FCS flag**. Independent
  FCS verification stays `null`; raw packets were not retained.
- [Radiotap Rate](https://radiotap.org/fields/Rate.html) uses units of 500 Kbps.
  The local collector reports only this legacy field. Missing rate information
  cannot be counted as zero-rate traffic or used to infer HT rates.

### Recorded-corpus findings

| Session | Windows | Delivered records | Bad-FCS flagged | Accepted without bad-FCS flag |
| --- | ---: | ---: | ---: | ---: |
| survey-initial | 6 | 73 | 57 | unknown |
| band-survey | 39 | 149 | 114 | unknown |
| activity-watch | 24 | 180 | 56 | 124 |
| immediate-trigger | 1 | 5 | 1 | 4 |
| packet-health-and-rates | 12 | 85 | 66 | 19 |

The two historical surveys explicitly say their type/retry counts include
failed-FCS headers. Their accepted types, retries, rates and unparsed partition
are not reconstructed from the available aggregates. For post-fix sessions,
`received = accepted + bad + unparsed`, accepted types sum to accepted records,
and retry/rate counts cannot exceed accepted records. Sparse missing count keys
mean zero under that documented collector policy. Missing measurement fields,
such as the older sessions' rate histograms and beacon airtime, remain `null`.

In the rate session, the accepted histogram is 14 records at 1 Mb/s and five at
12 Mb/s. Its seven accepted beacons contribute **20.984 ms** of saved octet/rate
airtime. This reproduces an aggregate; individual octet lengths, padding flags,
checksums, PHY preambles and missed records cannot be independently rechecked.
The bad-FCS share is 66/85 of parsed delivered records, about **77.65%**. This
is a property of received records at this location/time, not a packet-loss rate.
RSSI in the original sessions pools parsed good and bad-FCS records, so it is
not an accepted-frame-only RSSI statistic.

The 13-channel sweep's candidate-channel occupancies are:

| Channel | Median busy % | Pooled busy % | Valid windows | Total active ms |
| --- | ---: | ---: | ---: | ---: |
| 1 | 10.297 | 8.719 | 3 | 1514 |
| 6 | 15.675 | 15.013 | 3 | 1512 |
| 11 | 12.127 | 12.103 | 3 | 1512 |

The median summarizes a typical sampled window. The pooled value is
`100 × sum(busy_ms) / sum(active_ms)` over valid windows, which weights counter
exposure. Neither includes unsampled channel time. Channel 1's first window
is 3.960%, followed by 11.905% and 10.297%; three observations are insufficient
for a stable future channel recommendation. The ordering 1, 11, 6 holds within
each recorded sweep for these candidates, but they were sampled sequentially.

The full sweep's first-to-last end-timestamp skew is **7.144–7.157 seconds per
round**. Its 19.6765 seconds of recorded window durations span approximately
23.14284 seconds, leaving about **3.46634 seconds outside the windows**. These
are UTC/elapsed proxies for the recorded portion of the session, not exact
tuning dead time or the full process duration. Per-channel observations are
more sparse still. The tool exposes the per-round order and ranking, each
channel's temporal span, and missing/extra windows rather than assuming a
simultaneous band measurement.

For the before/after pair, channel sets, round counts (2 versus 3) and dwell
(1.0 versus 0.5 seconds) all differ. Recomputed changes on their common channels:

| Channel | Median change, percentage points | Pooled change, percentage points |
| --- | ---: | ---: |
| 1 | +1.14 | -0.44 |
| 6 | +2.14 | +1.47 |
| 11 | -2.07 | -2.09 |

The auditor recomputes from integer counters; the older root comparison uses
already rounded stored percentages, causing sub-0.001-point rounding differences.
No confidence interval, causal conclusion, source identification or throughput
prediction is justified by these short records.

The immediate-trigger session records **82 ms** from alert reporting to
follow-up invocation, then **690 ms** through supervisor return: approximately
**772 ms** after the alert to completion/recovery. The physical snapshot start
and burst onset have no corresponding timestamps and stay `null`. A 0.25-second
occupancy window also integrates activity before its alert. The original burst
may already have ended. The older activity-watch session lacks alert-to-launch
timing entirely, so its total delay remains unknown. Coarse second-resolution
supervisor timestamps are not used to invent missing precision.

### What is checked, and what stays unknown

The auditor excludes invalid interval ratios (nonpositive active time, negative
counters, or busy greater than active), checks saved validity and rounded
percentages, and never guesses a counter-wrap modulus. V1 sessions retain only
deltas: raw endpoints and counter resets/wraps that happen to yield plausible
deltas cannot be verified, so endpoint verification remains `null`.

It warns when active time differs from elapsed wall time by more than the
larger of 5 ms or 5%, or elapsed differs from requested dwell by more than the
larger of 10 ms or 10%. These are explicit diagnostic thresholds, not calibration
or acceptance guarantees. All present recorded windows are within them.

UTC labels are taken after acquisition; elapsed time uses a monotonic clock
and omits some boundary work. Estimated window starts, gaps and sweep skews
are approximate. Overlaps/clock steps trigger warnings and suppress span/gap
proxies. The tool cannot infer socket drops, undelivered bad frames, simultaneous
channel activity, absolute RF power, calibrated receive sensitivity, or the
unknown raw-sample clock/layout/gain/passband.

### Verification and synthetic-only evidence

Seventeen track tests pass, plus the existing five observatory tests. Fault
fixtures cover counter reset/zero/overflow-like intervals, an impossible busy
ratio, forged saved percentages, unequal-duration pooling, packet partitions,
failed-FCS header exclusion, unparsed records, legacy-policy rejection,
missing/invalid rate data, sequential rank reversals, clock steps, wall/counter
disagreement, incomplete follow-up timing and unequal comparison designs.
The original `PassiveRadio.observe` runs only with mocked sockets, survey reads
and clocks; its live context is never entered. Synthetic radiotap/header bytes
exercise accounting only and are not protocol decodes or RT3290 receptions.
CLI tests check error exits, nonfinite tolerances and overwrite protection.

`tools/verify_evidence.py` passed: 165 original evidence files, four legacy/control
runs, twelve isolated captures, five observatory sessions and 21 tuning trials
(15 completed snapshots). Shared evidence and manifests remain unchanged.
Source hash checks passed for both Linux files and both Radiotap pages.

### Next live gate — coordinator only

[coordinator-passive.sh](coordinator-passive.sh) defaults to a plan and performs
no hardware access in that mode. The coordinator can schedule one bounded
3-round, 0.5-second survey on channels 1/6/11 with `--execute`. Its live path
has been **syntax checked and plan tested only**, not executed in this pass.
It holds `<absolute git-common-dir>/rt3290-hardware.lock` through preflight,
acquisition, cleanup and final verification, requires the stock/disconnected
RT3290 and the connected USB adapter on the default IPv4 route, and writes a
unique ignored `live-runs/` directory. It uses existing normal monitor survey
acquisition, without a raw snapshot or capture helper.

The EXIT/signal procedure deletes the monitor owned by this slot if needed,
restores internal adapter management, disconnects the internal adapter if it
became connected, records a final inventory, and checks the stock driver,
absent helper/monitor, managed/disconnected internal state, USB connection state
and unchanged default route. Failure stops the recipe without retry; the
coordinator must inspect `recovery.log` and `execution.json` before scheduling
anything else. State/route checks do not prove uninterrupted USB connectivity,
and neither a trap nor a userspace timeout guarantees recovery from a kernel
hang. No driver unbind, reboot configuration or firmware write is in this recipe.

The first live acceptance gate is nine correctly ordered windows, no accounting
errors, successful state checks, and a review of sweep skew and counter/elapsed
differences. This validates the workflow on the current kernel; it cannot prove
channel-planning effectiveness. A subsequent labeled A/B comparison should keep
placement, channel order, dwell and round count fixed, alternate repeated
baseline/condition sessions, record the intervention times, and repeat baseline
controls. No spatial coordinates or causal labels should be inferred after the
fact. Capture-start latency measurement needs additional coordinator-approved
monotonic timestamps in the capture supervisor; the present first pass cannot
recover those from old recordings.
