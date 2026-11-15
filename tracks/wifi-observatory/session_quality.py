#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Audit saved observatory sessions without importing or accessing live radios.

Sparse packet counters are zeros only under the documented post-fix policy.
UTC-derived windows are estimates: v1 has no monotonic boundary timestamps.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[2]
KINDS = ('beacon', 'management', 'control', 'data', 'extension')


def number(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def nonnegative(value):
    return number(value) and value >= 0


def count(value):
    return type(value) is int and value >= 0


def rounded(value):
    return round(value, 6) if value is not None else None


def utc_seconds(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.timestamp() if stamp.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def counter_interval(before, after):
    """No guessed modulo wrap: resets and unbounded wraps need raw evidence."""
    for item in (before, after):
        if not isinstance(item, dict) or any(not count(item.get(k)) for k in ('active_ms', 'busy_ms')) or item['busy_ms'] > item['active_ms']:
            return {'valid': False, 'active_ms': None, 'busy_ms': None, 'busy_percent': None}
    active = after['active_ms'] - before['active_ms']
    busy = after['busy_ms'] - before['busy_ms']
    valid = active > 0 and 0 <= busy <= active
    return {'valid': valid, 'active_ms': active, 'busy_ms': busy,
            'busy_percent': 100 * busy / active if valid else None}


def followup_timing(session):
    launch = session.get('alert_to_followup_launch_seconds')
    elapsed = session.get('followup_capture_elapsed_seconds')
    present = any(k in session for k in ('followup_capture', 'followup_capture_error',
                                        'alert_to_followup_launch_seconds', 'followup_capture_elapsed_seconds'))
    result = {'present': present, 'launch_delay_seconds': launch,
              'supervisor_elapsed_seconds': elapsed,
              'alert_to_supervisor_return_seconds': None,
              'capture_start_delay_seconds': None, 'burst_onset_delay_seconds': None,
              'capture_completed': session.get('followup_capture', {}).get('capture', {}).get('completed'),
              'pipeline_test_threshold': session.get('pipeline_test_threshold'),
              'note': 'Launch follows alert and cleanup. Supervisor elapsed includes setup, capture and recovery; no capture-start or onset timestamp is available.'}
    if nonnegative(launch) and nonnegative(elapsed):
        result['alert_to_supervisor_return_seconds'] = rounded(launch + elapsed)
    return result


def audit_session(session, *, wall_tolerance_ms=5, wall_tolerance_fraction=.05):
    if session.get('schema') != 'rt3290-observatory-v1':
        raise ValueError('Expected rt3290-observatory-v1')
    observations = session.get('observations')
    channels = session.get('channels')
    rounds = session.get('rounds')
    dwell = session.get('dwell_seconds')
    if (not isinstance(observations, list) or not isinstance(channels, list) or not channels
            or any(type(c) is not int or c not in range(1, 14) for c in channels)
            or len(set(channels)) != len(channels) or not count(rounds) or rounds < 1
            or not number(dwell) or dwell <= 0):
        raise ValueError('Invalid observations, channels, rounds, or dwell_seconds')
    issues = []

    def issue(code, index=None, severity='error'):
        entry = {'code': code, 'severity': severity}
        if index is not None:
            entry['observation_index'] = index
        issues.append(entry)

    policy = session.get('packet_count_policy', '')
    post_fix = 'Frame-type and retry counts exclude bad-FCS records' in policy
    if not post_fix:
        issue('historical_or_unknown_fcs_policy', severity='warning')
    if len(channels) > 1:
        issue('sequential_channel_comparison', severity='warning')
    expected = [c for r in range(rounds)
                for c in channels[r % len(channels):] + channels[:r % len(channels)]]
    if len(observations) != len(expected):
        issue('incomplete_or_extra_windows', severity='warning')
    if session.get('management_restored') is not True:
        issue('management_restoration_not_confirmed', severity='warning')
    if session.get('error') or session.get('followup_capture_error'):
        issue('acquisition_error_recorded')
    groups, totals = defaultdict(list), Counter()
    windows, timings, rates = [], [], Counter()
    rate_windows = 0
    airtime_values = []
    packet_ok = True
    for index, obs in enumerate(observations):
        if not isinstance(obs, dict):
            raise ValueError('Each observation must be an object')
        channel = obs.get('channel')
        channel_ok = type(channel) is int and channel in channels
        if not channel_ok:
            issue('unexpected_channel', index)
        if index >= len(expected) or channel != expected[index]:
            issue('rotating_order_mismatch', index, 'warning')
        active, busy = obs.get('active_ms'), obs.get('busy_ms')
        valid = count(active) and count(busy) and active > 0 and busy <= active
        if type(obs.get('valid')) is not bool or obs['valid'] != valid:
            issue('valid_flag_mismatch', index)
        if not valid:
            issue('invalid_counter_interval', index)
        ratio = 100 * busy / active if valid else None
        stored = obs.get('busy_percent')
        if (valid and (not number(stored) or abs(stored - ratio) > .000501)
                or not valid and stored is not None):
            issue('stored_busy_percent_mismatch', index)
        # Recompute ratios, never use saved rounded percentages for arithmetic.
        if valid and channel_ok:
            groups[channel].append((index, active, busy, ratio))
        elapsed = obs.get('elapsed_seconds')
        stamp = utc_seconds(obs.get('utc'))
        wall_ok = number(elapsed) and elapsed > 0
        if not wall_ok:
            issue('invalid_elapsed_seconds', index)
        if stamp is None:
            issue('missing_or_invalid_utc', index)
        if wall_ok and stamp is not None:
            start = stamp - elapsed
            timings.append((index, start, stamp, elapsed))
            if timings[:-1] and start < timings[-2][2] - .001:
                issue('utc_overlap_or_clock_step', index, 'warning')
        difference = active - elapsed * 1000 if valid and wall_ok else None
        if difference is not None and abs(difference) > max(wall_tolerance_ms, wall_tolerance_fraction * elapsed * 1000):
            issue('active_wall_disagreement', index, 'warning')
        if wall_ok and abs(elapsed - dwell) > max(.01, .1 * dwell):
            issue('elapsed_dwell_disagreement', index, 'warning')
        counts = obs.get('packet_counts', {})
        counts_ok = isinstance(counts, dict) and all(count(v) for v in counts.values())
        if not counts_ok:
            issue('invalid_packet_counts', index)
            packet_ok = False
            counts = {}
        received = counts.get('received_records', 0)
        bad = counts.get('bad_fcs', 0)
        if bad > received:
            issue('bad_fcs_exceeds_received', index)
            packet_ok = False
        if post_fix and counts_ok:
            accepted = counts.get('valid_fcs_records', 0)
            unparsed = counts.get('unparsed_records', 0)
            if accepted + bad + unparsed != received:
                issue('packet_partition_mismatch', index)
                packet_ok = False
            if sum(counts.get(k, 0) for k in KINDS) != accepted:
                issue('accepted_type_partition_mismatch', index)
                packet_ok = False
            if counts.get('retry', 0) > accepted:
                issue('retry_exceeds_accepted', index)
                packet_ok = False
        totals.update(counts)
        histogram = obs.get('valid_legacy_rate_histogram_mbps')
        if histogram is not None:
            histogram_ok = isinstance(histogram, dict)
            if histogram_ok:
                for key, value in histogram.items():
                    try:
                        rate = float(key)
                    except (ValueError, TypeError):
                        rate = None
                    if not number(rate) or not 0 < rate <= 54 or not (rate * 2).is_integer() or not count(value):
                        histogram_ok = False
            if not histogram_ok or (post_fix and sum(histogram.values()) > counts.get('valid_fcs_records', 0)):
                issue('invalid_legacy_rate_histogram', index)
                packet_ok = False
            elif post_fix:
                rate_windows += 1
                rates.update(histogram)
        airtime = obs.get('observed_beacon_octet_airtime_lower_bound_us')
        if airtime is not None:
            if not nonnegative(airtime) or (post_fix and airtime > 0 and counts.get('beacon', 0) == 0):
                issue('invalid_beacon_octet_airtime', index)
                packet_ok = False
            elif post_fix:
                airtime_values.append(airtime)
        windows.append({'index': index, 'channel': channel, 'counter_interval_valid': valid,
                        'recomputed_busy_percent': rounded(ratio),
                        'active_minus_elapsed_ms': rounded(difference)})
    clock_problem = any(x['code'] == 'utc_overlap_or_clock_step' for x in issues)
    rows = []
    for channel, items in sorted(groups.items()):
        active = sum(x[1] for x in items)
        busy = sum(x[2] for x in items)
        values = [x[3] for x in items]
        observed_times = [t for t in timings if observations[t[0]].get('channel') == channel]
        span = max(t[2] for t in observed_times) - min(t[1] for t in observed_times) if len(observed_times) == len(items) and not clock_problem else None
        rows.append({'channel': channel, 'valid_windows': len(items), 'active_ms': active, 'busy_ms': busy,
                     'median_busy_percent': rounded(statistics.median(values)),
                     'pooled_busy_percent': rounded(100 * busy / active),
                     'minimum_busy_percent': rounded(min(values)), 'maximum_busy_percent': rounded(max(values)),
                     'utc_span_proxy_seconds': rounded(span),
                     'elapsed_window_sum_seconds': rounded(sum(t[3] for t in observed_times))})
    sweep_rows = []
    n = len(channels)
    for start in range(0, len(observations), n):
        subset = observations[start:start + n]
        if len(subset) != n or {x.get('channel') for x in subset} != set(channels):
            continue
        lookup = {x['index']: x for x in windows[start:start + n] if x['counter_interval_valid']}
        ranks = sorted(({'channel': observations[i]['channel'], 'busy_percent': lookup[i]['recomputed_busy_percent']}
                        for i in lookup), key=lambda x: (x['busy_percent'], x['channel']))
        times = [t[2] for t in timings if start <= t[0] < start + n]
        sweep_rows.append({'round_index': start // n, 'order': [x['channel'] for x in subset],
                           'ranking': ranks,
                           'end_timestamp_skew_seconds': rounded(max(times) - min(times)) if len(times) == n and not clock_problem else None})
    timing_ok = len(timings) == len(observations) and bool(timings) and not clock_problem
    span = max(t[2] for t in timings) - min(t[1] for t in timings) if timing_ok else None
    elapsed_sum = sum(t[3] for t in timings) if timing_ok else None
    parsed = totals['bad_fcs'] + totals['valid_fcs_records'] if post_fix and packet_ok else None
    followup = followup_timing(session)
    if followup['present']:
        for key in ('launch_delay_seconds', 'supervisor_elapsed_seconds'):
            if followup[key] is not None and not nonnegative(followup[key]):
                issue('invalid_followup_delay')
        if not session.get('alerts'):
            issue('followup_without_alert')
        if followup['pipeline_test_threshold'] or session.get('threshold_percent') == 0:
            issue('zero_threshold_pipeline_test', severity='warning')
        issue('followup_is_not_onset_capture', severity='warning')
    return {'schema': 'rt3290-session-quality-v1', 'issues': issues,
            'error_count': sum(x['severity'] == 'error' for x in issues),
            'window_count': len(observations), 'expected_window_count': len(expected),
            'declared_channels': channels, 'declared_dwell_seconds': dwell, 'declared_rounds': rounds,
            'valid_counter_window_count': sum(x['counter_interval_valid'] for x in windows),
            'raw_counter_endpoint_verification': None,
            'channels': rows, 'sweeps': sweep_rows, 'windows': windows,
            'timing': {'utc_span_proxy_seconds': rounded(span), 'elapsed_window_sum_seconds': rounded(elapsed_sum),
                       'outside_windows_proxy_seconds': rounded(span - elapsed_sum) if span is not None else None,
                       'note': 'UTC end minus monotonic elapsed is approximate; counter-read boundaries, tuning and setup are not fully timestamped. Clock steps invalidate this proxy.'},
            'packets': {'received_records': totals['received_records'], 'bad_fcs_flagged_records': totals['bad_fcs'],
                        'post_fix_count_policy': post_fix, 'accounting_consistent': packet_ok if post_fix else None,
                        'accepted_without_bad_fcs_flag_records': totals['valid_fcs_records'] if post_fix and packet_ok else None,
                        'unparsed_records': totals['unparsed_records'] if post_fix and packet_ok else None,
                        'bad_fcs_fraction_of_parsed_records': rounded(totals['bad_fcs'] / parsed) if parsed else None,
                        'accepted_beacons': totals['beacon'] if post_fix and packet_ok else None,
                        'legacy_rate_histogram_mbps': dict(sorted(rates.items())) if rate_windows and packet_ok else None,
                        'legacy_rate_observed_windows': rate_windows,
                        'beacon_airtime_observed_windows': len(airtime_values),
                        'beacon_octet_airtime_lower_bound_us': rounded(sum(airtime_values)) if airtime_values and packet_ok else None,
                        'independent_fcs_verification': None,
                        'note': 'Absent BADFCS is driver-reported acceptance, not an independent checksum. Ratios describe delivered parsed records, not link loss. RSSI mixes good and bad-FCS records.'},
            'followup': followup,
            'interpretation': 'Sequential CCA fractions are local observations, not throughput, source identity, causal effects or simultaneous wideband measurements.'}


def compare_reports(before, after):
    left = {r['channel']: r for r in before['channels']}
    right = {r['channel']: r for r in after['channels']}
    mismatches = [k for k in ('declared_channels', 'declared_dwell_seconds', 'declared_rounds') if before[k] != after[k]]
    return {'schema': 'rt3290-quality-comparison-v1', 'design_mismatches': mismatches,
            'input_error_counts': [before['error_count'], after['error_count']],
            'channels_only_before': sorted(left.keys() - right.keys()), 'channels_only_after': sorted(right.keys() - left.keys()),
            'comparison': [{'channel': c, 'before_valid_windows': left[c]['valid_windows'],
                            'after_valid_windows': right[c]['valid_windows'],
                            'median_delta_percentage_points': rounded(right[c]['median_busy_percent'] - left[c]['median_busy_percent']),
                            'pooled_delta_percentage_points': rounded(right[c]['pooled_busy_percent'] - left[c]['pooled_busy_percent'])}
                           for c in sorted(left.keys() & right.keys())],
            'interpretation': 'Descriptive changes only. Check unequal dwell, order, coverage, time, receiver placement and environment; no causal or throughput conclusion.'}


def identity(path):
    path = Path(path).resolve()
    try:
        label = str(path.relative_to(ROOT))
    except ValueError:
        label = str(path)
    return {'path': label, 'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sessions', type=Path, nargs='+')
    parser.add_argument('--compare', action='store_true', help='Compare exactly two audited sessions')
    parser.add_argument('--output', type=Path, help='New output path; existing evidence is never overwritten')
    parser.add_argument('--wall-tolerance-ms', type=float, default=5)
    parser.add_argument('--wall-tolerance-fraction', type=float, default=.05)
    args = parser.parse_args()
    if args.compare and len(args.sessions) != 2:
        parser.error('--compare needs exactly two sessions')
    if any(not nonnegative(x) for x in (args.wall_tolerance_ms, args.wall_tolerance_fraction)):
        parser.error('Tolerances must be finite and nonnegative')
    reports = []
    try:
        for path in args.sessions:
            report = audit_session(json.loads(path.read_text()), wall_tolerance_ms=args.wall_tolerance_ms,
                                   wall_tolerance_fraction=args.wall_tolerance_fraction)
            report['input'] = identity(path)
            reports.append(report)
        result = {'schema': 'rt3290-quality-batch-v1',
                  'tool_sources': [identity(Path(__file__)), identity(ROOT / 'radio_observatory.py')],
                  'parameters': {'wall_tolerance_ms': args.wall_tolerance_ms, 'wall_tolerance_fraction': args.wall_tolerance_fraction,
                                 'percent_rounding_tolerance': .000501, 'dwell_warning_ms_floor': 10, 'dwell_warning_fraction': .1,
                                 'utc_overlap_tolerance_ms': 1},
                  'sessions': reports}
        if args.compare:
            result['comparison'] = compare_reports(*reports)
        data = json.dumps(result, indent=2, allow_nan=False) + '\n'
        if args.output:
            with args.output.open('x') as out:
                out.write(data)
        else:
            print(data, end='')
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        parser.error(str(error))
    return int(any(r['error_count'] for r in reports))


if __name__ == '__main__':
    raise SystemExit(main())
