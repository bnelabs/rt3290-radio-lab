# SPDX-License-Identifier: GPL-2.0-only
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import file_exchange


class FileDropTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.http = file_exchange.server('127.0.0.1', 0, self.root)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.client = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=4)

    def tearDown(self):
        self.client.close()
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=2)
        self.directory.cleanup()

    def upload(self, content, headers=None, client=None):
        client = client or self.client
        client.request('POST', '/drop', body=content, headers=headers or {'Content-Type': 'application/octet-stream'})
        response = client.getresponse()
        return response.status, json.loads(response.read())

    def download(self, url):
        self.client.request('GET', url)
        response = self.client.getresponse()
        return response.status, response.getheaders(), response.read()

    def test_raw_file_roundtrip_opaque_id_and_private_storage(self):
        payload = b'<script>not executable</script>\0\xff' * 17
        status, result = self.upload(payload, {'Content-Disposition': 'attachment; filename="../../outside.txt"'})
        self.assertEqual(status, 201)
        self.assertEqual(set(result), {'id', 'bytes', 'sha256', 'url'})
        self.assertRegex(result['id'], r'^[0-9a-f]{32}$')
        self.assertEqual(result['url'], '/drop/' + result['id'])
        self.assertEqual(result['bytes'], len(payload))
        self.assertEqual(result['sha256'], hashlib.sha256(payload).hexdigest())
        stored = self.root / 'drop' / result['id']
        self.assertEqual(stored.read_bytes(), payload)
        self.assertEqual(stat.S_IMODE(stored.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(stored.parent.stat().st_mode), 0o700)
        self.assertEqual(list(self.root.iterdir()), [stored.parent])
        code, headers, data = self.download(result['url'])
        headers = dict(headers)
        self.assertEqual((code, data), (200, payload))
        self.assertEqual(headers['Content-Type'], 'application/octet-stream')
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(headers['Content-Disposition'], 'attachment; filename="drop-' + result['id'] + '.bin"')
        self.assertFalse(self.http.client_roundtrip.is_set())
        self.assertEqual(self.http.events, [])

    def test_full_eight_files_and_32_mib_boundary(self):
        ids = set()
        for index in range(8):
            payload = bytes([index]) * (4 * 1024 * 1024)
            code, result = self.upload(payload)
            self.assertEqual(code, 201)
            ids.add(result['id'])
        self.assertEqual(len(ids), 8)
        self.assertEqual(sum(p.stat().st_size for p in (self.root / 'drop').iterdir()), 32 * 1024 * 1024)
        self.assertEqual(self.upload(b'x')[0], 507)
        self.assertEqual(len(list((self.root / 'drop').iterdir())), 8)

    def test_concurrent_empty_files_still_have_eight_file_limit(self):
        def request(_):
            client = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=4)
            try:
                return self.upload(b'', client=client)[0]
            finally:
                client.close()
        with ThreadPoolExecutor(max_workers=9) as pool:
            statuses = list(pool.map(request, range(9)))
        self.assertEqual(statuses.count(201), 8)
        self.assertEqual(statuses.count(507), 1)
        self.assertEqual(len(list((self.root / 'drop').iterdir())), 8)
        self.assertEqual(sum(p.stat().st_size for p in (self.root / 'drop').iterdir()), 0)

    def test_bad_lengths_and_transfer_encoding_create_no_storage(self):
        for value, expected in [('4194305', 413), ('9' * 5000, 413), ('-1', 400), ('abc', 400)]:
            with self.subTest(value=value[:20]):
                code, _ = self.upload(None, {'Content-Length': value})
                self.assertEqual(code, expected)
        self.client.putrequest('POST', '/drop')
        self.client.endheaders()
        response = self.client.getresponse()
        self.assertEqual(response.status, 411)
        response.read()
        self.client.putrequest('POST', '/drop')
        self.client.putheader('Content-Length', '1')
        self.client.putheader('Content-Length', '2')
        self.client.endheaders(b'x')
        response = self.client.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        self.assertEqual(self.upload(b'x', {'Transfer-Encoding': 'chunked', 'Content-Length': '1'})[0], 400)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_interrupted_upload_removes_partial_file_and_keeps_capacity(self):
        self.client.request('POST', '/drop', body=b'ab', headers={'Content-Length': '3'})
        self.client.sock.shutdown(socket.SHUT_WR)
        response = self.client.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
        self.assertEqual(list((self.root / 'drop').iterdir()), [])
        self.assertEqual(self.upload(b'complete')[0], 201)
        self.assertEqual(len(list((self.root / 'drop').iterdir())), 1)

    def test_upload_deadline_removes_incomplete_file(self):
        with patch.object(file_exchange, 'DROP_UPLOAD_SECONDS', 0.1):
            self.client.putrequest('POST', '/drop')
            self.client.putheader('Content-Length', '10')
            self.client.endheaders()
            response = self.client.getresponse()
            self.assertEqual(response.status, 408)
            response.read()
        self.assertEqual(list((self.root / 'drop').iterdir()), [])
        self.assertEqual(self.upload(b'complete')[0], 201)

    def test_collision_does_not_overwrite_original(self):
        identifier = 'a' * 32
        with patch.object(file_exchange.secrets, 'token_hex', return_value=identifier):
            self.assertEqual(self.upload(b'original')[0], 201)
            self.assertEqual(self.upload(b'replacement')[0], 503)
        self.assertEqual(self.download('/drop/' + identifier)[2], b'original')
        self.assertEqual(len(list((self.root / 'drop').iterdir())), 1)

    def test_paths_unknown_ids_and_symlink_downloads_are_rejected(self):
        code, result = self.upload(b'owned')
        self.assertEqual(code, 201)
        for url in ('/drop/../../etc/passwd', '/drop/%2e%2e/secret', '/drop/' + 'b' * 32, result['url'] + '?x=1'):
            self.assertEqual(self.download(url)[0], 404)
        with tempfile.TemporaryDirectory() as other:
            secret = Path(other) / 'secret'
            secret.write_bytes(b'PRIVATE-HOST-CANARY')
            stored = self.root / 'drop' / result['id']
            stored.unlink()
            stored.symlink_to(secret)
            code, _, body = self.download(result['url'])
            self.assertEqual(code, 404)
            self.assertNotIn(b'PRIVATE-HOST-CANARY', body)
            stored.unlink()
            os.link(secret, stored)
            self.assertEqual(self.download(result['url'])[0], 404)
            self.assertEqual(secret.read_bytes(), b'PRIVATE-HOST-CANARY')

    def test_known_id_replaced_with_fifo_does_not_block(self):
        code, result = self.upload(b'owned')
        self.assertEqual(code, 201)
        path = self.root / 'drop' / result['id']
        path.unlink()
        os.mkfifo(path, 0o600)
        self.client.timeout = 2
        try:
            self.assertEqual(self.download(result['url'])[0], 404)
        finally:
            # If a regression blocks the reader at open(), unblock it so the
            # test reports failure rather than hanging in server cleanup.
            try:
                writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                pass
            else:
                os.close(writer)

    def test_preexisting_directory_or_symlink_is_never_adopted(self):
        with tempfile.TemporaryDirectory() as other:
            (self.root / 'drop').symlink_to(other, target_is_directory=True)
            self.assertEqual(self.upload(b'payload')[0], 503)
            self.assertEqual(list(Path(other).iterdir()), [])
            (self.root / 'drop').unlink()
            (self.root / 'drop').mkdir()
            self.assertEqual(self.upload(b'payload')[0], 503)
            self.assertEqual(list((self.root / 'drop').iterdir()), [])

    def test_file_picker_script_uses_real_local_api_and_literal_text(self):
        if not shutil.which('node'):
            self.skipTest('Node unavailable for UI fixture')
        code = r'''
const base=process.argv[1];const page=await(await fetch(base+'/')).text();
const scripts=[...page.matchAll(/<script>([\s\S]*?)<\/script>/g)];if(scripts.length!==2)throw Error('Missing file-drop script');
let run;const button={disabled:false,addEventListener:(_,f)=>{run=f;}};
const status={textContent:''},input={files:[]},link={hidden:true,removeAttribute:n=>{delete link[n];}};
for(const object of [status,link])Object.defineProperty(object,'innerHTML',{set:()=>{throw Error('Unsafe HTML insertion');}});
const doc={getElementById:id=>({'drop-file':input,'drop-upload':button,'drop-status':status,'drop-link':link})[id]};
let requests=0;let mode='real';
const send=async(url,options)=>{requests++;if(url!=='/drop')throw Error('Unexpected route');
if(mode==='quota')return {ok:false,json:async()=>({error:'Session full <b>literal</b>'})};
if(mode==='bad-url')return {ok:true,json:async()=>({id:'a'.repeat(32),url:'javascript:alert(1)',bytes:input.files[0].size,sha256:'b'.repeat(64)})};
return fetch(base+url,options);};
new Function('document','fetch',scripts[1][1])(doc,send);
await run();if(requests||!status.textContent.includes('Choose'))throw Error('Empty selection sent');
input.files=[{size:4194305,name:'big'}];await run();if(requests||!status.textContent.includes('4 MiB'))throw Error('Oversized file sent');
const bytes=new Uint8Array([0,255,7,1,3]);const file=new Blob([bytes]);file.name='<img src=x onerror=alert(1)>';
input.files=[file];await run();if(!status.textContent.includes(file.name)||link.hidden||button.disabled)throw Error('Upload UI failed');
if(!/^\/drop\/[0-9a-f]{32}$/.test(link.href))throw Error('Invalid download link');
const downloaded=new Uint8Array(await(await fetch(base+link.href)).arrayBuffer());
if(downloaded.length!==bytes.length||downloaded.some((v,i)=>v!==bytes[i]))throw Error('Returned bytes differ');
mode='quota';await run();if(!link.hidden||link.href||!status.textContent.includes('<b>literal</b>')||button.disabled)throw Error('Failure state unsafe');
mode='bad-url';await run();if(!link.hidden||link.href||!status.textContent.includes('Invalid server response'))throw Error('Unsafe link exposed');
process.stdout.write('File-picker UI passed using loopback only.');
'''
        p = subprocess.run(['node', '--input-type=module', '-e', code, f'http://127.0.0.1:{self.http.server_port}'],
                           capture_output=True, text=True, timeout=12)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.http.events, [])
        self.assertFalse(self.http.client_roundtrip.is_set())


if __name__ == '__main__':
    unittest.main()
