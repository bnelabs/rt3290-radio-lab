#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Coordinator-only temporary AP and bounded file-exchange trial; default PLAN."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time

import ap_preflight as ap
from file_exchange import REFERENCE, server

HERE = Path(__file__).resolve().parent


def validate_parent_lock(common, descriptor):
    expected = (common / 'rt3290-hardware.lock').stat()
    inherited = os.fstat(descriptor)
    parent = (Path('/proc') / str(os.getppid()) / 'fd' / str(descriptor)).stat()
    if any((value.st_dev, value.st_ino) != (expected.st_dev, expected.st_ino) for value in (inherited, parent)):
        raise ValueError('Coordinator parent and child must retain the inherited common lock')
    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def process_identity(pid):
    try:
        stat_text = (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
        return None if stat_text[0] == 'Z' else int(stat_text[19])
    except (OSError, ValueError, IndexError):
        return None


def owned_dnsmasq_processes(before):
    found = []
    for name, prior in before['dnsmasq_auxiliary_files'].items():
        path = Path(name)
        if prior['exists'] or not name.endswith('.pid') or not path.exists():
            continue
        pid = int(path.read_text())
        start = process_identity(pid)
        if start is None:
            continue
        arguments = (Path('/proc') / str(pid) / 'cmdline').read_bytes()
        if b'dnsmasq' not in arguments or not (b'wlo1' in arguments or b'10.42.113.1' in arguments):
            raise ValueError('New PID file does not identify the AP dnsmasq')
        found.append((pid, start))
    return found


def ap_dnsmasq_processes():
    matches = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            arguments = (entry / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if not arguments or Path(os.fsdecode(arguments[0])).name != 'dnsmasq':
            continue
        if any(b'wlo1' in value or b'10.42.113.1' in value for value in arguments[1:]):
            matches.append(int(entry.name))
    return matches


HTTP_RULE_SPEC = ('-s', '10.42.113.0/24', '-d', '10.42.113.1', '-p', 'tcp',
                  '--dport', '8765', '-m', 'comment', '--comment',
                  'rt3290-file-exchange', '-j', 'ACCEPT')


def http_rule_argv(operation):
    if operation not in ('-I', '-D', '-C'):
        raise ValueError('Unsupported temporary HTTP rule operation')
    return ['iptables', '--wait', '2', '-t', 'filter', operation,
            'nm-sh-in-wlo1', *HTTP_RULE_SPEC]


def http_rule_absent(run):
    probe = run(http_rule_argv('-C'))
    if probe.returncode not in (0, 1):
        probe.check_returncode()
    return probe.returncode == 1


@contextmanager
def temporary_http_access(run, result):
    # Attempted is set before insertion: a timeout may occur after kernel commit.
    result['temporary_http_rule_attempted'] = True
    result['temporary_http_rule_removed'] = False
    try:
        run(http_rule_argv('-I')).check_returncode()
        yield
    finally:
        try:
            deletion = run(http_rule_argv('-D'))
            if deletion.returncode not in (0, 1):
                deletion.check_returncode()
            result['temporary_http_rule_removed'] = http_rule_absent(run)
            if not result['temporary_http_rule_removed']:
                raise RuntimeError('Exact temporary HTTP rule remains present')
        except Exception as error:
            result['cleanup_errors'].append('Temporary HTTP rule cleanup: ' + str(error))


def bounded_client_wait(value):
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError('Client wait must be an integer from 1 to 1800')
    if str(seconds) != str(value) or not 1 <= seconds <= 1800:
        raise argparse.ArgumentTypeError('Client wait must be an integer from 1 to 1800')
    return seconds


def ready_to_finish(report, result, dns_processes):
    return (report['all_checks_passed'] and result.get('private_credentials_removed')
            and result.get('tracked_dnsmasq_processes_exited') is True
            and (not result.get('temporary_http_rule_attempted') or result.get('temporary_http_rule_removed') is True)
            and not any(process_identity(pid) == start for pid, start in dns_processes))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def firewall_snapshot():
    output = {}
    for name, args in [('iptables', ['iptables-save']), ('ip6tables', ['ip6tables-save']), ('nft', ['nft', '-j', 'list', 'ruleset'])]:
        p = subprocess.run(args, capture_output=True, text=True, timeout=10, check=True)
        output[name] = p.stdout
    return output


def recover_empty_nat(before_firewall):
    before = json.loads(before_firewall['nft'])['nftables']
    if any(x.get('table', {}).get('family') == 'ip' and x.get('table', {}).get('name') == 'nat' for x in before):
        raise ValueError('NAT table existed before; cannot remove it')
    content = json.loads(subprocess.check_output(['nft', '-j', 'list', 'table', 'ip', 'nat'], text=True))['nftables']
    for item in content:
        if 'metainfo' in item or 'table' in item:
            continue
        chain = item.get('chain')
        if chain is None or chain['name'] not in {'PREROUTING', 'INPUT', 'OUTPUT', 'POSTROUTING'}:
            raise ValueError('New NAT table contains rules or other objects; manual review required')
    subprocess.run(['nft', 'delete', 'table', 'ip', 'nat'], check=True)


def local_transfer(ip, directory, port=8765):
    instance = server(ip, port, directory)
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        client = http.client.HTTPConnection(ip, instance.server_port, timeout=5)
        client.request('GET', '/test.bin')
        response = client.getresponse()
        content = response.read()
        assert response.status == 200 and content == REFERENCE
        client.request('POST', '/upload', body=content)
        response = client.getresponse()
        reply = json.loads(response.read())
        assert response.status == 200 and reply['sha256'] == hashlib.sha256(content).hexdigest()
        assert (directory / 'received.bin').read_bytes() == content
        client.close()
        return dict(local_HTTP_download_upload_passed=True, bytes=len(content), sha256=reply['sha256'],
                    wireless_client_tested=False, path='Host-local TCP to the AP address; not a radio link test')
    finally:
        instance.shutdown(); instance.server_close(); thread.join(timeout=2)


def local_dns(ip):
    ident = secrets.randbits(16)
    query = struct.pack('!6H', ident, 0x0100, 1, 0, 0, 0) + b'\x09localhost\x00' + struct.pack('!HH', 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.sendto(query, (ip, 53))
        data, _ = sock.recvfrom(4096)
    packet_id, flags, questions, answers, _, _ = struct.unpack('!6H', data[:12])
    assert packet_id == ident and flags & 0x8000
    return dict(local_DNS_response_received=True, response_code=flags & 15, answer_count=answers,
                queried_name='localhost', wireless_client_tested=False)


def execute(name, lock_fd, client_session=False, simple_test_password=False, client_wait_seconds=180):
    if type(client_wait_seconds) is not int or not 1 <= client_wait_seconds <= 1800:
        raise ValueError("Client wait must be an integer from 1 to 1800")
    repo = HERE.parent.parent
    common = Path(subprocess.check_output(['git', '-c', 'safe.directory=' + str(repo), '-C', str(repo),
        'rev-parse', '--path-format=absolute', '--git-common-dir'], text=True).strip())
    validate_parent_lock(common, lock_fd)
    # The parent shell retains this descriptor even if the child terminates.
    directory = HERE / '.cache' / name
    directory.mkdir(mode=0o700)
    before = ap.inventory('wlo1', 'wlxd03745071a6d', 6)
    plan = ap.make_plan(before, validation=ap.validate_profile(ap.profile_args()))
    write_json(directory / 'before.json', before)
    write_json(directory / 'plan.json', plan)
    if plan['blockers'] or not plan['ready_for_coordinator_review']:
        raise ValueError('Fresh preflight blocks activation: ' + str(plan['blockers']))
    snippets = Path('/etc/NetworkManager/dnsmasq-shared.d')
    if snippets.exists() and any(snippets.iterdir()):
        raise ValueError('Shared DNS snippets require a separate review')
    before_firewall = firewall_snapshot()
    write_json(directory / 'firewall-before-private.json', before_firewall)
    runtime = Path(tempfile.mkdtemp(prefix='rt3290-ap-', dir='/run'))
    os.chmod(runtime, 0o700)
    password_file = runtime / 'passwords'
    passphrase = '12345678' if simple_test_password else secrets.token_hex(8)
    password_file.write_text('802-11-wireless-security.psk:' + passphrase + '\n')
    os.chmod(password_file, 0o600)
    result = dict(trial=name, live_AP_activated=False, owned_wireless_client_tested=False,
                  internet_relay_end_to_end_verified=False, commands=[], cleanup_errors=[])
    creation_attempted = False
    dns_processes = []
    def run(args, timeout=20):
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        result['commands'].append(dict(argv=args, returncode=proc.returncode,
                                       stdout=proc.stdout, stderr=proc.stderr))
        return proc
    try:
        creation_attempted = True
        run(plan['future_add_profile_argv']).check_returncode()
        activation = [str(password_file) if a == '<private-runtime-password-file>' else a for a in plan['future_activate_argv']]
        run(activation, timeout=35).check_returncode()
        dns_processes = owned_dnsmasq_processes(before)
        live = ap.inventory('wlo1', 'wlxd03745071a6d', 6)
        write_json(directory / 'active.json', live)
        assert live['radios']['internal']['info']['mode'] == 'AP'
        assert live['radios']['internal']['info']['primary_frequency_mhz'] == 2437
        assert live['radios']['upstream']['peer_sha256'] == before['radios']['upstream']['peer_sha256']
        assert live['radios']['upstream']['info'] == before['radios']['upstream']['info']
        assert live['internet_route_lookup'][0]['dev'] == 'wlxd03745071a6d'
        assert any(x.get('local') == '10.42.113.1' for x in live['internal_ipv4_addresses'])
        result['live_AP_activated'] = True
        result['services'] = dict(DHCP_DNS_auxiliary_state=live['dnsmasq_auxiliary_files'],
                                  AP_ipv4='10.42.113.1/24', WPA2_RSN_CCMP_requested=True,
                                  temporary_profile=True, protected_USB_retained=True)
        result['file_exchange'] = local_transfer('10.42.113.1', directory)
        result['dns'] = local_dns('10.42.113.1')
        if client_session:
            with temporary_http_access(run, result):
                instance = server('10.42.113.1', 8765, directory)
                service_thread = threading.Thread(target=instance.serve_forever, daemon=True)
                service_thread.start()
                try:
                    # Credentials go only to the coordinator's terminal, never result/evidence JSON.
                    print(json.dumps(dict(client_session_ready=True, SSID='RT3290-Lab',
                                          temporary_passphrase=passphrase, URL='http://10.42.113.1:8765/',
                                          session_max_seconds=client_wait_seconds)), flush=True)
                    success = instance.client_roundtrip.wait(client_wait_seconds)
                    if success:
                        instance.internet_reported.wait(15)
                    result['owned_wireless_client_tested'] = success
                    result['client_transfer_events'] = instance.events
                    result['client_roundtrip_verified'] = success
                    station = subprocess.check_output(['iw', 'dev', 'wlo1', 'station', 'dump'], text=True)
                    (directory / 'client-stations-private.txt').write_text(station)
                    result['associated_station_count'] = len(re.findall(r'^Station ', station, re.M))
                    firewall = subprocess.check_output(['iptables-save', '-c'], text=True)
                    (directory / 'client-forward-counters-private.txt').write_text(firewall)
                    result['NM_forward_rule_counters'] = [line for line in firewall.splitlines() if 'nm-sh-fw-wlo1' in line and line.startswith('[')]
                    counters = result['NM_forward_rule_counters']
                    outbound = inbound = 0
                    for line in counters:
                        match = re.match(r'\[(\d+):(\d+)\]', line)
                        if not match or ' -j ACCEPT' not in line:
                            continue
                        packets = int(match[1])
                        if ' -i wlo1 ' in line and ' -o wlo1 ' not in line:
                            outbound += packets
                        if ' -o wlo1 ' in line and ' -i wlo1 ' not in line:
                            inbound += packets
                    result['forwarded_client_packets'] = dict(outbound=outbound, inbound_established=inbound)
                    result['browser_external_fetch_reported'] = instance.internet_result
                    result['internet_relay_end_to_end_verified'] = bool(success and instance.internet_result is True and inbound > 0 and outbound > 0 and result['associated_station_count'] > 0)
                    time.sleep(3)
                finally:
                    instance.shutdown(); instance.server_close(); service_thread.join(timeout=2)
        time.sleep(2)
    except BaseException as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        if creation_attempted:
            try:
                dns_processes = dns_processes or owned_dnsmasq_processes(before)
            except Exception as error:
                result['cleanup_errors'].append('PID capture: ' + str(error))
            # A timed-out add may already have created the profile in the daemon.
            # The UUID was absent at preflight; address only this trial's UUID.
            for args in (plan['future_deactivate_argv'], plan['future_delete_profile_argv']):
                try:
                    proc = run(args)
                    if proc.returncode not in (0, 10):
                        proc.check_returncode()
                except Exception as error:
                    result['cleanup_errors'].append(str(error))
        if result.get('temporary_http_rule_attempted'):
            try:
                # NM teardown removes the owned chain even if exact deletion failed.
                result['temporary_http_rule_removed'] = http_rule_absent(run)
            except Exception as error:
                result['temporary_http_rule_removed'] = False
                result['cleanup_errors'].append('Post-NM HTTP rule absence: ' + str(error))
        try:
            shutil.rmtree(runtime)
        except Exception as error:
            result['cleanup_errors'].append('Private credential cleanup: ' + str(error))
        result['private_credentials_removed'] = not runtime.exists()
        values = before['sysctls']
        assert values['ip_forward'] in ('0', '1') and values['ip_dynaddr'] in ('0', '1', '2')
        try:
            run(['sysctl', '-q', '-w', 'net.ipv4.ip_forward=' + values['ip_forward'],
                 'net.ipv4.ip_dynaddr=' + values['ip_dynaddr']]).check_returncode()
        except Exception as error:
            result['cleanup_errors'].append('Sysctl restoration: ' + str(error))
        deadline = time.monotonic() + 4
        while any(process_identity(pid) == start for pid, start in dns_processes) and time.monotonic() < deadline:
            time.sleep(0.1)
        dns_stopped = bool(dns_processes) and all(process_identity(pid) != start for pid, start in dns_processes)
        result['tracked_dnsmasq_processes_exited'] = dns_stopped
        result['tracked_dnsmasq_process_identities'] = dns_processes
        for path, previous in before['dnsmasq_auxiliary_files'].items():
            p = Path(path)
            if not previous['exists'] and p.exists() and path.endswith('.leases'):
                try:
                    active = subprocess.check_output(['nmcli', '-g', 'GENERAL.CON-UUID', 'device', 'show', 'wlo1'], text=True, timeout=10).strip()
                    if active in ('', '--') and dns_stopped:
                        p.unlink()
                except Exception as error:
                    result['cleanup_errors'].append('Lease cleanup: ' + str(error))
        write_json(directory / 'result.json', result)
    while True:
        after = ap.inventory('wlo1', 'wlxd03745071a6d', 6)
        report = ap.audit(before, after)
        write_json(directory / 'after.json', after)
        write_json(directory / 'audit.json', report)
        write_json(directory / 'firewall-after-private.json', firewall_snapshot())
        print(json.dumps(dict(result={k:v for k,v in result.items() if k != 'commands'},
                              recovery=report, evidence_directory=str(directory))), flush=True)
        print('COORDINATOR_REVIEW_PENDING', flush=True)
        action = input().strip()
        if action == 'finish' and ready_to_finish(report, result, dns_processes):
            return int('error' in result or bool(result['cleanup_errors']))
        if action == 'verify-dnsmasq-absence':
            remaining = ap_dnsmasq_processes()
            result['reviewed_per_interface_dnsmasq_absence'] = not remaining
            if not remaining:
                result['tracked_dnsmasq_processes_exited'] = True
            write_json(directory / 'result.json', result)
        if action == 'recover-empty-nat':
            if any(not passed for key, passed in report['checks'].items() if not key.startswith('firewall.')):
                print('Refusing table cleanup while other state differs', flush=True)
                continue
            recover_empty_nat(before_firewall)
            result.setdefault('reviewed_recovery_actions', []).append('Removed only a new rule-free IPv4 NAT table after coordinator review')
            write_json(directory / 'result.json', result)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--inherited-lock-fd', type=int, default=9)
    parser.add_argument('--client-session', action='store_true')
    parser.add_argument('--client-wait-seconds', type=bounded_client_wait, default=180,
                        help='Owned-client window in seconds (1..1800, default 180)')
    parser.add_argument('--simple-test-password', action='store_true',
                        help='Use 12345678 for this temporary lab session only')
    parser.add_argument('trial', nargs='?', default='ap-trial-001')
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps(dict(execute=False, internal='wlo1', protected_upstream='wlxd03745071a6d',
                              action='Temporary WPA2 AP plus bounded host-local file/DNS service tests',
                              radio_client_tested=False, requires='Coordinator owns shared lock and final recovery review')))
        return
    if os.geteuid() != 0 or not re.fullmatch('[A-Za-z0-9_-]+', args.trial):
        parser.error('Root and a new bounded trial name are required')
    def interrupted(_signal, _frame):
        raise InterruptedError('Trial interrupted; parent coordinator retains the lock')
    signal.signal(signal.SIGTERM, interrupted)
    raise SystemExit(execute(args.trial, args.inherited_lock_fd, args.client_session,
                            args.simple_test_password, args.client_wait_seconds))


if __name__ == '__main__': main()
