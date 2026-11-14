# SPDX-License-Identifier: GPL-2.0-only
"""Prepare a known local RT3290 image for analysis; no hardware access."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--source', type=Path, required=True)
args = parser.parse_args()
expected = json.loads((ROOT / 'firmware-manifest.json').read_text())
if args.source.suffix == '.zst':
    data = subprocess.check_output(['zstd', '-dc', str(args.source)])
else:
    data = args.source.read_bytes()
if len(data) != expected['bytes'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
    raise SystemExit('Firmware differs from the investigated image; refusing to apply fixed offsets.')
crc = 0xffff
for value in data[:-2]:
    crc ^= value
    for _ in range(8):
        crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
crc = ((crc & 255) << 8) | (crc >> 8)
if crc != int.from_bytes(data[-2:], 'big'):
    raise SystemExit('Firmware CRC mismatch')
lines = [':020000040000FA']
for address in range(0, len(data), 16):
    chunk = data[address:address + 16]
    record = bytes([len(chunk), address >> 8, address & 255, 0]) + chunk
    lines.append(':' + record.hex().upper() + f'{(-sum(record)) & 255:02X}')
lines.append(':00000001FF')
(ROOT / 'rt3290.bin').write_bytes(data)
(ROOT / 'rt3290.hex').write_text('\n'.join(lines) + '\n')
print(f'Prepared verified {len(data)}-byte firmware and Intel HEX; CRC 0x{crc:04x}.')
