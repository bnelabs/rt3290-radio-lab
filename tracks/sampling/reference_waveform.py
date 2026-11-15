# SPDX-License-Identifier: GPL-2.0-only
"""Generate OFFLINE reference-source files; never tune or transmit anything."""
import hashlib
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REFERENCE_RATE = 20_000_000
CHIP_RATE = 2_000_000
OFFSETS = (137_000, 383_000, 911_000)


def waveforms():
    n = np.arange(REFERENCE_RATE // 100)  # 10 ms; each CW loops at an integer number of cycles.
    result = {f'tone_{f}': .4 * np.exp(2j * np.pi * f * n / REFERENCE_RATE) for f in OFFSETS}
    chips = 2 * np.random.Generator(np.random.PCG64(329015)).integers(0, 2, 2047) - 1
    result['marker_bpsk'] = .4 * np.repeat(chips, REFERENCE_RATE // CHIP_RATE).astype(complex)
    return result, chips


def main():
    directory = HERE / '.cache/reference-waveforms'
    directory.mkdir(parents=True, exist_ok=True)
    generated, chips = waveforms()
    files = {}
    for name, x in generated.items():
        raw = x.astype('<c8').tobytes()
        path = directory / (name + '.cf32')
        path.write_bytes(raw)
        files[path.name] = {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
                            'complex_samples': len(x)}
    chip_raw = np.asarray(chips, dtype=np.int8).tobytes()
    (directory / 'marker-chips.s8').write_bytes(chip_raw)
    files['marker-chips.s8'] = {'bytes': len(chip_raw), 'sha256': hashlib.sha256(chip_raw).hexdigest()}
    manifest = {
        'evidence_kind': 'synthetic_reference_source_files_not_radio_reception',
        'reference_generator_sample_rate_assumption_hz': REFERENCE_RATE,
        'rt3290_sample_rate_hz': None, 'encoding': 'little-endian float32 real then imaginary',
        'tone_offsets_hz': OFFSETS, 'marker_chip_rate_hz': CHIP_RATE,
        'marker_chip_count': len(chips), 'marker_rng': 'NumPy PCG64 seed 329015',
        'pulse_shape': 'rectangular; reference source must document any reconstruction filtering',
        'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'numpy_version': np.__version__, 'files': files,
    }
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
