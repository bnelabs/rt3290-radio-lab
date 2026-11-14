# SPDX-License-Identifier: GPL-2.0-only
"""One-shot capture supervisor: validate live BTF, always rebind afterward.

Research prototype for this specific RT3290/kernel. Module is loaded only for
the experiment and removed afterward; no boot or module configuration changes.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parent
PCI_ID = '0000:02:00.0'
PCI = Path('/sys/bus/pci/devices') / PCI_ID
MODULE = 'rt3290_capture'
MON = 'rt3290lab'
parser = argparse.ArgumentParser()
parser.add_argument('--channel', type=int, choices=(1, 6, 11), default=11)
parser.add_argument('--adc-bits', type=int, choices=(0, 8), default=0,
                    help='0: native; 8: experimental forced eight-bit receive acquisition')
args = parser.parse_args()


def run(*args, timeout=15):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=timeout)


if os.geteuid() != 0:
    raise SystemExit('Run with sudo; experiment controls only the disconnected RT3290.')
if Path('/sys/module', MODULE).exists():
    raise SystemExit('Capture module already loaded; do not take over another experiment.')
if (PCI / 'vendor').read_text().strip() != '0x1814' or (PCI / 'device').read_text().strip() != '0x3290':
    raise SystemExit('PCI identity mismatch')
if not run('nmcli', '-g', 'GENERAL.STATE', 'device', 'show', 'wlo1').startswith('30 '):
    raise SystemExit('Internal adapter is not disconnected')
raw_btf = run('bpftool', 'btf', 'dump', 'file', '/sys/kernel/btf/rt2x00lib', 'format', 'raw')
block = raw_btf.split("STRUCT 'rt2x00_dev'", 1)[1].split('\n[', 1)[0]
expected = json.loads((ROOT / 'btf-offsets.json').read_text())
for name, offset in expected.items():
    target = block
    field = name
    if name == 'ops_hw':
        target = raw_btf.split("STRUCT 'rt2x00_ops'", 1)[1].split('\n[', 1)[0]
        field = 'hw'
    actual = int(re.search(r"'" + field + r"' type_id=\d+ bits_offset=(\d+)", target)[1]) // 8
    if actual != offset:
        raise SystemExit(f'Running BTF offset changed: {name}')
flags = raw_btf.split("ENUM 'rt2x00_state_flags'", 1)[1].split('\n[', 1)[0]
for name, value in [('DEVICE_STATE_PRESENT', 0), ('DEVICE_STATE_INITIALIZED', 2),
                    ('DEVICE_STATE_STARTED', 3), ('DEVICE_STATE_ENABLED_RADIO', 4),
                    ('DEVICE_STATE_SCANNING', 5)]:
    if not re.search(r"'" + name + r"' val=" + str(value) + r'\b', flags):
        raise SystemExit('Running driver flag enumeration changed')

directory = ROOT / 'runs' / str(time.time_ns())
directory.mkdir(parents=True)
record = {'channel': args.channel, 'adc_bits_requested': args.adc_bits, 'pci': PCI_ID, 'running_btf_validated': True,
          'started': run('date', '--iso-8601=seconds').strip(),
          'module_sha256': hashlib.sha256((ROOT / (MODULE + '.ko')).read_bytes()).hexdigest(),
          'recovery': {}}
loaded = False
read_attempted = False
try:
    run('nmcli', 'device', 'set', 'wlo1', 'managed', 'no')
    run('ip', 'link', 'set', 'wlo1', 'down')
    phy = Path('/sys/class/net/wlo1/phy80211').resolve().name
    run('iw', 'phy', phy, 'interface', 'add', MON, 'type', 'monitor')
    run('ip', 'link', 'set', MON, 'up')
    run('iw', 'dev', MON, 'set', 'channel', str(args.channel), 'HT20')
    for interface in (PCI / 'net').iterdir():
        if interface.name != MON and int((interface / 'flags').read_text().strip(), 16) & 1:
            raise RuntimeError('Another RT3290 interface is up; refusing capture')
    run('insmod', str(ROOT / (MODULE + '.ko')), 'adc_bits=' + str(args.adc_bits))
    loaded = True
    read_attempted = True
    # Keep the supervisor outside the capture file's kernel read context.
    run('dd', 'if=/sys/kernel/debug/rt3290_capture_lab/snapshot',
        'of=' + str(directory / 'snapshot.bin'), 'bs=65536', 'status=none', timeout=10)
    raw = (directory / 'snapshot.bin').read_bytes()
    if len(raw) != 128 + 32768 * 2:
        raise RuntimeError(f'Unexpected snapshot length {len(raw)}')
    header = struct.unpack_from('<32I', raw)
    if header[:3] != (0x52333239, 3, 32768):
        raise RuntimeError('Snapshot header mismatch')
    (directory / 'before.bin').write_bytes(raw[128:128 + 32768])
    (directory / 'after.bin').write_bytes(raw[128 + 32768:])
    record['capture'] = {
        'completed': bool(header[10]), 'stop_verified': bool(header[12]),
        'wake_response_status': header[3], 'pci_command_during_capture': hex(header[15]),
        'rf8_rf9_rf11_before': hex(header[16]), 'rf8_rf9_rf11_after_wake': hex(header[17]),
        'tuning_registers_preserved': header[16] == header[17],
        'pci_status_before': hex(header[18]), 'pci_status_after': hex(header[19]),
        'new_pci_status_bits': hex(header[19] & ~header[18]),
        'trigger_poll_microseconds': header[20],
        'pattern_control_before': hex(header[21]), 'pattern_write_address': hex(header[22]),
        'rf_test_control': hex(header[23]), 'rf36_loopback_state': hex(header[24]),
        'bbp3_before': hex(header[25]), 'bbp3_selected': hex(header[26]),
        'bbp4': hex(header[27]), 'bbp31': hex(header[28]), 'adc_bits_requested': header[29],
        'pattern_control_after': hex(header[30]), 'rf_setting': hex(header[31]),
        'mandatory_rebind': bool(header[13]), 'driver_flags_while_capturing': hex(header[14]),
        'trigger_to_readout_microseconds': header[11],
        'capture_before': hex(header[4]), 'capture_final': hex(header[5]),
        'changed_bytes': sum(a != b for a, b in zip(raw[128:128 + 32768], raw[128 + 32768:])),
        'after_sha256': hashlib.sha256(raw[128 + 32768:]).hexdigest(),
    }
except Exception as error:
    record['error'] = str(error)
finally:
    if loaded:
        try:
            result = subprocess.run(['rmmod', MODULE], capture_output=True, text=True, timeout=5)
            record['recovery']['helper_unloaded'] = result.returncode == 0
            if result.returncode:
                record['recovery']['unload_error'] = result.stderr.strip()
        except Exception as error:
            record['recovery']['unload_error'] = str(error)
        # Unload failure must never skip the independent rebind path below.
    if read_attempted:
        # Native stop/suspend does not resume: recover with the stock driver.
        try:
            if (PCI / 'driver').exists():
                Path('/sys/bus/pci/drivers/rt2800pci/unbind').write_text(PCI_ID)
            Path('/sys/bus/pci/drivers/rt2800pci/bind').write_text(PCI_ID)
            record['recovery']['driver_rebound'] = True
        except Exception as error:
            record['recovery']['error'] = str(error)
    else:
        subprocess.run(['iw', 'dev', MON, 'del'], capture_output=True, text=True)
    for attempt in range(50):
        result = subprocess.run(['nmcli', 'device', 'set', 'wlo1', 'managed', 'yes'], capture_output=True, text=True)
        if result.returncode == 0:
            record['recovery']['management_restored'] = True
            break
        time.sleep(.1)
    record['recovery']['capture_module_present'] = Path('/sys/module', MODULE).exists()
    record['finished'] = run('date', '--iso-8601=seconds').strip()
    (directory / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps(record, indent=2))
if (record.get('error') or not record.get('capture', {}).get('completed') or
        not record['recovery'].get('driver_rebound') or
        not record['recovery'].get('management_restored') or
        record['recovery'].get('capture_module_present')):
    raise SystemExit(1)
