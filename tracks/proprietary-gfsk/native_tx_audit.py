# SPDX-License-Identifier: GPL-2.0-only
"""Offline dependency audit for pinned RTBT LE TX initialization; no device I/O.

Requires the ignored cache prepared by native_audit.py. Executes only nm and
objdump, never rtbt, its firmware, a loader, native command or hardware query.
"""
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

from native_audit import CACHE, TRACK, elf_range
from native_tx_model import CLASS1_DEFAULT, CLASS2_DEFAULT, synthetic_cases

SITES = {
    'main': {0x4b04d4: 'mov    esi,0x2ecc0', 0x4b04dc: 'call   4b21f8 <RtlZeroMemory>'},
    'RtbtCoreThread': {0x4afd3d: 'call   4a37be <BT_Initialise>'},
    'BT_Initialise': {0x4a3850: 'mov    BYTE PTR [rax+0x2a],dl',
                      0x4a388b: 'mov    BYTE PTR [rax+0x29],0x1',
                      0x4a3893: 'mov    BYTE PTR [rax+0x28],0xa0',
                      0x4a38a6: 'mov    QWORD PTR [rax+0x20],0x32900003',
                      0x4a38b2: 'mov    DWORD PTR [rax+0x2ec00],0xfe010307',
                      0x4a38f6: 'mov    BYTE PTR [rax+0x2ec6d],0x0',
                      0x4a392e: 'call   4a4552 <LECFG_Initialise>',
                      0x4a39b4: 'call   401056 <RADIO_Initialise>'},
    'RADIO_Initialise': {0x401066: 'movzx  eax,BYTE PTR [rax+0x28]',
                          0x40106e: 'mov    QWORD PTR [rip+', 0x4010bf: 'call   rdx'},
    'RF_Initialise_3290': {0x402bf3: 'call   4a9270 <Bth_EEPROM_READ16>',
                            0x402c3b: 'movzx  eax,BYTE PTR [rax+0x29]',
                            0x402cf5: 'cmp    WORD PTR [rbp-0xa],0xe00',
                            0x402d05: 'mov    WORD PTR [rbp-0xa],0xcec',
                            0x402d5a: 'lea    rdx,[rax+0x775c]',
                            0x402d76: 'lea    rdx,[rax+0x775d]',
                            0x402de2: 'add    rax,0xf020',
                            0x402e2f: 'call   4a9270 <Bth_EEPROM_READ16>',
                            0x402f08: 'call   4a9270 <Bth_EEPROM_READ16>',
                            0x402f53: 'mov    BYTE PTR [rip+',
                            0x402f95: 'mov    BYTE PTR [rip+',
                            0x402fcd: 'mov    QWORD PTR [rip+',
                            0x402fe0: 'mov    QWORD PTR [rip+',
                            0x403320: 'movzx  eax,BYTE PTR [rax+0x2ec6d]',
                            0x40337a: 'add    rax,0x954'},
    'LECFG_Initialise': {0x4a46fc: 'mov    BYTE PTR [rax+0x2eb40],0x3',
                          0x4a4707: 'mov    BYTE PTR [rax+0x2eb41],0x3',
                          0x4a4712: 'mov    BYTE PTR [rax+0x2eb42],0x3'},
    '_PLINK_NewLEAdv': {0x4353a7: 'movzx  edx,BYTE PTR [rax+0x2eb41]',
                          0x43548c: 'mov    rdx,QWORD PTR [rip+',
                          0x435497: 'movzx  eax,BYTE PTR [rax+0x4]',
                          0x4354a1: 'movzx  edx,BYTE PTR [rax]',
                          0x4354a8: 'mov    BYTE PTR [rax+0x24],dl'},
    '_PLINK_NewLETest': {0x4356e5: 'movzx  edx,BYTE PTR [rax+0x2eb40]',
                           0x4357c8: 'mov    rdx,QWORD PTR [rip+',
                           0x4357e4: 'mov    BYTE PTR [rax+0x24],dl'},
    '_PLINK_WriteMcuLink': {0x435cc3: 'movzx  eax,BYTE PTR [rax+0x2]',
                            0x435cca: 'add    eax,0x390', 0x435ccf: 'shl    eax,0x6'},
    'LINK_NewLEAdv': {0x42e1e9: 'call   435306 <_PLINK_NewLEAdv>',
                       0x42e2a7: 'call   435ca7 <_PLINK_WriteMcuLink>'},
    'LINK_NewLETxTest': {0x42e694: 'call   435686 <_PLINK_NewLETest>',
                          0x42e752: 'call   435ca7 <_PLINK_WriteMcuLink>'},
    'LCCMD_LEAdvertiseRequest': {0x4261ad: 'mov    esi,0x30',
                                  0x4262e9: 'call   41f1a7 <LLINK_ReadMasterPicoClock>',
                                  0x4262f7: 'mov    DWORD PTR [rbp-0x44],0x4',
                                  0x426311: 'and    eax,0xfffffffc'},
    'PNET_Initialise': {0x4369ee: 'mov    WORD PTR [rax+0x61b4],0x620'},
    'LLINK_ReadMasterPicoClock': {0x41f1e8: 'movzx  eax,WORD PTR [rax+0xd914]',
                                  0x41f204: 'call   4b2604 <RT_PCI_IO_READ32>'},
    'BthInitializeAsic': {0x40b363: 'mov    BYTE PTR [rax+0x2ec6d],0x1',
                           0x40b413: 'mov    BYTE PTR [rax+0x2ec6e],0x1'},
    'BthInitializeAdapter': {0x4ad311: 'call   40afb0 <BthInitializeAsic>',
                              0x4ad31d: 'call   4a37be <BT_Initialise>'},
    'DM_Enlist_Timer': {0x49b865: 'movzx  eax,BYTE PTR [rax+0x2ec6e]',
                         0x49b86e: 'je     49b8d4', 0x49b88c: 'call   40aa9c <Tmr_Start_Timer>'},
    'DM_Handle_Timer_Interrupt': {0x49be1c: 'movzx  eax,BYTE PTR [rax+0x2ec6e]',
                                   0x49be25: 'je     49c008'},
    'RtbtSetCoreIdleTime': {0x4af52f: 'movzx  eax,BYTE PTR [rax+0x2ec6e]',
                             0x4af538: 'je     4af562', 0x4af5d6: 'call   4b244d <KeSetTimer>'},
    'LLCFG_ReadAdvertisingChannelTxPower': {0x4a58e8: 'lea    rcx,[rax+0x2eb41]'},
    'Bth_EEPROM_READ16': {0x4a945e: 'movzx  eax,BYTE PTR [rax+0x2a]'},
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    reference = json.loads((TRACK / 'native_references.json').read_text())
    for path, wanted in reference['upstream']['files_sha256'].items():
        if sha((CACHE / path).read_bytes()) != wanted:
            raise SystemExit('Pinned input mismatch: ' + path)
    binary = CACHE / 'tools/rtbt'
    raw = binary.read_bytes()
    symbols = {}
    for line in subprocess.check_output(['nm', '-S', '--defined-only', str(binary)], text=True).splitlines():
        fields = line.split()
        if len(fields) == 4:
            symbols[fields[3]] = int(fields[0], 16), int(fields[1], 16)
    evidence = []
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
                raise SystemExit(f'Instruction mismatch at {name}:{site:x}')
            checked.append({'address': hex(site), 'instruction': instructions[site]})
        if name == 'RtbtCoreThread' and ('<BthInitializeAsic>' in asm or '<BthInitializeAdapter>' in asm):
            raise SystemExit('Core thread direct-call path changed')
        evidence.append({'symbol': name, 'address': hex(address), 'size': size,
                         'symbol_sha256': sha(elf_range(raw, address, size)), 'sites': checked})
    tables = []
    for name, expected in [('gTxPwrTable3290_class1', CLASS1_DEFAULT), ('gTxPwrTable3290_class2', CLASS2_DEFAULT)]:
        address, size = symbols[name]
        data = elf_range(raw, address, size)
        if data != expected:
            raise SystemExit('Literal power table vector mismatch')
        tables.append({'symbol': name, 'address': hex(address), 'initial_bytes_hex': data.hex(),
                       'sha256': sha(data), 'meaning': 'ELF defaults, not post-EEPROM or observed RF power'})
    address, size = symbols['RADIO_FUNC_RT3290']
    functions = struct.unpack('<7Q', elf_range(raw, address, size))
    if functions[0] != symbols['RF_Initialise_3290'][0]:
        raise SystemExit('Indirect radio initialization target mismatch')
    anchors = []
    for path, fragment in [('rtbth_core_init.c', 'pAd->bUseEfuse = (BOOLEAN)eFuseCtrl.field.SEL_EFUSE'),
                           ('rtbth_core_init.c', 'pAd->EEPROMVersion = ucValue'),
                           ('rtbth_core_init.c', 'pAd->RFVersion = RFIC_3290'),
                           ('rtbth_hlpr_hw.c', 'pAd->bHwTimerSupported = TRUE'),
                           ('rtbth_hlpr_hw.c', 'CmbCtrl.field.AuxOpt |= AUX_OPT_INTF_CLK_MASK'),
                           ('include/rt3298_iomap.h', 'UINT8       TxPwr;  // Bit 0:5'),
                           ('include/rt3298_iomap.h', '#define LC_ANTENNA_MODE')]:
        lines = (CACHE / path).read_text().splitlines()
        number = next((n for n, line in enumerate(lines, 1) if fragment in line), None)
        if number is None:
            raise SystemExit('Source anchor missing: ' + fragment)
        anchors.append({'path': path, 'line': number, 'anchor': fragment})
    paths = [Path(__file__), TRACK / 'native_tx_model.py', TRACK / 'native_tx_references.json',
             TRACK / 'tests/test_native_tx_model.py', TRACK / 'native_audit.py']
    result = {'schema': 'rtbt-le-tx-dependency-audit-v1', 'evidence_kind': 'static-source-binary-and-synthetic-data-flow',
              'hardware_or_native_helper_execution': False, 'additional_state_import_or_fix_proposed': False,
              'upstream_revision': reference['upstream']['revision'], 'binary_sha256': sha(raw),
              'instruction_evidence': evidence, 'source_anchors': anchors, 'initial_power_tables': tables,
              'radio_init_function_pointer': hex(functions[0]), 'synthetic_eeprom_cases': synthetic_cases(),
              'unknowns': {'post_initialization_power_table_bytes': None, 'live_advertiser_phy_index': None,
                           'live_mcu_tx_power_byte': None, 'actual_eeprom_version': None,
                           'actual_eeprom_calibration_words': None, 'measured_tx_power_dbm': None,
                           'antenna_or_pa_fault': None, 'native_clock_progression_during_advertising': None},
              'source_hashes': {p.name: sha(p.read_bytes()) for p in paths},
              'reproduce': 'python3 tracks/proprietary-gfsk/native_tx_audit.py'}
    (TRACK / 'results/native-tx-audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(f'Checked {len(SITES)} pinned binary functions, two ELF power tables and {len(anchors)} source anchors.')
    print('Derived data flow only. No measured RF power, extra import, or hardware fix is claimed.')


if __name__ == '__main__':
    main()
