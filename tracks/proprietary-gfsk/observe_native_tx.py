# SPDX-License-Identifier: GPL-2.0-only
"""Plan by default; bounded read-only /proc observation of a coordinator's helper.

--execute never starts/stops a helper, opens a radio/device, calls HCI/ioctls,
reads EEPROM or writes target memory. PID/pointers/paths are omitted from output.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct

ELF_SHA256 = '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b'
UPSTREAM = 'dea896a66a21c713d4a0b77a0ebc45a891234f21'
GLOBAL = 0x702598  # ET_EXEC gTxPwrTable: source sites 0x43548c, 0x402fcd.
TABLES = {0x6f4188: ('class1', 5), 0x6f418d: ('class2', 4)}
ADAPTER_SIZE = 0x2ecc0


class Refused(ValueError):
    """A public-safe refusal reason, containing no target identifiers."""



def parse_maps(text):
    result = []
    for line in text.splitlines():
        f = line.split(None, 5)
        if len(f) < 5:
            raise Refused('Malformed process maps')
        low, high = (int(v, 16) for v in f[0].split('-'))
        major, minor = (int(v, 16) for v in f[3].split(':'))
        result.append((low, high, f[1], int(f[2], 16), (major, minor, int(f[4])), f[5] if len(f) == 6 else ''))
    return result


def containing(maps, address, size, *, anonymous=False, identity=None, file_offset=None):
    for lo, hi, perms, offset, image, name in maps:
        if lo <= address and address + size <= hi and perms[:2] == 'rw' and perms[3] == 'p':
            if anonymous and (image[2] != 0 or name not in ('', '[heap]')):
                continue
            if identity is not None and (image != identity or offset + address - lo != file_offset):
                continue
            return
    raise Refused('Requested range is outside the reviewed private writable mapping')


def elf_offset(raw, address, size, *, file_backed=True):
    if raw[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<HH', raw, 16) != (2, 62):
        raise Refused('Expected pinned non-PIE x86-64 ELF')
    phoff = struct.unpack_from('<Q', raw, 32)[0]
    entry_size, count = struct.unpack_from('<HH', raw, 54)
    if entry_size != 56 or count > 32 or phoff + count * 56 > len(raw):
        raise Refused('Invalid ELF program headers')
    for i in range(count):
        kind, flags, offset, vaddr, _, filesz, memsz, _ = struct.unpack_from('<II6Q', raw, phoff + i * 56)
        extent = filesz if file_backed else memsz
        if kind == 1 and flags & 2 and vaddr <= address and address + size <= vaddr + extent:
            return offset + address - vaddr
    raise Refused('Symbol range is not in the pinned writable ELF load segment')


def bridge_identity(state):
    if (state.get('state_import_verified') is not True or state.get('debugger_used') is not False
            or state.get('helper_sha256') != ELF_SHA256 or state.get('helper_code_changed') is not False
            or state.get('firmware_changed') is not False or state.get('imported_field_bytes_per_epoch') != 9
            or state.get('completed_import_epochs', 0) < 1
            or not re.fullmatch(r'[0-9a-f]{64}', state.get('preload_sha256', ''))):
        raise Refused('Verified original-helper bridge state is required')
    records = {r.get('stage'): r for r in state.get('observations', [])}
    selected = [records.get(s) for s in ('imported_before_capability_selection', 'verified_after_initialization_before_SYNC')]
    if any(not r or r.get('asic_word') != '0x32900015' or r.get('le_flag') != 1 for r in selected):
        raise Refused('Bridge must verify the reviewed state before and after initialization')
    pointers = {int(r['adapter_pointer'], 16) for r in selected}
    pid, ticks = state.get('helper_pid'), state.get('process_start_ticks')
    if len(pointers) != 1 or not isinstance(pid, int) or pid <= 0 or not isinstance(ticks, int) or ticks <= 0:
        raise Refused('Bridge process identity is incomplete or inconsistent')
    pointer = pointers.pop()
    if pointer <= 0 or pointer & 7:
        raise Refused('Invalid bridge-verified adapter pointer')
    return pid, ticks, pointer


def start_ticks(text):
    return int(text.rsplit(')', 1)[1].split()[19])


def require_lock(repo):
    dotgit = repo / '.git'
    gitdir = dotgit if dotgit.is_dir() else (repo / dotgit.read_text().strip().removeprefix('gitdir: ')).resolve()
    common_file = gitdir / 'commondir'
    common = (gitdir / common_file.read_text().strip()).resolve() if common_file.exists() else gitdir
    expected, inherited = (common / 'rt3290-hardware.lock').stat(), os.fstat(9)
    if not stat.S_ISREG(inherited.st_mode) or (expected.st_dev, expected.st_ino) != (inherited.st_dev, inherited.st_ino):
        raise Refused('FD 9 is not the common hardware lock')
    require_lock_record(Path('/proc/self/fdinfo/9').read_text(),
                        (os.major(inherited.st_dev), os.minor(inherited.st_dev), inherited.st_ino))


def require_lock_record(text, identity):
    for line in text.splitlines():
        if line.startswith('lock:'):
            f = line.split()[1:]
            if len(f) == 8 and f[1:4] == ['FLOCK', 'ADVISORY', 'WRITE'] and f[6:] == ['0', 'EOF']:
                major, minor, inode = f[5].split(':')
                if (int(major, 16), int(minor, 16), int(inode)) == identity:
                    return
    raise Refused('FD 9 must already hold the exclusive common lock; observer will not acquire it')


def snapshot(read, maps, pointer, image_identity, raw_elf):
    containing(maps, pointer, ADAPTER_SIZE, anonymous=True)
    elf_offset(raw_elf, GLOBAL, 8, file_backed=False)
    containing(maps, GLOBAL, 8, anonymous=True)

    def exact(address, count):
        data = read(address, count)
        if len(data) != count:
            raise Refused('Short process-memory read')
        return data

    if struct.unpack('<Q', exact(pointer + 0x20, 8))[0] != 0x32900015:
        raise Refused('Live adapter ASIC state differs from verified bridge state')
    rf, version, efuse = exact(pointer + 0x28, 3)
    indices = exact(pointer + 0x2eb40, 3)
    le, hw_timer = exact(pointer + 0x2ec6d, 2)
    if rf != 0xa0 or efuse not in (0, 1) or le != 1 or hw_timer not in (0, 1):
        raise Refused('Live adapter is outside the reviewed RT3290 LE state')
    table_pointer = struct.unpack('<Q', exact(GLOBAL, 8))[0]
    if table_pointer not in TABLES:
        raise Refused('Unreviewed power-table pointer; no location or length will be guessed')
    label, count = TABLES[table_pointer]
    containing(maps, table_pointer, count, identity=image_identity,
               file_offset=elf_offset(raw_elf, table_pointer, count))
    table = exact(table_pointer, count)
    if any(i >= count for i in indices):
        raise Refused('Power index is outside the reviewed selected table')
    return {'rf_version_raw': rf, 'eeprom_format_version_raw': version, 'use_efuse': bool(efuse),
            'power_indices': dict(zip(('scan_and_test', 'advertising', 'initiator'), indices)),
            'hardware_timer_flag_raw': hw_timer, 'power_table_class': label,
            'power_table_bytes_hex': table.hex(),
            'selected_codes_raw': {k: table[i] for k, i in zip(('scan_and_test', 'advertising', 'initiator'), indices)},
            'measured_power_dbm': None}


def observe(state_path):
    if os.geteuid() != 0:
        raise Refused('Execution requires the coordinator root session')
    repo = Path(__file__).resolve().parents[2]
    require_lock(repo)
    state_bytes = state_path.read_bytes()
    pid, ticks, pointer = bridge_identity(json.loads(state_bytes))
    proc = Path('/proc') / str(pid)

    def identity():
        if start_ticks((proc / 'stat').read_text()) != ticks:
            raise Refused('Helper start ticks changed')
        uid = next(line.split()[1:] for line in (proc / 'status').read_text().splitlines() if line.startswith('Uid:'))
        if uid != ['0'] * 4:
            raise Refused('Target is not the root helper')
        raw = (proc / 'exe').read_bytes()
        if hashlib.sha256(raw).hexdigest() != ELF_SHA256:
            raise Refused('Running executable differs from the pinned original ELF')
        st = (proc / 'exe').stat()
        return raw, (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino)

    raw, image = identity()
    maps_text = (proc / 'maps').read_text()
    maps = parse_maps(maps_text)
    # Verify fixed ET_EXEC text belongs to the same executable as the table mapping.
    if not any(lo == 0x400000 and perms == 'r-xp' and off == 0 and ident == image
               for lo, _, perms, off, ident, _ in maps):
        raise Refused('Pinned executable does not occupy its reviewed text mapping')
    with (proc / 'mem').open('rb', buffering=0) as memory:
        read = lambda address, count: os.pread(memory.fileno(), count, address)
        first = snapshot(read, maps, pointer, image, raw)
        second = snapshot(read, maps, pointer, image, raw)
    if first != second or (proc / 'maps').read_text() != maps_text or identity() != (raw, image):
        raise Refused('Process identity, maps or observed configuration changed during the bounded read')
    require_lock(repo)
    return {'schema': 'rtbt-readonly-tx-config-v1', 'evidence_kind': 'live-read-only-process-configuration',
            'helper_sha256': ELF_SHA256, 'source_revision': UPSTREAM,
            'bridge_state_sha256': hashlib.sha256(state_bytes).hexdigest(), 'identity_and_mapping_guards_passed': True,
            'exclusive_inherited_fd9_verified': True, 'repeated_snapshot_equal': True,
            'process_identifiers_included': False, 'target_memory_written': False,
            'hci_register_eeprom_or_radio_operations': False, 'rf_transmission_verified': False,
            'configuration': first}


def publish_new(path, result):
    temporary = path.with_name(path.name + '.pending')
    created = False
    try:
        with temporary.open('x') as output:
            created = True
            output.write(json.dumps(result, indent=2) + '\n')
        os.link(temporary, path)
    finally:
        if created:
            temporary.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--bridge-state', type=Path, help='Verified helper-state.json for this still-running bridge epoch')
    parser.add_argument('--output', type=Path, help='New output file; existing evidence is never replaced')
    args = parser.parse_args(argv)
    if not args.execute:
        print(json.dumps({'mode': 'PLAN', 'target_access': False, 'required': ['root', 'already-held common lock on FD 9',
              'verified bridge-state for the existing helper', 'new output path'], 'helper_sha256': ELF_SHA256, 'source_revision': UPSTREAM,
              'adapter_offsets_hex': ['0x20 (identity guard)', '0x28..0x2a', '0x2eb40..0x2eb42', '0x2ec6d..0x2ec6e'],
              'power_table_pointer_location': hex(GLOBAL), 'allowed_table_lengths': [4, 5],
              'reads_per_snapshot_max_bytes': 29, 'snapshot_count': 2, 'no_hardware_commands': True}, indent=2))
        return 0
    if args.bridge_state is None or args.output is None:
        parser.error('--execute requires --bridge-state and --output')
    try:
        if args.output.exists():
            raise Refused('Output already exists')
        result = observe(args.bridge_state)
        publish_new(args.output, result)
        print('Wrote bounded read-only configuration; identifiers omitted; no RF measurement claimed.')
    except (OSError, ValueError, TypeError, IndexError, KeyError, StopIteration, struct.error) as exc:
        reason = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        parser.exit(1, f'Observer refused: {reason}. No result published.\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
