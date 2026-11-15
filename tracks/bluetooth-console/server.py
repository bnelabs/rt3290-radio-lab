#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Coordinator-owned, one-client BLE ATT text console. Default is PLAN only."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import select
import signal
import socket
import struct
import subprocess
import time

from att import ATT, MAX_MTU, NAME, SERVICE_UUID, TEXT_UUID, VALUE_HANDLE
from linux_bt import (AF_BT, BTPROTO_HCI, BTPROTO_L2CAP, SOL_BT, BT_SECURITY, BT_RCVMTU,
                      NativeABI, HCI, ADV_PARAMETERS, ADV_PAYLOAD, EMPTY_SCAN_RESPONSE,
                      sockaddr_hci, sockaddr_l2, read_mgmt_info, require_mgmt_ready)

HERE = Path(__file__).resolve().parent
HELPER_SHA = '3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b'


class Journal:
    def __init__(self, path):
        if path.parent.stat().st_mode & 0o077:
            raise ValueError('Journal parent must be private (mode0700)')
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        self.path, self.count, self.size, self.failed = path, 0, 0, False

    def add(self, kind, value):
        if self.failed:
            return
        line = (json.dumps(dict(kind=kind, monotonic=time.monotonic(), hex=value.hex())) + '\n').encode()
        if self.count >= 1024 or self.size + len(line) > 262144:
            self.failed = True
            return
        try:
            if os.write(self.fd, line) != len(line):
                raise OSError('Short journal write')
            self.count += 1
            self.size += len(line)
        except OSError:
            # Preserve cleanup even if logging fails; the serving loop stops.
            self.failed = True

    def close(self):
        os.close(self.fd)


def check_context(controller, queries_path, state_path):
    if os.geteuid() != 0 or platform.machine() != 'x86_64' or platform.release() != '6.8.0-149-generic':
        raise ValueError('Reviewed root x86-64 kernel 6.8.0-149-generic required')
    if not re.fullmatch('hci[0-9]+', controller):
        raise ValueError('Invalid controller index')
    common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(HERE.parent.parent),
        '-C', str(HERE.parent.parent), 'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
    a, b = (common / 'rt3290-hardware.lock').stat(), os.fstat(9)
    if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
        raise ValueError('Inherited common hardware lock FD9 required')
    fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'bluetooth.service']).returncode == 0:
        raise ValueError('bluetoothd must be stopped by the coordinator')
    if (Path('/sys/class/bluetooth') / controller / 'device').resolve() != Path('/sys/bus/pci/devices/0000:02:00.1').resolve():
        raise ValueError('Wrong PCI controller')
    state, queries = json.loads(state_path.read_text()), json.loads(queries_path.read_text())
    if not state.get('state_import_verified') or state.get('post_initialization_scan_state') != dict(field_0x2eb90=0, field_0x2eb94=0, field_0x2ebe0=0):
        raise ValueError('Bridge verified idle state required')
    if not queries['decoded'].get('le_hci_evidence_consistent') or queries.get('query_errors'):
        raise ValueError('Successful local LE information queries required')
    pid = state['helper_pid']
    process = Path('/proc') / str(pid)
    ticks = int((process / 'stat').read_text().rsplit(')', 1)[1].split()[19])
    if ticks != state['process_start_ticks'] or hashlib.sha256((process / 'exe').read_bytes()).hexdigest() != HELPER_SHA:
        raise ValueError('Running helper identity mismatch')


def serve_pdus(client, journal, deadline, engine=None, stats=None):
    engine = engine or ATT()
    result = stats if stats is not None else {}
    result.update(att_pdus_received=0, att_responses_queued=0, writes_accepted=0,
                  custom_read_responses_queued=0, full_reads_after_write=0,
                  negotiated_mtu=23, phone_confirmed_response=False)
    last_counted_write = 0
    while time.monotonic() < deadline and result['att_pdus_received'] < 256:
        client.settimeout(max(.001, min(1, deadline - time.monotonic())))
        try:
            pdu, _, flags, _ = client.recvmsg(MAX_MTU + 1)
        except socket.timeout:
            continue
        if not pdu:
            result['client_closed'] = True
            break
        journal.add('att_rx', pdu)
        if flags & socket.MSG_TRUNC or len(pdu) > MAX_MTU:
            raise ValueError('Oversize ATT SDU; closing this session')
        response = engine.handle(pdu)
        result['att_pdus_received'] += 1
        result['writes_accepted'] = len(engine.writes)
        result['negotiated_mtu'] = engine.mtu
        if response is not None:
            if len(response) > engine.mtu:
                raise ValueError('ATT response exceeds negotiated MTU')
            if client.send(response) != len(response):
                raise OSError('Short sequenced-packet ATT send')
            journal.add('att_tx', response)
            result['att_responses_queued'] += 1
            if pdu == b'\x0a' + struct.pack('<H', VALUE_HANDLE) and response[:1] == b'\x0b':
                result['custom_read_responses_queued'] += 1
                if response == b'\x0b' + engine.value and len(engine.writes) > last_counted_write:
                    result['full_reads_after_write'] += 1
                    last_counted_write = len(engine.writes)
        if journal.failed:
            raise OSError('Private journal limit or I/O failure')
    result['request_limit_reached'] = result['att_pdus_received'] == 256
    return result


def run(args):
    check_context(args.controller, args.queries, args.state)
    index = int(args.controller[3:])
    started = time.monotonic()
    deadline = started + args.seconds
    # Reserve six seconds for an owned Disconnect status/event, or advertising off.
    serving_deadline = deadline - 6
    result = dict(evidence_class='bounded-LE-ATT-text-console', service_uuid=SERVICE_UUID,
                  characteristic_uuid=TEXT_UUID, device_name=NAME.decode(),
                  overall_limit_seconds=args.seconds, setup_succeeded=False, listener_ready=False,
                  advertising_enable_succeeded=False, accepted_ATT_channel=False,
                  matching_peripheral_connection=False, advertising_ended_by_connection=False,
                  explicit_advertising_disable_succeeded=False, owned_disconnect_confirmed=False,
                  owned_disconnect_status_race_confirmed=False,
                  phone_confirmed_response=False, payloads_and_peer_identifiers_omitted=True)
    journal = Journal(args.journal)
    att_stats = {}
    listener = raw = client = hci = None
    enable_attempted = False
    old_handlers = {}
    def stop(signum, _):
        raise InterruptedError(f'Session interrupted by signal {signum}')
    for sig in (signal.SIGINT, signal.SIGTERM):
        old_handlers[sig] = signal.signal(sig, stop)
    try:
        abi = NativeABI()
        info = read_mgmt_info(index, abi, journal=journal)
        result['management_info_read'] = True
        result['kernel_current_settings'] = hex(info['current_settings'])
        result['kernel_supported_settings'] = hex(info['supported_settings'])
        result['kernel_LE_enabled'] = bool(info['current_settings'] & (1 << 9))
        result['kernel_powered'] = bool(info['current_settings'] & 1)
        require_mgmt_ready(info, args.address)
        listener = socket.socket(AF_BT, socket.SOCK_SEQPACKET, BTPROTO_L2CAP)
        listener.setsockopt(SOL_BT, BT_SECURITY, b'\x01\x00')
        abi.bind(listener, sockaddr_l2(args.address))
        listener.setsockopt(SOL_BT, BT_RCVMTU, struct.pack('<H', MAX_MTU))
        listener.listen(1)
        listener.setblocking(False)
        result['listener_ready'] = True
        result['setup_succeeded'] = True
        if args.listen_preflight:
            result['listen_preflight_only'] = True
            print(json.dumps(dict(event='listener_ready', advertising=False,
                session_remaining_seconds=max(0, round(deadline - time.monotonic(), 1)))), flush=True)
            remaining = max(0, deadline - time.monotonic())
            if select.select([listener], [], [], remaining)[0]:
                raise RuntimeError('Unexpected connection during listen-only preflight')
        else:
            raw = socket.socket(AF_BT, socket.SOCK_RAW, BTPROTO_HCI)
            raw.setsockopt(0, 2, struct.pack('@IIIH2x', 1 << 4, (1 << 14) | (1 << 15) | (1 << 5), 1 << 30, 0))
            abi.bind(raw, sockaddr_hci(index))
            hci = HCI(raw, journal, deadline=serving_deadline)
            hci.command(0x2006, ADV_PARAMETERS)
            hci.command(0x2008, ADV_PAYLOAD)
            hci.command(0x2009, EMPTY_SCAN_RESPONSE)
            result['advertising_parameters_configured'] = True
            enable_attempted = True
            hci.command(0x200a, b'\1')
            result['advertising_enable_succeeded'] = True
            print(json.dumps(dict(event='console_ready', name=NAME.decode(),
                service_uuid=SERVICE_UUID, text_uuid=TEXT_UUID,
                session_remaining_seconds=max(0, round(serving_deadline - time.monotonic(), 1)))), flush=True)
            remaining = serving_deadline - time.monotonic()
            if remaining > 0 and select.select([listener], [], [], remaining)[0]:
                client = abi.accept(listener)
                result['accepted_ATT_channel'] = True
                address, kind = abi.peer(client)
                hci.own_connection(address, kind)
                result['matching_peripheral_connection'] = True
                result['advertising_ended_by_connection'] = True
                serve_pdus(client, journal, serving_deadline, stats=att_stats)
            else:
                result['no_client_before_deadline'] = True
    except (OSError, ValueError, RuntimeError) as error:
        result['error'] = str(error)
    finally:
        # Cleanup commands never depend on the journal remaining writable.
        if hci is not None:
            hci.deadline = deadline
            try:
                # Observe an already queued peer disconnect before requesting one.
                for _ in range(32):
                    if time.monotonic() >= deadline or not select.select([raw], [], [], 0)[0]:
                        break
                    hci.receive(min(.01, deadline - time.monotonic()))
                if hci.owned_handle is not None:
                    # A verified peripheral connection terminates legacy ADV_IND.
                    hci.disconnect_owned()
                    result['owned_disconnect_confirmed'] = hci.owned_handle in hci.disconnected
                elif enable_attempted:
                    hci.command(0x200a, b'\0')
                    result['explicit_advertising_disable_succeeded'] = True
            except (OSError, ValueError, RuntimeError) as error:
                result['cleanup_error'] = str(error)
            result['owned_disconnect_status_race_confirmed'] = hci.disconnect_status_race_confirmed
            result['hci_command_statuses'] = hci.responses
        for item in (client, listener, raw):
            if item is not None:
                item.close()
        journal.close()
        for sig, old in old_handlers.items():
            signal.signal(sig, old)
        result['elapsed_seconds'] = time.monotonic() - started
        result.update(att_stats)
        result['private_journal_records'] = journal.count
        result['private_journal_incomplete'] = journal.failed
        result['private_journal_sha256'] = hashlib.sha256(args.journal.read_bytes()).hexdigest()
        with args.summary.open('x') as output:
            output.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return int('error' in result or 'cleanup_error' in result or journal.failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--controller', default='hci0')
    parser.add_argument('--address')
    parser.add_argument('--queries', type=Path)
    parser.add_argument('--state', type=Path)
    parser.add_argument('--journal', type=Path)
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--seconds', type=int, default=120)
    parser.add_argument('--listen-preflight', action='store_true', help='Bind/listen only; no advertising or ATT session, maximum10seconds.')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps(dict(execute=False, bluetooth_sockets_opened=False, seconds_max=10 if args.listen_preflight else 600,
            transport='Linux L2CAP LE-public fixed CID4, PSM0, securityLOW', name=NAME.decode(),
            service_uuid=SERVICE_UUID, text_uuid=TEXT_UUID, value_handle=VALUE_HANDLE,
            ATT_mtu_default=23, ATT_mtu_max=64, text_limit_bytes=48,
            proof='owned phone writes fresh nonce and reads matching ack:nonce')))
        return
    if args.listen_preflight:
        args.seconds = min(args.seconds, 10)
    if not (1 <= args.seconds <= 10 if args.listen_preflight else 15 <= args.seconds <= 600) or any(getattr(args, key) is None for key in ('address', 'queries', 'state', 'journal', 'summary')):
        parser.error('Execution requires address, query/state evidence, new private journal/summary, and15..600seconds')
    if args.summary.exists() or args.journal.exists():
        parser.error('Never overwrite an earlier console session')
    raise SystemExit(run(args))


if __name__ == '__main__':
    main()
