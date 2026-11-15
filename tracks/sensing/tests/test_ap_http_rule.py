# SPDX-License-Identifier: GPL-2.0-only
import argparse
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ap_trial import bounded_client_wait, http_rule_argv, ready_to_finish, temporary_http_access


class TemporaryHTTPRuleTests(unittest.TestCase):
    def runner(self, install_error=None, cleanup_error=False):
        calls = []
        def run(argv):
            calls.append(argv)
            if '-I' in argv and install_error:
                raise install_error
            code = 4 if cleanup_error and ('-D' in argv or '-C' in argv) else 1 if '-C' in argv else 0
            return subprocess.CompletedProcess(argv, code)
        return run, calls

    def test_exact_narrow_rule_is_deleted_after_success(self):
        run, calls = self.runner()
        result = {'cleanup_errors': []}
        with temporary_http_access(run, result):
            self.assertFalse(result['temporary_http_rule_removed'])
        self.assertEqual([next(x for x in ('-I','-D','-C') if x in a) for a in calls], ['-I','-D','-C'])
        self.assertEqual(calls[0][6:], ['nm-sh-in-wlo1', '-s', '10.42.113.0/24', '-d', '10.42.113.1', '-p', 'tcp', '--dport', '8765', '-m', 'comment', '--comment', 'rt3290-file-exchange', '-j', 'ACCEPT'])
        self.assertEqual(calls[0][6:], calls[1][6:])
        self.assertTrue(result['temporary_http_rule_removed'])
        self.assertEqual(result['cleanup_errors'], [])

    def test_uncertain_insertion_and_body_errors_both_remove_exact_rule(self):
        for phase in ('insert', 'body'):
            with self.subTest(phase=phase):
                run, calls = self.runner(subprocess.TimeoutExpired('iptables', 20) if phase == 'insert' else None)
                result = {'cleanup_errors': []}
                with self.assertRaises((subprocess.TimeoutExpired, RuntimeError)):
                    with temporary_http_access(run, result):
                        raise RuntimeError('Client operation failed')
                self.assertIn(http_rule_argv('-D'), calls)
                self.assertTrue(result['temporary_http_rule_removed'])

    def test_unknown_cleanup_blocks_finish(self):
        run, calls = self.runner(cleanup_error=True)
        result = dict(cleanup_errors=[], private_credentials_removed=True, tracked_dnsmasq_processes_exited=True)
        with temporary_http_access(run, result):
            pass
        self.assertTrue(result['cleanup_errors'])
        self.assertFalse(result['temporary_http_rule_removed'])
        self.assertFalse(ready_to_finish({'all_checks_passed': True}, result, []))

    def test_client_wait_bounds_and_integer_validation(self):
        self.assertEqual(bounded_client_wait('180'), 180)
        self.assertEqual(bounded_client_wait('600'), 600)
        self.assertEqual(bounded_client_wait('1800'), 1800)
        for value in ('0', '1801', '-1', '1.5', 'abc'):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                bounded_client_wait(value)


if __name__ == '__main__':
    unittest.main()
