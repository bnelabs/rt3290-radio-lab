#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a local preload library; never load it or execute the helper."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess

HERE = Path(__file__).resolve().parent
ORIGINAL_SHA256 = '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b'
FLAGS = ['-std=gnu11', '-O2', '-g', '-fPIC', '-shared', '-fno-builtin',
         '-fno-omit-frame-pointer', '-fno-optimize-sibling-calls',
         '-fno-tree-loop-distribute-patterns', '-Wall', '-Wextra', '-Werror',
         '-Wl,-z,relro,-z,now,-z,noexecstack', '-Wl,--no-undefined']


def fixture_marker(data):
    if data[:7] != bytes.fromhex('7f454c46020101'):
        raise ValueError('Expected little-endian ELF64 library')
    shoff = struct.unpack_from('<Q', data, 40)[0]
    size, count = struct.unpack_from('<HH', data, 58)
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, shoff + i * size) for i in range(count)]
    for section in sections:
        if section[1] != 11:  # dynamic symbols
            continue
        strings = sections[section[6]]
        names = data[strings[4]:strings[4] + strings[5]]
        for offset in range(section[4], section[4] + section[5], section[9]):
            name, _, _, index, address, length = struct.unpack_from('<IBBHQQ', data, offset)
            if names[name:names.find(b'\0', name)] == b'rtbt_bridge_fixture_mode':
                target = sections[index]
                start = target[4] + address - target[3]
                if length != 4:
                    raise ValueError('Unexpected build marker size')
                return struct.unpack_from('<I', data, start)[0]
    raise ValueError('Missing bridge build marker')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / '.cache/bridge.so')
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    command = ['cc', *FLAGS, '-o', str(args.output), str(HERE / 'preload.c')]
    subprocess.run(command, check=True)
    image = args.output.read_bytes()
    assert fixture_marker(image) == 0
    report = dict(evidence_class='offline-production-preload-build',
                  original_helper_sha256=ORIGINAL_SHA256, library_sha256=hashlib.sha256(image).hexdigest(),
                  fixture_build=False, native_helper_executed=False, hardware_accessed=False,
                  compiler=subprocess.check_output(['cc', '--version'], text=True).splitlines()[0],
                  command=command,
                  source_sha256={name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                                 for name in ('preload.c', 'policy.h')})
    manifest = args.output.with_suffix('.json')
    manifest.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
