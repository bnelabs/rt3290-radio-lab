# SPDX-License-Identifier: GPL-2.0-only
"""Bounded experimental Ralink capture probe. Only for this idle RT3290.

The capture-control interpretation comes from related-chip datasheets, not
an RT3290 programming manual. Data is saved as unclassified device memory.
No EEPROM, flash, firmware image, RF tuning register or transmit mode writes.
"""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import signal
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument('--channel', type=int, choices=(1, 6, 11), default=1)
parser.add_argument('--source', choices=('adc', 'feq'), default='adc')
parser.add_argument('--rx-off', action='store_true')
args = parser.parse_args()
RUN = ROOT / 'capture-runs' / str(time.time_ns())
RUN.mkdir(parents=True)
PCI = Path('/sys/bus/pci/devices/0000:02:00.0')
MON = 'rt3290cap'
REGS = (0x0208, 0x0400, 0x0440, 0x1004)
result = {'experimental': True, 'interpretation': 'related-chip hypothesis; buffer is NOT validated IQ', 'channel': args.channel, 'receiver_enabled': not args.rx_off, 'captures': [], 'run_directory': str(RUN.relative_to(ROOT))}
saved = {}
mm = None
fd = None


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def rd(offset):
    return struct.unpack_from('<I', mm, offset)[0]


def wr(offset, value):
    if offset not in REGS:
        raise ValueError('Register not on fixed write allowlist')
    struct.pack_into('<I', mm, offset, value)
    return rd(offset)  # Flush posted PCIe write.


def read_packet_buffer():
    # PCI MMIO must use register-sized reads. Python mmap slicing performed
    # bulk reads that returned 0xff throughout on this device.
    return b''.join(struct.pack('<I', rd(offset)) for offset in range(0x8000, 0x10000, 4))


def aborted(signum, frame):
    raise RuntimeError(f'Interrupted by signal {signum}')


for sig in (signal.SIGINT, signal.SIGTERM):
    signal.signal(sig, aborted)
if (PCI / 'vendor').read_text().strip() != '0x1814' or (PCI / 'device').read_text().strip() != '0x3290':
    raise SystemExit('Wrong PCI device')
if not run('nmcli', '-g', 'GENERAL.STATE', 'device', 'show', 'wlo1').startswith('30 '):
    raise SystemExit('Internal adapter must be disconnected')
phy = Path('/sys/class/net/wlo1/phy80211').resolve().name
try:
    run('nmcli', 'device', 'set', 'wlo1', 'managed', 'no')
    run('ip', 'link', 'set', 'wlo1', 'down')
    run('iw', 'phy', phy, 'interface', 'add', MON, 'type', 'monitor')
    run('ip', 'link', 'set', MON, 'up')
    run('iw', 'dev', MON, 'set', 'channel', str(args.channel), 'HT20')
    fd = os.open(PCI / 'resource0', os.O_RDWR | os.O_SYNC)
    mm = mmap.mmap(fd, 65536, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ | mmap.PROT_WRITE)
    if rd(0x1000) >> 16 != 0x3290:
        raise RuntimeError('Chip identity mismatch')
    saved = {r: rd(r) for r in REGS}
    result['saved'] = {hex(r): hex(v) for r, v in saved.items()}
    (RUN / 'capture-register-backup.json').write_text(json.dumps(result['saved'], indent=2))
    if saved[0x0400] & ((1 << 14) | (1 << 16)) or saved[0x0440] & (1 << 30):
        raise RuntimeError('Device is already in capture/program-write/start state')
    # Disable ordinary MAC TX/RX, then disable host TX and RX DMA.
    wr(0x1004, saved[0x1004] & ~0x0C)
    wr(0x0208, saved[0x0208] & ~0x05)
    deadline = time.monotonic() + .2
    while rd(0x0208) & 0x0A:
        if time.monotonic() > deadline:
            raise RuntimeError('DMA did not become idle')
        time.sleep(.001)
    # Keep the existing packet-memory bank. Do not change clock/reset bits.
    wr(0x0400, saved[0x0400] | (1 << 14))
    result['capture_mode_readback'] = hex(rd(0x0400))
    # Baseline and result must be read with IDENTICAL memory-map mode bits.
    before = read_packet_buffer()
    time.sleep(.01)
    control = read_packet_buffer()
    (RUN / 'capture-buffer-before.bin').write_bytes(before)
    result['before_sha256'] = hashlib.sha256(before).hexdigest()
    result['before_stable_without_trigger'] = before == control
    # Enable receive only. No TX or DMA is enabled during capture.
    wr(0x1004, (saved[0x1004] & ~0x0C) | (0 if args.rx_off else 0x08))
    cap_config = (saved[0x0440] & 0x1FFF0000) | ((1 << 31) if args.source == 'feq' else 0)
    wr(0x0440, cap_config | (1 << 30))
    result['armed_readback'] = hex(rd(0x0440))
    time.sleep(.005)
    wr(0x0440, cap_config | (1 << 30) | (1 << 29))
    polls = []
    deadline = time.monotonic() + .25
    while True:
        value = rd(0x0440)
        polls.append(hex(value))
        if not value & (1 << 30) or time.monotonic() > deadline:
            break
        time.sleep(.005)
    wr(0x1004, saved[0x1004] & ~0x0C)
    after = read_packet_buffer()
    time.sleep(.01)
    result['after_stable_without_trigger'] = after == read_packet_buffer()
    (RUN / 'capture-buffer-after.bin').write_bytes(after)
    result['captures'].append({
        'source_hypothesis': args.source, 'polls': polls,
        'start_bit_cleared': not bool(value & (1 << 30)),
        'start_address_bits': value & 0x1FFF,
        'after_sha256': hashlib.sha256(after).hexdigest(),
        'changed_bytes': sum(x != y for x, y in zip(before, after)),
        'after_unique_bytes': len(set(after)),
    })
except Exception as exc:
    result['error'] = str(exc)
finally:
    if mm is not None:
        if saved:
            # Stop receiver and capture before restoring normal buffer/DMA use.
            wr(0x1004, saved[0x1004] & ~0x0C)
            wr(0x0440, saved[0x0440] & 0x9FFF0000)
            wr(0x0400, saved[0x0400])
            wr(0x0208, saved[0x0208] & ~0x0A)
            wr(0x1004, saved[0x1004])
            result['restored'] = {hex(r): hex(rd(r)) for r in REGS}
        mm.close()
    if fd is not None:
        os.close(fd)
    cleanup = subprocess.run(['iw', 'dev', MON, 'del'], capture_output=True, text=True)
    restore = subprocess.run(['nmcli', 'device', 'set', 'wlo1', 'managed', 'yes'], capture_output=True, text=True)
    result['monitor_removed'] = cleanup.returncode == 0
    result['management_restored'] = restore.returncode == 0
    (ROOT / 'capture-probe.json').write_text(json.dumps(result, indent=2) + '\n')
    (RUN / 'capture-probe.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
