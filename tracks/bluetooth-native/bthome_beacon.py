#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Publish three bounded, nonconnectable BTHome battery/CPU-temperature updates."""
import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import time

HERE = Path(__file__).resolve().parent
NAME = b'RT3290-Lab'
# 500..510 ms, ADV_NONCONN_IND, static random own address, all primary channels.
PARAMETERS = struct.pack('<HHBBB6sBB', 800, 816, 3, 1, 0, bytes(6), 7, 0)


def element(kind, data):
    return bytes([len(data) + 1, kind]) + data


def encode(packet_id, battery, temperature_centi=None):
    if not 0 <= packet_id <= 255 or not 0 <= battery <= 100:
        raise ValueError('Invalid packet ID or battery percentage')
    service = b'\xd2\xfc\x40\x00' + bytes([packet_id, 1, battery])
    if temperature_centi is not None:
        if not -32768 <= temperature_centi <= 32767:
            raise ValueError('Temperature does not fit the signed BTHome field')
        service += b'\x02' + struct.pack('<h', temperature_centi)
    # LE General Discoverable; do not falsely mark this dual-mode adapter BR/EDR-incapable.
    payload = element(1, b'\x02') + element(9, NAME) + element(0x16, service)
    if len(payload) > 31:
        raise ValueError('Legacy advertising payload exceeds 31 bytes')
    return payload


def decode(payload):
    output, offset = {}, 0
    while offset < len(payload):
        length = payload[offset]
        if length < 1 or offset + 1 + length > len(payload):
            raise ValueError('Malformed advertising-data element')
        kind = payload[offset + 1]
        data = payload[offset + 2:offset + length + 1]
        offset += length + 1
        if kind != 0x16 or not data.startswith(b'\xd2\xfc'):
            continue
        if len(data) < 3 or data[2] != 0x40:
            raise ValueError('Expected unencrypted periodic BTHome v2 data')
        values, i, last = {}, 3, -1
        while i < len(data):
            ident = data[i]
            i += 1
            if ident <= last:
                raise ValueError('Object IDs must increase')
            last = ident
            sizes = {0: 1, 1: 1, 2: 2, 3: 2}
            if ident not in sizes or i + sizes[ident] > len(data):
                raise ValueError('Unknown or truncated measurement')
            value = int.from_bytes(data[i:i + sizes[ident]], 'little', signed=ident == 2)
            i += sizes[ident]
            key = {0: 'packet_id', 1: 'battery_percent', 2: 'temperature_centi_c', 3: 'humidity_centi_percent'}[ident]
            values[key] = value
        output.update(values)
    if not output:
        raise ValueError('No supported BTHome service data')
    return output


def read_measurements(power=Path('/sys/class/power_supply'), hwmon=Path('/sys/class/hwmon')):
    batteries = []
    for item in power.glob('*'):
        try:
            if (item / 'type').read_text().strip() == 'Battery':
                batteries.append(item / 'capacity')
        except OSError:
            continue
    if len(batteries) != 1:
        raise ValueError('Expected one actual laptop battery measurement')
    battery = int(batteries[0].read_text())
    measurement = dict(battery_percent=battery, battery_source=str(batteries[0]),
                       temperature_centi_c=None, temperature_source=None,
                       temperature_description='System-reported CPU control temperature, not room temperature')
    for item in hwmon.glob('*'):
        try:
            if (item / 'name').read_text().strip() != 'k10temp':
                continue
            raw = int((item / 'temp1_input').read_text())
        except (OSError, ValueError):
            continue
        measurement['temperature_centi_c'] = round(raw / 10)
        measurement['temperature_source'] = str(item / 'temp1_input')
        break
    encode(0, battery, measurement['temperature_centi_c'])
    return measurement


def allowed(opcode, data):
    if opcode == 0x2005:
        if len(data) != 6 or data[5] & 0xc0 != 0xc0:
            return False
        random_bits = int.from_bytes(data, 'little') & ((1 << 46) - 1)
        return random_bits not in (0, (1 << 46) - 1)
    if opcode == 0x2006:
        return data == PARAMETERS
    if opcode == 0x200a:
        return data in (b'\x00', b'\x01')
    if opcode == 0x2008 and len(data) == 32 and 0 < data[0] <= 31 and not any(data[1 + data[0]:]):
        try:
            values = decode(data[1:1 + data[0]])
            return data[1:1 + data[0]] == encode(values['packet_id'], values['battery_percent'], values.get('temperature_centi_c'))
        except (KeyError, ValueError):
            return False
    return False


def command(sock, opcode, data, responses):
    if not allowed(opcode, data):
        raise ValueError('Command is outside the bounded telemetry-beacon procedure')
    sock.sendall(b'\x01' + struct.pack('<HB', opcode, len(data)) + data)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        sock.settimeout(max(0.001, deadline - time.monotonic()))
        frame = sock.recv(260)
        if len(frame) < 3 or frame[0] != 4 or frame[2] != len(frame) - 3:
            continue
        if frame[1] == 0x0e and len(frame) >= 7 and int.from_bytes(frame[4:6], 'little') == opcode:
            if len(frame) != 7:
                raise ValueError('Expected status-only command completion')
            responses.append(dict(opcode=hex(opcode), parameters=data.hex(' '), response=frame.hex(' ')))
            if frame[6]:
                raise RuntimeError(f'{opcode:#x} returned status {frame[6]:#x}')
            return
        if frame[1] == 0x0f and len(frame) == 7 and int.from_bytes(frame[5:7], 'little') == opcode and frame[3]:
            raise RuntimeError(f'{opcode:#x} rejected with status {frame[3]:#x}')
    raise TimeoutError(f'No matching completion for {opcode:#x}')


def collect(controller, queries, state_file, output, lock_fd):
    decoded, state = json.loads(queries.read_text())['decoded'], json.loads(state_file.read_text())
    if not decoded.get('le_hci_evidence_consistent') or not state.get('state_import_verified'):
        raise ValueError('Verified LE setup required')
    if state.get('post_initialization_scan_state') != dict(field_0x2eb90=0, field_0x2eb94=0, field_0x2ebe0=0):
        raise ValueError('Observed fresh idle state required before advertising')
    repo = HERE.parent.parent
    common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(repo), '-C', str(repo),
        'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
    a, b = (common / 'rt3290-hardware.lock').stat(), os.fstat(lock_fd)
    if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
        raise ValueError('Wrong inherited hardware lock')
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if (Path('/sys/class/bluetooth') / controller / 'device').resolve() != Path('/sys/bus/pci/devices/0000:02:00.1').resolve():
        raise ValueError('Wrong physical controller')
    result = dict(evidence_class='bounded-live-BTHome-telemetry-publisher',
                  observed_at=datetime.datetime.now().astimezone().isoformat(),
                  nonconnectable=True, nonscannable=True, protocol='BTHome v2',
                  command_responses=[], updates=[], advertising_disable_succeeded=False,
                  independent_receiver_confirmed=False)
    try:
        with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
            sock.setsockopt(0, 2, struct.pack('@IIIH2x', 1 << 4, (1 << 14) | (1 << 15), 0, 0))
            sock.bind((int(controller[3:]),))
            address = bytearray(secrets.token_bytes(6))
            address[5] |= 0xc0
            if not allowed(0x2005, address):
                address[0] ^= 1
            command(sock, 0x2005, bytes(address), result['command_responses'])
            command(sock, 0x2006, PARAMETERS, result['command_responses'])
            for packet_id in range(3):
                measured = read_measurements()
                payload = encode(packet_id, measured['battery_percent'], measured['temperature_centi_c'])
                command(sock, 0x2008, bytes([len(payload)]) + payload.ljust(31, b'\x00'), result['command_responses'])
                attempted = False
                try:
                    attempted = True
                    command(sock, 0x200a, b'\x01', result['command_responses'])
                    start = time.monotonic()
                    time.sleep(2)
                    result['updates'].append(dict(measured=measured, payload=payload.hex(' '),
                                                  decoded=decode(payload), enabled_seconds=time.monotonic() - start))
                finally:
                    if attempted:
                        command(sock, 0x200a, b'\x00', result['command_responses'])
                        result['advertising_disable_succeeded'] = True
    except (OSError, RuntimeError, ValueError) as error:
        result['error'] = str(error)
    finally:
        with output.open('x') as destination:
            destination.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return int('error' in result or len(result['updates']) != 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--controller', default='hci0')
    parser.add_argument('--queries', type=Path)
    parser.add_argument('--state', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--lock-fd', type=int, default=9)
    args = parser.parse_args()
    if not args.execute:
        measured = read_measurements()
        payload = encode(0, measured['battery_percent'], measured['temperature_centi_c'])
        print(json.dumps(dict(execute=False, measurements=measured, payload=payload.hex(' '), decoded=decode(payload),
                              plan='Three nonconnectable telemetry updates, each enabled for two seconds'), indent=2))
        return
    if os.geteuid() != 0 or not re.fullmatch('hci[0-9]+', args.controller) or any(x is None for x in (args.queries, args.state, args.output)):
        parser.error('Root, controller, preceding setup evidence and a new output are required')
    raise SystemExit(collect(args.controller, args.queries, args.state, args.output, args.lock_fd))


if __name__ == '__main__':
    main()
