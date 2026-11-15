# SPDX-License-Identifier: GPL-2.0-only
"""Build/run a pinned independent C decoder offline, using only synthetic bits.

First populate .cache using fetch_references.py. No network/radio operations
occur here. External implementation is never imported into project code.
"""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess

from esb import clean_bits, decode_at, encode

TRACK = Path(__file__).resolve().parent


def main():
    sources = json.loads((TRACK / 'references.json').read_text())['sources']
    source = next(s for s in sources if s['id'] == 'independent-c-decoder')
    src = TRACK / '.cache' / source['cache_name']
    if hashlib.sha256(src.read_bytes()).hexdigest() != source['sha256']:
        raise SystemExit('Independent source SHA-256 mismatch')
    binary = TRACK / '.cache/nrf-decoder'
    compiler = subprocess.run(['cc', '--version'], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    build = subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-o', str(binary), str(src)],
                           capture_output=True, text=True, check=True, timeout=30)
    cases = []
    vectors = json.loads((TRACK / 'vectors.json').read_text())['vectors']
    for vector in vectors:
        cases.append((vector['id'], bytes.fromhex(vector['address_air_hex']), vector['crc_width'],
                      bytes.fromhex(vector['payload_hex']), clean_bits(vector['bits'])))
    # Also test both preambles and maximum size, beyond the published examples.
    for address in (bytes.fromhex(h) for h in ('c2a739', '42a739', 'c2a739d4', '42a739d4', 'c2a739d46b', '42a739d46b')):
        for width in (8, 16):
            for length in (0, 1, 4, 32):
                payload = bytes((i * 71 + 3) % 256 for i in range(length))
                cases.append((f'synthetic-{address.hex()}-{width}-{length}', address, width, payload,
                              encode(address, payload, length % 4, bool(length % 2), width)))
    results = []
    for name, address, width, payload, bits in cases:
        args = [str(binary), '--spb', '2', '--sz-addr', str(len(address)), '--dyn-lengths',
                '--filter-addr', address.hex(), '--disp', 'verbose', '--dump-payload', 'all']
        if width == 16:
            args.append('--crc16')
        # C decoder buffers a maximum-size packet before examining it: pad AFTER
        # the frame and pass binary 0/1 bytes, two samples per bit, never ASCII.
        stream = bytes(int(b) for b in ('0000000' + bits + '0' * 512) for _ in range(2))
        proc = subprocess.run(args, input=stream, capture_output=True, check=True, timeout=5)
        if proc.stdout != payload or b'(ok)' not in proc.stderr:
            raise RuntimeError(f'{name}: reference mismatch: {proc.stdout!r} {proc.stderr!r}')
        # Corrupt final CRC bit and require reference rejection, even empty ACK.
        broken = bits[:-1] + str(1 - int(bits[-1]))
        negative_stream = bytes(int(b) for b in ('0000000' + broken + '0' * 512) for _ in range(2))
        neg = subprocess.run(args, input=negative_stream, capture_output=True, check=True, timeout=5)
        if neg.stdout or b'(ok)' in neg.stderr:
            raise RuntimeError(f'{name}: reference accepted CRC corruption')
        frame = decode_at(bits, 0, address, width, payload)
        results.append({'id': name, 'input_hard_bits_sha256': hashlib.sha256(bits.encode()).hexdigest(),
                        'frame': asdict(frame), 'independent_decoder_agrees': True,
                        'independent_decoder_rejects_crc_flip': True})
    result = {'evidence_kind': 'offline-published-vectors-and-synthetic-hard-bits',
              'source_sha256': source['sha256'], 'source_commit': source['commit'],
              'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(), 'compiler': compiler,
              'compile_warnings': build.stderr, 'cases': results,
              'source_files': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
                               (TRACK / 'esb.py', TRACK / 'crosscheck.py', TRACK / 'vectors.json')},
              'case_count': len(results), 'new_live_reception': False,
              'reproduce': 'python3 tracks/proprietary-gfsk/crosscheck.py'}
    (TRACK / 'results/crosscheck.json').write_text(json.dumps(result, indent=2) + '\n')
    print(f'Independent C decoder agrees on {len(results)} frames and rejects {len(results)} CRC flips.')


if __name__ == '__main__':
    main()
