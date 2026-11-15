#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Offline bits or candidate complex NumPy samples to bounded BLE validation.

Nothing in this command loads drivers, opens hardware, or transmits. An assumed
sample rate never becomes a measurement in its output.
"""
import argparse
import hashlib
import json
from io import BytesIO
from pathlib import Path

from ble import bits_lsb, scan_bits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    bits = sub.add_parser('bits', help='On-air octets packed LSB-first')
    bits.add_argument('--hex', required=True)
    iq = sub.add_parser('iq', help='One-dimensional complex .npy (allow_pickle=False)')
    iq.add_argument('--input', type=Path, required=True)
    iq.add_argument('--assumed-rate-hz', type=int, required=True)
    for child in (bits, iq):
        child.add_argument('--channel', type=int, choices=(37, 38, 39), required=True)
        child.add_argument('--expected-pdu', help='Optional exact dewhitened PDU hex; mismatch exits 1')
    args = parser.parse_args()
    try:
        expected = bytes.fromhex(args.expected_pdu).hex() if args.expected_pdu is not None else None
        if args.mode == 'bits':
            if len(args.hex) > 375000:
                raise ValueError('Hex input exceeds bounded packet search')
            data = bytes.fromhex(args.hex)
            result = scan_bits(bits_lsb(data), args.channel)
            source = {'type': 'supplied_on_air_bits', 'packed_input_sha256': hashlib.sha256(data).hexdigest()}
        else:
            import numpy as np
            from gfsk import demodulate
            if not 4_000_000 <= args.assumed_rate_hz <= 80_000_000 or args.assumed_rate_hz % 1_000_000:
                raise ValueError('Assumed rate must be an integer multiple of 1 MHz from 4..80 MHz')
            if args.input.stat().st_size > 2_000_000:
                raise ValueError('Input exceeds 2 MB limit')
            data = args.input.read_bytes()
            samples = np.load(BytesIO(data), allow_pickle=False)
            if not np.iscomplexobj(samples):
                raise ValueError('Expected complex samples after an explicit layout conversion')
            result = demodulate(samples, args.assumed_rate_hz // 1_000_000, args.channel)
            source = {'type': 'unverified_candidate_complex_samples',
                      'input_path': str(args.input), 'input_sha256': hashlib.sha256(data).hexdigest(),
                      'assumed_rate_hz': args.assumed_rate_hz,
                      'sample_rate_hz': None, 'physical_iq_layout': None,
                      'actual_receive_frequency_hz': None, 'gain': None, 'receive_passband_hz': None}
    except (OSError, ValueError) as error:
        parser.error(str(error))
    matches = result['valid_frames']
    expected_match = any(frame['pdu_hex'] == expected for frame in matches) if expected is not None else None
    print(json.dumps({'source': source, 'channel_index': args.channel,
                      'result': result, 'expected_pdu_match': expected_match,
                      'rt3290_reception_established': False}, indent=2, allow_nan=False))
    return 0 if matches and expected_match is not False else 1


if __name__ == '__main__':
    raise SystemExit(main())
