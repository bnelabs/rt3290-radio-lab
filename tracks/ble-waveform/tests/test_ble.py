# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import random
import sys
import subprocess
import tempfile
import unittest

TRACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRACK))
from ble import ACCESS_ADDRESS, bits_lsb, pack_lsb, whitening, crc24, encode, scan_bits, decode_at
from gfsk import synthesize, demodulate
import numpy as np

VECTOR = json.loads((TRACK / 'known-vectors.json').read_text())
PDU = bytes.fromhex(VECTOR['pdu_hex'])
PUBLISHED = list(map(int, VECTOR['complete_packet_bits']))


class FramingTests(unittest.TestCase):
    def test_published_complete_vector(self):
        # Expected complete packet was transcribed from SIG, not our encoder.
        self.assertEqual(encode(PDU, 38), PUBLISHED)
        self.assertEqual(crc24(PDU).hex(), VECTOR['crc_hex'])
        frame = decode_at(PUBLISHED, 38)
        self.assertEqual(frame['pdu_hex'], PDU.hex())
        self.assertEqual(frame['advertiser_address_display'], 'c1:a2:a3:a4:a5:a6')
        self.assertEqual(frame['adv_data_hex'], '010203')
        self.assertEqual(len(PUBLISHED), 152)

    def test_published_whitening(self):
        for channel, expected in VECTOR['whitening_first_64'].items():
            self.assertEqual(''.join(map(str, whitening([0] * 64, int(channel)))), expected)
            bits = bits_lsb(PDU)
            self.assertEqual(whitening(whitening(bits, int(channel)), int(channel)), bits)
            stream = whitening([0] * 254, int(channel))
            self.assertEqual(stream[:127], stream[127:])

    def test_independent_polynomial_long_division(self):
        # Independent arithmetic model: append input to initial register, then
        # do GF(2) long division; avoids the streaming feedback implementation.
        rng = random.Random(3290)
        for length in range(8, 40):
            pdu = rng.randbytes(length)
            message = int(''.join(map(str, bits_lsb(pdu))), 2)
            dividend = (0x555555 << (8 * length)) ^ (message << 24)
            poly = (1 << 24) | 0x65b
            while dividend.bit_length() > 24:
                dividend ^= poly << (dividend.bit_length() - 25)
            out = pack_lsb([(dividend >> i) & 1 for i in range(23, -1, -1)])
            self.assertEqual(crc24(pdu), out)

    def test_every_single_bit_corruption_rejected(self):
        for index in range(len(PUBLISHED)):
            damaged = PUBLISHED.copy()
            damaged[index] ^= 1
            self.assertFalse(scan_bits(damaged, 38)['valid_frames'], index)

    def test_wrong_channel_bit_order_and_truncation(self):
        for channel in (37, 39):
            self.assertFalse(scan_bits(PUBLISHED, channel)['valid_frames'])
        msb = [b for i in range(0, len(PUBLISHED), 8) for b in PUBLISHED[i:i + 8][::-1]]
        for bad in (msb, PUBLISHED[1:], PUBLISHED[:-1], PUBLISHED[:55], [1 - b for b in PUBLISHED]):
            self.assertFalse(scan_bits(bad, 38)['valid_frames'])
        wrong_crc = PDU + bytes.fromhex('b52dd7')
        self.assertFalse(scan_bits(bits_lsb(b'\xaa' + ACCESS_ADDRESS) + whitening(bits_lsb(wrong_crc), 38), 38)['valid_frames'])

    def test_nonbyte_alignment_multiple_frames_and_bounds(self):
        stream = [1, 1, 0] + PUBLISHED + [0] * 7 + PUBLISHED
        result = scan_bits(stream, 38)
        self.assertEqual([f['offset_bits'] for f in result['valid_frames']], [3, 162])
        for channel in (37, 38, 39):
            for kind in (0, 2, 4, 6):
                for length in (6, 37):
                    pdu = bytes([kind, length]) + bytes(range(length))
                    self.assertEqual(decode_at(encode(pdu, channel), channel)['payload_length'], length)
        with self.assertRaises(ValueError):
            scan_bits([0] * 1000001, 38)
        with self.assertRaises(ValueError):
            scan_bits([2], 38)
        with self.assertRaises(ValueError):
            scan_bits(PUBLISHED, 0)

    def test_valid_crc_cannot_override_bad_header(self):
        for h0, length in ((0x42, 5), (0x42, 38), (0x52, 9), (0xc2, 9), (0x62, 9), (7, 9), (0x42, 255)):
            pdu = bytes([h0, length]) + bytes(length)
            bits = bits_lsb(b'\xaa' + ACCESS_ADDRESS) + whitening(bits_lsb(pdu + crc24(pdu)), 38)
            self.assertFalse(scan_bits(bits, 38)['valid_frames'])

    def test_seeded_random_false_frames(self):
        rng = random.Random(3290)
        random_bits = [rng.randrange(2) for _ in range(200000)]
        self.assertFalse(scan_bits(random_bits, 38)['valid_frames'])
        for _ in range(100):
            pdu = bytes([0x42, 9]) + rng.randbytes(9)
            crc = bytearray(crc24(pdu)); crc[0] ^= 1
            planted = bits_lsb(b'\xaa' + ACCESS_ADDRESS) + whitening(bits_lsb(pdu + crc), 38)
            result = scan_bits(planted, 38)
            self.assertEqual(result['rejections'], {'crc_mismatch': 1})


class WaveformTests(unittest.TestCase):
    def test_known_waveform_channels_noise_offset_timing_orientation(self):
        for channel in (37, 38, 39):
            for cfo in (-120000, 0, 120000):
                for conjugated in (False, True):
                    x = synthesize(encode(PDU, channel), sps=8, cfo_hz=cfo, snr_db=15,
                                   seed=channel, timing_samples=5, conjugate=conjugated)
                    frames = demodulate(x, 8, channel)['valid_frames']
                    self.assertTrue(any(f['pdu_hex'] == PDU.hex() for f in frames), (channel, cfo, conjugated))

    def test_published_waveform_at_corpus_rates(self):
        for sps in (20, 40, 80):
            x = synthesize(PUBLISHED, sps=sps, snr_db=18, seed=sps)
            self.assertEqual(demodulate(x, sps, 38)['valid_frames'][0]['pdu_hex'], PDU.hex())

    def test_waveform_crc_and_noise_rejection(self):
        corrupt = PUBLISHED.copy(); corrupt[110] ^= 1
        self.assertFalse(demodulate(synthesize(corrupt), 8, 38)['valid_frames'])
        self.assertFalse(demodulate(synthesize(PUBLISHED), 8, 37)['valid_frames'])
        rng = np.random.default_rng(3290)
        for _ in range(5):
            noise = rng.normal(size=2048) + 1j * rng.normal(size=2048)
            self.assertFalse(demodulate(noise, 8, 38)['valid_frames'])
        for x in (np.zeros(2048), np.ones(2048), np.tile([1, 1j, -1, -1j], 512)):
            self.assertFalse(demodulate(x, 8, 38)['valid_frames'])

    def test_quantized_interleaved_byte_insertion(self):
        # Tests only a synthetic signed-int8 I,Q packing and the shared layout
        # adapter; cannot establish the hardware uses this encoding.
        sys.path.insert(0, str(TRACK.parents[1]))
        from waveform_layout import layouts
        x = synthesize(PUBLISHED, sps=20, snr_db=18, seed=20)
        x = np.pad(x, (0, (-len(x)) % 2))
        lanes = np.empty(2 * len(x), dtype=np.int8)
        lanes[::2] = np.clip(np.rint(x.real * 60), -128, 127).astype(np.int8)
        lanes[1::2] = np.clip(np.rint(x.imag * 60), -128, 127).astype(np.int8)
        candidate = layouts(lanes.tobytes())['word_0123']
        self.assertEqual(demodulate(candidate, 20, 38)['valid_frames'][0]['pdu_hex'], PDU.hex())

    def test_cli_bits_and_candidate_iq(self):
        command = [sys.executable, str(TRACK / 'receive.py')]
        hex_packet = pack_lsb(PUBLISHED).hex()
        result = subprocess.run(command + ['bits', '--hex', hex_packet, '--channel', '38',
                                          '--expected-pdu', PDU.hex()], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['expected_pdu_match'])
        result = subprocess.run(command + ['bits', '--hex', hex_packet, '--channel', '37'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        with tempfile.TemporaryDirectory(dir=TRACK) as temp:
            path = Path(temp) / 'candidate.npy'
            np.save(path, synthesize(PUBLISHED))
            result = subprocess.run(command + ['iq', '--input', str(path), '--assumed-rate-hz', '8000000',
                                              '--channel', '38'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIsNone(json.loads(result.stdout)['source']['sample_rate_hz'])
            self.assertFalse(json.loads(result.stdout)['rt3290_reception_established'])

    def test_waveform_input_bounds(self):
        for x, sps in (([complex('nan')], 8), ([0] * 100001, 8), ([1] * 80, 0)):
            with self.assertRaises(ValueError):
                demodulate(x, sps, 38)


if __name__ == '__main__':
    unittest.main()
