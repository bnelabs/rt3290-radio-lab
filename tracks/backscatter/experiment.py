# SPDX-License-Identifier: MIT
"""Offline 802.11b airtime planning and strict known-message PCAP validation.

No sockets, subprocesses, hardware access, or radio configuration. Synthetic
fixtures validate the software contract; they do not establish RF reception.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

HERE = Path(__file__).resolve().parent
LLC = bytes.fromhex('aaaa0300000088b5')  # Local Experimental EtherType 1.
SOURCE = bytes.fromhex('020000329001')  # Locally administered laboratory MAC.
HEADER = struct.Struct('<4sB16sHH')
RATES = (2, 4, 11, 22)  # Radiotap units: 500 kbit/s.
DEMO_NONCE = '00112233445566778899aabbccddeeff'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def crc(data):
    return struct.pack('<I', zlib.crc32(data))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def airtime_us(psdu_octets, rate_units, short=False):
    """DS/CCK PPDU time, including FCS in PSDU; excludes SIFS/ACK/backoff.

    Linux v6.8 net/mac80211/util.c ieee80211_frame_duration, DS branch,
    with its extra 10 us SIFS removed. PBCC is not modeled.
    """
    if rate_units not in RATES or psdu_octets <= 0:
        raise ValueError('positive PSDU size and an 802.11b rate required')
    if short and rate_units == 2:
        raise ValueError('1 Mbit/s uses long preamble in this experiment')
    return (96 if short else 192) + (16 * psdu_octets + rate_units - 1) // rate_units


def make_frame(message, nonce, sequence):
    if len(nonce) != 16 or not 0 <= sequence < 4096 or len(message) > 512:
        raise ValueError('16-byte nonce, 12-bit sequence, message <=512 bytes required')
    mac = struct.pack('<HH', 0x0008, 0) + b'\xff' * 6 + SOURCE * 2
    mac += struct.pack('<H', sequence << 4)
    body = HEADER.pack(b'RTBS', 1, nonce, sequence, len(message)) + message
    mpdu = mac + LLC + body + crc(body)
    return mpdu + crc(mpdu)


def make_plan(message=b'RT3290-BACKSCATTER', nonce_hex=DEMO_NONCE, count=16):
    nonce = bytes.fromhex(nonce_hex)
    if not 1 <= count <= 4096:
        raise ValueError('count must be 1..4096')
    frames = [make_frame(message, nonce, n) for n in range(count)]
    octets = len(frames[0])
    timings = []
    for rate in RATES:
        for short in (False, True):
            if short and rate == 2:
                continue
            duration = airtime_us(octets, rate, short)
            timings.append({'rate_mbps': rate / 2, 'short_preamble': short,
                            'ppdu_us': duration,
                            'fits_assumed_248us_tone': duration <= 248,
                            'ppdu_duty_percent_at_assumed_10pps': duration / 1000})
    return {'schema': 'rt3290-backscatter-plan-v1', 'kind': 'offline_laboratory_plan',
            'message_hex': message.hex(), 'nonce_hex': nonce.hex(), 'count': count,
            'frequency_mhz': 2437, 'source_mac_hex': SOURCE.hex(),
            'psdu_octets_including_fcs': octets, 'frames_hex': [f.hex() for f in frames],
            'airtime': timings,
            'assumptions': {'tone_window_us': 248, 'packet_period_us': 100000,
                            'tag_turnaround_us': None, 'receiver_sensitivity_dbm': None,
                            'backscatter_loss_db': None, 'measured_passband_mhz': None,
                            'adc_sample_rate_hz': None, 'adc_iq_layout': None},
            'model_sources': {
                'linux_revision': 'e8f897f4afef0031fe618a8e94127a0934896aba',
                'airtime_function': 'net/mac80211/util.c:ieee80211_frame_duration (DS branch, SIFS removed)',
                'tone_window_paper': 'https://arxiv.org/pdf/1607.04663v1',
                'tone_window_paper_sha256': 'a6e6748db580ef09fe58e515556013977d54c5c65a8cd682618cf4c2d9ef59c5',
                'reference_index': 'tracks/backscatter/sources.json'},
            'limits': 'PPDU-only timing, no measured RF/link budget or packet success prediction'}


def radiotap(raw):
    if len(raw) < 8 or raw[0] != 0 or raw[1] != 0:
        raise ValueError('radiotap_header')
    length, present = struct.unpack_from('<HI', raw, 2)
    if not 8 <= length <= len(raw):
        raise ValueError('radiotap_length')
    position, word = 8, present
    while word & (1 << 31):
        if position + 4 > length:
            raise ValueError('radiotap_bitmap')
        word, = struct.unpack_from('<I', raw, position)
        position += 4
    # These legacy fields precede every other field, so later fields can be
    # skipped using the total radiotap header length, even with vendor namespaces.
    metadata = {'flags': None, 'rate_units': None, 'frequency_mhz': None,
                'signal_dbm': None, 'tsft_us': None}
    for bit, alignment, fmt, key in [(0, 8, '<Q', 'tsft_us'), (1, 1, '<B', 'flags'),
                                    (2, 1, '<B', 'rate_units'),
                                    (3, 2, '<HH', 'frequency_mhz'),
                                    (4, 2, '<BB', None), (5, 1, '<b', 'signal_dbm')]:
        if present & (1 << bit):
            position += -position % alignment
            if position + struct.calcsize(fmt) > length:
                raise ValueError('radiotap_field')
            values = struct.unpack_from(fmt, raw, position)
            if key:
                metadata[key] = values[0]
            position += struct.calcsize(fmt)
    return metadata, raw[length:]


def validate_record(raw, plan, allow_stripped_fcs=False):
    meta, frame = radiotap(raw)
    flags = meta['flags']
    if flags is None:
        raise ValueError('fcs_not_available')
    if not flags & 0x10 and not allow_stripped_fcs:
        raise ValueError('fcs_not_available')
    if flags & 0x40:
        raise ValueError('driver_bad_fcs')
    if flags & 0x20:
        raise ValueError('padded_frame_unsupported')
    has_fcs = bool(flags & 0x10)
    if has_fcs and (len(frame) < 4 or crc(frame[:-4]) != frame[-4:]):
        raise ValueError('fcs_mismatch')
    meta['fcs_evidence'] = 'recomputed' if has_fcs else 'driver_flag_clear_only'
    meta['computed_fcs_valid'] = True if has_fcs else None
    if meta['rate_units'] not in RATES:
        raise ValueError('legacy_b_rate_missing_or_wrong')
    if flags & 0x02 and meta['rate_units'] == 2:
        raise ValueError('short_preamble_at_1mbps')
    if meta['frequency_mhz'] != plan['frequency_mhz']:
        raise ValueError('frequency_missing_or_wrong')
    mpdu = frame[:-4] if has_fcs else frame
    if len(mpdu) < 24 + len(LLC) + HEADER.size + 4:
        raise ValueError('frame_too_short')
    fc, = struct.unpack_from('<H', mpdu)
    # Accept only plain no-DS, unfragmented, unprotected data (retry is allowed).
    if fc & ~0x0800 != 0x0008:
        raise ValueError('unsupported_frame_control')
    seq_control, = struct.unpack_from('<H', mpdu, 22)
    if seq_control & 15:
        raise ValueError('fragment_unsupported')
    source = bytes.fromhex(plan['source_mac_hex'])
    if mpdu[4:22] != b'\xff' * 6 + source * 2:
        raise ValueError('wrong_laboratory_addresses')
    if mpdu[24:32] != LLC:
        raise ValueError('wrong_llc')
    body, body_crc = mpdu[32:-4], mpdu[-4:]
    if crc(body) != body_crc:
        raise ValueError('application_crc_mismatch')
    magic, version, nonce, sequence, size = HEADER.unpack_from(body)
    if magic != b'RTBS' or version != 1 or len(body) != HEADER.size + size:
        raise ValueError('application_framing')
    if nonce.hex() != plan['nonce_hex']:
        raise ValueError('wrong_run_nonce')
    if body[HEADER.size:].hex() != plan['message_hex']:
        raise ValueError('wrong_known_message')
    if sequence >= plan['count'] or seq_control >> 4 != sequence:
        raise ValueError('sequence_out_of_contract')
    return sequence, meta


def pcap_records(path):
    """Classic PCAP only, linktype 127. Preserve missing metadata as unknown."""
    with path.open('rb') as stream:
        header = stream.read(24)
        formats = {b'\xd4\xc3\xb2\xa1': ('<', 1000000), b'\xa1\xb2\xc3\xd4': ('>', 1000000),
                   b'\x4d\x3c\xb2\xa1': ('<', 1000000000), b'\xa1\xb2\x3c\x4d': ('>', 1000000000)}
        if len(header) != 24 or header[:4] not in formats:
            raise ValueError('classic PCAP required (convert pcapng before analysis)')
        endian, scale = formats[header[:4]]
        major, minor, _, _, snaplen, linktype = struct.unpack(endian + 'HHIIII', header[4:])
        if (major, minor) != (2, 4) or linktype != 127 or not 1 <= snaplen <= 65535:
            raise ValueError('PCAP v2.4 radiotap linktype 127, snaplen <=65535 required')
        while True:
            packet_header = stream.read(16)
            if not packet_header:
                break
            if len(packet_header) != 16:
                raise ValueError('truncated PCAP record header')
            _, fraction, size, original = struct.unpack(endian + 'IIII', packet_header)
            if size > snaplen or size != original or fraction >= scale:
                raise ValueError('truncated/invalid PCAP record')
            raw = stream.read(size)
            if len(raw) != size:
                raise ValueError('truncated PCAP packet')
            yield raw


def check(path, plan, origin='unspecified_capture', allow_stripped_fcs=False):
    accepted, reasons, samples = set(), Counter(), []
    records = 0
    for raw in pcap_records(path):
        records += 1
        try:
            sequence, meta = validate_record(raw, plan, allow_stripped_fcs)
        except ValueError as error:
            reasons[str(error)] += 1
            continue
        if sequence in accepted:
            reasons['duplicate_sequence'] += 1
        else:
            accepted.add(sequence)
            samples.append({'sequence': sequence, **meta})
    return {'schema': 'rt3290-backscatter-check-v1', 'origin': origin,
            'fcs_policy': 'allow_driver_status_with_application_crc' if allow_stripped_fcs else 'require_recomputed_fcs',
            'capture_sha256': sha256(path.read_bytes()),
            'tool_sha256': sha256(Path(__file__).read_bytes()),
            'plan_canonical_json_sha256': sha256(json.dumps(plan, sort_keys=True).encode()),
            'records': records, 'expected_count': plan['count'],
            'accepted_unique_count': len(accepted), 'accepted_sequences': sorted(accepted),
            'accepted_recomputed_fcs_count': sum(s['fcs_evidence'] == 'recomputed' for s in samples),
            'accepted_driver_status_only_count': sum(s['fcs_evidence'] == 'driver_flag_clear_only' for s in samples),
            'missing_sequences': sorted(set(range(plan['count'])) - accepted),
            'rejected_or_duplicate': dict(sorted(reasons.items())), 'accepted_metadata': samples,
            'rf_provenance_verified': None,
            'meaning': 'Frame/content validation only; capture origin and backscatter causality require external evidence'}


def wrap(frame, flags=0x10, rate=2, frequency=2437):
    # Synthetic RX metadata. No sample clock, RF model, or actual reception.
    return struct.pack('<BBHIBBH Hb', 0, 0, 15, 0x2e, flags, rate, frequency, 0xa0, -50) + frame


def write_pcap(path, records):
    with path.open('wb') as stream:
        stream.write(struct.pack('<IHHIIII', 0xa1b2c3d4, 2, 4, 0, 0, 65535, 127))
        for n, raw in enumerate(records):
            seconds, micros = divmod(n * 100000, 1000000)
            stream.write(struct.pack('<IIII', seconds, micros, len(raw), len(raw)))
            stream.write(raw)


def demo(output):
    output.mkdir(parents=True, exist_ok=True)
    plan = make_plan()
    save(output / 'known-message.json', plan)
    frames = [bytes.fromhex(f) for f in plan['frames_hex']]
    bad_fcs = frames[0][:-1] + bytes([frames[0][-1] ^ 1])
    bad_body = bytearray(frames[0][:-4])
    bad_body[-1] ^= 1  # Recompute MAC FCS while keeping a bad application CRC.
    other = make_frame(b'WRONG', bytes.fromhex(DEMO_NONCE), 0)
    stale = make_frame(bytes.fromhex(plan['message_hex']), b'\x00' * 16, 0)
    records = [wrap(f) for f in frames] + [wrap(frames[0]), wrap(bad_fcs),
               wrap(frames[0], flags=0x50), wrap(frames[0][:-4], flags=0),
               wrap(frames[0], rate=12), wrap(frames[0], frequency=2412),
               wrap(bytes(bad_body) + crc(bad_body)), wrap(other), wrap(stale)]
    capture = output / 'synthetic.pcap'
    write_pcap(capture, records)
    report = check(capture, plan, 'synthetic_software_fixture')
    report['plan_file_sha256'] = sha256((output / 'known-message.json').read_bytes())
    report['reproduce'] = 'python3 tracks/backscatter/experiment.py demo --output tracks/backscatter/results'
    save(output / 'offline.json', report)
    stripped = output / 'synthetic-stripped-fcs.pcap'
    write_pcap(stripped, [wrap(f[:-4], flags=0) for f in frames]
               + [wrap(bytes(bad_body), flags=0)])
    stripped_report = check(stripped, plan, 'synthetic_stripped_fcs_fixture', True)
    stripped_report['plan_file_sha256'] = report['plan_file_sha256']
    stripped_report['reproduce'] = report['reproduce']
    save(output / 'stripped-fcs-offline.json', stripped_report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    fixture = sub.add_parser('demo', help='write deterministic synthetic PCAP and results')
    fixture.add_argument('--output', type=Path, required=True)
    planner = sub.add_parser('plan', help='write PSDU bytes and airtime; never transmit')
    planner.add_argument('--message', default='RT3290-BACKSCATTER')
    planner.add_argument('--nonce', required=True, help='fresh 16-byte nonce as 32 hex digits')
    planner.add_argument('--count', type=int, default=16)
    planner.add_argument('--output', type=Path, required=True)
    validator = sub.add_parser('check', help='validate an existing radiotap PCAP offline')
    validator.add_argument('--capture', type=Path, required=True)
    validator.add_argument('--plan', type=Path, required=True)
    validator.add_argument('--output', type=Path, required=True)
    validator.add_argument('--allow-stripped-fcs', action='store_true',
                           help='explicitly allow driver-status-only FCS evidence; application CRC still required')
    args = parser.parse_args()
    try:
        if args.command == 'demo':
            result = demo(args.output)
        elif args.command == 'plan':
            save(args.output, make_plan(args.message.encode(), args.nonce, args.count))
            return 0
        else:
            result = check(args.capture, json.loads(args.plan.read_text()),
                           allow_stripped_fcs=args.allow_stripped_fcs)
            result['plan_file_sha256'] = sha256(args.plan.read_bytes())
            save(args.output, result)
        print(json.dumps({k: result[k] for k in ('origin', 'records', 'accepted_unique_count', 'missing_sequences')}))
        return 2 if result['missing_sequences'] else 0
    except (ValueError, OSError, KeyError, struct.error) as error:
        parser.exit(2, f'error: {error}\n')


if __name__ == '__main__':
    sys.exit(main())
