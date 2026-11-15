#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect pinned source and ELF bytes offline; never execute the rtbt helper."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

TRACK = Path(__file__).resolve().parent
SYMBOLS = ('BthLoadFirmware', 'BthInitializeAsic', 'BTCFG_Initialise', 'LECFG_Initialise',
           'HCI_Read_Local_Version_Info_Command', 'HCI_Read_Local_Supported_Commands_Command',
           'HCI_Read_Local_Supported_Features_Command', 'HCI_LE_Read_Local_Supported_Features_Command',
           'BTCFG_ReadLocalVersionInformation', 'BTCFG_ReadLocalSupportedCommands',
           'BTCFG_ReadLocalSupportedFeatures', 'LECFG_ReadLocalSupportedFeatures')


def run(*args):
    return subprocess.check_output(args, text=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def audit():
    pins = json.loads((TRACK / 'sources.json').read_text())
    rows = []
    for source in pins['driver_sources']:
        checkout = TRACK / '.cache' / source['id']
        helper = checkout / 'tools/rtbt'
        for name, sha in source['files_sha256'].items():
            data = subprocess.check_output(['git', '-C', str(checkout), 'show', source['revision'] + ':' + name])
            if digest(data) != sha:
                raise ValueError('Pinned source bytes mismatch: ' + name)
        binary = helper.read_bytes()
        if digest(binary) != source['files_sha256']['tools/rtbt']:
            raise ValueError('Cached helper differs from pinned helper')
        # This offset is established by the pinned ELF .data section and FirmwareImage symbol.
        embedded = binary[0xf4320:0xf4320 + 40958]
        new = (checkout / 'tools/rt3298_new.bin').read_bytes()
        if digest(new) != source['files_sha256']['tools/rt3298_new.bin']:
            raise ValueError('Cached firmware differs from pinned file')
        rows.append(dict(source_id=source['id'], helper_sha256=digest(binary), helper_size=len(binary),
                         firmware_file_size=len(new), firmware_file_sha256=digest(new),
                         firmware_symbol_file_offset='0xf4320', firmware_symbol_size=40958,
                         embedded_symbol_sha256=digest(embedded),
                         embedded_replacement_span_sha256=digest(embedded[:40955]),
                         embedded_replacement_equals_new=embedded[:40955] == new,
                         embedded_ascii_strings=[m.decode('ascii') for m in re.findall(rb'[ -~]{5,}', embedded[-64:])],
                         elf_dynamic=run('readelf', '-d', str(helper))))
    loimu = TRACK / '.cache/loimu/tools/rtbt'
    return dict(evidence_class='static-source-and-binary-analysis', helper_executed=False,
                sources=rows, elf_header=run('readelf', '-h', str(loimu)),
                elf_sections=run('readelf', '-SW', str(loimu)),
                firmware_symbol=[line for line in run('nm', '-S', str(loimu)).splitlines() if 'FirmwareImage' in line],
                disassembly={s: run('objdump', '-d', '--no-show-raw-insn', '--disassemble=' + s, str(loimu)) for s in SYMBOLS})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    text = json.dumps(audit(), indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end='')


if __name__ == '__main__':
    main()
