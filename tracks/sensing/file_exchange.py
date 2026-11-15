# SPDX-License-Identifier: GPL-2.0-only
"""Bounded file-exchange service for a temporary, password-protected lab AP."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import stat
from pathlib import Path
import threading
import time

REFERENCE = bytes(range(256)) * 4096
LIMIT = 4 * 1024 * 1024
DROP_MAX_FILES = 8
DROP_TOTAL_LIMIT = 32 * 1024 * 1024
DROP_UPLOAD_SECONDS = 10


class DropError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class DropStore:
    """One private session, addressed only by generated IDs and anchored dir FDs."""
    def __init__(self, parent):
        self.parent = Path(parent)
        self.lock = threading.Lock()
        self.directory_fd = None
        self.entries = {}
        self.used_bytes = 0
        self.closed = False

    def _directory(self):
        if self.directory_fd is not None:
            return self.directory_fd
        parent_fd = os.open(self.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            # Existing directories/files/symlinks are never adopted as this session.
            os.mkdir('drop', mode=0o700, dir_fd=parent_fd)
            self.directory_fd = os.open('drop', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
        return self.directory_fd

    def save(self, chunks, length):
        with self.lock:
            if self.closed:
                raise DropError(503, 'File-drop session is closed.')
            if len(self.entries) >= DROP_MAX_FILES or self.used_bytes + length > DROP_TOTAL_LIMIT:
                raise DropError(507, 'Session limit reached: 8 files or 32 MiB.')
            directory = self._directory()
            for _ in range(8):
                identifier = secrets.token_hex(16)
                try:
                    fd = os.open(identifier, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                                 0o600, dir_fd=directory)
                    break
                except FileExistsError:
                    continue
            else:
                raise DropError(503, 'Could not allocate a new file ID.')
            try:
                digest, received = hashlib.sha256(), 0
                with os.fdopen(fd, 'wb') as output:
                    for chunk in chunks:
                        received += len(chunk)
                        if received > length:
                            raise DropError(400, 'Upload length does not match.')
                        output.write(chunk)
                        digest.update(chunk)
                    if received != length:
                        raise DropError(400, 'Upload ended before its declared length.')
                    info = os.fstat(output.fileno())
                public = dict(id=identifier, bytes=length, sha256=digest.hexdigest(), url='/drop/' + identifier)
                self.entries[identifier] = dict(public=public, identity=(info.st_dev, info.st_ino))
                self.used_bytes += length
                return public
            except BaseException:
                os.unlink(identifier, dir_fd=directory)
                raise

    def load(self, identifier):
        with self.lock:
            entry = self.entries.get(identifier)
            if self.closed or entry is None:
                raise DropError(404, 'File not found in this session.')
            fd = os.open(identifier, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=self.directory_fd)
            with os.fdopen(fd, 'rb') as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (info.st_dev, info.st_ino) != entry['identity']:
                    raise DropError(404, 'File not found in this session.')
                data = source.read(LIMIT + 1)
            if len(data) != entry['public']['bytes'] or hashlib.sha256(data).hexdigest() != entry['public']['sha256']:
                raise DropError(404, 'File not found in this session.')
            return data

    def close(self):
        # Mark closed before waiting, so queued handlers cannot begin new uploads.
        self.closed = True
        with self.lock:
            if self.directory_fd is not None:
                os.close(self.directory_fd)
                self.directory_fd = None


class SessionHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, upload_directory):
        self.drop_store = DropStore(upload_directory)
        super().__init__(address, handler)

    def server_close(self):
        super().server_close()
        self.drop_store.close()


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
        if self.path.startswith('/drop/'):
            match = re.fullmatch(r'/drop/([0-9a-f]{32})', self.path)
            if not match:
                self.reply(404, b'{}')
                return
            try:
                data = self.server.drop_store.load(match[1])
            except (DropError, OSError):
                self.reply(404, b'{}')
                return
            self.connection.settimeout(5)
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Content-Disposition', 'attachment; filename="drop-' + match[1] + '.bin"')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(data)
        elif self.path in ('/internet-reported?ok=1', '/internet-reported?ok=0'):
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
<p>The diagnostic downloads 1 MiB of test data and sends it back to the laptop. No personal files are used for the diagnostic.</p>
<p>A successful diagnostic finishes the timed lab session. Download any saved files first.</p>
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
}catch(error){out.textContent='FAILED: '+error.message;}finally{button.disabled=false;}});</script>
<section aria-labelledby="drop-heading"><h2 id="drop-heading">Send a file</h2>
<p>Up to 4 MiB per file, 8 files and 32 MiB per session. Download before this session ends.</p>
<input id="drop-file" type="file" aria-label="Choose a file to send">
<button id="drop-upload">Upload file</button>
<pre id="drop-status" aria-live="polite" style="white-space:pre-wrap;overflow-wrap:anywhere">Choose a file.</pre>
<a id="drop-link" hidden>Download saved file</a></section>
<script>const dropFile=document.getElementById('drop-file'),dropButton=document.getElementById('drop-upload');
const dropStatus=document.getElementById('drop-status'),dropLink=document.getElementById('drop-link');
dropButton.addEventListener('click',async()=>{dropLink.hidden=true;dropLink.removeAttribute('href');
const file=dropFile.files[0];if(!file){dropStatus.textContent='Choose a file first.';return;}
if(file.size>4*1024*1024){dropStatus.textContent='File is larger than 4 MiB.';return;}
dropButton.disabled=true;dropStatus.textContent='Uploading...';
try{const response=await fetch('/drop',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
const result=await response.json();if(!response.ok)throw Error(result.error||'Upload failed');
if(!/^[0-9a-f]{32}$/.test(result.id)||result.url!=='/drop/'+result.id||result.bytes!==file.size||!/^[0-9a-f]{64}$/.test(result.sha256))throw Error('Invalid server response');
dropStatus.textContent='Saved '+file.name+' ('+result.bytes+' bytes).\\nSHA-256: '+result.sha256;
dropLink.href=result.url;dropLink.download='drop-'+result.id+'.bin';dropLink.textContent='Download saved file';dropLink.hidden=false;
}catch(error){dropStatus.textContent='Upload failed: '+error.message;}finally{dropButton.disabled=false;}});</script></html>'''
            self.reply(200, page.encode(), 'text/html; charset=utf-8')
        else:
            self.reply(404, b'{}')

    def _drop_chunks(self, length):
        deadline = time.monotonic() + DROP_UPLOAD_SECONDS
        remaining = length
        while remaining:
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise DropError(408, 'Upload timed out.')
            self.connection.settimeout(min(5, seconds))
            chunk = self.rfile.read1(min(65536, remaining))
            if not chunk:
                raise DropError(400, 'Upload ended before its declared length.')
            remaining -= len(chunk)
            yield chunk

    def _receive_drop(self):
        try:
            lengths = self.headers.get_all('Content-Length', [])
            if self.headers.get('Transfer-Encoding') or len(lengths) > 1:
                raise DropError(400, 'Use one Content-Length and a raw request body.')
            if not lengths:
                raise DropError(411, 'Content-Length is required.')
            if not re.fullmatch(r'[0-9]+', lengths[0].strip()):
                raise DropError(400, 'Invalid Content-Length.')
            digits = lengths[0].strip().lstrip('0') or '0'
            if len(digits) > len(str(LIMIT)):
                raise DropError(413, 'File is larger than 4 MiB.')
            length = int(digits)
            if length > LIMIT:
                raise DropError(413, 'File is larger than 4 MiB.')
            result = self.server.drop_store.save(self._drop_chunks(length), length)
            self.reply(201, json.dumps(result).encode())
        except DropError as error:
            self.close_connection = True
            self.reply(error.status, json.dumps(dict(error=error.message)).encode())
        except TimeoutError:
            self.close_connection = True
            self.reply(408, b'{"error":"Upload timed out."}')
        except OSError:
            self.close_connection = True
            self.reply(503, b'{"error":"File-drop storage unavailable."}')

    def do_POST(self):
        if self.path == '/drop':
            self._receive_drop()
            return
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
    # Lazy storage keeps diagnostic-only sessions byte-for-byte compatible.
    instance = SessionHTTPServer((address, port), Handler, upload_directory)
    instance.upload_directory = Path(upload_directory)
    instance.events = []
    instance.client_roundtrip = threading.Event()
    instance.internet_reported = threading.Event()
    instance.internet_result = None
    return instance
