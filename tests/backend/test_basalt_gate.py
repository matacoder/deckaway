import http.client
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from integrations import basalt_gate


class Upstream(BaseHTTPRequestHandler):
    running = 0
    most = 0
    lock = threading.Lock()

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({'data': [{'id': 'm'}], 'auth': self.headers.get('Authorization')}).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        with Upstream.lock:
            Upstream.running += 1
            Upstream.most = max(Upstream.most, Upstream.running)
        time.sleep(0.2)
        with Upstream.lock:
            Upstream.running -= 1
        self.send_response(200)
        self.end_headers()  # no length: streamed, relayed chunked
        self.wfile.write(b'data: ok\n\n')


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def ask(port, method='GET', path='/v1/models', body=None):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    connection.request(method, path, body=body, headers={'Authorization': 'Bearer k', 'Content-Type': 'application/json'})
    try:
        reply = connection.getresponse()
        return reply.status, reply.read()
    finally:
        connection.close()


class GateTests(unittest.TestCase):
    def setUp(self):
        ThreadingHTTPServer.daemon_threads = True
        self.upstream = serve(ThreadingHTTPServer(('127.0.0.1', 0), Upstream))
        port = self.upstream.server_address[1]
        self.gate = serve(ThreadingHTTPServer(('127.0.0.1', 0), basalt_gate.handler(port, threading.Semaphore(2))))
        self.port = self.gate.server_address[1]
        for server in (self.upstream, self.gate):
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def test_the_api_passes_with_its_key_and_nothing_else_does(self):
        status, body = ask(self.port)
        self.assertEqual((status, json.loads(body)['auth']), (200, 'Bearer k'))
        self.assertEqual(ask(self.port, path='/')[0], 404)
        self.assertEqual(ask(self.port, path='/monitor')[0], 404)

    def test_generations_wait_beyond_the_limit_and_streams_are_relayed(self):
        Upstream.most = 0
        results = []
        threads = [threading.Thread(target=lambda: results.append(ask(self.port, 'POST', '/v1/messages', b'{}')))
                   for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([status for status, _ in results], [200] * 5)
        self.assertEqual({body for _, body in results}, {b'data: ok\n\n'})
        self.assertEqual(Upstream.most, 2)

    def test_a_loading_engine_is_a_503_not_an_error(self):
        self.upstream.shutdown()
        self.upstream.server_close()
        self.upstream.shutdown = lambda: None
        self.assertEqual(ask(self.port)[0], 503)


if __name__ == '__main__':
    unittest.main()
