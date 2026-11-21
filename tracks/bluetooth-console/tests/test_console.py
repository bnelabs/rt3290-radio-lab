# SPDX-License-Identifier: GPL-2.0-only
import ctypes
import io
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from att import ATT, NAME, SERVICE_UUID, TEXT_UUID, VALUE_HANDLE, u16, uuid_wire
from linux_bt import (ADV_DATA, ADV_PARAMETERS, ADV_PAYLOAD, HCI, HCICommandError, sockaddr_l2, sockaddr_hci,
                      parse_mgmt_info, require_mgmt_ready, address_bytes)
from server import Journal, serve_pdus, main, run


class MemoryJournal:
    failed = False
    def __init__(self): self.rows = []
    def add(self, kind, value): self.rows.append((kind, value))


class FakeSocket:
    def __init__(self, frames=()): self.frames, self.sent = list(frames), []
    def settimeout(self, _): pass
    def recv(self, _):
        if not self.frames: raise TimeoutError('Inert fixture exhausted')
        return self.frames.pop(0)
    def recvmsg(self, _): return self.frames.pop(0), [], 0, None
    def sendall(self, value): self.sent.append(value)
    def send(self, value): self.sent.append(value); return len(value)


def complete(opcode, status=0, extra=b''):
    p = b'\x01' + u16(opcode) + bytes([status]) + extra
    return b'\x04\x0e' + bytes([len(p)]) + p


def connection(address, handle=0x31):
    p = b'\x01\x00' + u16(handle) + b'\x01\x00' + address + u16(24) + u16(0) + u16(200) + b'\x00'
    return b'\x04\x3e' + bytes([len(p)]) + p


class ATTTests(unittest.TestCase):
    def setUp(self): self.att = ATT()
    def test_default_and_negotiated_mtu(self):
        self.assertEqual(self.att.mtu, 23)
        self.assertEqual(self.att.handle(b'\x02' + u16(517)), b'\x03' + u16(64))
        self.assertEqual(self.att.mtu, 64)
        self.assertEqual(ATT().handle(b'\x02' + u16(22))[-1], 4)
    def test_primary_service_discovery_paginates_uuid_width(self):
        first = self.att.handle(bytes.fromhex('100100ffff0028'))
        self.assertEqual(first, bytes.fromhex('1106010005000018060006000118'))
        second = self.att.handle(bytes.fromhex('100700ffff0028'))
        self.assertEqual(second, b'\x11\x14' + u16(7) + u16(10) + uuid_wire(SERVICE_UUID))
    def test_128bit_characteristic_declaration(self):
        actual = self.att.handle(bytes.fromhex('0807000a000328'))
        self.assertEqual(actual, b'\x09\x15' + u16(8) + b'\x0a' + u16(9) + uuid_wire(TEXT_UUID))
        self.assertEqual(len(actual), 23)
    def test_find_information_and_find_service_by_value(self):
        self.assertEqual(self.att.handle(b'\x04' + u16(VALUE_HANDLE) + u16(10)), b'\x05\x02' + u16(VALUE_HANDLE) + uuid_wire(TEXT_UUID))
        self.assertEqual(self.att.handle(b'\x06' + u16(1) + u16(0xffff) + u16(0x2800) + uuid_wire(SERVICE_UUID)), b'\x07' + u16(7) + u16(10))
    def test_ping_and_fresh_nonce_readback(self):
        self.assertEqual(self.att.handle(b'\x12' + u16(VALUE_HANDLE) + b'ping'), b'\x13')
        self.assertEqual(self.att.handle(b'\x0a' + u16(VALUE_HANDLE)), b'\x0bpong')
        self.att.handle(b'\x12' + u16(VALUE_HANDLE) + b'ios-rt3-7c91')
        self.assertEqual(self.att.handle(b'\x0a' + u16(VALUE_HANDLE)), b'\x0back:ios-rt3-7c91')
    def test_blob_read_of_bounded_long_value(self):
        self.att.handle(b'\x02' + u16(64))
        self.att.handle(b'\x12' + u16(VALUE_HANDLE) + b'a' * 48)
        self.assertEqual(self.att.handle(b'\x0c' + u16(VALUE_HANDLE) + u16(4)), b'\x0d' + b'a' * 48)
        self.assertEqual(self.att.handle(b'\x0c' + u16(VALUE_HANDLE) + u16(53))[-1], 7)
    def test_readonly_invalid_utf8_control_and_oversize_writes(self):
        self.assertEqual(self.att.handle(b'\x12' + u16(3) + b'x')[-1], 3)
        for value in (b'\xff', b'\0', b'\n'):
            self.assertEqual(self.att.handle(b'\x12' + u16(VALUE_HANDLE) + value)[-1], 0x13)
        self.att.handle(b'\x02' + u16(64))
        self.assertEqual(self.att.handle(b'\x12' + u16(VALUE_HANDLE) + b'a' * 49)[-1], 0x0d)
        self.assertEqual(self.att.value, b'ready')
    def test_unknown_handle_and_invalid_ranges(self):
        self.assertEqual(self.att.handle(b'\x0a' + u16(99)), b'\x01\x0a' + u16(99) + b'\x01')
        self.assertEqual(self.att.handle(bytes.fromhex('100000ffff0028'))[-1], 1)
        self.assertEqual(self.att.handle(bytes.fromhex('100100ffff0129'))[-1], 0x10)
    def test_commands_responses_and_long_write_procedures_do_not_execute(self):
        self.assertIsNone(self.att.handle(b'\x52' + u16(VALUE_HANDLE) + b'ping'))
        self.assertEqual(self.att.value, b'ready')
        self.assertIsNone(self.att.handle(b'\x13'))
        self.assertEqual(self.att.handle(b'\x16' + u16(VALUE_HANDLE) + u16(0) + b'ping')[-1], 6)
        self.assertEqual(self.att.handle(b'\x18\x01')[-1], 6)
    def test_malformed_requests_never_exceed_mtu(self):
        for pdu in (b'\x02', b'\x04', b'\x08\x01', b'\x0c\x07', b'\x12', b'\x0a'+bytes(64)):
            result = self.att.handle(pdu)
            self.assertEqual(result[0], 1)
            self.assertLessEqual(len(result), 23)


class ABITests(unittest.TestCase):
    def test_le_public_fixed_cid_sockaddr_bytes(self):
        actual = sockaddr_l2('12:34:56:78:9A:BC')
        self.assertEqual(len(actual), 14)
        self.assertEqual(actual.hex(), '1f000000bc9a7856341204000100')
        self.assertEqual(sockaddr_hci(0xffff, 3), bytes.fromhex('1f00ffff0300'))
    def test_uuid_and_advertising_payload_byte_order(self):
        self.assertEqual(uuid_wire(SERVICE_UUID).hex(), '010000000000529c7d4a1e4b0090327a')
        self.assertLessEqual(len(ADV_DATA), 31)
        self.assertEqual(ADV_DATA[:3], bytes.fromhex('020102'))
        self.assertEqual(len(ADV_PAYLOAD), 32)
        self.assertEqual(struct.unpack('<HHBBB6sBB', ADV_PARAMETERS), (160, 240, 0, 0, 0, bytes(6), 7, 0))
    def test_management_info_and_kernel_le_precondition(self):
        address = address_bytes('12:34:56:78:9A:BC')
        data = address + b'\x06' + u16(91) + struct.pack('<II', 0x201, 0x201) + bytes(263)
        self.assertEqual(len(data), 280)
        payload = u16(4) + b'\0' + data
        frame = struct.pack('<HHH', 1, 0, len(payload)) + payload
        value = parse_mgmt_info(frame, 0)
        require_mgmt_ready(value, '12:34:56:78:9A:BC')
        for current in (0, 1, 0x200, 0x601):
            with self.subTest(current=current), self.assertRaises(ValueError):
                require_mgmt_ready(dict(value, current_settings=current), '12:34:56:78:9A:BC')
    def test_management_rejects_truncation_and_error(self):
        with self.assertRaises(ValueError): parse_mgmt_info(b'\1', 0)
        with self.assertRaises(RuntimeError): parse_mgmt_info(struct.pack('<HHH', 1, 0, 3) + u16(4) + b'\x0c', 0)
        with self.assertRaises(RuntimeError): parse_mgmt_info(struct.pack('<HHH', 2, 0, 3) + u16(4) + b'\x0c', 0)
    def test_no_socket_open_in_default_plan(self):
        with patch('socket.socket', side_effect=AssertionError('No Bluetooth socket allowed')), patch('sys.argv', ['server.py']), patch('sys.stdout', new_callable=io.StringIO) as stdout:
            main()
            self.assertFalse(json.loads(stdout.getvalue())['bluetooth_sockets_opened'])


class TransportTests(unittest.TestCase):
    def test_hci_fixed_command_and_completion(self):
        sock, journal = FakeSocket([complete(0x2006)]), MemoryJournal()
        hci = HCI(sock, journal)
        hci.command(0x2006, ADV_PARAMETERS)
        self.assertEqual(sock.sent, [b'\1' + u16(0x2006) + b'\x0f' + ADV_PARAMETERS])
    def test_unapproved_hci_commands_rejected_before_send(self):
        sock, hci = FakeSocket(), HCI(FakeSocket(), MemoryJournal())
        for op, params in ((0x2005, bytes(6)), (0x200d, b''), (0x201e, bytes(3)), (0x0406, b'\x01\x00\x13'), (0x200a, b'\x02')):
            with self.subTest(op=op), self.assertRaises(ValueError): hci.command(op, params)
        self.assertEqual(hci.sock.sent, [])
    def test_bad_or_oversize_completions_are_stop_conditions(self):
        for frame in (complete(0x200a, 0x0c), complete(0x200a, extra=b'\0')):
            with self.subTest(frame=frame), self.assertRaises((ValueError, RuntimeError)):
                HCI(FakeSocket([frame]), MemoryJournal()).command(0x200a, b'\1')
    def test_expired_deadline_does_not_send(self):
        sock = FakeSocket()
        with self.assertRaises(TimeoutError):
            HCI(sock, MemoryJournal(), deadline=time.monotonic()-1).command(0x200a, b'\1')
        self.assertEqual(sock.sent, [])
    def test_matching_peripheral_connection_and_owned_disconnect(self):
        address = bytes.fromhex('bc9a78563412')
        status = bytes.fromhex('040f0400010604')
        done = bytes.fromhex('04050400310013')
        hci = HCI(FakeSocket([connection(address), status, done]), MemoryJournal())
        self.assertEqual(hci.own_connection(address, 1), 0x31)
        hci.disconnect_owned()
        self.assertIn(0x31, hci.disconnected)
        self.assertEqual(hci.sock.sent, [bytes.fromhex('01060403310013')])

    def owned_hci(self, frames):
        hci = HCI(FakeSocket(frames), MemoryJournal(), deadline=time.monotonic()+1)
        hci.owned_handle = 0x31
        return hci

    def test_already_confirmed_disconnect_sends_no_command(self):
        hci = self.owned_hci([])
        hci.disconnected.add(0x31)
        hci.disconnect_owned()
        self.assertEqual(hci.sock.sent, [])
        self.assertFalse(hci.disconnect_status_race_confirmed)

    def test_peer_disconnect_before_unknown_connection_status_confirms_race(self):
        for status in (bytes.fromhex('040f0402010604'), complete(0x0406, 2)):
            with self.subTest(event=status[1]):
                hci = self.owned_hci([bytes.fromhex('04050400310013'), status])
                hci.disconnect_owned()
                self.assertTrue(hci.disconnect_status_race_confirmed)
                self.assertIn(0x31, hci.disconnected)
                self.assertEqual(hci.responses[-1]['status'], 2)
                self.assertEqual(hci.responses[-1]['opcode'], '0x406')
                self.assertEqual(len(hci.sock.sent), 1)

    def test_unknown_connection_status_before_peer_disconnect_confirms_race(self):
        hci = self.owned_hci([bytes.fromhex('040f0402010604'), bytes.fromhex('04050400310013')])
        hci.disconnect_owned()
        self.assertTrue(hci.disconnect_status_race_confirmed)
        self.assertEqual(hci.responses, [dict(opcode='0x406', status=2, event='command_status')])
        self.assertEqual(hci.sock.frames, [])
        self.assertEqual(len(hci.sock.sent), 1)

    def test_unknown_connection_without_disconnect_proof_still_fails(self):
        hci = self.owned_hci([bytes.fromhex('040f0402010604')])
        with self.assertRaises(TimeoutError):
            hci.disconnect_owned()
        self.assertFalse(hci.disconnect_status_race_confirmed)
        self.assertNotIn(0x31, hci.disconnected)
        self.assertEqual(hci.responses[-1]['status'], 2)
        # Expiry after the rejection must not start another receive or command.
        hci = self.owned_hci([bytes.fromhex('040f0402010604')])
        hci.deadline = 1
        with patch('linux_bt.time.monotonic', side_effect=[0, 0, 0, 0, 0, 2, 2]), self.assertRaises(TimeoutError):
            hci.disconnect_owned()
        self.assertEqual(len(hci.sock.sent), 1)

    def test_wrong_handle_or_failed_disconnect_event_is_not_proof(self):
        for event in (bytes.fromhex('04050400320013'), bytes.fromhex('04050403310013')):
            with self.subTest(event=event):
                hci = self.owned_hci([bytes.fromhex('040f0402010604'), event])
                with self.assertRaises(TimeoutError):
                    hci.disconnect_owned()
                self.assertFalse(hci.disconnect_status_race_confirmed)
                self.assertNotIn(0x31, hci.disconnected)

    def test_other_command_status_fails_even_with_owned_disconnect_event(self):
        for status in (3, 0x0c):
            with self.subTest(status=status):
                hci = self.owned_hci([bytes.fromhex('04050400310013'),
                                      b'\x04\x0f\x04' + bytes([status]) + b'\x01\x06\x04'])
                with self.assertRaises(HCICommandError) as error:
                    hci.disconnect_owned()
                self.assertEqual((error.exception.opcode, error.exception.status), (0x0406, status))
                self.assertIn(0x31, hci.disconnected)
                self.assertFalse(hci.disconnect_status_race_confirmed)
                self.assertEqual(hci.responses[-1]['status'], status)

    def test_bounded_serving_records_nonce_exchange_without_phone_claim(self):
        nonce = b'ios-rt3-7c91'
        sock = FakeSocket([b'\x12' + u16(VALUE_HANDLE) + nonce, b'\x0a' + u16(VALUE_HANDLE), b''])
        result = serve_pdus(sock, MemoryJournal(), time.monotonic()+1)
        self.assertEqual(sock.sent, [b'\x13', b'\x0back:' + nonce])
        self.assertEqual(result['writes_accepted'], 1)
        self.assertEqual(result['full_reads_after_write'], 1)
        self.assertFalse(result['phone_confirmed_response'])
        self.assertNotIn(nonce.decode(), json.dumps(result))
    def test_request_cap_and_private_journal_bound(self):
        sock = FakeSocket([b'\x0a' + u16(3)] * 256)
        result = serve_pdus(sock, MemoryJournal(), time.monotonic()+1)
        self.assertTrue(result['request_limit_reached'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'private.jsonl'
            journal = Journal(path)
            for _ in range(1100): journal.add('att_rx', bytes(64))
            journal.close()
            self.assertTrue(journal.failed)
            self.assertLessEqual(path.stat().st_size, 262144)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)



class RuntimeFixtures(unittest.TestCase):
    def fixture(self, *, preflight=False, le=True, enable_status=0):
        class InertSocket(FakeSocket):
            closed = False
            def setsockopt(self, *args): pass
            def listen(self, backlog): self.backlog = backlog
            def setblocking(self, value): pass
            def close(self): self.closed = True
        class InertABI:
            def bind(self, sock, raw): self.bound = raw
        listener = InertSocket()
        raw = InertSocket([complete(0x2006), complete(0x2008), complete(0x2009), complete(0x200a, enable_status), complete(0x200a)])
        info = dict(address=address_bytes('12:34:56:78:9A:BC'), supported_settings=0x201,
                    current_settings=0x201 if le else 1)
        with tempfile.TemporaryDirectory() as directory:
            args = SimpleNamespace(controller='hci0', queries=Path('unused'), state=Path('unused'),
                    address='12:34:56:78:9A:BC', seconds=10 if preflight else 120,
                    listen_preflight=preflight, journal=Path(directory)/'raw.jsonl', summary=Path(directory)/'summary.json')
            sockets = [listener] if preflight else [listener, raw]
            with patch('server.check_context'), patch('server.NativeABI', return_value=InertABI()), patch('server.read_mgmt_info', return_value=info), patch('server.socket.socket', side_effect=sockets) as factory, patch('server.select.select', return_value=([],[],[])), patch('sys.stdout', new_callable=io.StringIO) as stdout:
                code = run(args)
                result = json.loads(args.summary.read_text())
                first = json.loads(stdout.getvalue().splitlines()[0]) if le and (preflight or not enable_status) else None
                if first is not None:
                    self.assertEqual(first['event'], 'listener_ready' if preflight else 'console_ready')
                    self.assertNotIn('address', first)
                    self.assertNotIn('peer', first)
                    self.assertGreaterEqual(first['session_remaining_seconds'], 0)
            return code, result, listener, raw, factory.call_count

    def test_no_client_path_disables_advertising_and_closes_sockets(self):
        code, result, listener, raw, count = self.fixture()
        self.assertEqual(code, 0)
        self.assertTrue(result['listener_ready'])
        self.assertTrue(result['advertising_enable_succeeded'])
        self.assertTrue(result['explicit_advertising_disable_succeeded'])
        self.assertTrue(result['no_client_before_deadline'])
        self.assertTrue(listener.closed and raw.closed)
        self.assertEqual(count, 2)
        self.assertEqual([int.from_bytes(p[1:3], 'little') for p in raw.sent], [0x2006,0x2008,0x2009,0x200a,0x200a])

    def test_listen_preflight_never_opens_hci_advertising_socket(self):
        code, result, listener, raw, count = self.fixture(preflight=True)
        self.assertEqual(code, 0)
        self.assertTrue(result['listener_ready'])
        self.assertFalse(result['advertising_enable_succeeded'])
        self.assertEqual(count, 1)
        self.assertEqual(raw.sent, [])
        self.assertTrue(listener.closed)

    def test_kernel_le_off_stops_before_listener_and_advertising(self):
        code, result, listener, raw, count = self.fixture(le=False)
        self.assertEqual(code, 1)
        self.assertTrue(result['management_info_read'])
        self.assertFalse(result['kernel_LE_enabled'])
        self.assertFalse(result['listener_ready'])
        self.assertEqual(count, 0)
        self.assertEqual(raw.sent, [])

    def test_failed_enable_still_attempts_disable_and_records_failure(self):
        code, result, listener, raw, count = self.fixture(enable_status=0x0c)
        self.assertEqual(code, 1)
        self.assertFalse(result['advertising_enable_succeeded'])
        self.assertTrue(result['explicit_advertising_disable_succeeded'])
        self.assertEqual(raw.sent[-1], bytes.fromhex('010a200100'))
        self.assertTrue(listener.closed and raw.closed)


if __name__ == '__main__': unittest.main()
