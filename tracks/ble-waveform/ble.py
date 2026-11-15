# SPDX-License-Identifier: GPL-2.0-only
"""Bounded offline LE 1M legacy advertising validator; no radio access.

Octets are packed LSB-first in transmission order, including returned CRC bytes.
Only ADV_IND, ADV_NONCONN_IND, SCAN_RSP and ADV_SCAN_IND are accepted. A valid
link-layer CRC does not authenticate an advertiser or validate its application.
"""
from collections import Counter

ACCESS_ADDRESS = bytes.fromhex('d6be898e')
PDU_NAMES = {0: 'ADV_IND', 2: 'ADV_NONCONN_IND', 4: 'SCAN_RSP', 6: 'ADV_SCAN_IND'}
MAX_BITS = 1_000_000


def bits_lsb(octets):
    return [(value >> bit) & 1 for value in octets for bit in range(8)]


def pack_lsb(bits):
    if len(bits) % 8 or any(b not in (0, 1) for b in bits):
        raise ValueError('Expected whole octets of binary bits')
    return bytes(sum(int(bits[i + j]) << j for j in range(8))
                 for i in range(0, len(bits), 8))


def whitening(bits, channel):
    """XOR PDU + CRC, resetting at PDU bit zero (Core 6.1 Vol 6 B 3.2)."""
    if channel not in (37, 38, 39):
        raise ValueError('Only primary advertising channels 37, 38, 39')
    if any(b not in (0, 1) for b in bits):
        raise ValueError('Expected binary bits')
    state, result = channel | 0x40, []
    for bit in bits:
        low = state & 1
        result.append(int(bit) ^ low)
        state >>= 1
        if low:
            state ^= 0x44
    return result


def crc24(pdu):
    """CRCInit 0x555555; left-shift register with polynomial low bits 0x65b.

    Input PDU octets LSB-first. Serialize register bits 23 down to 0, then pack
    each group of 8 LSB-first. No implicit zero extension or final XOR.
    """
    state = 0x555555
    for bit in bits_lsb(pdu):
        feedback = (state >> 23) ^ bit
        state = (state << 1) & 0xffffff
        if feedback:
            state ^= 0x65b
    return pack_lsb([(state >> i) & 1 for i in range(23, -1, -1)])


def validate_header(header):
    if len(header) != 2:
        raise ValueError('truncated_header')
    kind, length = header[0] & 15, header[1]
    if kind not in PDU_NAMES:
        raise ValueError('unsupported_pdu')
    # Bit 5 is ChSel for ADV_IND; bit 4 and RxAdd are RFU in this subset.
    allowed = 0x6f if kind == 0 else 0x4f
    if header[0] & ~allowed:
        raise ValueError('reserved_header_bits')
    if not 6 <= length <= 37:
        raise ValueError('invalid_legacy_length')
    return kind, length


def encode(pdu, channel):
    """Generate offline test bits only; this function has no transport."""
    _, length = validate_header(pdu[:2])
    if len(pdu) != 2 + length:
        raise ValueError('length_mismatch')
    return bits_lsb(b'\xaa' + ACCESS_ADDRESS) + whitening(bits_lsb(pdu + crc24(pdu)), channel)


def decode_at(bits, channel, offset=0):
    if offset < 0:
        raise ValueError('invalid_offset')
    if bits[offset:offset + 40] != bits_lsb(b'\xaa' + ACCESS_ADDRESS):
        raise ValueError('sync_mismatch')
    start = offset + 40
    if len(bits) < start + 16:
        raise ValueError('truncated_header')
    header = pack_lsb(whitening(bits[start:start + 16], channel))
    kind, length = validate_header(header)
    end = start + (2 + length + 3) * 8
    if len(bits) < end:
        raise ValueError('truncated_frame')
    body = pack_lsb(whitening(bits[start:end], channel))
    pdu, received_crc = body[:-3], body[-3:]
    if crc24(pdu) != received_crc:
        raise ValueError('crc_mismatch')
    return {'offset_bits': offset, 'end_bits': end, 'channel_index': channel,
            'pdu_type': PDU_NAMES[kind], 'pdu_hex': pdu.hex(),
            'advertiser_address_display': ':'.join(f'{b:02x}' for b in pdu[2:8][::-1]),
            'tx_address_random': bool(header[0] & 0x40), 'payload_length': length,
            'adv_data_hex': pdu[8:].hex(), 'crc_hex': received_crc.hex(),
            'framing_valid': True, 'crc_valid': True}


def scan_bits(bits, channel):
    """Require an exact 8-bit preamble AND 32-bit AA; no bit correction.

    A million-bit limit bounds external inputs. Each candidate has at most
    376 packet bits; no guessed padding or circular-buffer wrapping is used.
    """
    if len(bits) > MAX_BITS or any(b not in (0, 1) for b in bits):
        raise ValueError('Expected <= 1000000 binary bits')
    if channel not in (37, 38, 39):
        raise ValueError('Invalid advertising channel')
    stream, sync = bytes(bits), bytes(bits_lsb(b'\xaa' + ACCESS_ADDRESS))
    matches, rejects, candidates, pos = [], Counter(), 0, 0
    while (pos := stream.find(sync, pos)) >= 0:
        candidates += 1
        try:
            matches.append(decode_at(bits, channel, pos))
        except ValueError as error:
            rejects[str(error)] += 1
        pos += 1
    return {'sync_candidates': candidates, 'valid_frames': matches, 'rejections': dict(rejects)}
