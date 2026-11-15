#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Offline x86-64 gate study. Reads helper bytes; never executes the native ELF."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

import unicorn
from unicorn import Uc, UC_ARCH_X86, UC_MODE_64, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.x86_const import UC_X86_REG_RIP, UC_X86_REG_RSP, UC_X86_REG_RBP, UC_X86_REG_RAX, UC_X86_REG_RDI, UC_X86_REG_RSI, UC_X86_REG_RDX, UC_X86_REG_FS_BASE

HERE = Path(__file__).resolve().parent
PIN = 'dea896a66a21c713d4a0b77a0ebc45a891234f21'
HELPERS = {
    'original': '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b',
    'firmware-2014': 'ffb56e6f3950ec0368e4d4bf492cf7f6964c12fe9054d4671b49530c7be7a706',
}
ADAPTER, ADAPTER_SIZE = 0x10000000, 0x40000
STACK, STACK_SIZE = 0x20000000, 0x20000
TLS, STOP = 0x30000000, 0x40000000
MMIO = 0x50000000  # Deliberately unmapped. Only explicit stubs may handle it.
LE_FLAG, ASIC_WORD, PCI_CTRL = 0x2ec6d, 0x20, 0x2ec00
EVENT_DISPATCH, EVENT3_ENTRY, EVENT3_RETURN = 0x4afc20, 0x4afcdf, 0x4afd42
EVENT_FRAGMENTS = ((EVENT_DISPATCH, 0x4afc42), (EVENT3_ENTRY, EVENT3_RETURN))
PATCHES = {
    'keep-le': [(0x4a38f6, bytes.fromhex('c6 80 6d ec 02 00 00'))],
    'keep-asic-and-le': [(0x4a38a6, bytes.fromhex('48 c7 40 20 03 00 90 32')),
                         (0x4a38f6, bytes.fromhex('c6 80 6d ec 02 00 00'))],
}
EXECUTED = ('BthInitializeAdapter', 'BthInitializeAsic', 'BT_Initialise',
            'BTCFG_Initialise', 'LECFG_Initialise', 'Dispatch_Le_Control_Command',
            'HCI_LE_Read_Local_Supported_Features_Command', 'LECFG_ReadLocalSupportedFeatures')
# Stubbed subsystem entry points: these functions' bodies never execute.
OMITTED = ('DebugPrint', 'RtbtWriteModemRegister', 'BTSTS_Initialise', 'LESTS_Initialise',
           'LC_Initialise', 'QUEUE_Initialise', 'TRAHCI_Initialise', 'HCI_Initialise',
           'LM_Initialise', 'LL_Initialise', 'MCU_Initialise', 'RADIO_Initialise',
           'BTCoex_Initialize', 'Codec_Initialise', 'LCCMD_SetLocalBDAddrRequest',
           'UDM_ComputeSR', 'LCCMD_SetSRModeRequest', 'LCCMD_SetClassOfDeviceRequest')


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ScopeViolation(RuntimeError):
    pass


class Elf:
    """Small reader for this pinned little-endian ELF64 executable, no loader execution."""
    def __init__(self, data):
        if data[:7] != bytes.fromhex('7f 45 4c 46 02 01 01'):
            raise ValueError('Expected little-endian ELF64')
        self.data = data
        phoff, shoff = struct.unpack_from('<QQ', data, 32)
        phsize, phnum, shsize, shnum = struct.unpack_from('<HHHH', data, 54)
        self.loads = []
        for i in range(phnum):
            kind, flags, off, va, _, size, memsize, _ = struct.unpack_from('<IIQQQQQQ', data, phoff + i * phsize)
            if kind == 1:
                self.loads.append(dict(offset=off, address=va, size=size, memory_size=memsize, flags=flags))
        sections = [struct.unpack_from('<IIQQQQIIQQ', data, shoff + i * shsize) for i in range(shnum)]
        self.symbols = {}
        for section in sections:
            if section[1] != 2:
                continue
            strings = sections[section[6]]
            table = data[strings[4]:strings[4] + strings[5]]
            for off in range(section[4], section[4] + section[5], section[9]):
                name, info, _, _, value, size = struct.unpack_from('<IBBHQQ', data, off)
                label = table[name:table.find(b'\0', name)].decode('ascii')
                if size and label:
                    self.symbols.setdefault(label, []).append((value, size, info))

    def symbol(self, name):
        entries = self.symbols[name]
        if len(entries) != 1:
            raise ValueError('Ambiguous symbol: ' + name)
        return entries[0][:2]

    def offset(self, address, length=1):
        for load in self.loads:
            delta = address - load['address']
            if 0 <= delta and delta + length <= load['size']:
                return load['offset'] + delta
        raise ValueError('Address outside ELF file segments')

    def code(self, name):
        va, size = self.symbol(name)
        off = self.offset(va, size)
        return self.data[off:off + size]


class GateMachine:
    def __init__(self, data, variant='original', flag=0, asic=0x3290001d, canary=0x1122334455667788,
                 initialization='seeded'):
        if sha(data) not in HELPERS.values():
            raise ValueError('Helper SHA-256 is not one of the pinned inputs')
        if flag not in (0, 1) or variant not in ('original', *PATCHES):
            raise ValueError('Invalid synthetic flag or variant')
        if initialization not in ('seeded', 'zeroed-event-adapter'):
            raise ValueError('Invalid adapter initialization')
        if initialization == 'zeroed-event-adapter' and (flag or asic):
            raise ValueError('The event-path adapter must begin zeroed, without ASIC/flag seeds')
        self.original_sha, self.elf = sha(data), Elf(data)
        modified = bytearray(data)
        self.patches = []
        for va, before in PATCHES.get(variant, []):
            off = self.elf.offset(va, len(before))
            if data[off:off + len(before)] != before:
                raise ValueError('Candidate instruction bytes differ from the pinned input')
            modified[off:off + len(before)] = b'\x90' * len(before)
            self.patches.append(dict(address=hex(va), file_offset=hex(off), before=before.hex(' '), after=(b'\x90' * len(before)).hex(' ')))
        self.guest_image_sha = sha(modified)
        self.variant, self.calls, self.events, self.steps = variant, [], [], 0
        self.entries = []
        self.event3_active, self.event3_snapshots = False, []
        self.initialization = initialization
        self.mmio_base = MMIO if initialization == 'seeded' else 0
        self.stopped = False
        self.uc = Uc(UC_ARCH_X86, UC_MODE_64)
        for load in self.elf.loads:
            start = load['address'] & ~0xfff
            end = (load['address'] + load['memory_size'] + 0xfff) & ~0xfff
            self.uc.mem_map(start, end - start)
            self.uc.mem_write(load['address'], bytes(modified[load['offset']:load['offset'] + load['size']]))
            # Guest code must not change any ELF segment, including code and tables.
            self.uc.mem_protect(start, end - start, UC_PROT_READ | UC_PROT_EXEC)
        for address, size in ((ADAPTER, ADAPTER_SIZE), (STACK, STACK_SIZE), (TLS, 4096), (STOP, 4096)):
            self.uc.mem_map(address, size)
        self.uc.reg_write(UC_X86_REG_FS_BASE, TLS)
        self.put(TLS + 0x28, struct.pack('<Q', canary))
        if initialization == 'seeded':
            self.put(ADAPTER, struct.pack('<Q', MMIO))
            self.put(ADAPTER + ASIC_WORD, struct.pack('<Q', asic))
            self.put(ADAPTER + LE_FLAG, bytes([flag]))
            self.put(ADAPTER + PCI_CTRL, struct.pack('<Q', 1))
        self.allowed = []
        self.named_entries = {}
        for name in EXECUTED:
            va, size = self.elf.symbol(name)
            self.allowed.append((va, va + size))
            self.named_entries[va] = name
        # Local data-unit serializers are pure guest-memory operations. Their
        # duplicate local names require address-specific ranges from pinned ELF.
        for va, size in ((0x40edf5, 0x3f), (0x4a4520, 0x32)):
            self.allowed.append((va, va + size))
        self.allowed.extend(EVENT_FRAGMENTS)
        self.stubs = {self.elf.symbol(name)[0]: name for name in OMITTED}
        for name in ('RtlCopyMemory', 'RtlFillMemory', 'Bth_EEPROM_READ16',
                     'RT_PCI_IO_READ32', 'RT_PCI_IO_WRITE32', 'EG_Generate_Command_Complete_Event',
                     'ral_mem_alloc'):
            self.stubs[self.elf.symbol(name)[0]] = name
        self.uc.hook_add(UC_HOOK_CODE, self._instruction)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._write)

    def put(self, address, data):
        ranges = ((ADAPTER, ADAPTER + ADAPTER_SIZE), (STACK, STACK + STACK_SIZE), (TLS, TLS + 4096))
        if not any(lo <= address and address + len(data) <= hi for lo, hi in ranges):
            raise ScopeViolation(f'Stub write outside synthetic memory: {address:#x}')
        self.uc.mem_write(address, data)

    def _write(self, uc, access, address, size, value, _):
        if not (ADAPTER <= address and address + size <= ADAPTER + ADAPTER_SIZE or STACK <= address and address + size <= STACK + STACK_SIZE):
            raise ScopeViolation(f'Guest write outside adapter/stack: {address:#x}')

    def _return_stub(self, value=0):
        sp = self.uc.reg_read(UC_X86_REG_RSP)
        target = struct.unpack('<Q', self.uc.mem_read(sp, 8))[0]
        self.uc.reg_write(UC_X86_REG_RAX, value)
        self.uc.reg_write(UC_X86_REG_RSP, sp + 8)
        self.uc.reg_write(UC_X86_REG_RIP, target)

    def _instruction(self, uc, address, size, _):
        self.steps += 1
        if self.event3_active:
            stages = {0x4afd3d: 'before_direct_BT_Initialise',
                      0x4a3916: 'before_capability_configuration',
                      EVENT3_RETURN: 'after_BT_Initialise_before_SYNC'}
            if address in stages:
                self.event3_snapshots.append(dict(stage=stages[address], pc=hex(address),
                                                  **self.gate_state()))
            if address == EVENT3_RETURN:
                self.stopped = True
                uc.emu_stop()
                return
        if address == STOP:
            self.stopped = True
            uc.emu_stop()
            return
        if address in self.named_entries:
            self.entries.append(self.named_entries[address])
        if address in self.stubs:
            name = self.stubs[address]
            rdi, rsi, rdx = (uc.reg_read(r) for r in (UC_X86_REG_RDI, UC_X86_REG_RSI, UC_X86_REG_RDX))
            call = dict(name=name, arguments=[hex(rdi), hex(rsi), hex(rdx)])
            self.calls.append(call)
            value = 0
            if name == 'RtlCopyMemory':
                if rdx > 0x40000:
                    raise ScopeViolation('Unbounded copy')
                self.put(rdi, bytes(uc.mem_read(rsi, rdx)))
            elif name == 'RtlFillMemory':
                if rdx > 0x40000:
                    raise ScopeViolation('Unbounded fill')
                self.put(rdi, bytes([rsi & 255]) * rdx)
            elif name == 'Bth_EEPROM_READ16':
                # Synthetic words only, not a copy of device EEPROM.
                value = {0x1a: 0x1100, 0x1c: 0x3322, 0x1e: 0x5544}.get(rsi, 0xffff)
                call['synthetic_return'] = value
            elif name == 'RT_PCI_IO_READ32':
                if not self.mmio_base <= rdi < self.mmio_base + 0x20000:
                    raise ScopeViolation('Unexpected synthetic register address')
                self.put(rsi, struct.pack('<I', 0))
                call['synthetic_returned_word'] = 0
            elif name == 'RT_PCI_IO_WRITE32':
                if not self.mmio_base <= rdi < self.mmio_base + 0x20000:
                    raise ScopeViolation('Unexpected synthetic register address')
                call['omitted_register_offset'] = hex(rdi - self.mmio_base)
                call['omitted_value'] = rsi & 0xffffffff
            elif name == 'ral_mem_alloc':
                if not self.event3_active or rdi not in (0x200, 0x3f) or rsi != 1:
                    raise ScopeViolation('Unexpected event-branch allocation')
                value = ADAPTER + (0x35000 if rdi == 0x200 else 0x36000)
                self.put(value, bytes(rdi))
                call['synthetic_allocation'] = hex(value)
            elif name == 'EG_Generate_Command_Complete_Event':
                opcode = struct.unpack('<H', uc.mem_read(rsi, 2))[0]
                units, payload, ptr = [], bytearray(), rdx
                for _ in range(8):
                    nxt, data, length = struct.unpack('<QQI', uc.mem_read(ptr, 20))
                    if length > 256:
                        raise ScopeViolation('Unbounded event data unit')
                    units.append(dict(next=hex(nxt), data=hex(data), length=length))
                    payload += uc.mem_read(data, length)
                    if not nxt:
                        break
                    ptr = nxt
                else:
                    raise ScopeViolation('Event data-unit list did not terminate')
                self.events.append(dict(opcode=hex(opcode), return_parameters=payload.hex(' '), units=units,
                                        provenance='synthetic-marshalling-of-emulated-data-units'))
            self._return_stub(value)
            return
        if not any(lo <= address and address + size <= hi for lo, hi in self.allowed):
            raise ScopeViolation(f'Execution outside approved functions: {address:#x}')
        if bytes(uc.mem_read(address, size))[:2] in (b'\x0f\x05', b'\x0f\x34', b'\xcd\x80'):
            raise ScopeViolation('Guest syscall instruction')

    def call(self, name, *args):
        sp = STACK + STACK_SIZE - 0x108
        self.put(sp, struct.pack('<Q', STOP))
        self.uc.reg_write(UC_X86_REG_RSP, sp)
        for reg, arg in zip((UC_X86_REG_RDI, UC_X86_REG_RSI, UC_X86_REG_RDX), args):
            self.uc.reg_write(reg, arg)
        self.stopped = False
        self.uc.emu_start(self.elf.symbol(name)[0], STOP + 1, timeout=2_000_000, count=50_000)
        if not self.stopped:
            raise ScopeViolation('Emulation instruction/time limit reached')
        return self.uc.reg_read(UC_X86_REG_RAX) & 0xffffffff

    def state(self):
        def read(off, n):
            return bytes(self.uc.mem_read(ADAPTER + off, n))
        commands_ptr = struct.unpack('<Q', read(0x2ea48, 8))[0]
        commands = bytes(self.uc.mem_read(commands_ptr, 64)) if commands_ptr else None
        return dict(le_flag=read(LE_FLAG, 1)[0], asic_word=hex(struct.unpack('<Q', read(ASIC_WORD, 8))[0]),
                    hci_version=read(0x2ea77, 1)[0], lmp_version=read(0x2ea76, 1)[0],
                    lmp_features=read(0x2ea38, 8).hex(' '), le_features=read(0x2ea80, 8).hex(' '),
                    commands_pointer=hex(commands_ptr), supported_commands=commands.hex(' ') if commands else None)

    def gate_state(self):
        return dict(adapter_pointer=hex(ADAPTER),
                    asic_word=hex(struct.unpack('<Q', self.uc.mem_read(ADAPTER + ASIC_WORD, 8))[0]),
                    le_flag=bytes(self.uc.mem_read(ADAPTER + LE_FLAG, 1))[0])

    def event3_initialize(self):
        """Run the actual event dispatch/INIT branch; stop before its SYNC ioctl.

        The kernel event read, main allocation/zeroing, and preceding LM/queue
        setup are modeled, not executed. No kernel adapter fields are imported.
        """
        if self.initialization != 'zeroed-event-adapter':
            raise ValueError('Event 3 requires the separately zeroed helper adapter')
        if any(self.uc.mem_read(ADAPTER, 0x2ecc0)):
            raise ValueError('Unexpected nonzero state before modeled event receipt')
        rbp = STACK + STACK_SIZE - 0x100
        self.put(rbp - 0x38, struct.pack('<Q', ADAPTER))
        self.put(rbp - 0x18, struct.pack('<I', 3))
        self.put(rbp - 0xc, struct.pack('<I', 4))
        self.uc.reg_write(UC_X86_REG_RBP, rbp)
        self.uc.reg_write(UC_X86_REG_RSP, rbp - 0x40)
        self.named_entries.update({EVENT_DISPATCH: 'RtbtCoreThread:event-dispatch',
                                   EVENT3_ENTRY: 'RtbtCoreThread:INIT_COREINIT_EVENT'})
        self.event3_active, self.stopped = True, False
        try:
            self.uc.emu_start(EVENT_DISPATCH, EVENT3_RETURN + 1, timeout=2_000_000, count=50_000)
            if not self.stopped:
                raise ScopeViolation('Event initialization instruction/time limit reached')
        finally:
            self.event3_active = False

    def dispatch(self, opcode=0x2003, length=0):
        before = len(self.events)
        # The dispatcher expects opcode | parameter-length << 16, not H4 bytes.
        returned = self.call('Dispatch_Le_Control_Command', ADAPTER, opcode | length << 16, ADAPTER + 0x3f000)
        return dict(return_status=returned, events=self.events[before:])


def scenario(data, variant, flag, mode, asic=0x3290001d):
    event_path = mode == 'event3-zeroed-helper'
    machine = GateMachine(data, variant, flag, asic,
                          initialization='zeroed-event-adapter' if event_path else 'seeded')
    if mode == 'tables-only':
        machine.call('BTCFG_Initialise', ADAPTER)
        machine.call('LECFG_Initialise', ADAPTER)
    elif mode in ('BT_Initialise', 'BthInitializeAdapter'):
        machine.call(mode, ADAPTER)
    elif event_path:
        machine.event3_initialize()
    else:
        raise ValueError('Invalid mode')
    initialized = machine.state()
    dispatched = machine.dispatch()
    result = dict(helper_sha256=sha(data), guest_image_sha256=machine.guest_image_sha,
                variant=variant, mode=mode, synthetic_seed=dict(le_flag=flag, asic_word=hex(asic)),
                model_class='event3-separate-zeroed-helper' if event_path else 'conditional-seeded-function-model',
                initialized=initialized, dispatch=dispatched, patches=machine.patches,
                executed_entries=machine.entries, instruction_count=machine.steps,
                stubs=machine.calls, on_air_reception=None)
    if event_path:
        result['event_path'] = dict(event_number=3, kernel_state_transferred=False,
                                   helper_adapter_initialization='zeroed; no ASIC word or LE flag seed',
                                   actual_guest_ranges=[[hex(lo), hex(hi)] for lo, hi in EVENT_FRAGMENTS],
                                   stop_before_sync_ioctl=hex(EVENT3_RETURN),
                                   snapshots=machine.event3_snapshots)
    return result


def study(paths):
    images = [p.read_bytes() for p in paths]
    cases = []
    for image in images:
        for flag in (0, 1):
            cases.append(scenario(image, 'original', flag, 'tables-only'))
            for variant in ('original', *PATCHES):
                cases.append(scenario(image, variant, flag, 'BT_Initialise'))
        for asic in (0x32900002, 0x32900003, 0x32900010, 0x32900011, 0x3290001d):
            for variant in ('original', 'keep-asic-and-le'):
                cases.append(scenario(image, variant, 0, 'BthInitializeAdapter', asic))
    # Preserve all prior 36 conditional cases, then append the event route that
    # the coordinator's native trial actually reached. The kernel is not run.
    for image in images:
        for variant in ('original', 'keep-asic-and-le'):
            cases.append(scenario(image, variant, 0, 'event3-zeroed-helper', asic=0))
    elf = Elf(images[0])
    input_sources = {
        HELPERS['original']: dict(repository='https://github.com/loimu/rtbth-dkms', revision=PIN),
        HELPERS['firmware-2014']: dict(repository='https://github.com/florescu-theodor-n4h/rtbth-dkms', revision='ccdb20ef878d5514d300308252c447ae119715f9'),
    }
    comparison = None
    if len(images) == 2:
        differences = [i for i, (a, b) in enumerate(zip(*images)) if a != b]
        comparison = dict(equal_size=len(images[0]) == len(images[1]),
                          identical_outside_firmware_span=images[0][:0xf4320] == images[1][:0xf4320] and images[0][0xfe31b:] == images[1][0xfe31b:],
                          replacement_span_start='0xf4320', replacement_span_end_exclusive='0xfe31b',
                          differing_byte_count=len(differences), first_difference=hex(min(differences)), last_difference=hex(max(differences)))
    return dict(evidence_class='isolated-x86-64-emulation-with-explicit-stubs',
                inputs=[dict(path=str(p), sha256=sha(d), size=len(d), **input_sources[sha(d)]) for p, d in zip(paths, images)],
                comparison=comparison, physical_asic_word=None, physical_le_capability=None,
                candidate_changes_applied='guest memory only; no executable helper output',
                unicorn_version=unicorn.__version__, native_helper_executed=False,
                hardware_accessed=False, firmware_executed=False,
                symbols={n:dict(address=hex(elf.symbol(n)[0]), size=elf.symbol(n)[1],
                                sha256=sha(elf.code(n))) for n in EXECUTED},
                event_path_fragments=[dict(start=hex(lo), end_exclusive=hex(hi),
                                           sha256=sha(images[0][elf.offset(lo):elf.offset(lo) + hi - lo]))
                                      for lo, hi in EVENT_FRAGMENTS],
                model_counts={'conditional-seeded-function-model': 18 * len(images),
                              'event3-separate-zeroed-helper': 2 * len(images)},
                omitted_subsystems=list(OMITTED), cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--helper', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = study(args.helper)
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    else:
        print(text, end='')


if __name__ == '__main__':
    main()
