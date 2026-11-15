#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare the fixed, reviewed state-preserving helper; never execute it."""
import argparse
import hashlib
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGINAL_SHA256 = '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b'
CANDIDATE_SHA256 = '3922a8eaa883ce58de402dc3273c6475d81957c2623cdf049f2b419e69b2775a'
PATCHES = ((0xa38a6, bytes.fromhex('48 c7 40 20 03 00 90 32')),
           (0xa38f6, bytes.fromhex('c6 80 6d ec 02 00 00')))
CANDIDATE = HERE / '.cache/rtbt-keep-asic-and-le'


def build_image(original):
    if hashlib.sha256(original).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('Original helper hash does not match the reviewed input')
    image = bytearray(original)
    for offset, before in PATCHES:
        if image[offset:offset + len(before)] != before:
            raise ValueError('Instruction preimage mismatch')
        image[offset:offset + len(before)] = b'\x90' * len(before)
    if hashlib.sha256(image).hexdigest() != CANDIDATE_SHA256:
        raise ValueError('Candidate hash does not match the reviewed image')
    return bytes(image)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare', action='store_true')
    args = parser.parse_args()
    report = dict(variant='keep-asic-and-le', source_sha256=ORIGINAL_SHA256,
                  candidate_sha256=CANDIDATE_SHA256, hardware_accessed=False,
                  helper_executed=False, firmware_changed=False,
                  patches=[dict(file_offset=hex(o), before=b.hex(' '),
                                after=(b'\x90' * len(b)).hex(' ')) for o, b in PATCHES])
    if args.prepare:
        image = build_image((HERE / '.cache/loimu/tools/rtbt').read_bytes())
        # An existing reviewed image may be reused; no input or different image is overwritten.
        if CANDIDATE.exists():
            if CANDIDATE.read_bytes() != image:
                raise ValueError('Existing candidate differs; refusing to overwrite')
        else:
            fd = os.open(CANDIDATE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
            with os.fdopen(fd, 'wb') as output:
                output.write(image)
        report['path'] = str(CANDIDATE)
        (HERE / '.cache/candidate-preparation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
