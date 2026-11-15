# SPDX-License-Identifier: GPL-2.0-only
"""Offline 2.4 GHz legacy 802.15.4 PHY validation, with explicit input domains.

Chip strings below run left to right C0..C31 (TI CC2420 Table 3). They are
NOT the FM-discriminator sequences in gr-ieee802-15-4/packet_sink.cc.
The coherent waveform helpers require supplied timing/carrier parameters;
they are a synthetic reference, not a blind or calibrated RT3290 demodulator.
"""
import argparse
import cmath
import hashlib
import json
import math
from pathlib import Path
import struct


CHIP_STRINGS = (
    '11011001110000110101001000101110',
    '11101101100111000011010100100010',
    '00101110110110011100001101010010',
    '00100010111011011001110000110101',
    '01010010001011101101100111000011',
    '00110101001000101110110110011100',
    '11000011010100100010111011011001',
    '10011100001101010010001011101101',
    '10001100100101100000011101111011',
    '10111000110010010110000001110111',
    '01111011100011001001011000000111',
    '01110111101110001100100101100000',
    '00000111011110111000110010010110',
    '01100000011101111011100011001001',
    '10010110000001110111101110001100',
    '11001001011000000111011110111000',
)
CHIP_WORDS = tuple(int(bits, 2) for bits in CHIP_STRINGS)
SHR = b'\x00\x00\x00\x00\xa7'
CHIP_RATE_HZ = 2_000_000
BYTE_AIRTIME_US = 32


def fcs(data):
    """CRC-16/KERMIT: init=0, reflected 0x1021 -> 0x8408, xorout=0.

    Only the MAC bytes before FCS enter the CRC, excluding SHR and PHR.
    Returned bytes are in air byte order (low byte first).
    """
    remainder = 0
    for byte in data:
        remainder ^= byte
        for _ in range(8):
            remainder = (remainder >> 1) ^ (0x8408 if remainder & 1 else 0)
    return remainder.to_bytes(2, 'little')


def make_ppdu(mac):
    """Build a legacy PPDU from MAC bytes WITHOUT FCS; no RF side effects."""
    if not 1 <= len(mac) <= 125:
        raise ValueError('MAC bytes before FCS must have length 1..125')
    psdu = bytes(mac) + fcs(mac)
    return SHR + bytes([len(psdu)]) + psdu


def validate_ppdu(ppdu, expected_psdu=None):
    """Validate a complete, exactly delimited PPDU; does not parse MAC payload."""
    if len(ppdu) < 6 or ppdu[:5] != SHR:
        raise ValueError('Four zero preamble bytes and SFD 0xa7 required')
    length = ppdu[5]
    if length & 0x80 or not 3 <= length <= 127:
        raise ValueError('PHR reserved bit must be zero; supported PSDU length 3..127')
    if len(ppdu) != 6 + length:
        raise ValueError('Truncated PPDU or trailing bytes outside PHR length')
    psdu = ppdu[6:]
    if psdu[-2:] != fcs(psdu[:-2]):
        raise ValueError('FCS mismatch')
    if expected_psdu is not None and psdu != bytes(expected_psdu):
        raise ValueError('Known-content mismatch')
    return {
        'psdu_hex': psdu.hex(), 'psdu_length': length,
        'fcs_air_hex': psdu[-2:].hex(), 'fcs_valid': True,
        'known_content_matches': True if expected_psdu is not None else None,
        'ppdu_airtime_us': BYTE_AIRTIME_US * len(ppdu),
        'mac_semantics_checked': False, 'zigbee_or_thread_identified': False,
    }


def bytes_to_chips(data):
    """Low nibble first, then table order C0..C31; no further bit reversal."""
    return ''.join(CHIP_STRINGS[n] for b in data for n in (b & 15, b >> 4))


def decode_symbol(chips, max_errors=0):
    """Unique nearest standard chip word; bounded radius below d_min/2."""
    if max_errors not in range(6):
        raise ValueError('max_errors must be 0..5 (minimum codeword distance 12)')
    if len(chips) != 32 or set(chips) - {'0', '1'}:
        raise ValueError('Exactly 32 hard binary chips required')
    word = int(chips, 2)
    distances = [(word ^ reference).bit_count() for reference in CHIP_WORDS]
    nearest = min(distances)
    if nearest > max_errors or distances.count(nearest) != 1:
        raise ValueError('Outside unique chip-decision radius')
    return distances.index(nearest), nearest


def chips_to_bytes(chips, max_errors=0):
    if len(chips) % 64:
        raise ValueError('Whole bytes require 64 chips each')
    output = bytearray()
    errors = []
    for pos in range(0, len(chips), 64):
        low, e0 = decode_symbol(chips[pos:pos + 32], max_errors)
        high, e1 = decode_symbol(chips[pos + 32:pos + 64], max_errors)
        output.append(low | (high << 4))
        errors.extend((e0, e1))
    return bytes(output), errors


def find_chip_frames(chips, max_errors=0, expected_psdu=None):
    """Search every chip alignment for full SHR/PHR/PSDU and valid FCS.

    Input must ALREADY be standard chronological chip decisions. Searches
    memory order only; no hidden polarity, conjugation or circular rotation.
    A rejected candidate is not returned as a decoded frame.
    """
    if set(chips) - {'0', '1'}:
        raise ValueError('Input must contain only binary chips')
    if max_errors not in range(6):
        raise ValueError('max_errors must be 0..5')
    results = []
    word = 0
    minimum_chips = (6 + 3) * 64
    for end, chip in enumerate(chips):
        word = ((word << 1) | int(chip)) & 0xffffffff
        start = end - 31
        if start < 0 or len(chips) - start < minimum_chips:
            continue
        if (word ^ CHIP_WORDS[0]).bit_count() > max_errors:
            continue
        try:
            header, _ = chips_to_bytes(chips[start:start + 384], max_errors)
            if header[:5] != SHR or header[5] & 0x80 or not 3 <= header[5] <= 127:
                continue
            stop = start + (6 + header[5]) * 64
            if stop > len(chips):
                continue
            packet, errors = chips_to_bytes(chips[start:stop], max_errors)
            record = validate_ppdu(packet, expected_psdu)
        except ValueError:
            continue
        results.append({**record, 'start_chip': start, 'stop_chip_exclusive': stop,
                        'corrected_chip_decisions': sum(errors),
                        'maximum_errors_in_symbol': max(errors),
                        'input_domain': 'standard_hard_chips',
                        'rf_reception_proven_by_this_tool': False})
    return results


def _check_spc(samples_per_chip):
    if not isinstance(samples_per_chip, int) or samples_per_chip < 1:
        raise ValueError('A positive integer samples_per_chip is required')


def oqpsk_half_sine(chips, samples_per_chip=2):
    """Ideal baseband; chip=1 -> +1; I even/Q odd, Q delayed Tc=0.5 us.

    Each branch pulse spans 2*Tc, not Tc. Sample rate is ASSUMED to be
    2e6*samples_per_chip. The final pulse tail adds Tc beyond chip duration.
    """
    _check_spc(samples_per_chip)
    if not chips or set(chips) - {'0', '1'}:
        raise ValueError('Nonempty binary chip string required')
    pulse = [math.sin(math.pi * n / (2 * samples_per_chip))
             for n in range(2 * samples_per_chip)]
    result = [0j] * ((len(chips) + 1) * samples_per_chip)
    for index, chip in enumerate(chips):
        value = (1 if chip == '1' else -1) * (1 if index % 2 == 0 else 1j)
        start = index * samples_per_chip
        for n, weight in enumerate(pulse):
            result[start + n] += value * weight
    return result


def coherent_chip_decisions(iq, chip_count, samples_per_chip=2, start_sample=0,
                            phase_radians=0., cfo_cycles_per_sample=0.):
    """Matched half-sine chip decisions with PROVIDED timing and carrier.

    Absolute time n is used for phase/CFO correction. No acquisition, clock
    recovery, adaptive equalization, automatic DC/gain or spectral inversion.
    """
    _check_spc(samples_per_chip)
    if chip_count < 1 or start_sample < 0:
        raise ValueError('Positive chip_count and nonnegative start_sample required')
    if start_sample + (chip_count + 1) * samples_per_chip > len(iq):
        raise ValueError('Insufficient samples including final half-sine tail')
    if not all(math.isfinite(v) for v in (phase_radians, cfo_cycles_per_sample)):
        raise ValueError('Finite carrier parameters required')
    pulse = [math.sin(math.pi * n / (2 * samples_per_chip))
             for n in range(2 * samples_per_chip)]
    chips = []
    for index in range(chip_count):
        start = start_sample + index * samples_per_chip
        metric = 0.
        for n, weight in enumerate(pulse):
            absolute = start + n
            value = iq[absolute] * cmath.exp(-1j * (phase_radians
                       + 2 * math.pi * cfo_cycles_per_sample * absolute))
            if not (math.isfinite(value.real) and math.isfinite(value.imag)):
                raise ValueError('Finite I/Q samples required')
            metric += weight * (value.real if index % 2 == 0 else value.imag)
        chips.append('1' if metric > 0 else '0')
    return ''.join(chips)


def snapshot_budget(buffer_bytes=32768, bytes_per_complex=2, assumed_rate_hz=20_000_000):
    """Conditional upper bound for a full standard PPDU; excludes guard/tail."""
    if (buffer_bytes <= 0 or bytes_per_complex <= 0 or assumed_rate_hz <= 0
            or not math.isfinite(assumed_rate_hz) or buffer_bytes % bytes_per_complex):
        raise ValueError('Positive rate and whole complex sample count required')
    count = buffer_bytes // bytes_per_complex
    duration_us = count / assumed_rate_hz * 1e6
    psdu_limit = min(127, math.floor(duration_us / BYTE_AIRTIME_US) - 6)
    return {'buffer_bytes': buffer_bytes, 'bytes_per_complex_hypothesis': bytes_per_complex,
            'hypothesized_complex_count': count, 'assumed_rate_hz': assumed_rate_hz,
            'conditional_duration_us': duration_us,
            'conditional_max_psdu_bytes_without_guard': max(0, psdu_limit),
            'minimum_ack_ppdu_fits': duration_us >= 352,
            'known_12_byte_psdu_fits_without_guard': duration_us >= 576,
            'actual_sample_rate_hz': None, 'actual_capture_duration_us': None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    packet = sub.add_parser('ppdu', help='validate an exact PPDU hex string')
    packet.add_argument('hex')
    packet.add_argument('--expected-psdu')
    chip = sub.add_parser('chips', help='validate standard hard chips in an ASCII file')
    chip.add_argument('path', type=Path)
    chip.add_argument('--max-errors', type=int, choices=range(6), default=0)
    chip.add_argument('--expected-psdu')
    iq = sub.add_parser('coherent-iq', help='known-timing/known-carrier experiment only')
    iq.add_argument('path', type=Path, help='little-endian interleaved float32 I,Q file')
    iq.add_argument('--chips', type=int, required=True)
    iq.add_argument('--samples-per-chip', type=int, required=True)
    iq.add_argument('--start-sample', type=int, default=0)
    iq.add_argument('--phase-radians', type=float, default=0.)
    iq.add_argument('--cfo-cycles-per-sample', type=float, default=0.)
    iq.add_argument('--expected-psdu')
    args = parser.parse_args()
    try:
        expected = bytes.fromhex(args.expected_psdu) if args.expected_psdu is not None else None
        if args.command == 'ppdu':
            result = validate_ppdu(bytes.fromhex(args.hex), expected)
            result['rf_reception_proven_by_this_tool'] = False
        else:
            raw = args.path.read_bytes()
            if args.command == 'chips':
                chips = ''.join(raw.decode('ascii').split())
                max_errors = args.max_errors
            else:
                if len(raw) % 8:
                    raise ValueError('cf32le file must have whole I,Q pairs')
                samples = [complex(i, q) for i, q in struct.iter_unpack('<ff', raw)]
                chips = coherent_chip_decisions(samples, args.chips, args.samples_per_chip,
                          args.start_sample, args.phase_radians, args.cfo_cycles_per_sample)
                max_errors = 0
            frames = find_chip_frames(chips, max_errors, expected)
            result = {'input_sha256': hashlib.sha256(raw).hexdigest(),
                      'parameters': {k: str(v) if isinstance(v, Path) else v
                                     for k, v in vars(args).items()},
                      'valid_frames': frames, 'frame_count': len(frames),
                      'assumed_sample_rate_hz': (CHIP_RATE_HZ * args.samples_per_chip
                                                if args.command == 'coherent-iq' else None),
                      'sample_rate_hz': None, 'rf_reception_proven_by_this_tool': False}
            if not frames:
                print(json.dumps(result, indent=2))
                raise SystemExit(1)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, UnicodeError) as error:
        parser.exit(2, f'{error}\n')


if __name__ == '__main__':
    main()
