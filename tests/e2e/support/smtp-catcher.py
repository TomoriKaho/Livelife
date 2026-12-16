'''Local SMTP catcher (TLS-capable) for the password-reset E2E.

Listens on 127.0.0.1:2525 (SMTP + STARTTLS) and exposes the newest message at
http://127.0.0.1:2526/latest (JSON) so a browser E2E can read the 6-digit code.
This is a local test double for the mail channel only; the backend really speaks SMTP.

Usage:
  python tests/e2e/support/smtp-catcher.py
'''

from __future__ import annotations

import json
import os
import re
import socketserver
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

OUT_DIR = Path(os.environ.get('E2E_OUT_DIR') or (Path(__file__).resolve().parents[1] / '.out')).resolve()
BASE = OUT_DIR / 'smtp'
BASE.mkdir(parents=True, exist_ok=True)
CERT = BASE / 'cert.pem'
KEY = BASE / 'key.pem'
OUT = BASE / 'messages'
OUT.mkdir(parents=True, exist_ok=True)
LATEST = BASE / 'latest.json'

CTX = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
CTX.load_cert_chain(certfile=str(CERT), keyfile=str(KEY))


def parse_message(raw: bytes) -> dict:
    import email
    from email import policy

    msg = email.message_from_bytes(raw, policy=policy.default)
    body = ''
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == 'text/plain':
                body = part.get_content()
                break
    else:
        body = msg.get_content()
    return {
        'to': msg.get('To', ''),
        'subject': msg.get('Subject', ''),
        'body': body,
        'received_at': time.time(),
    }


class SmtpHandler(socketserver.StreamRequestHandler):
    def setup(self):
        super().setup()
        self.tls = False

    def reply(self, text: str) -> None:
        self.wfile.write(text.encode('utf-8'))
        self.wfile.flush()

    def handle(self):
        self.reply('220 localhost E2E-SMTP\r\n')
        while True:
            line = self.rfile.readline()
            if not line:
                return
            cmd = line.decode('utf-8', 'replace').strip()
            upper = cmd.upper()
            if upper.startswith('EHLO'):
                if self.tls:
                    self.reply('250-localhost\r\n250 AUTH PLAIN LOGIN\r\n')
                else:
                    self.reply('250-localhost\r\n250-STARTTLS\r\n250 AUTH PLAIN LOGIN\r\n')
            elif upper.startswith('HELO'):
                self.reply('250 localhost\r\n')
            elif upper == 'STARTTLS':
                self.reply('220 Ready to start TLS\r\n')
                try:
                    self.connection = CTX.wrap_socket(self.connection, server_side=True)
                except Exception as exc:  # noqa: BLE001
                    print('TLS handshake failed:', exc, flush=True)
                    return
                self.rfile = self.connection.makefile('rb')
                self.wfile = self.connection.makefile('wb')
                self.tls = True
            elif upper.startswith('MAIL FROM') or upper.startswith('RCPT TO'):
                self.reply('250 OK\r\n')
            elif upper == 'DATA':
                self.reply('354 End data with <CR><LF>.<CR><LF>\r\n')
                chunks = []
                while True:
                    data_line = self.rfile.readline()
                    if not data_line:
                        return
                    if data_line.rstrip(b'\r\n') == b'.':
                        break
                    chunks.append(data_line)
                raw = b''.join(chunks)
                (OUT / f'mail-{int(time.time() * 1000)}.eml').write_bytes(raw)
                info = parse_message(raw)
                match = re.search(r'(\d{6})', info['body'])
                info['code'] = match.group(1) if match else None
                LATEST.write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
                print('captured mail to', info['to'], 'code', info['code'], flush=True)
                self.reply('250 OK queued\r\n')
            elif upper == 'AUTH':
                self.reply('235 2.7.0 Authentication successful\r\n')
            elif upper == 'QUIT':
                self.reply('221 Bye\r\n')
                return
            elif upper == 'RSET' or upper == 'NOOP':
                self.reply('250 OK\r\n')
            else:
                self.reply('250 OK\r\n')


class SmtpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class HttpHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path.split('?')[0] != '/latest':
            self.send_response(404)
            self.end_headers()
            return
        try:
            payload = LATEST.read_text(encoding='utf-8').encode('utf-8')
        except FileNotFoundError:
            payload = b'{}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        return


def main() -> None:
    smtp_port = int(sys.argv[1]) if len(sys.argv) > 1 else 2525
    http_port = int(sys.argv[2]) if len(sys.argv) > 2 else 2526
    smtp = SmtpServer(('127.0.0.1', smtp_port), SmtpHandler)
    http = ThreadingHTTPServer(('127.0.0.1', http_port), HttpHandler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    print(f'smtp catcher on {smtp_port}, http on {http_port}', flush=True)
    smtp.serve_forever()


if __name__ == '__main__':
    main()
