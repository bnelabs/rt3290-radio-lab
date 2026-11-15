#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read private local AP evidence and emit only an allowlisted public archive.

No hardware, network or socket access. Run with read permission for .cache.
All output goes to stdout; no private files, credentials or system state change.
"""
import argparse
from collections import Counter
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True

import ap_preflight as ap

TRACK = Path(__file__).resolve().parent
REPO = TRACK.parents[1]
REVIEW_REVISION = 'e00730eae342183f6cb89eced0f85b48af4da698'
TRIALS = ('ap-trial-001', 'ap-client-001', 'ap-client-002', 'ap-client-003', 'ap-client-004')
FILES = {'before.json', 'active.json', 'after.json', 'plan.json', 'audit.json', 'result.json',
         'firewall-before-private.json', 'firewall-after-private.json', 'received.bin',
         'client-stations-private.txt', 'client-forward-counters-private.txt', 'coordinator-http-rule.json',
         'coordinator-runtime.json', 'user-confirmation.json', 'join-diagnostic-private.log',
         'auth-diagnostic-tool-private.log', 'auth-diagnostic-metadata.json'}
REFERENCE_SHA256 = hashlib.sha256(bytes(range(256)) * 4096).hexdigest()
RECOVERY_ACTION = 'Removed only a new rule-free IPv4 NAT table after coordinator review'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def source_provenance():
    files = {}
    for name in ('ap_trial.py', 'file_exchange.py', 'ap_preflight.py', 'measure.py'):
        relative = 'tracks/sensing/' + name
        data = subprocess.check_output(['git', '-c', 'safe.directory=' + str(REPO), '-C', str(REPO),
                                        'show', REVIEW_REVISION + ':' + relative])
        files[relative] = {'reviewed_revision_sha256': sha(data), 'archival_worktree_sha256': sha((TRACK / name).read_bytes())}
    return {'reviewed_source_revision': REVIEW_REVISION, 'reviewed_source_files': files,
            'runtime_ap_trial_revision': None, 'runtime_ap_trial_sha256': None,
            'note': 'The private trials did not record a runner revision/hash at execution. Reviewed source is pinned separately; its exact runtime identity is not retroactively asserted.'}


def recorded_runtime(record):
    commit = record.get('source_commit')
    require(isinstance(commit, str) and re.fullmatch(r'[0-9a-f]{40}', commit), 'Invalid recorded runtime commit')
    require(record.get('credentials_recorded') is False, 'Runtime metadata needs credential review')
    hashes = {}
    for name in ('ap_trial.py', 'file_exchange.py', 'ap_preflight.py'):
        digest = record['files_sha256'].get(name)
        require(isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest), 'Invalid recorded source hash')
        data = subprocess.check_output(['git', '-c', 'safe.directory=' + str(REPO), '-C', str(REPO),
                                        'show', commit + ':tracks/sensing/' + name])
        require(sha(data) == digest, 'Recorded runtime source does not match pinned commit')
        hashes[name] = digest
    wait = record.get('client_wait_seconds')
    require(type(wait) is int and 1 <= wait <= 1800, 'Invalid recorded client window')
    return {'runtime_ap_trial_revision': commit, 'runtime_ap_trial_sha256': hashes['ap_trial.py'],
            'recorded_runtime_source_sha256': hashes, 'recorded_client_wait_seconds': wait,
            'runtime_source_hashes_verified_against_commit': True,
            'note': 'Coordinator-recorded runtime commit/source hashes are preserved and verified against Git. Credentials, free-text mode and optional password-selector metadata are not published.'}


def trial_archive(name, source, wifi_only_confirmed=False):
    directory = TRACK / '.cache' / name
    require(directory.is_dir(), 'Missing private trial directory')
    private_files = []
    raw = {}
    for path in sorted(directory.iterdir()):
        require(path.name in FILES and path.is_file() and not path.is_symlink(), 'Unexpected private evidence member; review required')
        data = path.read_bytes()
        raw[path.name] = data
        private_files.append({'name': path.name, 'bytes': len(data), 'sha256': sha(data)})
    def read(filename):
        return json.loads(raw[filename])
    before, active, after, plan, audit, result = (read(x) for x in
        ('before.json', 'active.json', 'after.json', 'plan.json', 'audit.json', 'result.json'))
    require(result['trial'] == name, 'Trial name mismatch')
    require(ap.audit(before, after) == audit, 'Stored final audit does not reproduce')
    require(audit['all_checks_passed'] and len(audit['checks']) > 0 and all(audit['checks'].values()), 'Recovery audit not completely passing')
    require(sha(raw['received.bin']) == REFERENCE_SHA256 and len(raw['received.bin']) == 1048576, 'Unexpected host-local test content')
    require(result['file_exchange']['sha256'] == REFERENCE_SHA256 and result['file_exchange']['bytes'] == 1048576,
            'Transfer result mismatch')
    require(type(result['owned_wireless_client_tested']) is bool and type(result['internet_relay_end_to_end_verified']) is bool,
            'Unexpected client status value')
    require(result['private_credentials_removed'] and result['tracked_dnsmasq_processes_exited'], 'Required recovery evidence missing')
    require(not result['cleanup_errors'] and 'error' not in result, 'Trial has an error requiring explicit review')
    require(before['tool_sha256'] == active['tool_sha256'] == after['tool_sha256'], 'Inventory source changed during trial')
    require(before['tool_sha256'] == sha((TRACK / 'ap_preflight.py').read_bytes()), 'Inventory tool hash mismatch')
    commands = []
    for command in result['commands']:
        argv = command['argv']
        if argv[0] == 'nmcli':
            operation = next((word for word in ('add', 'up', 'down', 'delete') if word in argv), None)
            require(operation is not None, 'Unexpected NM operation in private result')
            commands.append({'operation': 'nmcli.connection.' + operation, 'returncode': command['returncode']})
        elif argv[0] == 'iptables':
            operation = next((word for word in ('-I', '-D', '-C') if word in argv), None)
            require(operation is not None and 'nm-sh-in-wlo1' in argv and 'rt3290-file-exchange' in argv, 'Unexpected firewall mutation command')
            commands.append({'operation': 'temporary_http_rule.' + operation, 'returncode': command['returncode']})
        elif argv[0] == 'sysctl':
            commands.append({'operation': 'restore_saved_sysctls', 'returncode': command['returncode']})
        else:
            raise ValueError('Unexpected mutation command requires explicit review')
    require(all(row['returncode'] == (1 if row['operation'] == 'temporary_http_rule.-C' else 0) for row in commands), 'Unexpected recorded command status')
    for suffix, inventory in (('before', before), ('after', after)):
        firewall = read('firewall-' + suffix + '-private.json')
        for tool, data in firewall.items():
            normalized = json.dumps(ap.normalize_nft(json.loads(data)), sort_keys=True) if tool == 'nft' else ap.normalize_iptables(data)
            require(sha(normalized.encode()) == inventory['firewalls'][tool]['definitions_sha256'], 'Private firewall snapshot/inventory mismatch')
    runtime = recorded_runtime(read('coordinator-runtime.json')) if 'coordinator-runtime.json' in raw else {}
    confirmation = read('user-confirmation.json') if 'user-confirmation.json' in raw else None
    confirmation_keys = ('SSID_visible', 'joined_lab_AP', 'Cellular_Data_off_confirmed_by_answer_context',
                         'browser_file_roundtrip_PASS', 'browser_Internet_PASS')
    confirmation_booleans = {key: confirmation.get(key) is True for key in confirmation_keys} if confirmation is not None else None
    confirmed = bool(wifi_only_confirmed and (confirmation_booleans is None or all(confirmation_booleans.values())))
    diagnostics = 'join-diagnostic-private.log' in raw
    capture_metadata = read('auth-diagnostic-metadata.json') if 'auth-diagnostic-metadata.json' in raw else None
    events = Counter()
    for event in result.get('client_transfer_events', []):
        action = event.get('action')
        events[action if action in ('download', 'upload', 'browser_internet_report') else 'other'] += 1
    non_host_downloads = {e.get('peer') for e in result.get('client_transfer_events', []) if e.get('action') == 'download' and e.get('bytes') == 1048576 and e.get('peer') not in (None, '127.0.0.1', '10.42.113.1')}
    non_host_uploads = {e.get('peer') for e in result.get('client_transfer_events', []) if e.get('action') == 'upload' and e.get('bytes') == 1048576 and e.get('reference_matches') is True and e.get('sha256') == REFERENCE_SHA256 and e.get('peer') not in (None, '127.0.0.1', '10.42.113.1')}
    roundtrip_peers = non_host_downloads & non_host_uploads
    forwarding = result.get('forwarded_client_packets') or {}
    relay_verified = bool(result['internet_relay_end_to_end_verified'] and confirmed
                          and result.get('client_roundtrip_verified') is True and roundtrip_peers
                          and result.get('associated_station_count', 0) > 0
                          and forwarding.get('outbound', 0) > 0 and forwarding.get('inbound_established', 0) > 0
                          and result.get('browser_external_fetch_reported') is True)
    internal = active['radios']['internal']
    protected_peer = before['radios']['upstream']['peer_sha256']
    ap_address_present = any(item.get('local') == '10.42.113.1' and item.get('prefixlen') == 24
                             for item in active['internal_ipv4_addresses'])
    default_usb = all(row.get('dev') == active['radios']['upstream']['interface'] for row in active['routes_v4_all_tables']
                      if row.get('dst') == 'default' and row.get('table', 'main') == 'main')
    require(default_usb and bool(protected_peer), 'Protected USB context missing')
    public_result = {
        'schema': 'temporary-ap-public-result-v1', 'trial': name,
        'evidence_kind': 'coordinator_live_AP_activation_with_host_local_service_checks',
        'observed_utc': {'before': before['utc'], 'active': active['utc'], 'recovered': after['utc']},
        'ap': {'activation_succeeded': result['live_AP_activated'], 'driver': internal['driver'],
               'mode_observed': internal['info']['mode'], 'primary_frequency_mhz': internal['info']['primary_frequency_mhz'],
               'ipv4_cidr': '10.42.113.1/24' if ap_address_present else None,
               'security_requested': 'WPA2/RSN/CCMP', 'wireless_handshake_independently_captured': False,
               'in_memory_profile_requested': 'no' == plan['future_add_profile_argv'][plan['future_add_profile_argv'].index('save') + 1],
               'independent_beacon_or_handshake_capture_published': False},
        'host_local_http': {'passed': result['file_exchange']['local_HTTP_download_upload_passed'],
                            'bytes_each_direction': 1048576, 'sha256': REFERENCE_SHA256,
                            'received_payload_hash_rechecked_offline': True,
                            'path': 'Host TCP to its own AP IPv4 address; wireless hop was not tested'},
        'host_local_dns': {'response_received': result['dns']['local_DNS_response_received'],
                           'queried_name': 'localhost', 'rcode': result['dns']['response_code'],
                           'answer_count': result['dns']['answer_count'], 'wireless_client_tested': False},
        'client_session': {'enabled': name.startswith('ap-client-'),
                           'observed_associated_station_count': result.get('associated_station_count'),
                           'client_roundtrip_verified': result.get('client_roundtrip_verified', False),
                           'event_counts': dict(sorted(events.items())),
                           'forwarded_packet_counts': result.get('forwarded_client_packets'),
                           'browser_external_fetch_reported': result.get('browser_external_fetch_reported'),
                           'owned_wireless_client_tested': result['owned_wireless_client_tested'],
                           'runner_correlated_internet_signals_passed': result['internet_relay_end_to_end_verified'],
                           'user_confirmed_alternative_network_paths_disabled': True if confirmed and confirmation is None else None,
                           'user_confirmed_cellular_data_off': True if confirmed else None,
                           'user_confirmation_booleans': confirmation_booleans,
                           'internet_relay_end_to_end_verified': relay_verified,
                           'reference_roundtrip_consistent_non_host_peer_count': len(roundtrip_peers),
                           'non_host_event_peer_count': len({event.get('peer') for event in result.get('client_transfer_events', []) if event.get('peer') not in (None, '127.0.0.1', '10.42.113.1')})},
        'protected_usb': {'driver': active['radios']['upstream']['driver'],
                          'primary_frequency_mhz': active['radios']['upstream']['info']['primary_frequency_mhz'],
                          'width_mhz': active['radios']['upstream']['info']['width_mhz'],
                          'same_peer_before_active_after': protected_peer == active['radios']['upstream']['peer_sha256'] == after['radios']['upstream']['peer_sha256'],
                          'same_interface_info_before_active_after': before['radios']['upstream']['info'] == active['radios']['upstream']['info'] == after['radios']['upstream']['info'],
                          'default_route_preserved_at_active_snapshot': default_usb,
                          'continuous_connection_verified': False,
                          'coordinator_reported_roams_during_trial': True if diagnostics else None,
                          'roam_cause': None},
        'recovery': {'all_checks_passed': True, 'check_count': len(audit['checks']),
                     'private_runtime_credentials_removed_recorded': result['private_credentials_removed'],
                     'tracked_dnsmasq_processes_exited_recorded': result['tracked_dnsmasq_processes_exited'],
                     'tracked_dnsmasq_identity_count': len(result['tracked_dnsmasq_process_identities']),
                     'cleanup_error_count': len(result['cleanup_errors']),
                     'temporary_http_rule_absent_verified_by_runner': result.get('temporary_http_rule_removed'),
                     'coordinator_http_rule_sidecar_present': 'coordinator-http-rule.json' in raw,
                     'temporary_http_rule_comment_absent_in_final_firewall_snapshots': 'rt3290-file-exchange' not in raw['firewall-after-private.json'].decode(),
                     'before_sysctls': before['sysctls'], 'after_sysctls': after['sysctls'],
                     'new_rule_free_nat_table_removed_after_coordinator_review': RECOVERY_ACTION in result.get('reviewed_recovery_actions', []),
                     'final_internal_mode': after['radios']['internal']['info']['mode'],
                     'final_internal_connected': after['radios']['internal']['connected'],
                     'final_internal_ipv4_address_count': len(after['internal_ipv4_addresses'])},
        'diagnostics': {'join_journal_preserved_privately': diagnostics,
                        'temporary_monitor_created_then_removed_coordinator_report': True if diagnostics else None,
                        'monitor_activity_caused_phone_join': None,
                        'packet_capture_tool_returncode': capture_metadata.get('returncode') if capture_metadata else None,
                        'packet_capture_tool_permission_denied': b'permission denied' in raw.get('auth-diagnostic-tool-private.log', b'').lower(),
                        'independent_RF_packet_capture_published': False},
        'mutation_command_exit_statuses': commands,
        'limits': ['Host-local service checks are distinct from non-host client event/counter results',
                   'A browser Internet result is correlated with station/forwarding state by the runner; it is not an endpoint packet trace',
                   'No independently captured WPA handshake or beacon is published',
                   'Final audit is a recorded state comparison; not an atomic snapshot or guarantee for future runs']}
    require(public_result['ap']['activation_succeeded'] and public_result['ap']['mode_observed'] == 'AP'
            and public_result['ap']['primary_frequency_mhz'] == 2437 and ap_address_present, 'AP observation inconsistent')
    public_audit = {'schema': 'temporary-ap-public-audit-v1', 'trial': name,
                    'evidence_kind': 'offline_reproduced_final_recovery_audit',
                    'all_checks_passed': True, 'check_count': len(audit['checks']), 'checks': audit['checks'],
                    'audit_tool_mutations_executed': False,
                    'note': 'Only Boolean comparison results are published. No peer hashes, addresses, UUIDs or raw firewall rules are published.'}
    provenance = {'schema': 'temporary-ap-public-provenance-v1', 'trial': name,
                  'private_cache_relative_directory': '.cache/' + name,
                  'private_evidence_sha256': {row['name']: row['sha256'] for row in private_files},
                  'recorded_inventory_tool_sha256': before['tool_sha256'],
                  'archiver_sha256': sha(Path(__file__).read_bytes()), **source, **runtime,
                  'offline_checks': {'final_audit_exactly_reproduced': True, 'private_firewall_before_after_hashes_match_inventories': True,
                                     'known_payload_rehashed': True, 'recorded_mutation_and_rule_probe_statuses_expected': True},
                  'coordinator_attestation': {'parent_FD9_lock_retained_until_reviewed_finish': True,
                                              'parent_lock_released_after_final_audit': True,
                                              'initial_recovery_difference_was_only_a_new_empty_ip_nat_table': True if RECOVERY_ACTION in result.get('reviewed_recovery_actions', []) else None,
                                              'user_confirmed_cellular_data_off': True if confirmed else None,
                                              'USB_roams_during_trial': True if diagnostics else None,
                                              'temporary_monitor_created_then_removed': True if diagnostics else None},
                  'intermediate_failed_audit_snapshot_in_private_directory': False,
                  'redaction': {'method': 'Explicit field allowlist; raw command outputs and event identities omitted',
                                'omitted': ['credentials and runtime credential paths', 'raw firewall snapshots/counters',
                                            'MACs, peer hashes and client event addresses', 'connection UUIDs and local process identities',
                                            'unrelated routes, addresses, SSIDs and device paths']}}
    return {'result': public_result, 'audit': public_audit, 'provenance': provenance,
            'private_files': {'trial': name, 'files': private_files, 'raw_files_committed': False}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trials', nargs='+', default=list(TRIALS))
    parser.add_argument('--wifi-only-confirmed-for', nargs='*', default=[],
                        help='Only after explicit user confirmation of disabled alternative client paths')
    args = parser.parse_args()
    for name in args.trials:
        if not re.fullmatch(r'ap-(?:trial|client)-[0-9]{3}', name):
            parser.error('Use a local AP trial name')
    if not set(args.wifi_only_confirmed_for) <= set(args.trials):
        parser.error('Wi-Fi-only confirmations must name an archived trial')
    source = source_provenance()
    archive = {'schema': 'temporary-ap-public-archive-v1',
               'archiver_mutations_executed': False, 'archiver_network_or_socket_access': False,
               'trials': {name: trial_archive(name, source, name in args.wifi_only_confirmed_for) for name in args.trials}}
    # Do not accidentally publish identifiers already present in private inventories.
    serialized = json.dumps(archive, indent=2, sort_keys=True)
    for name in args.trials:
        before = json.loads((TRACK / '.cache' / name / 'before.json').read_text())
        for radio in before['radios'].values():
            peer = radio.get('peer_sha256')
            require(not peer or peer not in serialized, 'Private peer identifier escaped the allowlist')
        for profile in before['profile_uuids']:
            require(profile not in serialized, 'Private connection identifier escaped the allowlist')
    print(serialized)


if __name__ == '__main__':
    main()
