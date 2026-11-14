# SPDX-License-Identifier: GPL-2.0-only
"""Passive RT3290 channel surveys, activity alerts, and evidence comparisons.

Uses normal iw/mac80211 interfaces. Never associates, sends probe requests,
injects packets, stores packet payloads, or changes the active USB connection.
Packet headers are reduced immediately to counts; no addresses or SSIDs saved.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import select
import socket
import statistics
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parent
INTERFACE = 'wlo1'
MONITOR = 'rt3290obs'


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=15)


def survey_values(text, frequency):
    import re
    for block in text.split('Survey data from '):
        if re.search(rf'frequency:\s+{frequency} MHz\b', block):
            found = {}
            for name, label in [('active_ms', 'active'), ('busy_ms', 'busy')]:
                match = re.search(r'channel ' + label + r' time:\s+(\d+)', block)
                if not match:
                    raise ValueError('Required CCA counters missing')
                found[name] = int(match[1])
            return found
    raise ValueError('Requested channel missing from survey')


def packet_metadata(raw):
    """Only radiotap flags/RSSI and 802.11 type; never return identity/payload."""
    if len(raw) < 10 or raw[0] != 0:
        return None
    header_length = struct.unpack_from('<H', raw, 2)[0]
    if header_length < 8 or header_length + 2 > len(raw):
        return None
    first_presence = struct.unpack_from('<I', raw, 4)[0]
    position, presence = 8, first_presence
    while presence & (1 << 31):
        if position + 4 > header_length:
            return None
        presence = struct.unpack_from('<I', raw, position)[0]
        position += 4
    radio_flags = 0
    signal_dbm = None
    rate_mbps = None
    # The first six standard radiotap fields have fixed sizes/alignments.
    for bit, alignment, size in [(0, 8, 8), (1, 1, 1), (2, 1, 1),
                                 (3, 2, 4), (4, 2, 2), (5, 1, 1)]:
        if not first_presence & (1 << bit):
            continue
        position += (-position) % alignment
        if position + size > header_length:
            return None
        if bit == 1:
            radio_flags = raw[position]
        if bit == 5:
            signal_dbm = struct.unpack_from('<b', raw, position)[0]
        if bit == 2 and 0 < raw[position] <= 108:
            rate_mbps = raw[position] / 2
        position += size
    frame_control = struct.unpack_from('<H', raw, header_length)[0]
    if frame_control & 3:  # Unsupported 802.11 protocol version.
        return None
    kind = (frame_control >> 2) & 3
    subtype = (frame_control >> 4) & 15
    name = {0: 'management', 1: 'control', 2: 'data', 3: 'extension'}[kind]
    if kind == 0 and subtype == 8:
        name = 'beacon'
    return {'kind': name, 'bad_fcs': bool(radio_flags & 0x40),
            'retry': bool(frame_control & 0x0800), 'signal_dbm': signal_dbm,
            'rate_mbps': rate_mbps, 'frame_octets': len(raw) - header_length,
            'padded': bool(radio_flags & 0x20)}


def alert_for(observation, threshold):
    if observation['valid'] and observation['busy_percent'] >= threshold:
        return {'channel': observation['channel'], 'busy_percent': observation['busy_percent'],
                'threshold_percent': threshold, 'utc': observation['utc'],
                'meaning': 'CCA threshold crossed; signal source/protocol not identified'}
    return None


class PassiveRadio:
    def __init__(self):
        self.released = False
        self.created = False
        self.sock = None
        self.restored = False
        self.current_channel = None

    def __enter__(self):
        if os.geteuid() != 0:
            raise PermissionError('Live acquisition needs sudo; reports and comparisons do not.')
        device = Path('/sys/class/net') / INTERFACE / 'device'
        if ((device / 'vendor').read_text().strip(), (device / 'device').read_text().strip()) != ('0x1814', '0x3290'):
            raise RuntimeError('Expected the internal Ralink RT3290')
        if not command('nmcli', '-g', 'GENERAL.STATE', 'device', 'show', INTERFACE).startswith('30 '):
            raise RuntimeError('Internal adapter must be disconnected')
        try:
            command('nmcli', 'device', 'set', INTERFACE, 'managed', 'no')
            self.released = True
            command('ip', 'link', 'set', INTERFACE, 'down')
            phy = (Path('/sys/class/net') / INTERFACE / 'phy80211').resolve().name
            command('iw', 'phy', phy, 'interface', 'add', MONITOR, 'type', 'monitor',
                    'flags', 'otherbss', 'fcsfail', 'control')
            self.created = True
            command('ip', 'link', 'set', MONITOR, 'up')
            self.sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
            self.sock.bind((MONITOR, 0))
            self.sock.setblocking(False)
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *unused):
        failures = []
        if self.sock:
            self.sock.close()
        if self.created:
            try:
                command('iw', 'dev', MONITOR, 'del')
            except Exception as error:
                failures.append(str(error))
        if self.released:
            try:
                command('nmcli', 'device', 'set', INTERFACE, 'managed', 'yes')
                self.restored = True
            except Exception as error:
                failures.append(str(error))
        if failures:
            raise RuntimeError('Adapter cleanup failed: ' + '; '.join(failures))

    def read_survey(self, channel):
        return survey_values(command('iw', 'dev', MONITOR, 'survey', 'dump'), 2407 + channel * 5)

    def observe(self, channel, dwell):
        if self.current_channel != channel:
            command('iw', 'dev', MONITOR, 'set', 'channel', str(channel), 'HT20')
            self.current_channel = channel
            time.sleep(.08)
        # Discard frames left from another window/channel.
        while select.select([self.sock], [], [], 0)[0]:
            self.sock.recv(65535)
        before = self.read_survey(channel)
        start = time.monotonic()
        deadline = start + dwell
        counts, signals, rates = Counter(), [], Counter()
        observed_beacon_octet_airtime_us = 0.0
        while time.monotonic() < deadline:
            if not select.select([self.sock], [], [], max(0, deadline - time.monotonic()))[0]:
                continue
            raw = self.sock.recv(65535)
            metadata = packet_metadata(raw)
            counts['received_records'] += 1
            if metadata:
                counts['bad_fcs'] += metadata['bad_fcs']
                if not metadata['bad_fcs']:
                    counts['valid_fcs_records'] += 1
                    counts[metadata['kind']] += 1
                    counts['retry'] += metadata['retry']
                    if metadata['rate_mbps']:
                        rates[str(metadata['rate_mbps'])] += 1
                        if metadata['kind'] == 'beacon' and not metadata['padded']:
                            observed_beacon_octet_airtime_us += metadata['frame_octets'] * 8 / metadata['rate_mbps']
                if metadata['signal_dbm'] is not None:
                    signals.append(metadata['signal_dbm'])
            else:
                counts['unparsed_records'] += 1
        after = self.read_survey(channel)
        elapsed = time.monotonic() - start
        active = after['active_ms'] - before['active_ms']
        busy = after['busy_ms'] - before['busy_ms']
        valid = active > 0 and 0 <= busy <= active
        return {'utc': datetime.now(timezone.utc).isoformat(), 'channel': channel,
                'center_mhz': 2407 + 5 * channel, 'elapsed_seconds': round(elapsed, 4),
                'active_ms': active, 'busy_ms': busy, 'valid': valid,
                'busy_percent': round(100 * busy / active, 3) if valid else None,
                'packet_counts': dict(counts), 'packet_rssi_median_dbm': statistics.median(signals) if signals else None,
                'valid_legacy_rate_histogram_mbps': dict(rates),
                'observed_beacon_octet_airtime_lower_bound_us': round(observed_beacon_octet_airtime_us, 3)}


def channel_summary(observations):
    groups = {}
    for item in observations:
        if item['valid']:
            groups.setdefault(item['channel'], []).append(item)
    return [{'channel': channel, 'samples': len(items),
             'median_busy_percent': round(statistics.median(x['busy_percent'] for x in items), 3),
             'maximum_busy_percent': max(x['busy_percent'] for x in items),
             'received_records': sum(x['packet_counts'].get('received_records', 0) for x in items)}
            for channel, items in sorted(groups.items())]


def load_session(path):
    session = json.loads(Path(path).read_text())
    if session.get('schema') != 'rt3290-observatory-v1':
        raise ValueError('Not an observatory session')
    return session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    for name in ('survey', 'watch'):
        p = sub.add_parser(name)
        p.add_argument('--channels', default='1,6,11' if name == 'survey' else '6')
        p.add_argument('--rounds', type=int, default=3 if name == 'survey' else 20)
        p.add_argument('--dwell', type=float, default=1 if name == 'survey' else .25)
        p.add_argument('--threshold', type=float, default=40)
        p.add_argument('--output', type=Path, required=True)
        p.add_argument('--capture-on-alert', action='store_true')
    p = sub.add_parser('recommend')
    p.add_argument('session', type=Path)
    p.add_argument('--candidates', default='1,6,11')
    p = sub.add_parser('compare')
    p.add_argument('before', type=Path)
    p.add_argument('after', type=Path)
    args = parser.parse_args()
    if args.operation == 'recommend':
        candidates = {int(v) for v in args.candidates.split(',')}
        rows = [r for r in channel_summary(load_session(args.session)['observations']) if r['channel'] in candidates]
        rows.sort(key=lambda r: r['median_busy_percent'])
        print(json.dumps({'ranking': rows, 'recommended_channel': rows[0]['channel'] if rows else None,
                          'limitation': 'Sequential short CCA observations; does not measure link throughput, distance, or future occupancy.'}, indent=2))
        return
    if args.operation == 'compare':
        before = {x['channel']: x for x in channel_summary(load_session(args.before)['observations'])}
        after = {x['channel']: x for x in channel_summary(load_session(args.after)['observations'])}
        rows = [{'channel': c, 'before_busy_percent': before[c]['median_busy_percent'],
                 'after_busy_percent': after[c]['median_busy_percent'],
                 'delta_percentage_points': round(after[c]['median_busy_percent'] - before[c]['median_busy_percent'], 3)}
                for c in sorted(before.keys() & after.keys())]
        print(json.dumps({'comparison': rows, 'limitation': 'Temporal comparison; no source attribution or causal inference.'}, indent=2))
        return
    channels = [int(v) for v in args.channels.split(',')]
    if not channels or any(c not in range(1, 14) for c in channels):
        parser.error('Channels must be within 1–13; the kernel enforces actual availability.')
    if args.rounds < 1 or not .05 <= args.dwell <= 10 or not 0 <= args.threshold <= 100:
        parser.error('Use positive rounds, dwell 0.05–10 seconds, threshold 0–100.')
    output = args.output.resolve()
    if output.exists():
        parser.error('Output already exists; use a new session file.')
    output.parent.mkdir(parents=True, exist_ok=True)
    session = {'schema': 'rt3290-observatory-v1', 'operation': args.operation,
               'channels': channels, 'rounds': args.rounds, 'dwell_seconds': args.dwell,
               'threshold_percent': args.threshold, 'observations': [], 'alerts': [],
               'packet_identity_or_payload_saved': False,
               'packet_count_policy': 'Frame-type and retry counts exclude bad-FCS records; RSSI includes parsed radio records regardless of FCS.',
               'limitation': 'CCA is occupancy, not calibrated RF power. Packet counts cover selected-channel dwell windows only.'}
    radio = PassiveRadio()
    first_alert_time = None
    journal_path = output.with_suffix('.jsonl')
    if journal_path.exists():
        parser.error('Observation journal already exists; use a new session file.')
    output.write_text(json.dumps(session, indent=2) + '\n')
    try:
        with journal_path.open('x', buffering=1) as journal, radio:
            for index in range(args.rounds):
                # Rotate sweep order to reduce a fixed channel/time bias.
                order = channels[index % len(channels):] + channels[:index % len(channels)]
                for channel in order:
                    observation = radio.observe(channel, args.dwell)
                    session['observations'].append(observation)
                    journal.write(json.dumps(observation) + '\n')
                    event = alert_for(observation, args.threshold)
                    if event:
                        session['alerts'].append(event)
                        if first_alert_time is None:
                            first_alert_time = time.monotonic()
                        if args.capture_on_alert:
                            break
                if args.capture_on_alert and session['alerts']:
                    break
    except BaseException as error:
        session['error'] = str(error)
        raise
    finally:
        session['management_restored'] = radio.restored
        session['summary'] = channel_summary(session['observations'])
        output.write_text(json.dumps(session, indent=2) + '\n')
    if args.capture_on_alert and session['alerts']:
        event = session['alerts'][0]
        if event['channel'] not in (1, 6, 11):
            raise RuntimeError('Kernel capture currently supports only channels 1, 6, 11')
        start = time.monotonic()
        session['alert_to_followup_launch_seconds'] = round(start - first_alert_time, 4)
        try:
            raw = command('python3', str(ROOT / 'locked-capture/supervise_capture.py'), '--channel', str(event['channel']))
            session['followup_capture'] = json.loads(raw)
        except Exception as error:
            session['followup_capture_error'] = str(error)
            output.write_text(json.dumps(session, indent=2) + '\n')
            raise
        session['followup_delay_note'] = 'Monitoring stops on the first alert. Capture follows monitor cleanup and helper setup; no pretrigger/onset recording is claimed.'
        session['followup_capture_elapsed_seconds'] = round(time.monotonic() - start, 3)
        session['pipeline_test_threshold'] = args.threshold == 0
        output.write_text(json.dumps(session, indent=2) + '\n')
    print(json.dumps({'session': str(args.output), 'summary': session['summary'],
                      'alerts': len(session['alerts']), 'management_restored': radio.restored,
                      'followup_capture': bool(session.get('followup_capture'))}, indent=2))


if __name__ == '__main__':
    main()
