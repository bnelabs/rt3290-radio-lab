# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic GFSK and bounded discriminator search; no RF calibration implied."""
import numpy as np
from ble import bits_lsb, scan_bits


def synthesize(bits, sps=8, cfo_hz=0, snr_db=None, seed=0, timing_samples=3,
               conjugate=False, h=0.5):
    """Ideal BT=.5 Gaussian filtered NRZ, h=.5 default, LE 1M model.

    Unit amplitude complex samples; SNR is per complex sample. Four-symbol
    Gaussian truncation, zero channel distortion, no clock drift or multipath.
    Timing is an integer leading offset, followed by 16 guard symbols.
    """
    if not isinstance(sps, int) or sps < 4 or sps > 80 or timing_samples < 0:
        raise ValueError('sps 4..80 and nonnegative timing required')
    symbols = np.r_[np.zeros(16), 2 * np.asarray(bits, dtype=float) - 1, np.zeros(16)]
    nrz = np.repeat(symbols, sps)
    t = np.arange(-2 * sps, 2 * sps + 1) / sps
    gaussian = np.exp(-2 * np.pi ** 2 * .5 ** 2 * t ** 2 / np.log(2))
    gaussian /= gaussian.sum()
    shaped = np.convolve(nrz, gaussian, mode='same')
    phase_step = (np.pi * h * shaped + 2 * np.pi * cfo_hz / 1e6) / sps
    x = np.exp(1j * np.cumsum(phase_step))
    x = np.r_[np.ones(timing_samples, dtype=complex), x]
    if conjugate:
        x = np.conj(x)
    if snr_db is not None:
        rng = np.random.default_rng(seed)
        x += 10 ** (-snr_db / 20) / np.sqrt(2) * (rng.normal(size=len(x)) + 1j * rng.normal(size=len(x)))
    return x


def demodulate(x, sps, channel, cfo_hypotheses_hz=(-150000, -75000, 0, 75000, 150000)):
    """Integrate phase differences, all integer timing phases, both signs.

    Assumes exactly sps samples per 1 us symbol. CFO is a finite grid (no
    adaptive carrier loop). No fractional timing/clock recovery, channel filter,
    amplitude gate, circular reconstruction, or packet bit-error correction.
    """
    x = np.asarray(x, dtype=complex)
    if x.ndim != 1 or len(x) > 100000 or not np.isfinite(x).all():
        raise ValueError('Expected <=100000 finite complex samples')
    if not isinstance(sps, int) or not 4 <= sps <= 80:
        raise ValueError('sps must be an integer in 4..80')
    if len(cfo_hypotheses_hz) > 21 or not all(np.isfinite(c) and abs(c) <= 500000 for c in cfo_hypotheses_hz):
        raise ValueError('CFO grid exceeds finite search bounds')
    delta = np.angle(x[1:] * np.conj(x[:-1]))
    sync = np.asarray(bits_lsb(bytes.fromhex('aad6be898e')), dtype=np.int8)
    matches, rejections = [], {}
    attempts = sync_candidates = 0
    best_sync_errors = len(sync)
    for timing in range(sps):
        count = (len(delta) - timing) // sps
        if count < len(sync):
            continue
        frequency = delta[timing:timing + count * sps].reshape(-1, sps).mean(axis=1)
        for cfo in cfo_hypotheses_hz:
            # Flipping sign after CFO correction covers a conjugated input too:
            # it requires the opposite-signed CFO grid entry.
            centered = frequency - 2 * np.pi * cfo / (sps * 1e6)
            for polarity in (1, -1):
                bits = (polarity * centered > 0).astype(np.uint8)
                attempts += 1
                # diagnostic Hamming distance; not used to relax acceptance.
                correlation = np.correlate(2 * bits.astype(np.int16) - 1, 2 * sync.astype(np.int16) - 1, 'valid')
                best_sync_errors = min(best_sync_errors, int((len(sync) - correlation.max()) // 2))
                result = scan_bits(bits.tolist(), channel)
                sync_candidates += result['sync_candidates']
                for key, value in result['rejections'].items():
                    rejections[key] = rejections.get(key, 0) + value
                for frame in result['valid_frames']:
                    matches.append(dict(frame, timing_phase_samples=timing,
                                        assumed_sps=sps, cfo_grid_hz=cfo,
                                        polarity=polarity,
                                        offset_assumed_samples=timing + frame['offset_bits'] * sps))
    # Keep frame payloads and their approximate starts; repeated advertisements
    # at distinct positions remain distinct. Timing/CFO duplicates are counted.
    unique = []
    for item in matches:
        if not any(item['pdu_hex'] == prior['pdu_hex'] and
                   abs(item['offset_assumed_samples'] - prior['offset_assumed_samples']) < 2 * sps for prior in unique):
            unique.append(item)
    return {'demodulation_attempts': attempts, 'sync_candidates': sync_candidates,
            'minimum_sync_bit_errors': best_sync_errors if attempts else None,
            'rejections': rejections, 'valid_frame_hypothesis_count': len(matches),
            'valid_frames': unique}
