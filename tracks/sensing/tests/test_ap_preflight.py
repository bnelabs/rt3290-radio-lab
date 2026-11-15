# SPDX-License-Identifier: GPL-2.0-only
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

TRACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRACK))
import ap_preflight as ap


class APPreflightTest(unittest.TestCase):
    def baseline(self):
        # Real read-only inventory supplies documented driver/service evidence.
        return json.loads((TRACK / 'results/phase2/inventory-before.json').read_text())

    def test_plan_default_does_not_claim_live_results(self):
        result = ap.make_plan(self.baseline())
        self.assertEqual(result['mode'], 'PLAN')
        self.assertFalse(result['mutations_executed'])
        self.assertFalse(result['owned_client_verified'])
        self.assertFalse(result['internet_relay_verified'])
        self.assertEqual(result['blockers'], [])

    def test_active_usb_never_is_ap_target(self):
        result = ap.make_plan(self.baseline())
        args = result['future_add_profile_argv']
        self.assertEqual(args[args.index('ifname') + 1], 'wlo1')
        self.assertNotIn('wlxd03745071a6d', args)
        self.assertEqual(args[args.index('save') + 1], 'no')
        self.assertEqual(args[args.index('autoconnect') + 1], 'no')
        self.assertNotIn('wifi-sec.psk', args)

    def test_same_phy_connected_internal_or_unknown_state_block(self):
        for mutation in ('same_phy', 'connected', 'unknown'):
            state = self.baseline()
            if mutation == 'same_phy':
                state['radios']['internal']['phy'] = state['radios']['upstream']['phy']
            else:
                state['radios']['internal']['connected'] = True if mutation == 'connected' else None
            self.assertTrue(ap.make_plan(state)['blockers'])

    def test_supplicant_or_firewall_read_missing_blocks(self):
        state = self.baseline()
        state['supplicant_capabilities'] = None
        self.assertTrue(ap.make_plan(state)['blockers'])
        state = self.baseline()
        state['firewalls']['nft'] = None
        self.assertTrue(ap.make_plan(state)['blockers'])

    def test_unavailable_ap_channel_and_nm_support_block(self):
        for row in ('* 2437 MHz [6] (disabled)', '* 2437 MHz [6] (no IR)', None):
            state = self.baseline()
            state['radios']['internal']['selected_channel_row'] = row
            self.assertTrue(ap.make_plan(state)['blockers'])
        state = self.baseline()
        state['radios']['internal']['nm']['WIFI-PROPERTIES.AP'] = 'no'
        self.assertTrue(ap.make_plan(state)['blockers'])

    def test_collision_wrong_default_and_nonstandard_policy_block(self):
        for route in ({'dst': '10.42.113.0/24', 'dev': 'other'}, {'dst': 'default', 'dev': 'other'}):
            state = self.baseline()
            state['routes_v4_all_tables'].append(route)
            self.assertTrue(ap.make_plan(state)['blockers'])
        state = self.baseline()
        state['rules_v4'].append({'priority': 100, 'table': 100})
        self.assertTrue(ap.make_plan(state)['blockers'])

    def test_existing_profile_and_sharing_block(self):
        state = self.baseline()
        state['profile_uuids'].append(ap.PROFILE_UUID)
        self.assertTrue(ap.make_plan(state)['blockers'])
        state = self.baseline()
        state['firewalls']['iptables']['nm_shared_present'] = True
        self.assertTrue(ap.make_plan(state)['blockers'])

    def test_offline_validation_never_omits_offline(self):
        with patch.object(ap, 'query', return_value=({'returncode': 0}, '[connection]\n')) as query:
            result = ap.validate_profile(ap.profile_args())
            self.assertTrue(result['accepted'])
            self.assertEqual(query.call_args.args[0][:4], ['nmcli', '--offline', 'connection', 'add'])
        with patch.object(ap, 'query', return_value=({'returncode': 1}, '')):
            self.assertFalse(ap.validate_profile(ap.profile_args())['accepted'])

    def test_firewall_counters_are_ignored_but_rule_change_is_not(self):
        first = '# Generated at one\n*filter\n:INPUT DROP [1:20]\n-A INPUT -j ACCEPT\nCOMMIT\n'
        last = first.replace('at one', 'at two').replace('[1:20]', '[2:40]')
        self.assertEqual(ap.normalize_iptables(first), ap.normalize_iptables(last))
        self.assertNotEqual(ap.normalize_iptables(first), ap.normalize_iptables(last.replace('ACCEPT', 'DROP')))
        nft1 = {'nftables': [{'metainfo': {'json_schema_version': 1}}, {'rule': {'handle': 1, 'expr': [{'counter': {'packets': 10, 'bytes': 100}}, {'accept': None}]}}]}
        nft2 = copy.deepcopy(nft1)
        nft2['nftables'][1]['rule']['handle'] = 20
        nft2['nftables'][1]['rule']['expr'][0]['counter']['bytes'] = 1000
        self.assertEqual(ap.normalize_nft(nft1), ap.normalize_nft(nft2))
        nft2['nftables'][1]['rule']['expr'][-1] = {'drop': None}
        self.assertNotEqual(ap.normalize_nft(nft1), ap.normalize_nft(nft2))

    def test_recovery_audit_detects_dynaddr_and_profile_residue(self):
        first, last = self.baseline(), self.baseline()
        self.assertTrue(ap.audit(first, last)['all_checks_passed'])
        last['sysctls']['ip_dynaddr'] = '1'
        self.assertFalse(ap.audit(first, last)['checks']['sysctls'])
        last['profile_uuids'].append(ap.PROFILE_UUID)
        self.assertFalse(ap.audit(first, last)['checks']['profile_uuids'])
        last['radios']['upstream']['peer_sha256'] = 'changed'
        self.assertFalse(ap.audit(first, last)['checks']['upstream.peer_sha256'])

    def test_missing_firewall_is_not_recovery_success(self):
        first, last = self.baseline(), self.baseline()
        first['firewalls']['nft'] = last['firewalls']['nft'] = None
        self.assertFalse(ap.audit(first, last)['all_checks_passed'])
        first, last = self.baseline(), self.baseline()
        first['radios']['upstream']['connected'] = last['radios']['upstream']['connected'] = None
        self.assertFalse(ap.audit(first, last)['all_checks_passed'])

    def test_installed_nmcli_offline_profile(self):
        result = ap.validate_profile(ap.profile_args())
        self.assertTrue(result['accepted'])
        self.assertIn('autoconnect=false', result['keyfile'])
        self.assertIn('method=shared', result['keyfile'])
        self.assertIn('psk-flags=2', result['keyfile'])
        self.assertNotIn('\npsk=', result['keyfile'])
        self.assertIn('ap-isolation=1', result['keyfile'])


if __name__ == '__main__':
    unittest.main()
