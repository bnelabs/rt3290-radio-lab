# SPDX-License-Identifier: GPL-2.0-only
"""Bounded file-exchange service for a temporary, password-protected lab AP."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time

REFERENCE = bytes(range(256)) * 4096
LIMIT = 4 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, content, kind='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path in ('/internet-reported?ok=1', '/internet-reported?ok=0'):
            ok = self.path.endswith('1')
            self.server.events.append(dict(action='browser_internet_report', peer=self.client_address[0], resolved=ok))
            if self.client_address[0] not in ('127.0.0.1', '10.42.113.1'):
                self.server.internet_result = ok
                self.server.internet_reported.set()
            self.reply(200, b'{}')
        elif self.path == '/test.bin':
            self.reply(200, REFERENCE, 'application/octet-stream')
            self.server.events.append(dict(action='download', peer=self.client_address[0], bytes=len(REFERENCE), monotonic=time.monotonic()))
        elif self.path == '/':
            page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RT3290 wireless transfer test</title><h1>Wireless transfer test</h1>
<p>This downloads 1 MiB of test data and sends it back to the laptop. No personal files are used.</p>
<button id="run">Run 1 MiB roundtrip</button><pre id="out" aria-live="polite">Ready.</pre>
<script>const button=document.getElementById('run'),out=document.getElementById('out');
button.addEventListener('click',async()=>{button.disabled=true;out.textContent='Downloading...';
try{const download=await fetch('/test.bin',{cache:'no-store'});if(!download.ok)throw Error('Download failed');
const bytes=await download.arrayBuffer();out.textContent='Returning test data...';
const upload=await fetch('/upload',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:bytes});
const result=await upload.json();if(!upload.ok||!result.reference_matches)throw Error('Hash comparison failed');
out.textContent='PASS: 1 MiB downloaded and returned intact.\\nSHA-256: '+result.sha256+'\\nChecking Internet...';
try{await fetch('https://example.com/',{mode:'no-cors',cache:'no-store',credentials:'omit'});
await fetch('/internet-reported?ok=1');out.textContent+='\\nInternet fetch completed.';
}catch(error){await fetch('/internet-reported?ok=0');out.textContent+='\\nInternet check failed; local transfer passed.';}
}catch(error){out.textContent='FAILED: '+error.message;}finally{button.disabled=false;}});</script></html>'''
            self.reply(200, page.encode(), 'text/html; charset=utf-8')
        else:
            self.reply(404, b'{}')

    def do_POST(self):
        if self.path != '/upload':
            self.reply(404, b'{}')
            return
        try:
            length = int(self.headers.get('Content-Length', '-1'))
        except ValueError:
            length = -1
        if not 0 <= length <= LIMIT or self.headers.get('Transfer-Encoding'):
            self.reply(413, b'{}')
            self.close_connection = True
            return
        self.connection.settimeout(5)
        try:
            content = self.rfile.read(length)
        except OSError:
            self.close_connection = True
            return
        if len(content) != length:
            self.reply(400, b'{}')
            return
        # A fixed private destination; request paths and filenames never select files.
        path = self.server.upload_directory / 'received.bin'
        with path.open('wb') as output:
            output.write(content)
        matches = content == REFERENCE
        digest = hashlib.sha256(content).hexdigest()
        self.reply(200, json.dumps(dict(bytes=length, sha256=digest, reference_matches=matches)).encode())
        self.server.events.append(dict(action='upload', peer=self.client_address[0], bytes=length,
                                       sha256=digest, reference_matches=matches, monotonic=time.monotonic()))
        if matches and self.client_address[0] not in ('127.0.0.1', '10.42.113.1'):
            self.server.client_roundtrip.set()


def server(address, port, upload_directory):
    instance = ThreadingHTTPServer((address, port), Handler)
    instance.daemon_threads = True
    instance.upload_directory = Path(upload_directory)
    instance.events = []
    instance.client_roundtrip = threading.Event()
    instance.internet_reported = threading.Event()
    instance.internet_result = None
    return instance
