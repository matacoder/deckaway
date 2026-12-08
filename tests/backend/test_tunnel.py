import json
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from integrations import deck_transport, tunnel, tunnel_client
from integrations.decks import RemoteDecks
from support import PanelCase

TID, SECRET = 'a' * 16, 'b' * 64


class Panel(BaseHTTPRequestHandler):
    """The computer's own panel: answers with what it saw."""
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        body = json.dumps({'version': '9', 'host': self.headers.get('Host'), 'origin': self.headers.get('Origin')}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Gateway(ThreadingHTTPServer):
    """The server's side of `/api/tunnel`, as panel.py's `tunnel_accept` does it."""
    daemon_threads = True

    def __init__(self, hub, allowed):
        self.hub, self.allowed, self.kept = hub, allowed, set()

        class Accept(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(handler):
                found = tunnel.credential(handler.headers.get('Authorization'))
                handler.close_connection = True
                if not found or not self.allowed(*found):
                    handler.send_response(401)
                    handler.send_header('Content-Length', '0')
                    handler.end_headers()
                    return
                handler.send_response(101)
                handler.send_header('Upgrade', 'websocket')
                handler.send_header('Connection', 'Upgrade')
                handler.send_header('Sec-WebSocket-Accept', tunnel.accept_key(handler.headers['Sec-WebSocket-Key']))
                handler.end_headers()
                self.kept.add(handler.connection)
                self.hub.add(found[0], handler.connection)

            def log_message(handler, *args):
                pass
        super().__init__(('127.0.0.1', 0), Accept)

    def shutdown_request(self, request):
        if request not in self.kept:
            super().shutdown_request(request)


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def until(check, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


class TunnelTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.hub = tunnel.Hub()
        self.panel = serve(ThreadingHTTPServer(('127.0.0.1', 0), Panel))
        self.gateway = serve(Gateway(self.hub, lambda tid, secret: (tid, secret) == (TID, SECRET)))
        self.addCleanup(self.panel.shutdown)
        self.addCleanup(self.gateway.shutdown)
        self.at = '127.0.0.1:%d' % self.panel.server_address[1]
        self.hub.route(TID, self.at)
        self.enterContext(patch.object(deck_transport, 'TUNNELS', self.hub))
        self.client = tunnel_client.Client(self.home / 'tunnel.json', lambda: self.panel.server_address)

    def join(self, secret=SECRET):
        url = 'http://127.0.0.1:%d' % self.gateway.server_address[1]
        self.client.save(url, '', {'id': TID, 'secret': secret, 'name': 'UK'})

    def test_the_server_reaches_the_computer_through_the_connections_it_dialled(self):
        self.join()
        self.assertTrue(until(lambda: self.hub.status(TID) >= tunnel_client.IDLE))
        for _ in range(12):  # More than are kept waiting: each one taken is dialled again.
            status, _, body = deck_transport.http_request(f'tunnel://{TID}', 'GET', '/api/version',
                                                          headers={'Origin': deck_transport.origin(f'tunnel://{TID}')}, timeout=5)
            seen = json.loads(body)
            self.assertEqual((status, seen['version']), (200, '9'))
            # The panel sees itself dialled at its own address, as a gateway on the network would dial it.
            self.assertEqual((seen['host'], seen['origin']), (self.at, 'http://' + self.at))
        self.assertEqual(deck_transport.dialled(f'tunnel://{TID}'), self.at)
        self.assertTrue(self.client.status()['links'][0]['connected'])
        self.assertEqual(oct((self.home / 'tunnel.json').stat().st_mode & 0o777), '0o600')

    def test_a_computer_the_server_forgot_stops_dialling_and_says_so(self):
        self.join(secret='c' * 64)
        self.assertTrue(until(lambda: self.client.status()['links'][0]['refused']))
        self.assertEqual(self.hub.status(TID), 0)

    def test_no_connection_is_unreachable_so_another_address_may_be_tried(self):
        with self.assertRaises(deck_transport.Unreachable):
            deck_transport.http_request(f'tunnel://{TID}', 'GET', '/api/version', timeout=0.3)
        with self.assertRaises(deck_transport.Unreachable):
            deck_transport.dialled(f'tunnel://{"f" * 16}')

    def test_a_closed_connection_leaves_the_hub_and_a_forgotten_computer_loses_its_own(self):
        self.join()
        self.assertTrue(until(lambda: self.hub.status(TID) >= tunnel_client.IDLE))
        self.client.forget(TID)
        self.assertTrue(until(lambda: self.hub.status(TID) == 0, timeout=8))
        self.hub.route(TID, None)
        with self.assertRaises(tunnel.Unavailable):
            self.hub.open(TID, 0.2)


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class TlsTests(unittest.TestCase):
    """The computer's side over real TLS: the server's name is checked even when dialled at an entry point."""
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.cert, key = folder / 'cert.pem', folder / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=deck.test',
                        '-addext', 'subjectAltName=DNS:deck.test', '-keyout', str(key), '-out', str(self.cert)],
                       input=b'', capture_output=True, check=True)
        self.server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.server.load_cert_chain(self.cert, key)
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(self.listener.close)
        self.panel = serve(ThreadingHTTPServer(('127.0.0.1', 0), Panel))
        self.addCleanup(self.panel.shutdown)

    def gateway(self, seen):
        raw, _ = self.listener.accept()
        with self.server.wrap_socket(raw, server_side=True) as sock:
            head = b''
            while not head.endswith(b'\r\n\r\n'):
                head += sock.recv(1)
            seen['head'] = head.decode()
            sock.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n')
            sock.sendall(tunnel.OPEN)
            seen['ready'] = sock.recv(1)
            sock.sendall(b'GET /api/version HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            answer = b''
            while chunk := sock.recv(65536):
                answer += chunk
            seen['answer'] = answer

    def test_a_link_through_an_entry_point_checks_the_server_name_and_carries_the_request(self):
        seen = {}
        thread = threading.Thread(target=self.gateway, args=(seen,), daemon=True)
        thread.start()
        context = ssl.create_default_context(cafile=str(self.cert))
        link = {'url': 'https://deck.test', 'via': '127.0.0.1:%d' % self.listener.getsockname()[1], 'id': TID, 'secret': SECRET}
        client = tunnel_client.Client(Path(tempfile.mkdtemp()) / 'tunnel.json', lambda: self.panel.server_address, context)
        sock = tunnel_client.dial(link, context)
        self.assertTrue(client.wait(tunnel_client.Pool(link), sock))
        client.serve(sock)
        thread.join(5)
        self.assertIn('Host: deck.test\r\n', seen['head'])
        self.assertIn(f'Authorization: Bearer {TID}.{SECRET}', seen['head'])
        self.assertEqual(seen['ready'], tunnel.READY)
        self.assertIn(b'"version": "9"', seen['answer'])

    def test_a_certificate_for_another_name_is_refused(self):
        threading.Thread(target=lambda: self.listener.accept()[0].close(), daemon=True).start()
        context = ssl.create_default_context(cafile=str(self.cert))
        link = {'url': 'https://other.test', 'via': '127.0.0.1:%d' % self.listener.getsockname()[1], 'id': TID, 'secret': SECRET}
        with self.assertRaises((ssl.SSLError, OSError)):
            tunnel_client.dial(link, context)


class ProtocolTests(unittest.TestCase):
    def test_codes_round_trip_and_reject_anything_else(self):
        code = tunnel_client.make_code('https://cli.example.com', 'd' * 64, 'UK')
        self.assertEqual(tunnel_client.parse_code(code), ('https://cli.example.com', 'd' * 64, 'UK'))
        for bad in ('', 'deckaway1.e30', code[:-4], 'x' + code):
            with self.assertRaises(ValueError):
                tunnel_client.parse_code(bad)

    def test_a_server_by_name_needs_https_and_plain_http_stays_private(self):
        self.assertEqual(tunnel_client.server_url('https://cli.example.com/'), 'https://cli.example.com')
        self.assertEqual(tunnel_client.server_url('http://100.64.1.2:8790'), 'http://100.64.1.2:8790')
        for bad in ('http://cli.example.com', 'http://8.8.8.8', 'ftp://x', 'https://u:p@x.com', 'https://x.com/path'):
            with self.assertRaises(ValueError):
                tunnel_client.server_url(bad)
        self.assertEqual(tunnel_client.entry_point(' ru.example.com:443 '), 'ru.example.com:443')
        with self.assertRaises(ValueError):
            tunnel_client.entry_point('ru.example.com')

    def test_an_invite_works_once_and_not_after_half_an_hour(self):
        now = [0.0]
        invites = tunnel.Invites(clock=lambda: now[0])
        code = invites.create()
        self.assertTrue(invites.redeem(code))
        self.assertFalse(invites.redeem(code))
        late = invites.create()
        now[0] += tunnel.INVITE_TTL + 1
        self.assertFalse(invites.redeem(late))
        self.assertFalse(invites.redeem('nope'))

    def test_credentials_are_bearer_id_and_secret(self):
        self.assertEqual(tunnel.credential(f'Bearer {TID}.{SECRET}'), (TID, SECRET))
        self.assertIsNone(tunnel.credential(f'Bearer {TID}{SECRET}'))
        self.assertTrue(tunnel.same_secret(SECRET, tunnel.secret_hash(SECRET)))
        self.assertFalse(tunnel.same_secret('c' * 64, tunnel.secret_hash(SECRET)))


class AdoptTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.hub = tunnel.Hub()
        self.enterContext(patch.object(deck_transport, 'TUNNELS', self.hub))
        self.decks = RemoteDecks(self.home / 'decks', 'http://100.109.113.79:8790', lambda: 'u' * 24, lambda: None)
        self.offer = {'name': 'Mac', 'instance': 'm' * 24, 'at': '127.0.0.1:8790', 'pair': {'id': '1' * 16, 'key': '2' * 64}}

    def test_a_new_computer_becomes_a_connection_reached_only_through_its_link(self):
        joined = self.decks.adopt_tunnel(self.offer)
        deck = self.decks.status()['decks'][0]
        self.assertEqual((deck['name'], deck['url'], deck['link']), ('Mac', f"tunnel://{joined['id']}", 0))
        self.assertTrue(self.decks.tunnel_allowed(joined['id'], joined['secret']))
        self.assertFalse(self.decks.tunnel_allowed(joined['id'], 'c' * 64))
        self.assertEqual(self.hub.at(joined['id']), '127.0.0.1:8790')
        saved = json.loads((self.home / 'decks' / 'decks.json').read_text())
        self.assertNotIn(joined['secret'], json.dumps(saved))  # Only its hash is kept here.
        with self.assertRaisesRegex(ValueError, 'link'):
            self.decks.direct(deck['id'])
        # Joining again replaces the link; the old credential stops working at once.
        again = self.decks.adopt_tunnel(self.offer)
        self.assertEqual(len(self.decks.status()['decks']), 1)
        self.assertFalse(self.decks.tunnel_allowed(joined['id'], joined['secret']))
        self.assertIsNone(self.hub.at(joined['id']))
        self.decks.remove(deck['id'])
        self.assertIsNone(self.hub.at(again['id']))

    def test_a_computer_already_connected_by_tailscale_gets_the_link_as_its_last_address(self):
        profile = {'id': 'd' * 24, 'name': 'Mac', 'url': 'http://100.68.39.62:8790', 'username': 'denis',
                   'password': 'pw', 'instance': 'm' * 24}
        self.decks.profiles[profile['id']] = profile
        joined = self.decks.adopt_tunnel(self.offer)
        deck = self.decks.status()['decks'][0]
        self.assertEqual(deck['urls'], ['http://100.68.39.62:8790', f"tunnel://{joined['id']}"])
        self.assertEqual(self.decks.profiles[profile['id']]['pair'], self.offer['pair'])

    def test_invalid_offers_and_itself_are_refused(self):
        for change in ({'name': ''}, {'instance': 'x'}, {'at': 'host'}, {'pair': {'id': '1', 'key': '2'}}, {'instance': 'u' * 24}):
            with self.assertRaises(ValueError):
                self.decks.adopt_tunnel({**self.offer, **change})
        with self.assertRaisesRegex(ValueError, 'code'):
            self.decks.save({'name': 'X', 'url': f'tunnel://{TID}', 'username': '', 'password': ''})


if __name__ == '__main__':
    unittest.main()
