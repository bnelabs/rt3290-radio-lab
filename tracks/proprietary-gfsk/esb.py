# SPDX-License-Identifier: GPL-2.0-only
"""Bounded nRF24L01+ ESB/DPL hard-bit framing; no radio or sample demodulation.

Address bytes are in on-air order, each MSB first. CRC is MSB first, initialized
all ones, no reflection/final xor, over address + all 9 PCF bits + payload.
Static-length ESB, legacy ShockBurst, clones, and address discovery are excluded.
"""
import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path

MAX_BITS = 1_048_576
MAX_TEXT_BYTES = 2 * MAX_BITS
MAX_HITS = 256


def clean_bits(text):
    if len(text) > MAX_TEXT_BYTES:
        raise ValueError('bit text exceeds bounded input size')
    bits = ''.join(text.split())
    if len(bits) > MAX_BITS or any(b not in '01' for b in bits):
        raise ValueError('expected at most 1048576 binary digits and whitespace')
    return bits


def byte_bits(data):
    return ''.join(f'{b:08b}' for b in data)


def check_address(address):
    if not isinstance(address, bytes) or len(address) not in (3, 4, 5):
        raise ValueError('address must be 3, 4 or 5 on-air bytes')


def crc_bits(bits, width=16):
    if width not in (8, 16):
        raise ValueError('CRC width must be 8 or 16')
    if any(b not in '01' for b in bits):
        raise ValueError('CRC input must contain binary digits only')
    polynomial = {8: 0x07, 16: 0x1021}[width]
    value = mask = (1 << width) - 1
    for bit in bits:
        feedback = (value >> (width - 1)) ^ int(bit)
        value = (value << 1) & mask
        if feedback:
            value ^= polynomial
    return value


def encode(address, payload, pid=0, no_ack=False, crc_width=16):
    """Construct a synthetic DPL frame, including a possibly empty ACK shape."""
    check_address(address)
    if not isinstance(payload, bytes) or len(payload) > 32:
        raise ValueError('payload must be 0..32 bytes')
    if not isinstance(pid, int) or not 0 <= pid < 4:
        raise ValueError('PID must be 0..3')
    if no_ack not in (False, True):
        raise ValueError('NO_ACK must be boolean')
    body = byte_bits(address) + f'{len(payload):06b}{pid:02b}{int(no_ack):01b}' + byte_bits(payload)
    preamble = '10101010' if address[0] & 0x80 else '01010101'
    return preamble + body + f'{crc_bits(body, crc_width):0{crc_width}b}'


@dataclass(frozen=True)
class Frame:
    bit_offset: int
    bit_length: int
    address_air_hex: str
    payload_hex: str
    pid: int
    no_ack: bool
    crc_width: int
    crc_hex: str
    expected_payload_match: bool | None


def decode_at(bits, offset, address, crc_width=16, expected_payload=None):
    """Return a complete CRC-valid frame, or raise ValueError. Input is hard bits."""
    check_address(address)
    if crc_width not in (8, 16) or offset < 0:
        raise ValueError('invalid CRC width or offset')
    if len(bits) > MAX_BITS or any(b not in '01' for b in bits):
        raise ValueError('invalid or excessive hard-bit input')
    return _decode_at(bits, offset, address, crc_width, expected_payload)


def _decode_at(bits, offset, address, crc_width, expected_payload):
    prefix = ('10101010' if address[0] & 0x80 else '01010101') + byte_bits(address)
    if not bits.startswith(prefix, offset):
        raise ValueError('preamble or known address mismatch')
    pcf_start = offset + len(prefix)
    pcf = bits[pcf_start:pcf_start + 9]
    if len(pcf) != 9:
        raise ValueError('truncated PCF')
    length = int(pcf[:6], 2)
    if length > 32:
        raise ValueError('DPL length exceeds 32; static-length mode is unsupported')
    payload_start = pcf_start + 9
    crc_start = payload_start + length * 8
    end = crc_start + crc_width
    if end > len(bits):
        raise ValueError('truncated frame')
    body = bits[offset + 8:crc_start]
    received_crc = int(bits[crc_start:end], 2)
    if crc_bits(body, crc_width) != received_crc:
        raise ValueError('CRC mismatch')
    payload = bytes(int(bits[i:i + 8], 2) for i in range(payload_start, crc_start, 8))
    return Frame(offset, end - offset, address.hex(), payload.hex(), int(pcf[6:8], 2),
                 pcf[8] == '1', crc_width, f'{received_crc:0{crc_width // 4}x}',
                 None if expected_payload is None else payload == expected_payload)


def scan(text, address, crc_width=16, expected_payload=None, max_hits=MAX_HITS):
    """Find known-address frames at arbitrary bit offsets; no polarity guessing.

    Returns frames plus whether the result was capped. A content mismatch remains
    visible as a CRC-valid frame with expected_payload_match=False.
    """
    bits = clean_bits(text)
    check_address(address)
    if crc_width not in (8, 16) or not 1 <= max_hits <= MAX_HITS:
        raise ValueError('invalid CRC width or hit limit')
    prefix = ('10101010' if address[0] & 0x80 else '01010101') + byte_bits(address)
    frames, offset = [], 0
    while (offset := bits.find(prefix, offset)) >= 0:
        try:
            frame = _decode_at(bits, offset, address, crc_width, expected_payload)
        except ValueError:
            pass
        else:
            if len(frames) == max_hits:
                return frames, True
            frames.append(frame)
        offset += 1
    return frames, False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bits', type=Path, help='ASCII hard bits (0/1, whitespace allowed)')
    parser.add_argument('--address-air', required=True, help='3..5 address bytes in on-air hex order')
    parser.add_argument('--crc-width', type=int, choices=(8, 16), default=16)
    parser.add_argument('--expect-payload', help='exact expected payload hex, including empty string')
    parser.add_argument('--invert', action='store_true', help='explicitly invert hard-bit polarity')
    args = parser.parse_args()
    try:
        with args.bits.open('rb') as handle:
            raw = handle.read(MAX_TEXT_BYTES + 1)
        bits = clean_bits(raw.decode('ascii'))
        if args.invert:
            bits = bits.translate(str.maketrans('01', '10'))
        expected = None if args.expect_payload is None else bytes.fromhex(args.expect_payload)
        if expected is not None and len(expected) > 32:
            raise ValueError('expected payload exceeds 32 bytes')
        frames, capped = scan(bits, bytes.fromhex(args.address_air), args.crc_width, expected)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({'evidence_kind': 'offline-hard-bit-input',
                      'input_sha256': hashlib.sha256(raw).hexdigest(),
                      'input_bits': len(bits), 'inverted': args.invert,
                      'sample_rate_hz': None, 'physical_iq_layout': None,
                      'protocol_reception_on_rt3290_demonstrated': False,
                      'results_capped': capped, 'frames': [asdict(f) for f in frames]}, indent=2))
    return 0 if any(f.expected_payload_match is not False for f in frames) else 1


if __name__ == '__main__':
    raise SystemExit(main())
