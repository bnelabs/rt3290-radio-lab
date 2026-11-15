# SPDX-License-Identifier: GPL-2.0-only
import hashlib
import http.client
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from file_exchange import LIMIT, REFERENCE, server


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.http = server('127.0.0.1', 0, self.directory.name)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.client = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=3)

    def tearDown(self):
        self.client.close(); self.http.shutdown(); self.http.server_close()
        self.thread.join(); self.directory.cleanup()

    def test_download_upload_known_bytes_and_hash(self):
        import json
        self.client.request('GET', '/test.bin')
        response = self.client.getresponse()
        self.assertEqual(response.status, 200)
        data = response.read()
        self.assertEqual(hashlib.sha256(data).digest(), hashlib.sha256(REFERENCE).digest())
        self.client.request('POST', '/upload', body=data)
        response = self.client.getresponse()
        result = json.loads(response.read())
        self.assertEqual(response.status, 200)
        self.assertEqual(result, dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), reference_matches=True))
        self.assertEqual((Path(self.directory.name) / 'received.bin').read_bytes(), data)

    def test_paths_and_oversize_upload_cannot_select_other_files(self):
        self.client.request('GET', '/../../etc/passwd')
        response = self.client.getresponse(); self.assertEqual(response.status, 404); response.read()
        self.client.request('POST', '/upload', headers={'Content-Length': str(LIMIT + 1)})
        response = self.client.getresponse(); self.assertEqual(response.status, 413); response.read()
        self.assertEqual(list(Path(self.directory.name).iterdir()), [])


if __name__ == '__main__': unittest.main()
