# SPDX-License-Identifier: GPL-2.0-only
"""Offline RTBT LE descriptor and framing models; never access hardware."""
import struct

from esb import byte_bits, encode

ADV_ACCESS_ADDRESS = 0x8e89bed6
DTM_ACCESS_ADDRESS = 0x71764129


def sync_air_bits(access_address):
    if not 0 <= access_address < 2**32:
        raise ValueError('access address must fit 32 bits')
    return ''.join(f'{b:08b}'[::-1] for b in access_address.to_bytes(4, 'little'))


def air_address_for_ble_sync(access_address):
    bits = sync_air_bits(access_address)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, 32, 8))


def whitening_mask(channel_index, count):
    """BLE chronological-bit LFSR convention, checked against Core sample data."""
    if not 0 <= channel_index <= 39 or not 0 <= count <= 1024:
        raise ValueError('invalid channel or bit count')
    state, output = channel_index | 0x40, []
    for _ in range(count):
        bit = state & 1
        output.append(str(bit))
        if bit:
            state ^= 0x88
        state >>= 1
    return ''.join(output)


def dtm_channel_to_logical(channel):
    """Mirror the pinned ConvertRFChannelToChannelIdx only for validated 0..39."""
    if not isinstance(channel, int) or not 0 <= channel <= 39:
        raise ValueError('HCI Rx_Channel must be 0..39')
    if channel == 0:
        return 37
    if channel <= 11:
        return channel - 1
    if channel == 12:
        return 38
    if channel <= 38:
        return channel - 2
    return 39


def nrf_to_dtm_channel(nrf_channel):
    """Exact center overlap on the standard LE 2 MHz grid, not analog tolerance."""
    if not isinstance(nrf_channel, int) or not 0 <= nrf_channel <= 125:
        raise ValueError('nRF channel must be 0..125')
    if nrf_channel % 2 or not 2 <= nrf_channel <= 80:
        return None
    return (nrf_channel - 2) // 2


def parse_le_rxbi(raw):
    """Pinned little-endian 16-byte LE_RXBI layout; descriptor, not raw RF bits.

    Rssi/Lna stay raw fields. No dBm calibration or physical units are inferred.
    CRC is the controller's BLE error flag, never an ESB CRC verification.
    """
    if len(raw) != 16:
        raise ValueError('LE RXBI must contain exactly 16 bytes')
    w0, w1, w2, w3 = struct.unpack('<4I', raw)
    return {'length_reported': w0 & 0xfff, 'packet_type': (w0 >> 12) & 15,
            'adv_tag': bool(w0 & (1 << 16)), 'crc_error_reported': bool(w0 & (1 << 24)),
            'advertising': bool(w0 & (1 << 25)), 'ch_sel_raw': (w0 >> 29) & 3,
            'queue_select': (w0 >> 31) & 1, 'channel_raw': w1 & 127,
            'logical_link_index': (w1 >> 8) & 31, 'intraslot_counter_raw': (w1 >> 16) & 2047,
            'bt_clock_raw': w2 & 0xfffffff, 'rssi_raw': w3 & 255,
            'lna_raw': (w3 >> 8) & 3, 'baseband_ack_raw': (w3 >> 12) & 15,
            'pdu_header_raw': w3 >> 16}


def projected_esb_header(address, payload, pid=0, no_ack=True, *, access_address=DTM_ACCESS_ADDRESS,
                         whiten_channel=None):
    """Hypothetical BLE interpretation after EXACT 4-byte sync matching.

    This is a bit algebra counterexample, not a hardware receiver simulation.
    Enabling whitening models BLE de-whitening of an unwhitened ESB body.
    """
    if len(address) != 4:
        raise ValueError('projection requires exactly four ESB address bytes')
    frame = encode(address, payload, pid, no_ack, 16)
    body = frame[40:]
    if len(body) < 16:
        raise ValueError('not enough bits for a hypothetical BLE header')
    if whiten_channel is not None:
        mask = whitening_mask(whiten_channel, len(body))
        body = ''.join(str(int(a) ^ int(b)) for a, b in zip(body, mask))
    # BLE octets are transmitted least-significant bit first; ESB bytes are MSB first.
    header = bytes(int(body[i:i + 8][::-1], 2) for i in (0, 8))
    return {'evidence_kind': 'hypothetical-bit-projection-not-RF-reception',
            'address_air_hex': address.hex(), 'esb_payload_hex': payload.hex(),
            'sync_matches': byte_bits(address) == sync_air_bits(access_address),
            'access_address_numeric': f'{access_address:08x}', 'dewhitening_channel_assumed': whiten_channel,
            'hypothetical_ble_header_hex': header.hex(), 'low_header_type_nibble': header[0] & 15,
            'hypothetical_legacy_scan_length': header[1] & 63,
            'hypothetical_test_length_octet': header[1], 'esb_bits_after_sync': len(frame) - 40,
            'esb_bits_after_sync_mod_8': (len(frame) - 40) % 8,
            'physical_demodulation_or_dma_delivery_proven': False}
