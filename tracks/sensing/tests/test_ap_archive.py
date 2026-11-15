# SPDX-License-Identifier: GPL-2.0-only
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import archive_ap_trials as archive


class PublicArchiveTests(unittest.TestCase):
    def fixture(self, directory):
        track = Path(directory)
        tool = b'original synthetic tool fixture'
        (track / 'ap_preflight.py').write_bytes(tool)
        root = track / '.cache/ap-client-900'
        root.mkdir(parents=True)
        info = dict(mode='managed', primary_frequency_mhz=5200, width_mhz=80)
        inventory = dict(utc='2026-01-01T00:00:00+00:00', tool_sha256=hashlib.sha256(tool).hexdigest(),
                         profile_uuids=['PRIVATE-UUID-CANARY'], internal_ipv4_addresses=[],
                         radios={'internal': dict(driver='rt2800pci', connected=False, info=dict(mode='managed'), peer_sha256=None),
                                 'upstream': dict(driver='rtw_8821au', interface='synthetic-usb', info=info, peer_sha256='PRIVATE-PEER-CANARY')},
                         routes_v4_all_tables=[dict(dst='default', dev='synthetic-usb')],
                         sysctls=dict(ip_forward='1', ip_dynaddr='0'), firewalls={})
        firewall = dict(iptables='', ip6tables='', nft='{"nftables":[]}')
        for name, data in firewall.items():
            normalized = json.dumps(archive.ap.normalize_nft(json.loads(data)), sort_keys=True) if name == 'nft' else archive.ap.normalize_iptables(data)
            inventory['firewalls'][name] = dict(definitions_sha256=hashlib.sha256(normalized.encode()).hexdigest())
        before, after, active = copy.deepcopy(inventory), copy.deepcopy(inventory), copy.deepcopy(inventory)
        active['radios']['internal']['info'] = dict(mode='AP', primary_frequency_mhz=2437)
        active['internal_ipv4_addresses'] = [dict(local='10.42.113.1', prefixlen=24)]
        audit = dict(all_checks_passed=True, checks={'synthetic_fixture_check': True})
        payload = bytes(range(256)) * 4096
        result = dict(trial='ap-client-900', live_AP_activated=True, owned_wireless_client_tested=True,
                      internet_relay_end_to_end_verified=True, associated_station_count=1,
                      client_roundtrip_verified=True, client_transfer_events=[
                          dict(action='download',peer='CLIENT-IP-CANARY',bytes=1048576),
                          dict(action='upload',peer='CLIENT-IP-CANARY',bytes=1048576,reference_matches=True,sha256=hashlib.sha256(payload).hexdigest())],
                      forwarded_client_packets=dict(inbound_established=10,outbound=20), browser_external_fetch_reported=True,
                      private_credentials_removed=True, tracked_dnsmasq_processes_exited=True,
                      tracked_dnsmasq_process_identities=[[42,1234]], cleanup_errors=[],
                      commands=[dict(argv=['nmcli','connection','up'],returncode=0,stdout='PASSWORD-CANARY',stderr='MAC-CANARY')],
                      file_exchange=dict(sha256=hashlib.sha256(payload).hexdigest(),bytes=len(payload),local_HTTP_download_upload_passed=True),
                      dns=dict(local_DNS_response_received=True,response_code=0,answer_count=1))
        for name, value in [('before',before),('after',after),('active',active),('audit',audit),('result',result),
                            ('plan',dict(future_add_profile_argv=['save','no'])),
                            ('firewall-before-private',firewall),('firewall-after-private',firewall)]:
            (root/(name+'.json')).write_text(json.dumps(value))
        (root/'received.bin').write_bytes(payload)
        (root/'coordinator-http-rule.json').write_text('{"private":"SIDE-CAR-CANARY"}')
        (root/'user-confirmation.json').write_text(json.dumps(dict(SSID_visible=True,joined_lab_AP=True,
            Cellular_Data_off_confirmed_by_answer_context=True,browser_file_roundtrip_PASS=True,browser_Internet_PASS=True,owned_device='PRIVATE-DEVICE-CANARY')))
        return track, root, audit

    def test_unknown_private_fields_and_sidecar_never_become_public(self):
        with tempfile.TemporaryDirectory() as directory:
            track, root, audit = self.fixture(directory)
            with patch.object(archive, 'TRACK', track), patch.object(archive.ap, 'audit', return_value=audit):
                result = archive.trial_archive('ap-client-900', {})
            public = json.dumps(result)
            for secret in ('PASSWORD-CANARY','MAC-CANARY','PRIVATE-UUID-CANARY','PRIVATE-PEER-CANARY','CLIENT-IP-CANARY','SIDE-CAR-CANARY','PRIVATE-DEVICE-CANARY'):
                self.assertNotIn(secret, public)
            self.assertTrue(result['result']['client_session']['owned_wireless_client_tested'])
            self.assertEqual(result['result']['client_session']['non_host_event_peer_count'], 1)

    def test_correlated_signals_need_explicit_wifi_only_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            track, root, audit = self.fixture(directory)
            with patch.object(archive,'TRACK',track), patch.object(archive.ap,'audit',return_value=audit):
                default = archive.trial_archive('ap-client-900', {})
                confirmed = archive.trial_archive('ap-client-900', {}, wifi_only_confirmed=True)
            self.assertTrue(default['result']['client_session']['runner_correlated_internet_signals_passed'])
            self.assertFalse(default['result']['client_session']['internet_relay_end_to_end_verified'])
            self.assertTrue(confirmed['result']['client_session']['internet_relay_end_to_end_verified'])
            with tempfile.TemporaryDirectory() as invalid_directory:
                invalid_track, invalid_root, invalid_audit = self.fixture(invalid_directory)
                (invalid_root/'user-confirmation.json').write_text('{}')
                with patch.object(archive,'TRACK',invalid_track), patch.object(archive.ap,'audit',return_value=invalid_audit):
                    invalid = archive.trial_archive('ap-client-900', {}, wifi_only_confirmed=True)
                self.assertFalse(invalid['result']['client_session']['internet_relay_end_to_end_verified'])

    def test_recorded_runtime_hashes_are_verified_not_guessed(self):
        blob = b'original known source bytes'
        digest = hashlib.sha256(blob).hexdigest()
        record = dict(source_commit='a'*40, credentials_recorded=False, client_wait_seconds=1800,
                      files_sha256={name:digest for name in ('ap_trial.py','file_exchange.py','ap_preflight.py')})
        with patch.object(archive.subprocess,'check_output',return_value=blob):
            verified = archive.recorded_runtime(record)
            self.assertEqual(verified['runtime_ap_trial_sha256'], digest)
            self.assertEqual(verified['runtime_ap_trial_revision'], 'a'*40)
            record['files_sha256']['ap_trial.py'] = 'b'*64
            with self.assertRaisesRegex(ValueError,'does not match'):
                archive.recorded_runtime(record)

    def test_unknown_evidence_member_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            track, root, audit = self.fixture(directory)
            (root/'unreviewed-password.txt').write_text('PRIVATE-CREDENTIAL-CANARY')
            with patch.object(archive,'TRACK',track), self.assertRaisesRegex(ValueError,'Unexpected private evidence member'):
                archive.trial_archive('ap-client-900', {})


if __name__ == '__main__':
    unittest.main()
