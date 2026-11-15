#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""PLAN by default: inspect a temporary internal AP / protected USB IPv4 relay.

This program has no apply mode. It only reads state, emits future command
arguments, validates profiles with nmcli --offline, and compares saved inventories.
No scan, connection activation, interface change, firewall write or TX is issued.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

import measure

PROFILE_UUID = '29d3af49-8cf3-4be4-b8c7-44a96ea79c7f'
NM_FIELDS = ('GENERAL.STATE', 'GENERAL.NM-MANAGED', 'WIFI-PROPERTIES.AP', 'WIFI-PROPERTIES.2GHZ', 'WIFI-PROPERTIES.5GHZ')
SYSCTLS = ('ip_forward', 'ip_dynaddr')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def query(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=15,
                           env=dict(os.environ, LC_ALL='C'), check=False)
        return {'argv': args, 'returncode': p.returncode,
                'stdout_sha256': sha(p.stdout.encode()), 'stderr_sha256': sha(p.stderr.encode())}, p.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'argv': args, 'returncode': None, 'error': type(exc).__name__}, ''


def modes(phy):
    match = re.search(r'Supported interface modes:(.*?)(?=\n\s*Band \d+:|\Z)', phy, re.S)
    return re.findall(r'\* ([^\n]+)', match[1]) if match else []


def channel_row(phy, channel):
    return next((line.strip() for line in phy.splitlines() if re.search(rf' MHz \[{channel}\](?: |$)', line)), None)


def normalize_iptables(text):
    return '\n'.join(re.sub(r'\[\d+:\d+\]', '[COUNTERS]', line.strip())
                     for line in text.splitlines() if line.strip() and not line.startswith('#'))


def normalize_nft(value):
    if isinstance(value, dict):
        output = {}
        for key, item in value.items():
            if key in ('handle', 'metainfo'):
                continue
            if key == 'counter' and isinstance(item, dict):
                output[key] = {k: v for k, v in item.items() if k not in ('packets', 'bytes')}
            else:
                output[key] = normalize_nft(item)
        return output
    if isinstance(value, list):
        return [normalize_nft(item) for item in value if not isinstance(item, dict) or 'metainfo' not in item]
    return value


def profile_args(internal='wlo1', channel=6, address='10.42.113.1/24', ssid='RT3290-Lab'):
    # Future daemon-backed add arguments; only validate_profile invokes nmcli,
    # and it always inserts --offline before these arguments.
    return ['connection', 'add', 'save', 'no', 'type', 'wifi', 'ifname', internal,
            'con-name', 'rt3290-temporary-ap', 'autoconnect', 'no', 'ssid', ssid,
            'connection.uuid', PROFILE_UUID, '802-11-wireless.mode', 'ap',
            '802-11-wireless.band', 'bg', '802-11-wireless.channel', str(channel),
            '802-11-wireless.ap-isolation', '1', 'wifi-sec.key-mgmt', 'wpa-psk',
            'wifi-sec.proto', 'rsn', 'wifi-sec.pairwise', 'ccmp', 'wifi-sec.group', 'ccmp',
            'wifi-sec.psk-flags', '2', 'ipv4.method', 'shared', 'ipv4.addresses', address,
            'ipv4.never-default', 'yes', 'ipv6.method', 'disabled']


def validate_profile(arguments):
    metadata, output = query(['nmcli', '--offline', *arguments])
    return {'command': metadata, 'accepted': metadata['returncode'] == 0,
            'keyfile_sha256': sha(output.encode()) if metadata['returncode'] == 0 else None,
            'keyfile': output if metadata['returncode'] == 0 else None,
            'daemon_profile_created': False}


def inventory(internal, upstream, channel):
    commands = []
    def get(args):
        meta, text = query(args)
        commands.append(meta)
        return text if meta['returncode'] == 0 else None
    radios = {}
    for role, interface in (('internal', internal), ('upstream', upstream)):
        base = Path('/sys/class/net') / interface
        phy = (base / 'phy80211').resolve().name
        phy_text = get(['iw', 'phy', phy, 'info'])
        info = get(['iw', 'dev', interface, 'info'])
        link = get(['iw', 'dev', interface, 'link'])
        peer = re.search(r'^Connected to ([0-9a-fA-F:]{17})', link or '', re.M)
        nm = get(['nmcli', '-g', ','.join(NM_FIELDS), 'device', 'show', interface])
        nm_values = nm.strip().splitlines() if nm is not None else []
        radios[role] = {'interface': interface, 'phy': phy,
                        'device_path': str((base / 'device').resolve()),
                        'driver': (base / 'device/driver').resolve().name,
                        'operstate': (base / 'operstate').read_text().strip(),
                        'info': measure.parse_info(info or ''),
                        'connected': peer is not None if link is not None else None,
                        'peer_sha256': sha(peer[1].lower().encode()) if peer else None,
                        'interface_modes': modes(phy_text or ''),
                        'interface_combinations': (phy_text or '').split('valid interface combinations:', 1)[-1].split('HT Capability overrides:')[0].strip() if 'valid interface combinations:' in (phy_text or '') else None,
                        'selected_channel_row': channel_row(phy_text or '', channel),
                        'nm': dict(zip(NM_FIELDS, nm_values))}
    routes_text = get(['ip', '-j', '-4', 'route', 'show', 'table', 'all'])
    rules_text = get(['ip', '-j', '-4', 'rule', 'show'])
    lookup_text = get(['ip', '-j', '-4', 'route', 'get', '1.1.1.1'])  # routing lookup only; sends no packets
    addr_text = get(['ip', '-j', '-4', 'address', 'show', 'dev', internal])
    profiles = get(['nmcli', '-g', 'UUID', 'connection', 'show'])
    active = get(['nmcli', '-t', '-f', 'UUID,TYPE,DEVICE', 'connection', 'show', '--active'])
    capabilities = get(['busctl', 'get-property', 'fi.w1.wpa_supplicant1', '/fi/w1/wpa_supplicant1', 'fi.w1.wpa_supplicant1', 'Capabilities'])
    nm_config = get(['NetworkManager', '--print-config'])
    backend = re.search(r'^firewall-backend=(\S+)', nm_config or '', re.M)
    firewalls = {}
    for tool, argv in [('iptables', ['iptables-save']), ('ip6tables', ['ip6tables-save']), ('nft', ['nft', '-j', 'list', 'ruleset'])]:
        text = get(argv)
        if text is None:
            firewalls[tool] = None
            continue
        normalized = json.dumps(normalize_nft(json.loads(text)), sort_keys=True) if tool == 'nft' else normalize_iptables(text)
        firewalls[tool] = {'definitions_sha256': sha(normalized.encode()),
                           'ufw_present': 'ufw' in normalized,
                           'nm_shared_present': any(x in normalized for x in ('nm-shared', 'nm-sh-in-', 'nm-sh-fw-'))}
    tools = {}
    for name, version_flag in [('nmcli', '--version'), ('iw', '--version'), ('dnsmasq', '--version'), ('wpa_supplicant', '-v'), ('hostapd', '-v'), ('iptables', '--version')]:
        path = shutil.which(name)
        text = get([name, version_flag]) if path else None
        tools[name] = {'path': path, 'version_line': text.splitlines()[0] if text else None}
    aux = {}
    for path in (f'/run/NetworkManager/nm-dnsmasq-{internal}.pid', f'/run/nm-dnsmasq-{internal}.pid', f'/var/lib/NetworkManager/dnsmasq-{internal}.leases'):
        p = Path(path)
        aux[path] = {'exists': p.exists(), 'sha256': sha(p.read_bytes()) if p.exists() else None}
    return {'schema': 'temporary-ap-inventory-v1', 'evidence_kind': 'read_only_driver_and_service_inventory',
            'utc': datetime.now(timezone.utc).isoformat(), 'effective_uid': os.geteuid(),
            'tool_sha256': sha(Path(__file__).read_bytes()), 'radios': radios,
            'routes_v4_all_tables': json.loads(routes_text) if routes_text is not None else None,
            'rules_v4': json.loads(rules_text) if rules_text is not None else None,
            'internet_route_lookup': json.loads(lookup_text) if lookup_text is not None else None,
            'internal_ipv4_addresses': [a for link in json.loads(addr_text or '[]') for a in link.get('addr_info', [])],
            'profile_uuids': sorted(profiles.splitlines()) if profiles is not None else None,
            'active_profile_rows': sorted(active.splitlines()) if active is not None else None,
            'supplicant_capabilities': shlex.split(capabilities)[2:] if capabilities else None,
            'firewall_backend_configured': backend[1] if backend else None, 'firewalls': firewalls,
            'netfilter_modules_loaded': sorted(line.split()[0] for line in Path('/proc/modules').read_text().splitlines() if line.split()[0] in ('ip_tables', 'iptable_nat', 'nf_nat', 'nf_conntrack', 'nft_chain_nat')),
            'sysctls': {name: Path('/proc/sys/net/ipv4', name).read_text().strip() for name in SYSCTLS},
            'hci_controllers': sorted(p.name for p in Path('/sys/class/bluetooth').glob('hci*')),
            'bluetooth_pci_driver': Path('/sys/bus/pci/devices/0000:02:00.1/driver').resolve().name if Path('/sys/bus/pci/devices/0000:02:00.1/driver').exists() else None,
            'dnsmasq_auxiliary_files': aux, 'tools': tools, 'commands': commands,
            'note': 'Route lookup is local and sends no packets. Missing privileged state stays unknown. No radio scan, profile creation or TX.'}


def make_plan(data, channel=6, address='10.42.113.1/24', ssid='RT3290-Lab', validation=None):
    internal, upstream = data['radios']['internal'], data['radios']['upstream']
    subnet = ipaddress.IPv4Interface(address).network
    blockers = []
    def require(condition, text):
        if not condition:
            blockers.append(text)
    require(internal['driver'] == 'rt2800pci', 'Internal driver must be rt2800pci')
    require(upstream['driver'] == 'rtw_8821au', 'Protected upstream must be the known rtw_8821au adapter')
    require(internal['phy'] != upstream['phy'] and internal['device_path'] != upstream['device_path'], 'Internal and upstream must be distinct physical radios')
    require(internal['connected'] is False and internal['info']['mode'] == 'managed', 'Internal must begin managed and disconnected')
    require(internal['nm'].get('GENERAL.STATE', '').startswith('30 '), 'Internal NM state must be disconnected')
    require(upstream['nm'].get('GENERAL.STATE', '').startswith('100 ') and upstream['nm'].get('GENERAL.NM-MANAGED') == 'yes', 'USB must be NM-managed and connected')
    require(not data['internal_ipv4_addresses'], 'Internal must have no IPv4 addresses before the session')
    require(upstream['connected'] is True and upstream['info']['mode'] == 'managed', 'USB must remain associated in managed mode')
    frequency = upstream['info']['primary_frequency_mhz']
    require(frequency is not None and 5000 <= frequency < 5900, 'Protected upstream must currently be on 5 GHz')
    require(internal['nm'].get('GENERAL.NM-MANAGED') == 'yes', 'NetworkManager must already manage the internal card')
    require(internal['nm'].get('WIFI-PROPERTIES.AP') == 'yes' and 'AP' in internal['interface_modes'], 'Both NM and kernel must report AP support')
    row = internal.get('selected_channel_row')
    require(bool(row) and f'[{channel}]' in row and not any(flag in row.lower() for flag in ('disabled', 'no ir', 'radar')), 'Selected 2.4 GHz channel must allow AP initiation in current kernel state')
    require('ap' in (data['supplicant_capabilities'] or []), 'Read supplicant AP capability with sufficient read permission')
    for name in ('nmcli', 'iw', 'dnsmasq', 'wpa_supplicant', 'iptables'):
        require(bool(data['tools'].get(name, {}).get('path')), 'Missing existing tool: ' + name)
    require(data['firewall_backend_configured'] == 'iptables', 'This reviewed plan expects the observed iptables backend')
    for key, value in data['firewalls'].items():
        require(value is not None, 'Privileged read-only firewall inventory required: ' + key)
        require(value is None or not value['nm_shared_present'], 'Existing sharing state must be reviewed first: ' + key)
    require(data['profile_uuids'] is not None and PROFILE_UUID not in data['profile_uuids'], 'Planned UUID must not already exist; profile inventory must succeed')
    defaults = [r for r in data['routes_v4_all_tables'] or [] if r.get('dst') == 'default' and r.get('table', 'main') == 'main']
    require(bool(defaults) and all(r.get('dev') == upstream['interface'] for r in defaults), 'Every main-table IPv4 default must use the protected USB')
    require(bool(data['internet_route_lookup']) and data['internet_route_lookup'][0].get('dev') == upstream['interface'], 'Local Internet route lookup must use protected USB')
    require(data['rules_v4'] == [{'priority': 0, 'src': 'all', 'table': 'local'}, {'priority': 32766, 'src': 'all', 'table': 'main'}, {'priority': 32767, 'src': 'all', 'table': 'default'}], 'Nonstandard policy routing needs separate review')
    for route in data['routes_v4_all_tables'] or []:
        dst = route.get('dst')
        if dst and dst != 'default' and ipaddress.ip_network(dst, strict=False).overlaps(subnet):
            blockers.append('Planned subnet overlaps existing route: ' + dst)
    if data['routes_v4_all_tables'] is None:
        blockers.append('Routing inventory missing')
    require(all(not value['exists'] for value in data['dnsmasq_auxiliary_files'].values()), 'Existing internal dnsmasq PID/lease state needs explicit preservation')
    if validation is not None:
        require(validation['accepted'], 'Installed nmcli rejected offline profile syntax')
    args = profile_args(internal['interface'], channel, address, ssid)
    return {'schema': 'temporary-ap-plan-v1', 'mode': 'PLAN', 'mutations_executed': False,
            'tool_sha256': sha(Path(__file__).read_bytes()), 'blockers': blockers,
            'ready_for_coordinator_review': not blockers,
            'live_ap_verified': False, 'owned_client_verified': False, 'internet_relay_verified': False,
            'proposed_profile_uuid': PROFILE_UUID, 'subnet': str(subnet),
            'future_add_profile_argv': ['nmcli', *args],
            'future_activate_argv': ['nmcli', '--wait', '30', 'connection', 'up', 'uuid', PROFILE_UUID, 'ifname', internal['interface'], 'passwd-file', '<private-runtime-password-file>'],
            'future_deactivate_argv': ['nmcli', '--wait', '15', 'connection', 'down', 'uuid', PROFILE_UUID],
            'future_delete_profile_argv': ['nmcli', 'connection', 'delete', 'uuid', PROFILE_UUID],
            'cleanup_sysctl_baseline': data['sysctls'],
            'offline_profile_validation': validation,
            'recovery_contract': ['Coordinator holds shared hardware lock through setup, recovery and final audit', 'save=no and autoconnect=no; delete only this UUID', 'Stop AP through NM; do not flush/restore entire firewall or stop NetworkManager', 'Restore ip_forward AND ip_dynaddr to saved values after ensuring no other sharing session began', 'Compare profile sets, interface/link identity, routes, rule definitions, sysctls and auxiliary files with baseline'],
            'limits': ['WPA2/CCMP AP syntax and capability support do not prove beaconing, association, DHCP, DNS or NAT', 'NAT shares the selected routing path; no bridge and no guarantee of isolation from upstream LAN or host', 'ap-isolation requests peer separation; enforcement requires an owned-client test', 'No HCI controller is currently inventoried; concurrent native BLE is not established', 'No custom PHY or packet injection tested'],
            'inventory': data}


def audit(before, after):
    checks = {'baseline_link_states_known': before['radios']['internal']['connected'] is False and before['radios']['upstream']['connected'] is True and before['radios']['upstream']['peer_sha256'] is not None}
    for role in ('internal', 'upstream'):
        for key in ('interface', 'phy', 'device_path', 'driver', 'operstate', 'info', 'connected', 'peer_sha256', 'nm'):
            checks[f'{role}.{key}'] = before['radios'][role].get(key) == after['radios'][role].get(key)
    for key in ('routes_v4_all_tables', 'rules_v4', 'internal_ipv4_addresses', 'profile_uuids', 'active_profile_rows', 'sysctls', 'dnsmasq_auxiliary_files'):
        checks[key] = before.get(key) is not None and before[key] == after.get(key)
    for name in ('iptables', 'ip6tables', 'nft'):
        first, last = before['firewalls'].get(name), after['firewalls'].get(name)
        checks['firewall.' + name] = bool(first and last and first['definitions_sha256'] == last['definitions_sha256'])
    return {'schema': 'temporary-ap-recovery-audit-v1', 'all_checks_passed': all(checks.values()),
            'checks': checks, 'mutations_executed': False,
            'note': 'Definition comparison ignores firewall counters/handles. It does not erase connection-tracking history, logs or arbitrary external service changes.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', nargs='?', choices=('plan', 'inventory', 'profile', 'audit'), default='plan')
    parser.add_argument('--internal', default='wlo1')
    parser.add_argument('--upstream', default='wlxd03745071a6d')
    parser.add_argument('--channel', type=int, default=6, choices=range(1, 14))
    parser.add_argument('--address', default='10.42.113.1/24')
    parser.add_argument('--ssid', default='RT3290-Lab')
    parser.add_argument('--inventory-file', type=Path)
    parser.add_argument('--before', type=Path)
    parser.add_argument('--after', type=Path)
    args = parser.parse_args()
    for interface in (args.internal, args.upstream):
        if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,15}', interface):
            parser.error('Invalid interface name')
    try:
        address = ipaddress.IPv4Interface(args.address)
        if address.network.prefixlen != 24 or not address.is_private or address.ip in (address.network.network_address, address.network.broadcast_address):
            raise ValueError('Use a private /24 host address')
    except ValueError as exc:
        parser.error(str(exc))
    if not 1 <= len(args.ssid.encode()) <= 32 or '\n' in args.ssid or '\r' in args.ssid:
        parser.error('SSID must be 1..32 UTF-8 bytes without newlines')
    if args.mode == 'audit':
        if not args.before or not args.after:
            parser.error('audit requires --before and --after inventory files')
        result = audit(json.loads(args.before.read_text()), json.loads(args.after.read_text()))
    elif args.mode == 'profile':
        result = validate_profile(profile_args(args.internal, args.channel, args.address, args.ssid))
    else:
        data = json.loads(args.inventory_file.read_text()) if args.inventory_file else inventory(args.internal, args.upstream, args.channel)
        result = data if args.mode == 'inventory' else make_plan(data, args.channel, args.address, args.ssid,
                                                                validate_profile(profile_args(data['radios']['internal']['interface'], args.channel, args.address, args.ssid)))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
