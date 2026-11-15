# SPDX-License-Identifier: GPL-2.0-only
import hashlib
import http.client
from pathlib import Path
import sys
import shutil
import subprocess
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

    def test_page_script_roundtrip_with_real_local_http_and_mock_external_fetch(self):
        if not shutil.which('node'):
            self.skipTest('Node unavailable for diagnostic-page script check')
        code = r'''
const base=process.argv[1];
const page=await(await fetch(base+'/')).text();
const source=page.match(/<script>([\s\S]*?)<\/script>/)[1];
let run;const button={disabled:false,addEventListener:(_event,callback)=>{run=callback;}};
const output={textContent:''};
const doc={getElementById:id=>id==='run'?button:output};
const localFetch=(url,options)=>url.startsWith('https://example.com')?Promise.resolve({}):fetch(base+url,options);
new Function('document','fetch',source)(doc,localFetch);
await run();
if(!output.textContent.startsWith('PASS:')||!output.textContent.includes('Internet fetch completed.'))throw Error(output.textContent);
process.stdout.write('Diagnostic page roundtrip passed; external fetch was mocked.');
'''
        p = subprocess.run(['node', '--input-type=module', '-e', code, f'http://127.0.0.1:{self.http.server_port}'],
                           capture_output=True, text=True, timeout=12)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == '__main__': unittest.main()
