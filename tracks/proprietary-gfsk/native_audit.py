# SPDX-License-Identifier: GPL-2.0-only
"""Read-only static RTBT audit and synthetic compatibility models.

Only git-show, nm and objdump are invoked. Never executes rtbt, queries devices,
opens a radio interface, changes firmware, or reads sysfs/MMIO. Preparation copies
pinned Git blobs into this track's ignored cache, without changing the source.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

from native_model import (ADV_ACCESS_ADDRESS, DTM_ACCESS_ADDRESS, air_address_for_ble_sync,
                          dtm_channel_to_logical, projected_esb_header)

TRACK = Path(__file__).resolve().parent
CACHE = TRACK / '.cache/native-rtbt'
REFERENCE = TRACK / 'native_references.json'
# Narrow, independently reviewable instruction sites in the exact pinned ELF.
SITES = {
    '_PLINK_NewLEScan': {0x4352a7: 'mov    DWORD PTR [rax+0x8],0x8e89bed6',
                         0x4352b2: 'mov    BYTE PTR [rax+0xc],0x55'},
    '_PLINK_NewLETest': {0x435752: 'mov    DWORD PTR [rax+0x8],0x71764129',
                         0x43575d: 'mov    BYTE PTR [rax+0xc],0x55',
                         0x435765: 'mov    BYTE PTR [rax+0xd],0x55',
                         0x43576d: 'mov    BYTE PTR [rax+0xe],0x55'},
    '_PLINK_WriteMcuLink': {0x435cca: 'add    eax,0x390', 0x435ccf: 'shl    eax,0x6',
                           0x435cd8: 'mov    ecx,0x40', 0x435ce0: 'call   405b35 <MCU_Write_Memory>'},
    'LLscan_ReceiveCB': {0x446b2f: 'movzx  eax,BYTE PTR [rax+0x3]',
                         0x446b33: 'and    eax,0x1', 0x446b38: 'je     446b4e',
                         0x446b49: 'jmp    446f6c'},
    'RtBtRxNotifyHandler': {0x4af8cc: 'mov    esi,0xc0046b0b',
                            0x4af94c: 'call   4ab95a <RtbtReceivePacket>'},
    'RtbtReceivePacket': {0x4ab98a: 'movzx  eax,BYTE PTR [rax+0x5]',
                           0x4ab98e: 'and    eax,0x1f',
                           0x4ab9a4: 'call   43205f <LLINK_SearchUsedLinkByLLIndx>'},
    'BBTEST_PrepareToChangeTestMode': {0x4379cd: 'add    eax,0x7c4',
                                      0x437a72: 'shl    edx,0x6',
                                      0x437b01: 'call   4b2684 <RT_PCI_IO_WRITE32>'},
    'LCCMD_SetTestModeRequest': {0x42303d: 'call   43794c <BBTEST_PrepareToChangeTestMode>',
                                0x423075: 'mov    esi,0xf'},
    'LCCMD_LESetTestModeRequest': {0x427edd: 'mov    esi,0x3a',
                                  0x427f11: 'mov    BYTE PTR [rax],dl',
                                  0x427f23: 'mov    BYTE PTR [rax],dl'},
    'LL_ReceiverTest': {0x4478f9: 'call   427e75 <LCCMD_LESetTestModeRequest>'},
    'HCI_LE_Receiver_Test_Command': {0x40fd93: 'cmp    BYTE PTR [rbp-0x1],0x27',
                                     0x40fdad: 'call   447835 <LL_ReceiverTest>'},
    'LLTest_LCCmdTestEndCB': {0x447708: 'add    rax,0xf024',
                             0x44771d: 'call   4b2604 <RT_PCI_IO_READ32>'},
    'RF_Initialise_3290': {0x402b2a: 'call   40ae1f <BthWriteRFRegister>',
                            0x402bbf: 'call   40af2e <RtbtWriteModemRegister>'},
    'ConvertRFChannelToChannelIdx': {0x4477dd: 'mov    BYTE PTR [rbp-0x1],0x25',
                                      0x447801: 'mov    BYTE PTR [rbp-0x1],0x26',
                                      0x447825: 'mov    BYTE PTR [rbp-0x1],0x27'},
}
REGISTERS = {'TEST_MODE_TBL0_0_CSR': 0x7c4, 'TEST_MODE_TBL0_1_CSR': 0x7c8,
             'TEST_MODE_TBL1_0_CSR': 0x7cc, 'TEST_MODE_TBL1_1_CSR': 0x7d0,
             'ECO_CTL_CSR': 0x820, 'MCU_PHY_LINK_ADDR': 0xe400,
             'MCU_PHY_LINK_TABLE_OFFSET': 64, 'MDM_CTRL': 0x6a0,
             'MDM_RDATA': 0x6a4, 'LE_TEST_NUM_OF_PKT': 0xf024}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(source, reference):
    revision = reference['upstream']['revision']
    for name, expected in reference['upstream']['files_sha256'].items():
        data = subprocess.check_output(['git', '-C', str(source), 'show', f'{revision}:{name}'])
        if sha(data) != expected:
            raise ValueError(f'Pinned Git blob mismatch: {name}')
        target = CACHE / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def elf_range(data, address, size):
    """Map a bounded file-backed ELF64 x86-64 virtual range to original bytes."""
    if data[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', data, 18)[0] != 62:
        raise ValueError('expected little-endian ELF64 x86-64')
    phoff = struct.unpack_from('<Q', data, 32)[0]
    entsize, count = struct.unpack_from('<HH', data, 54)
    if entsize != 56 or count > 128 or phoff + entsize * count > len(data):
        raise ValueError('invalid program-header table')
    for i in range(count):
        kind, _, offset, vaddr, _, filesz, _, _ = struct.unpack_from('<II6Q', data, phoff + entsize * i)
        if kind == 1 and vaddr <= address and address + size <= vaddr + filesz:
            start = offset + address - vaddr
            if size <= 0 or start + size > len(data):
                raise ValueError('invalid symbol file range')
            return data[start:start + size]
    raise ValueError('symbol is not completely file-backed')


def audit():
    reference = json.loads(REFERENCE.read_text())
    for name, expected in reference['upstream']['files_sha256'].items():
        if sha((CACHE / name).read_bytes()) != expected:
            raise ValueError(f'Cached input hash mismatch: {name}')
    binary = CACHE / 'tools/rtbt'
    raw = binary.read_bytes()
    symbols = {}
    for line in subprocess.check_output(['nm', '-S', '--defined-only', str(binary)], text=True).splitlines():
        fields = line.split()
        if len(fields) == 4:
            symbols[fields[3]] = (int(fields[0], 16), int(fields[1], 16))
    findings = []
    for name, sites in SITES.items():
        address, size = symbols[name]
        asm = subprocess.check_output(['objdump', '-d', '-M', 'intel', '--no-show-raw-insn',
                                       '--disassemble=' + name, str(binary)], text=True)
        (CACHE / (name + '.asm')).write_text(asm)
        instructions = {int(m[1], 16): m[2] for line in asm.splitlines()
                        if (m := re.match(r'\s*([0-9a-f]+):\s+(.+)', line))}
        checked = []
        for site, expected in sites.items():
            if expected not in instructions.get(site, ''):
                raise ValueError(f'Instruction evidence changed: {name}@{site:x}')
            checked.append({'virtual_address': hex(site), 'instruction': instructions[site]})
        findings.append({'symbol': name, 'virtual_address': hex(address), 'file_backed_bytes': size,
                         'symbol_bytes_sha256': sha(elf_range(raw, address, size)),
                         'checked_instruction_sites': checked})
    initial_tables = []
    for name in ('RT3290InitRFRegSeq', 'RT3290InitBBPRegSeq'):
        address, size = symbols[name]
        table = elf_range(raw, address, size)
        if size % 3:
            raise ValueError('initialization table is not made of three-byte entries')
        initial_tables.append({'symbol': name, 'virtual_address': hex(address),
                               'bytes_sha256': sha(table),
                               'triples_decimal': [list(table[i:i + 3]) for i in range(0, size, 3)],
                               'meaning': 'Binary initialization defaults and override metadata, not measured register state or decoded analog filter parameters.'})
    iomap = (CACHE / 'include/rt3298_iomap.h').read_text()
    register_evidence = []
    for name, value in REGISTERS.items():
        match = re.search(r'^#define\s+' + re.escape(name) + r'\s+(0x[0-9a-f]+|\d+)\b', iomap, re.M | re.I)
        if not match or int(match[1], 0) != value:
            raise ValueError('Source register definition changed: ' + name)
        register_evidence.append({'name': name, 'address_or_stride': hex(value),
                                  'source_path': 'include/rt3298_iomap.h',
                                  'line': iomap[:match.start()].count('\n') + 1})
    source_anchors = []
    anchors = [('include/rt3298_iomap.h', 'UINT32      EnableWhitening:1;'),
               ('include/rt3298_iomap.h', 'UINT32      AccessAddress;'),
               ('include/rt3298_iomap.h', 'UINT8       CrcInit[3];'),
               ('include/rt3298_iomap.h', 'UINT32      PDUHeader:16;'),
               ('rtbth_core_pci.c', 'rtbth_rx_packet(pAd, *(pRxBI),'),
               ('rtbth_core_init.c', 'kfifo_in(gpAd->rx_fifo, &rxbi,'),
               ('rtbth_core_us.c', 'kfifo_out(fifo, &rxbi, sizeof(rxbi))'),
               ('rtbth_hlpr_hw.c', 'RtbtWriteModemRegister(pAd, 0x10, 0x37);')]
    for path, fragment in anchors:
        lines = (CACHE / path).read_text().splitlines()
        number = next((i for i, line in enumerate(lines, 1) if fragment in line), None)
        if number is None:
            raise ValueError('Source anchor changed: ' + fragment)
        source_anchors.append({'path': path, 'line': number, 'anchor': fragment})
    cases = [projected_esb_header(air_address_for_ble_sync(aa), bytes.fromhex('0011aa55'),
                                  access_address=aa, whiten_channel=whiten)
             for aa, whiten in ((DTM_ACCESS_ADDRESS, None), (ADV_ACCESS_ADDRESS, None),
                                 (ADV_ACCESS_ADDRESS, 37))]
    return {'schema': 'rtbt-esb-static-audit-v1', 'evidence_kind': 'pinned-source-and-binary-static-analysis-plus-synthetic-models',
            'new_hardware_or_native_helper_execution': False, 'rt3298_esb_reception_demonstrated': False,
            'revision': reference['upstream']['revision'], 'input_hashes': reference['upstream']['files_sha256'],
            'instruction_evidence': findings, 'register_evidence': register_evidence, 'source_anchors': source_anchors,
            'binary_initialization_tables': initial_tables,
            'hypothetical_header_projections': cases,
            'standard_le_frequency_grid': [{'hci_test_rf_channel': ch, 'logical_channel_index': dtm_channel_to_logical(ch),
                                            'nominal_frequency_mhz': 2402 + 2 * ch, 'nrf_rf_ch': 2 + 2 * ch}
                                           for ch in range(40)],
            'unknowns': {'esb_demodulation_sensitivity': None, 'le_crc_error_dma_delivery': None,
                         'le_whitening_bypass_via_test_table': None, 'crc_polynomial_or_width_override': None,
                         'arbitrary_bit_capture_interface': None, 'analog_receive_filter_bandwidth_hz': None},
            'source_hashes': {p.name: sha(p.read_bytes()) for p in
                              (Path(__file__), TRACK / 'native_model.py', TRACK / 'native_references.json',
                               TRACK / 'tests/test_native_model.py', TRACK / 'esb.py')},
            'tools': {cmd: subprocess.check_output([cmd, '--version'], text=True).splitlines()[0]
                      for cmd in ('nm', 'objdump')},
            'reproduce': 'python3 tracks/proprietary-gfsk/native_audit.py'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-from', type=Path, help='Existing Git checkout containing the pinned revision; copy blobs to ignored track cache')
    args = parser.parse_args()
    if args.prepare_from:
        prepare(args.prepare_from, json.loads(REFERENCE.read_text()))
    result = audit()
    (TRACK / 'results/native-audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(f"Verified {len(result['input_hashes'])} pinned inputs, {len(SITES)} binary symbols and {len(REGISTERS)} source register definitions.")
    print('No helper/device/radio executed; model results are synthetic and unknown hardware controls stay null.')


if __name__ == '__main__':
    main()
