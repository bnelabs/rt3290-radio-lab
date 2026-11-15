#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""One ten-second passive legacy BLE listen; publish aggregate observations only."""
import argparse
from collections import Counter
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import time

HERE = Path(__file__).resolve().parent
PARAMETERS = struct.pack('<BHHBB', 0, 0x00a0, 0x0030, 0, 0)


def parse_reports(frame):
    if len(frame) < 3 or frame[:2] != b'\x04\x3e':
        return []
    if frame[2] != len(frame) - 3:
        raise ValueError('Malformed H4 event length')
    if len(frame) < 4 or frame[3] != 2:
        return []
    if len(frame) < 5 or frame[4] == 0:
        raise ValueError('Missing advertising report count')
    rows, offset = [], 5
    for _ in range(frame[4]):
        if offset + 10 > len(frame):
            raise ValueError('Truncated advertising report')
        event, address_type = frame[offset:offset + 2]
        length = frame[offset + 8]
        end = offset + 10 + length
        if event > 4 or address_type > 1 or length > 31 or end > len(frame):
            raise ValueError('Invalid legacy report fields or length')
        rows.append(dict(event_type=event, address_type=address_type,
                         address=frame[offset + 2:offset + 8],
                         data=frame[offset + 9:end - 1],
                         rssi=struct.unpack('b', frame[end - 1:end])[0]))
        offset = end
    if offset != len(frame):
        raise ValueError('Unexpected trailing report bytes')
    return rows


class Totals:
    def __init__(self):
        self.reports = 0
        self.addresses = set()
        self.types, self.lengths = Counter(), Counter()
        self.rssi = []
        self.malformed = 0
        self.phase = 'unspecified'
        self.phase_counts = Counter()

    def add(self, frame):
        try:
            rows = parse_reports(frame)
        except ValueError:
            self.malformed += 1
            return
        for row in rows:
            self.reports += 1
            self.phase_counts[self.phase] += 1
            self.addresses.add((row['address_type'], row['address']))
            self.types[row['event_type']] += 1
            self.lengths[len(row['data'])] += 1
            if -127 <= row['rssi'] <= 20:
                self.rssi.append(row['rssi'])

    def result(self):
        return dict(advertising_reports=self.reports, distinct_reported_addresses=len(self.addresses),
                    address_count_is_not_physical_device_count=True,
                    event_type_counts=dict(self.types), data_length_counts=dict(self.lengths),
                    malformed_events=self.malformed,
                    report_counts_by_phase=dict(self.phase_counts),
                    receive_window_advertising_reports=self.phase_counts['receive_window'],
                    rssi_dbm_range=[min(self.rssi), max(self.rssi)] if self.rssi else None,
                    names_addresses_and_payloads_omitted=True,
                    controlled_transmitter=False, independent_RF_CRC_checked=False)


def command(sock, opcode, parameters, totals, responses):
    allowed = opcode == 0x200b and parameters == PARAMETERS
    allowed |= opcode == 0x200c and parameters in (b'\x00\x01', b'\x01\x01')
    if not allowed:
        raise ValueError('Command outside the fixed passive-listen procedure')
    sock.sendall(b'\x01' + struct.pack('<HB', opcode, len(parameters)) + parameters)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        sock.settimeout(max(0.001, deadline - time.monotonic()))
        frame = sock.recv(260)
        totals.add(frame)
        if len(frame) >= 7 and frame[:2] == b'\x04\x0e' and frame[2] == len(frame) - 3 and int.from_bytes(frame[4:6], 'little') == opcode:
            if len(frame) != 7:
                raise ValueError('Scan command completion must contain exactly one status byte')
            responses.append(dict(opcode=hex(opcode), parameters=parameters.hex(' '), response=frame.hex(' ')))
            if frame[6]:
                raise RuntimeError(f'Command {opcode:#x} returned status {frame[6]:#x}')
            return
        if len(frame) == 7 and frame[:2] == b'\x04\x0f' and int.from_bytes(frame[5:7], 'little') == opcode and frame[3]:
            raise RuntimeError(f'Command {opcode:#x} rejected: {frame[3]:#x}')
    raise TimeoutError(f'No completion for {opcode:#x}')


def validate_ready(decoded, state):
    if not (decoded['le_hci_evidence_consistent'] and decoded['advertised_commands']['le_set_scan_parameters'] and decoded['advertised_commands']['le_set_scan_enable']):
        raise ValueError('Successful local LE evidence is required first')
    if not state.get('state_import_verified') or state.get('post_initialization_scan_state') != dict(field_0x2eb90=0, field_0x2eb94=0, field_0x2ebe0=0):
        raise ValueError('Fresh, observed idle scan state is required')


def collect(controller, queries, state_file, output, lock_fd):
    validate_ready(json.loads(queries.read_text())['decoded'], json.loads(state_file.read_text()))
    repo = HERE.parent.parent
    common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(repo), '-C', str(repo),
        'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
    a, b = (common / 'rt3290-hardware.lock').stat(), os.fstat(lock_fd)
    if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
        raise ValueError('Wrong inherited hardware lock')
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    parent = (Path('/sys/class/bluetooth') / controller / 'device').resolve()
    if parent != Path('/sys/bus/pci/devices/0000:02:00.1').resolve():
        raise ValueError('Wrong controller parent')
    totals = Totals()
    result = dict(evidence_class='live-opportunistic-passive-LE-listen',
                  observed_at=datetime.datetime.now().astimezone().isoformat(),
                  scan_type=0, interval_ms=100, window_ms=30, requested_receive_window_seconds=10,
                  counting_scope='All command waits plus receive window, with separate phase counts',
                  initial_scan_idle_observed=True,
                  command_responses=[], scan_disable_succeeded=False)
    try:
        with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
            sock.setsockopt(0, 2, struct.pack('@IIIH2x', 1 << 4, (1 << 14) | (1 << 15), 1 << (62 - 32), 0))
            sock.bind((int(controller[3:]),))
            attempted = False
            enable_started = None
            try:
                totals.phase = 'parameter_wait'
                command(sock, 0x200b, PARAMETERS, totals, result['command_responses'])
                attempted = True
                totals.phase = 'enable_wait'
                enable_started = time.monotonic()
                command(sock, 0x200c, b'\x01\x01', totals, result['command_responses'])
                totals.phase = 'receive_window'
                window_started = time.monotonic()
                deadline = window_started + 10
                while time.monotonic() < deadline:
                    sock.settimeout(max(0.001, deadline - time.monotonic()))
                    try:
                        totals.add(sock.recv(260))
                    except socket.timeout:
                        break
                result['actual_receive_window_seconds'] = time.monotonic() - window_started
            finally:
                if attempted:
                    totals.phase = 'disable_wait'
                    command(sock, 0x200c, b'\x00\x01', totals, result['command_responses'])
                    result['scan_disable_succeeded'] = True
                    result['enable_attempt_to_disable_complete_seconds'] = time.monotonic() - enable_started
    except (OSError, RuntimeError, ValueError) as error:
        result['error'] = str(error)
    finally:
        result.update(totals.result())
        with output.open('x') as destination:
            destination.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return int('error' in result or not result['scan_disable_succeeded'])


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
        print(json.dumps(dict(execute=False, passive_scan_type=0, duration_seconds=10,
                              interval_ms=100, window_ms=30, published_data='aggregate only')))
        return
    if os.geteuid() != 0 or not re.fullmatch('hci[0-9]+', args.controller) or args.queries is None or args.state is None or args.output is None:
        parser.error('Root, controller, preceding query evidence and new output are required')
    raise SystemExit(collect(args.controller, args.queries, args.state, args.output, args.lock_fd))


if __name__ == '__main__':
    main()
