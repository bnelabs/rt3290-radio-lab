# SPDX-License-Identifier: GPL-2.0-only
import fcntl
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ap_trial import local_transfer, ready_to_finish


class CoordinatorTests(unittest.TestCase):
    def test_unknown_dns_process_capture_does_not_pass_release_gate(self):
        result = dict(private_credentials_removed=True, tracked_dnsmasq_processes_exited=False)
        self.assertFalse(ready_to_finish(dict(all_checks_passed=True), result, []))
        result['tracked_dnsmasq_processes_exited'] = True
        self.assertTrue(ready_to_finish(dict(all_checks_passed=True), result, []))
        self.assertFalse(ready_to_finish(dict(all_checks_passed=False), result, []))
    def test_actual_coordinator_transfer_uses_module_and_temporary_server(self):
        with tempfile.TemporaryDirectory() as directory:
            result = local_transfer('127.0.0.1', Path(directory), port=0)
            self.assertTrue(result['local_HTTP_download_upload_passed'])
            self.assertFalse(result['wireless_client_tested'])
            self.assertEqual(result['bytes'], 1048576)

    def test_parent_lock_survives_child_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            common = Path(directory)
            lock_path = common / 'rt3290-hardware.lock'
            with lock_path.open('w+') as lock:
                descriptor = lock.fileno()
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                code = 'import sys;sys.path.insert(0,sys.argv[1]);from ap_trial import validate_parent_lock;from pathlib import Path;validate_parent_lock(Path(sys.argv[2]),int(sys.argv[3]))'
                subprocess.run([sys.executable, '-c', code, str(Path(__file__).resolve().parents[1]), directory, str(descriptor)],
                               pass_fds=(descriptor,), check=True, timeout=5)
                with lock_path.open('r+') as different:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(different.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


if __name__ == '__main__': unittest.main()
