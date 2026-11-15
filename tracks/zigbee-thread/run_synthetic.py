# SPDX-License-Identifier: GPL-2.0-only
"""Reproduce synthetic chips/IQ controls; writes only this track's artifacts."""
import cmath
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import struct

from phy802154 import (bytes_to_chips, coherent_chip_decisions, find_chip_frames,
                      make_ppdu, oqpsk_half_sine)

TRACK = Path(__file__).resolve().parent
SEED = 3290154
MAC = bytes.fromhex('418801cdabffff40e85a')


def packed(samples):
    return b''.join(struct.pack('<ff', s.real, s.imag) for s in samples)


def main():
    ppdu = make_ppdu(MAC)
    chips = bytes_to_chips(ppdu)
    spc, start, phase, cfo = 5, 19, .58, .007
    rng = random.Random(SEED)
    base = [0j] * start + oqpsk_half_sine(chips, spc)
    received = []
    for n, value in enumerate(base):
        noise = .08 * complex(rng.gauss(0, 1), rng.gauss(0, 1))
        scaled = (value * cmath.exp(1j * (phase + 2 * math.pi * cfo * n)) + noise) * 60
        received.append(complex(round(scaled.real), round(scaled.imag)))
    iq_raw = packed(received)
    # Exercise exactly the cf32le storage path accepted by the CLI.
    restored = [complex(i, q) for i, q in struct.iter_unpack('<ff', iq_raw)]
    recovered = coherent_chip_decisions(restored, len(chips), spc, start, phase, cfo)
    positive = find_chip_frames(recovered, expected_psdu=ppdu[6:])
    if len(positive) != 1 or recovered != chips:
        raise RuntimeError('Synthetic positive control failed')
    wrong_fcs = ppdu[:-1] + bytes([ppdu[-1] ^ 1])
    negatives = {
        'valid_chips_bad_fcs': bytes_to_chips(wrong_fcs),
        'preamble_repetition_without_sfd': bytes_to_chips(b'\x00' * 64),
        'wrong_carrier_parameters': coherent_chip_decisions(restored, len(chips), spc, start),
    }
    size = len(oqpsk_half_sine(chips, spc))
    for name, samples in (
        ('constant_iq', [1 + 1j] * size),
        ('single_tone', [cmath.exp(.17j * n) for n in range(size)]),
        ('white_noise', [complex(rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(size)]),
    ):
        negatives[name] = coherent_chip_decisions(samples, len(chips), spc)
    controls = {}
    for name, bits in negatives.items():
        found = find_chip_frames(bits)
        if found:
            raise RuntimeError(f'Synthetic negative control produced valid frames: {name}')
        controls[name] = {'input_chip_sha256': hashlib.sha256(bits.encode()).hexdigest(),
                          'frame_count': len(found)}
    cache = TRACK / '.cache'
    cache.mkdir(exist_ok=True)
    (cache / 'known-packet.cf32le').write_bytes(iq_raw)
    examples = TRACK / 'examples'
    examples.mkdir(exist_ok=True)
    (examples / 'known-packet.chips').write_text(chips + '\n')
    output = {
        'schema': 'zigbee-thread-synthetic-controls-v1',
        'evidence_kind': 'generated signal with PROVIDED carrier and timing; no RT3290 input',
        'python_version': platform.python_version(), 'seed': SEED,
        'parameters': {'samples_per_chip': spc, 'assumed_sample_rate_hz': spc * 2_000_000,
                       'start_sample': start, 'phase_radians': phase,
                       'cfo_cycles_per_sample': cfo, 'noise_component_sigma': .08,
                       'scale_and_integer_quantization': 60},
        'mac_without_fcs_hex': MAC.hex(), 'ppdu_hex': ppdu.hex(),
        'psdu_hex': ppdu[6:].hex(), 'chip_count': len(chips),
        'iq_cf32le_sha256': hashlib.sha256(iq_raw).hexdigest(),
        'ascii_chip_sha256': hashlib.sha256((chips + '\n').encode()).hexdigest(),
        'positive_frames': positive, 'negative_controls': controls,
        'wrong_known_content_frame_count': len(find_chip_frames(recovered, expected_psdu=b'wrong')),
        'actual_rt3290_sample_rate_hz': None, 'rt3290_reception_demonstrated': False,
        'source_sha256': {name: hashlib.sha256((TRACK / name).read_bytes()).hexdigest()
                          for name in ('run_synthetic.py', 'phy802154.py')},
        'reproduce': 'python3 tracks/zigbee-thread/run_synthetic.py',
    }
    destination = TRACK / 'results/synthetic-controls.json'
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(output, indent=2) + '\n')
    print(f'SYNTHETIC ONLY: {len(positive)} known-content frame; {len(controls)} negatives rejected')


if __name__ == '__main__':
    main()
