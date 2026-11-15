# SPDX-License-Identifier: GPL-2.0-only
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from build import FLAGS, fixture_marker
from launch import sealed_image
from report import normalize


class BridgeFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='bridge-fixtures-', dir=HERE / '.cache')
        cls.cache = Path(cls.directory.name)
        cls.program, cls.library = cls.cache / 'inert-helper', cls.cache / 'fixture.so'
        subprocess.run(['cc', '-O0', '-fno-builtin', '-fno-omit-frame-pointer', '-no-pie',
                        '-o', str(cls.program), str(HERE / 'fixtures/helper.c'), str(HERE / 'fixtures/frames.S')], check=True)
        symbols = {}
        for line in subprocess.check_output(['nm', '-n', str(cls.program)], text=True).splitlines():
            parts = line.split()
            if len(parts) == 3:
                symbols[parts[2]] = int(parts[0], 16)
        definitions = dict(RET_FILL='fixture_fill_return', RET_CFG_CLEAR='fixture_cfg_clear_return',
                           RET_BT_CFG='fixture_bt_cfg_return', RET_EVENT_INIT='fixture_event_return',
                           RET_SYNC='fixture_sync_return', RET_SOFT_CFG='fixture_soft_cfg_return')
        header = cls.cache / 'fixture-policy.h'
        header.write_text('\n'.join(f'#define {name} {symbols[label]:#x}UL' for name, label in definitions.items())
                          + '\n')
        subprocess.run(['cc', *FLAGS, '-DBRIDGE_FIXTURE', '-include', str(header),
                        '-o', str(cls.library), str(HERE / 'preload.c')], check=True)
        assert fixture_marker(cls.library.read_bytes()) == 1
        cls.results = []
        cls.original_image = cls.program.read_bytes()

    @classmethod
    def tearDownClass(cls):
        (HERE / '.cache/fixture-results.json').write_text(json.dumps(dict(
            evidence_class='inert-native-fixtures-with-no-real-ioctl-backend', cases=cls.results,
            production_helper_executed=False, hardware_accessed=False,
            fixture_image_sha256=hashlib.sha256(cls.original_image).hexdigest(),
            fixture_library_sha256=hashlib.sha256(cls.library.read_bytes()).hexdigest()), indent=2) + '\n')
        cls.directory.cleanup()

    def run_fixture(self, name, *, asic=0x32900015, fault=0, repeats=1, bad_descriptor=False, bad_lock=False, unsealed=False, soft=False):
        folder = self.cache / name
        folder.mkdir()
        lock_path = folder / 'hardware.lock'
        lock = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if lock != 9:
            os.dup2(lock, 9)
        log = os.open(folder / 'records.jsonl', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        device = os.memfd_create('inert-device')
        image = sealed_image('inert-helper', self.original_image)
        library = sealed_image('inert-preload', self.library.read_bytes())
        wrong = None
        try:
            environment = {k:v for k,v in os.environ.items() if not k.startswith(('LD_', 'RTBT_'))}
            environment.update(LD_PRELOAD=f'/proc/self/fd/{library}', RTBT_BRIDGE_LOG_FD=str(log),
                RTBT_BRIDGE_IMAGE_FD=str(image), RTBT_BRIDGE_LOCK_PATH=str(lock_path),
                RTBT_FIXTURE_FD=str(device), RTBT_FIXTURE_FD_INO=str(os.fstat(device).st_ino + int(bad_descriptor)),
                RTBT_FIXTURE_ASIC=hex(asic), RTBT_FIXTURE_FAULT=str(fault), RTBT_FIXTURE_REPEATS=str(repeats))
            if soft:
                environment['RTBT_FIXTURE_SOFT'] = '1'
            if bad_lock:
                environment['RTBT_BRIDGE_LOCK_PATH'] = str(folder / 'missing.lock')
            if unsealed:
                wrong = os.open(self.program, os.O_RDONLY)
                environment['RTBT_BRIDGE_IMAGE_FD'] = str(wrong)
            descriptors = tuple({9, log, device, image, library, *([wrong] if wrong is not None else [])})
            result = subprocess.run([f'/proc/self/fd/{image}'], executable=f'/proc/self/fd/{image}',
                env=environment, pass_fds=descriptors, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
            records = [json.loads(line) for line in (folder / 'records.jsonl').read_text().splitlines()]
            self.results.append(dict(name=name, exit_code=result.returncode, records=records,
                                     stderr=result.stderr.decode(), real_ioctls_available=False))
            self.assertEqual(self.program.read_bytes(), self.original_image)
            return result, records
        finally:
            for fd in {9, lock, log, device, image, library, *([wrong] if wrong is not None else [])}:
                os.close(fd)

    def test_real_preload_import_before_selection_and_verify_before_sync(self):
        result, records = self.run_fixture('success')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([r['phase'] for r in records], ['armed', 'before_import', 'imported_before_capability_selection',
                         'verified_after_initialization_before_SYNC', 'SYNC_forwarded'])
        self.assertEqual(records[-1]['fixture_reads'], 1)
        self.assertEqual(records[-1]['fixture_syncs'], 1)
        self.assertTrue(records[-1]['state_import_verified'])
        self.assertEqual(records[-1]['asic_word'], '0x32900015')
        self.assertEqual(records[-1]['le_flag'], 1)
        self.assertEqual(records[-1]['post_initialization_scan_state'],
                         dict(activity_flags=0, pending_state=0, scan_link='0x0'))
        self.assertGreater(records[-1]['process_start_ticks'], 0)
        with self.assertRaises(ValueError):
            normalize((json.dumps(records[0]) + '\n').encode())
        production_rows = [dict(r, fixture_build=False) for r in records]
        provenance = dict(phase='launcher_verified_sealed_images', fixture_build=False,
                          helper_sha256='3d1276348a361fee862f2e34313ab6d9cc3664d209d10bf61ce06e3e9a4f585b',
                          preload_sha256='0' * 64)
        raw = ('\n'.join(json.dumps(r) for r in [provenance, *production_rows]) + '\n').encode()
        report = normalize(raw)
        self.assertTrue(report['state_import_verified'])
        self.assertEqual(report['post_initialization_scan_state'],
                         dict(field_0x2eb90=0, field_0x2eb94=0, field_0x2ebe0=0))
        with self.assertRaises(ValueError):
            normalize(raw[:-1])
        with self.assertRaises(ValueError):
            normalize(b'\n'.join(raw.splitlines()[:-1]) + b'\n')

    def test_reinitialize_only_after_previous_sync(self):
        result, records = self.run_fixture('repeat', repeats=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(records[-1]['imports'], 2)
        self.assertEqual(records[-1]['fixture_reads'], 2)
        self.assertEqual(records[-1]['fixture_syncs'], 2)

    def test_soft_reset_configuration_clear_preserves_without_reimport(self):
        result, records = self.run_fixture('soft-reset', soft=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(records[-1]['imports'], 1)
        self.assertEqual(records[-1]['fixture_reads'], 1)

    def test_wrong_measured_revision_rejected_before_field_write(self):
        for value in (0, 0xffffffff, 0x32900003, 0x32900011, 0x12340015):
            with self.subTest(value=value):
                result, records = self.run_fixture(f'asic-{value:x}', asic=value)
                self.assertEqual(result.returncode, 125)
                self.assertEqual(records[-1]['asic_word'], '0x32900003')
                self.assertEqual(records[-1]['le_flag'], 0)
                self.assertEqual(records[-1]['fixture_syncs'], 0)

    def test_bad_preimage_or_event_caller_rejected(self):
        for fault in (1, 3, 4):
            with self.subTest(fault=fault):
                result, records = self.run_fixture(f'fault-{fault}', fault=fault)
                self.assertEqual(result.returncode, 125)
                self.assertEqual(records[-1]['fixture_syncs'], 0)

    def test_post_initialization_state_rejected_before_sync(self):
        result, records = self.run_fixture('post-state', fault=2)
        self.assertEqual(result.returncode, 125)
        self.assertFalse(records[-1]['state_import_verified'])
        self.assertEqual(records[-1]['fixture_syncs'], 0)

    def test_descriptor_lock_and_sealed_identity_guards(self):
        for key in ('bad_descriptor', 'bad_lock', 'unsealed'):
            with self.subTest(key=key):
                result, records = self.run_fixture(key, **{key:True})
                self.assertEqual(result.returncode, 125)
                self.assertEqual(records[-1]['fixture_syncs'], 0)

    def test_production_and_fixture_marker_are_distinct(self):
        production = HERE / '.cache/bridge.so'
        self.assertEqual(fixture_marker(production.read_bytes()), 0)
        self.assertEqual(fixture_marker(self.library.read_bytes()), 1)


if __name__ == '__main__':
    unittest.main()
