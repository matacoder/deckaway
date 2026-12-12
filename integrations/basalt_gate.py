"""Concurrency gate in front of a Basalt server, run by the release's own Python on Windows.

Basalt's `max-running` is both how many conversations keep their KV cache between turns and how many requests it
decodes at once, and the sm_86 engine crashes with 4+ decodes. Basalt gets many slots on a private port; this gate
holds the model's port and lets `--limit` generations through at a time, the rest wait in order. Only the API is
passed on (Basalt checks the key itself); while Basalt is still loading the gate answers 503, as Basalt does.
Adapted from matacoder/3090-ai-recepts basalt/basalt-gate.py. Stdlib only, ASCII: it is sent to Windows as text.

    python -I basalt_gate.py --listen PORT --upstream PORT --limit 3
"""
import argparse
import http.client
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GATED = ('/v1/chat/completions', '/v1/completions', '/v1/messages', '/v1/responses')
HOP = {'connection', 'keep-alive', 'proxy-connection', 'transfer-encoding', 'te', 'trailer', 'upgrade', 'host',
       'content-length'}
MAX_BODY = 64 * 1024 * 1024


def handler(upstream, gate):
    class Gate(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args):
            pass

        def _answer(self, status, message):
            body = ('{"error":{"message":"%s"}}' % message).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _relay(self):
            path = self.path.split('?')[0]
            if not (path == '/health' or path.startswith('/v1/')):
                return self._answer(404, 'not found')
            try:
                size = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                size = -1
            if not 0 <= size <= MAX_BODY:
                return self._answer(413, 'request too large')
            body = self.rfile.read(size) if size else None
            gated = self.command == 'POST' and path in GATED
            if gated:
                gate.acquire()
            try:
                self._forward(body)
            finally:
                if gated:
                    gate.release()

        def _forward(self, body):
            connection = http.client.HTTPConnection('127.0.0.1', upstream, timeout=7200)
            try:
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                if body is not None:
                    headers['Content-Length'] = str(len(body))
                try:
                    connection.request(self.command, self.path, body=body, headers=headers)
                    reply = connection.getresponse()
                except OSError:
                    return self._answer(503, 'the model is starting')
                self.send_response(reply.status, reply.reason)
                chunked = reply.getheader('Content-Length') is None
                for key, value in reply.getheaders():
                    if key.lower() not in HOP:
                        self.send_header(key, value)
                if chunked:
                    self.send_header('Transfer-Encoding', 'chunked')
                else:
                    self.send_header('Content-Length', reply.getheader('Content-Length'))
                self.end_headers()
                while True:
                    chunk = reply.read1(65536) if chunked else reply.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(b'%x\r\n%s\r\n' % (len(chunk), chunk) if chunked else chunk)
                    self.wfile.flush()
                if chunked:
                    self.wfile.write(b'0\r\n\r\n')
            except OSError:
                self.close_connection = True  # the client went away; Basalt's request ends with our socket
            finally:
                connection.close()

        do_GET = do_POST = do_DELETE = do_OPTIONS = _relay

    return Gate


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--listen', type=int, required=True)
    parser.add_argument('--upstream', type=int, required=True)
    parser.add_argument('--limit', type=int, default=3)
    options = parser.parse_args(argv)
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer(('127.0.0.1', options.listen),
                                 handler(options.upstream, threading.Semaphore(max(1, options.limit))))
    server.serve_forever()


if __name__ == '__main__':
    main()
