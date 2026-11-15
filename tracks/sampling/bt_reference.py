# SPDX-License-Identifier: GPL-2.0-only
"""Known LE 1M advertising/DTM bits and ideal waveforms; no device transport."""
from dataclasses import dataclass
import math

import numpy as np

GUARD_SYMBOLS = 8
MODEL_SPS = 64
COMMAND_BITS = {0x2005: 204, 0x2006: 205, 0x2008: 207, 0x200a: 209,
                0x201e: 229, 0x201f: 230}


def advertised_commands(events):
    """Decode only a saved exact successful Read Local Supported Commands reply."""
    payloads = []
    for frame in events:
        raw = bytes.fromhex(frame)
        if len(raw) >= 7 and raw[:2] == b'\x04\x0e' and raw[4:6] == b'\x02\x10':
            if len(raw) != 71 or raw[2] != 68 or raw[6] != 0:
                raise ValueError('Expected exact successful 64-byte supported-command payload')
            payloads.append(raw[7:])
    if not payloads or any(p != payloads[0] for p in payloads):
        raise ValueError('Missing or conflicting saved supported-command reply')
    return {f'0x{opcode:04x}': bool(payloads[0][bit // 8] & (1 << (bit % 8)))
            for opcode, bit in COMMAND_BITS.items()}


def bits(data):
    return np.array([(byte >> bit) & 1 for byte in data for bit in range(8)], dtype=np.uint8)


def octets(sequence):
    sequence = np.asarray(sequence)
    if sequence.ndim != 1 or len(sequence) % 8 or not np.isin(sequence, (0, 1)).all():
        raise ValueError('Whole octets of binary bits required')
    return bytes(np.sum(sequence.reshape(-1, 8) * (1 << np.arange(8)), axis=1).astype(np.uint8))


def crc(data):
    state = 0x555555
    for bit in bits(data):
        feedback = (state >> 23) ^ int(bit)
        state = (state << 1) & 0xffffff
        if feedback:
            state ^= 0x65b
    return octets([(state >> pos) & 1 for pos in range(23, -1, -1)])


def whiten(sequence, channel):
    if channel not in (37, 38, 39):
        raise ValueError('Primary advertising channel 37, 38 or 39 required')
    state = channel | 0x40
    result = []
    for bit in sequence:
        result.append(int(bit) ^ (state & 1))
        feedback = state & 1
        state >>= 1
        if feedback:
            state ^= 0x44
    return np.array(result, dtype=np.uint8)


def prbs9(length):
    register = [1] * 9
    sequence = []
    for _ in range(length):
        sequence.append(register[-1])
        register = [register[4] ^ register[8]] + register[:-1]
    return np.array(sequence, dtype=np.uint8)


@dataclass(frozen=True)
class Reference:
    kind: str
    pdu: bytes
    channel: int | None = None

    def wire_bits(self):
        body = bits(self.pdu + crc(self.pdu))
        if self.kind == 'advertising':
            return np.r_[bits(bytes.fromhex('aad6be898e')), whiten(body, self.channel)]
        if self.kind == 'dtm':
            return np.r_[bits(bytes.fromhex('5529417671')), body]
        raise ValueError('Unknown reference type')

    def manifest(self):
        count = len(self.wire_bits())
        return {'kind': self.kind, 'pdu_hex': self.pdu.hex(), 'crc_hex': crc(self.pdu).hex(),
                'channel_index': self.channel, 'packet_bits': count,
                'duration_at_assumed_le1m_us': count,
                'dtm_nominal_interval_us': math.ceil((count + 249) / 625) * 625
                if self.kind == 'dtm' else None,
                'whitening': self.kind == 'advertising', 'symbol_rate_assumption_hz': 1_000_000}


def advertising(label='A', channel=38):
    names = {'A': b'RT3290-CAL-A-7f19', 'B': b'RT3290-CAL-B-c263'}
    if label not in names or channel not in (37, 38, 39):
        raise ValueError('Lab reference A/B and primary advertising channel required')
    # Lab-owned static random address; most significant address octet has bits 7:6=11.
    address = bytes.fromhex('9a78563412c0')
    ad = bytes([len(names[label]) + 1, 0x09]) + names[label]
    return Reference('advertising', bytes([0x42, 6 + len(ad)]) + address + ad, channel)


def dtm(length=16, payload_type=0):
    if not isinstance(length, int) or not 0 <= length <= 37 or payload_type not in (0, 1, 2):
        raise ValueError('Bounded legacy DTM length 0..37 and payload type 0..2 required')
    if payload_type == 0:
        payload = octets(prbs9(length * 8))
    else:
        payload = bytes([0x0f if payload_type == 1 else 0x55]) * length
    return Reference('dtm', bytes([payload_type, length]) + payload)


def validate_decisions(decisions, reference):
    """Validate observed bits independently of correlation amplitude/threshold."""
    expected = reference.wire_bits()
    result = {'framing_valid': False, 'crc_valid': False, 'known_pdu_match': False,
              'whole_packet_bit_errors': None}
    observed = np.asarray(decisions)
    if len(observed) != len(expected) or not np.isin(observed, (0, 1)).all():
        return result
    result['whole_packet_bit_errors'] = int(np.count_nonzero(observed != expected))
    if not np.array_equal(observed[:40], expected[:40]):
        return result
    body_bits = observed[40:]
    body = octets(whiten(body_bits, reference.channel) if reference.kind == 'advertising' else body_bits)
    pdu, received_crc = body[:-3], body[-3:]
    length = pdu[1]
    if reference.kind == 'advertising':
        valid_header = pdu[0] == 0x42 and 6 <= length <= 37
    else:
        valid_header = pdu[0] in (0, 1, 2) and 0 <= length <= 37
    result['framing_valid'] = bool(valid_header and len(pdu) == length + 2)
    result['crc_valid'] = bool(result['framing_valid'] and crc(pdu) == received_crc)
    result['known_pdu_match'] = pdu == reference.pdu
    return result


def model_phase(reference):
    """Ideal h=.5, BT=.5, four-symbol Gaussian truncation at 64 samples/symbol."""
    return model_phase_bits(reference.wire_bits())


def model_phase_bits(sequence):
    symbols = np.r_[np.zeros(GUARD_SYMBOLS), 2 * np.asarray(sequence, dtype=float) - 1,
                    np.zeros(GUARD_SYMBOLS)]
    nrz = np.repeat(symbols, MODEL_SPS)
    t = np.arange(-2 * MODEL_SPS, 2 * MODEL_SPS + 1) / MODEL_SPS
    kernel = np.exp(-2 * np.pi ** 2 * .5 ** 2 * t ** 2 / np.log(2))
    shaped = np.convolve(nrz, kernel / kernel.sum(), mode='same')
    # Phase at sample instants; the first increment spans [0,1/MODEL_SPS].
    phase = np.r_[0., np.cumsum(np.pi * .5 * shaped / MODEL_SPS)]
    return np.arange(len(phase)) / MODEL_SPS, phase


def hci_plan(reference, dtm_rf_channel=17):
    """Return reviewable H4 bytes, never send/open/import a device API."""
    def command(opcode, parameters):
        return (b'\x01' + opcode.to_bytes(2, 'little') + bytes([len(parameters)]) + parameters).hex()
    if reference.kind == 'dtm':
        if dtm_rf_channel not in (17, 18):
            raise ValueError('Planned RF channels restricted to nominal 2436/2438 MHz')
        start = command(0x201e, bytes([dtm_rf_channel, reference.pdu[1], reference.pdu[0]]))
        return {'mode': 'plan_only_no_transport', 'rf_center_nominal_mhz': 2402 + 2 * dtm_rf_channel,
                'start_h4_hex': start, 'stop_h4_hex': command(0x201f, b''),
                'maximum_planned_source_window_ms': 50,
                'supported_commands_and_successful_status_required': True}
    data = reference.pdu[8:]
    parameters = (b'\xa0\x00\xb0\x00' + bytes([3, 1, 0]) + bytes(6)
                  + bytes([1 << (reference.channel - 37), 0]))
    return {'mode': 'plan_only_no_transport', 'rf_center_nominal_mhz': {37: 2402, 38: 2426, 39: 2480}[reference.channel],
            'setup_h4_hex': [command(0x2005, reference.pdu[2:8]), command(0x2006, parameters),
                             command(0x2008, bytes([len(data)]) + data.ljust(31, b'\0'))],
            'start_h4_hex': command(0x200a, b'\x01'), 'stop_h4_hex': command(0x200a, b'\x00'),
            'requested_interval_min_ms': 100, 'requested_interval_max_ms': 110,
            'air_event_times_not_determined_by_hci_completion': True,
            'supported_commands_and_successful_status_required': True}
