# SPDX-License-Identifier: GPL-2.0-only
"""Optional source audit; cached files suffice, --fetch opts into downloads.

External implementation files are data for independent comparisons. No
third-party source is imported, executed, compiled or committed by this tool.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
from urllib.request import Request, urlopen

from phy802154 import CHIP_STRINGS, fcs

TRACK = Path(__file__).resolve().parent
CACHE = TRACK / '.cache'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true', help='download missing pinned sources to .cache/')
    args = parser.parse_args()
    refs = json.loads((TRACK / 'sources.json').read_text())['sources']
    cache = {}
    CACHE.mkdir(exist_ok=True)
    for source in refs:
        path = CACHE / source['file']
        if not path.exists() and args.fetch:
            request = Request(source['url'], headers={'User-Agent': 'rt3290-zigbee-offline-research'})
            with urlopen(request, timeout=45) as response:
                raw = response.read()
            if hashlib.sha256(raw).hexdigest() != source['sha256']:
                raise ValueError(f'Downloaded source does not match pinned SHA-256: {source["id"]}')
            path.write_bytes(raw)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != source['sha256']:
            raise ValueError(f'Cached source SHA-256 mismatch: {source["id"]}')
        if source['git_blob_sha']:
            actual = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
            if actual != source['git_blob_sha']:
                raise ValueError(f'Git blob SHA mismatch: {source["id"]}')
            cache[source['id']] = raw.decode('utf-8')
    # Poppler preserves the PDF's table; the web search rendering transcribed
    # several chip strings incorrectly. Compare against the pinned PDF itself.
    pdf_text = subprocess.check_output(['pdftotext', '-layout', str(CACHE / 'cc2420.pdf'), '-'], text=True)
    table = re.findall(r'^\s*(\d+)\s+([01]{32})\s*$', pdf_text, re.M)
    if table != [(str(n), bits) for n, bits in enumerate(CHIP_STRINGS)]:
        raise ValueError('TI PDF table does not match all sixteen C0-first chip strings')
    if 'diag frame 0200ffc0ba' not in cache['openthread-diags']:
        raise ValueError('Independent ACK vector missing from pinned diagnostics reference')
    # Exercise bitwise CRC against the independently supplied 256-entry
    # reflected table in OpenThread's actual simulated radio implementation.
    c_table = cache['openthread-radio'].split('sFcsTable[256] = {', 1)[1].split('};', 1)[0]
    values = [int(x, 16) for x in re.findall(r'0x[0-9a-fA-F]+', c_table)]
    if len(values) != 256:
        raise ValueError('Expected 256 OpenThread FCS table entries')
    rng = random.Random(154)
    inputs = [b'', b'123456789'] + [bytes([n]) for n in range(256)]
    inputs += [bytes(rng.randrange(256) for _ in range(n)) for n in range(2, 126)]
    for data in inputs:
        crc = 0
        for byte in data:
            crc = (crc >> 8) ^ values[(crc ^ byte) & 255]
        if fcs(data) != crc.to_bytes(2, 'little'):
            raise ValueError('CRC mismatch against independent OpenThread table')
    vectors = json.loads((TRACK / 'vectors.json').read_text())
    for frame in vectors['frames']:
        if frame['source_id'] == 'scapy-vectors':
            literal = re.search(r'^' + frame['id'] + r' = (b".*")$', cache['scapy-vectors'], re.M)[1]
            if ast.literal_eval(literal).hex() != frame['psdu_hex']:
                raise ValueError('Scapy source vector differs from stored fixture')
    if 'different than the O-QPSK chip sequence' not in cache['gr-packet-sink']:
        raise ValueError('FM versus O-QPSK representation distinction missing')
    for term in ("vector: '[0, sin(pi/4), 1, sin(3*pi/4)]'", "delay: '2'"):
        if term not in cache['gr-oqpsk']:
            raise ValueError('Half-sine/Q-delay reference changed')
    output = {
        'schema': 'zigbee-thread-source-check-v1',
        'sources_verified': [{key: value for key, value in s.items() if key != 'supports'} for s in refs],
        'ti_mapping_words_checked': len(table), 'external_serialized_psdu_vectors_checked': len(vectors['frames']),
        'independent_openthread_table_crc_comparisons': len(inputs),
        'fm_mapping_is_not_standard_oqpsk_mapping': True,
        'rf_reception_claimed': False,
        'reproduce_cached': 'python3 tracks/zigbee-thread/check_sources.py',
        'reproduce_download': 'python3 tracks/zigbee-thread/check_sources.py --fetch',
        'source_sha256': {name: hashlib.sha256((TRACK / name).read_bytes()).hexdigest()
                          for name in ('check_sources.py', 'phy802154.py', 'sources.json', 'vectors.json')},
    }
    destination = TRACK / 'results/source-check.json'
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(output, indent=2) + '\n')
    print(f'Checked {len(refs)} pinned sources, {len(table)} chip words, {len(inputs)} CRC comparisons and 4 external PSDUs')


if __name__ == '__main__':
    main()
