#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Generate original deterministic synthetic pcapng controls, never RF samples."""
import argparse
from pathlib import Path
import struct
import zlib


def packet(*, fcs=True, bad_flag=False, corrupt=False, body=None, fc=0x00e0, fragment=0):
    # Known synthetic 20 MHz, SU, Nc=1, Nr=2, Ng=1, codebook=0,
    # first/only report segment; 52 * (4+2) bits = 39 angle bytes.
    if body is None:
        body = b"\x15\x00\x08\x80\x00\x20" + bytes(range(39))
    addresses = bytes.fromhex("020000000001020000000002020000000001")
    frame = struct.pack("<HH", fc, 0) + addresses + struct.pack("<H", fragment) + body
    if fcs:
        frame += struct.pack("<I", zlib.crc32(frame))
    if corrupt:
        frame = frame[:-1] + bytes([frame[-1] ^ 1])
    # TSFT, flags, rate, channel, signal. All alignments relative to header start.
    flags = (0x10 if fcs else 0) | (0x40 if bad_flag else 0)
    header = struct.pack("<BBHIQBBHHb", 0, 0, 23, 0x2f, 123456, flags, 12, 2412, 0x00c0, -55)
    return header + frame


def pcapng(packets, endian="<"):
    def block(kind, data):
        data += bytes((-len(data)) % 4)
        size = len(data) + 12
        return struct.pack(endian + "II", kind, size) + data + struct.pack(endian + "I", size)
    result = block(0x0a0d0d0a, struct.pack(endian + "IHHq", 0x1a2b3c4d, 1, 0, -1))
    result += block(1, struct.pack(endian + "HHI", 127, 0, 65535))
    for index, data in enumerate(packets):
        result += block(6, struct.pack(endian + "IIIII", 0, 0, index * 1000000, len(data), len(data)) + data)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_bytes(pcapng([packet(), packet(corrupt=True), packet(fcs=False),
                                    packet(bad_flag=True), packet(fragment=1),
                                    packet(body=b"\x15\x00\x08\x80\x00\x20")]))


if __name__ == "__main__":
    main()
