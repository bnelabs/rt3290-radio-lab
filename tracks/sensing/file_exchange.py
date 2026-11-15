# SPDX-License-Identifier: GPL-2.0-only
"""Bounded file-exchange service for a temporary, password-protected lab AP."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path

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
        if self.path == '/test.bin':
            self.reply(200, REFERENCE, 'application/octet-stream')
        elif self.path == '/':
            self.reply(200, json.dumps(dict(service='RT3290 temporary file exchange',
                download='/test.bin', upload='POST /upload', max_upload_bytes=LIMIT,
                reference_sha256=hashlib.sha256(REFERENCE).hexdigest())).encode())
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
        self.reply(200, json.dumps(dict(bytes=length, sha256=hashlib.sha256(content).hexdigest())).encode())


def server(address, port, upload_directory):
    instance = ThreadingHTTPServer((address, port), Handler)
    instance.daemon_threads = True
    instance.upload_directory = Path(upload_directory)
    return instance
