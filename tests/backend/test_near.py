import http.client
import json
import shutil
import ssl
import tempfile
from pathlib import Path
import socket
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch

from support import PanelCase

from integrations import near

KEY = b'k' * 32
ORIGIN = 'https://deck.example.com'
NOW = 1_800_000_000
LEAF = b'-----BEGIN CERTIFICATE-----\nleaf\n-----END CERTIFICATE-----\n'
ISSUER = b'-----BEGIN CERTIFICATE-----\nissuer\n-----END CERTIFICATE-----\n'
KEY_PEM = b'-----BEGIN EC PRIVATE KEY-----\nkey\n-----END EC PRIVATE KEY-----\n'
PEMS = LEAF + ISSUER + KEY_PEM


def status_json(**extra):
    return json.dumps({'BackendState': 'Running', 'MagicDNSSuffix': 'tail1.ts.net',
                       'Self': {'DNSName': 'mac.tail1.ts.net.'}, 'CertDomains': ['mac.tail1.ts.net'], **extra})


class LinkTests(unittest.TestCase):
    def path(self, name='work', origin=ORIGIN, epoch=0):
        return near.link_path(KEY, epoch, name, origin, now=NOW).split('?')[0]

    def test_a_signed_path_opens_one_session_for_one_framing_origin(self):
        found = near.check(KEY, 0, self.path() + '?arg=%3Dcc-work', now=NOW + 60)
        self.assertEqual(found[:2], ('work', ORIGIN))
        self.assertEqual(found[3], '/t/?arg=%3Dcc-work')
        self.assertTrue(found[2].startswith('/n/work/'))
        self.assertEqual(near.check(KEY, 0, self.path() + 'token', now=NOW)[3], '/t/token')

    def test_expired_revoked_forged_or_moved_paths_open_nothing(self):
        path = self.path()
        self.assertIsNone(near.check(KEY, 0, path, now=NOW + near.TTL + 1))
        self.assertIsNone(near.check(KEY, 1, path, now=NOW))  # Logging out moves the epoch.
        self.assertIsNone(near.check(b'x' * 32, 0, path, now=NOW))
        self.assertIsNone(near.check(KEY, 0, path.replace('/n/work/', '/n/other/'), now=NOW))
        other = self.path(origin='https://evil.example')
        forged = path.split('.')[0] + '.' + other.split('.')[1] + '.' + path.split('.')[-1]
        self.assertIsNone(near.check(KEY, 0, forged, now=NOW))
        self.assertIsNone(near.check(KEY, 0, '/n/work/zz.' + path.split('.', 1)[1], now=NOW))

    def test_only_plain_page_origins_and_session_names_are_signed(self):
        for origin in ('javascript:alert(1)', 'https://a.example/path', "https://a.example 'unsafe-inline'", None):
            with self.assertRaises(ValueError):
                near.link_path(KEY, 0, 'work', origin)
        with self.assertRaises(ValueError):
            near.link_path(KEY, 0, 'a;b', ORIGIN)

    def test_logs_hide_the_signature(self):
        self.assertEqual(near.IN_LOG.sub('/n/***/', 'GET ' + self.path() + ' 200'), 'GET /n/***/t/ 200')


class CertificateTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        temporary = tempfile.TemporaryDirectory()  # enterContext is 3.11+; CI also runs 3.10.
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / 'tls'

    def certificate(self, answers):
        calls, self.envs = [], []

        def run(command, **options):
            calls.append(command)
            answer = answers(command)
            if isinstance(answer, Exception):
                raise answer
            self.envs.append(options.get('env', {}).get('TAILSCALE_BE_CLI'))
            return Mock(stdout=answer)
        return near.Certificate(self.folder, run=run, binary=lambda: '/usr/bin/tailscale'), calls

    def test_fetches_the_certificate_for_its_own_tailscale_name_into_a_private_folder(self):
        certificate, calls = self.certificate(lambda command: status_json() if command[1] == 'status' else PEMS)
        self.assertEqual(certificate.refresh(), 'mac.tail1.ts.net')
        self.assertEqual(calls[1][1:], ['cert', '--cert-file', '-', '--key-file', '-', 'mac.tail1.ts.net'])
        self.assertEqual(self.envs, ['1', '1'])  # The Mac app's binary answers as the CLI.
        self.assertEqual((self.folder / 'near.crt').read_bytes(), LEAF + ISSUER)
        self.assertEqual((self.folder / 'near.key').read_bytes(), KEY_PEM)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.folder / 'near.key').stat().st_mode & 0o777, 0o600)
        stamp = certificate.stamp()
        certificate.refresh()
        self.assertEqual(certificate.stamp(), stamp)  # The same certificate is not rewritten.

    def test_an_empty_or_odd_answer_is_explained(self):
        certificate, _ = self.certificate(lambda command: '' if command[1] == 'status' else PEMS)
        with self.assertRaisesRegex(ValueError, 'Tailscale did not answer'):
            certificate.refresh()
        certificate, _ = self.certificate(lambda command: status_json() if command[1] == 'status' else LEAF)
        with self.assertRaisesRegex(ValueError, 'no certificate'):
            certificate.refresh()

    def test_says_what_to_switch_on(self):
        cases = [(status_json(BackendState='Stopped'), 'Connect this computer'),
                 (status_json(MagicDNSSuffix=''), 'MagicDNS'),
                 (status_json(CertDomains=None), 'HTTPS Certificates')]
        for answer, message in cases:
            certificate, _ = self.certificate(lambda command, answer=answer: answer)
            with self.assertRaisesRegex(ValueError, message):
                certificate.refresh()
        with self.assertRaisesRegex(ValueError, 'not installed'):
            near.Certificate(self.folder, binary=lambda: None).name()

    def test_a_user_without_rights_is_told_the_command(self):
        denied = subprocess.CalledProcessError(1, 'tailscale', stderr=b'Access denied: cert access denied')
        certificate, _ = self.certificate(lambda command: status_json() if command[1] == 'status' else denied)
        with self.assertRaisesRegex(ValueError, 'tailscale set --operator'):
            certificate.refresh()


class ListenerTests(unittest.TestCase):
    def listener(self, enabled=True, host='100.70.0.5', fail=None):
        certificate = Mock()
        certificate.refresh.side_effect = fail or (lambda step: 'mac.tail1.ts.net')
        certificate.stamp.return_value = (1, 1)
        self.clock = [NOW]
        serve = Mock(return_value=Mock())
        return near.Listener(lambda: enabled, serve, host, certificate, clock=lambda: self.clock[0]), serve, certificate

    def test_off_by_default_and_on_with_a_certificate(self):
        listener, serve, _ = self.listener(enabled=False)
        self.assertEqual(listener.sync(), {'near': False, 'address': None, 'error': None, 'port': near.PORT, 'pending': False,
                                           'step': None, 'panel': None, 'panel_error': None})
        serve.assert_not_called()
        listener, serve, _ = self.listener()
        self.assertEqual(listener.sync()['address'], f'https://mac.tail1.ts.net:{near.PORT}')
        self.assertEqual(serve.call_args[0][:2], ('100.70.0.5', near.PORT))

    def test_renews_daily_and_reopens_only_for_a_new_certificate(self):
        listener, serve, certificate = self.listener()
        listener.sync()
        listener.sync()
        self.assertEqual(certificate.refresh.call_count, 1)
        self.clock[0] += near.REFRESH
        listener.sync()
        self.assertEqual((certificate.refresh.call_count, serve.call_count), (2, 1))
        certificate.stamp.return_value = (2, 2)
        self.clock[0] += near.REFRESH
        listener.sync()
        self.assertEqual(serve.call_count, 2)

    def test_a_failed_renewal_keeps_the_open_door_and_a_broken_setup_is_retried_later(self):
        listener, serve, certificate = self.listener()
        listener.sync()
        certificate.refresh.side_effect = ValueError('Turn on HTTPS Certificates')
        self.clock[0] += near.REFRESH
        status = listener.sync()
        self.assertTrue(status['address'])
        self.assertIn('HTTPS', status['error'])
        broken, serve, certificate = self.listener(fail=ValueError('Turn on MagicDNS'))
        self.assertEqual(broken.sync()['error'], 'Turn on MagicDNS')
        broken.sync()
        self.assertEqual(certificate.refresh.call_count, 1)
        self.clock[0] += near.RETRY
        broken.sync()
        self.assertEqual(certificate.refresh.call_count, 2)
        serve.assert_not_called()

    def test_the_switch_answers_at_once_and_the_status_tells_each_step_meanwhile(self):
        release, seen = threading.Event(), []
        listener = None

        def slow(step):
            step('check')
            seen.append(listener.status())
            step('issue')
            seen.append(listener.status())  # The status answers while the certificate is on its way.
            release.wait(5)
            return 'mac.tail1.ts.net'
        listener, serve, certificate = self.listener()
        certificate.refresh.side_effect = slow
        answer = listener.sync_later()
        self.assertTrue(answer['pending'])
        self.assertIsNone(answer['address'])
        for _ in range(100):
            if len(seen) == 2:
                break
            threading.Event().wait(0.02)
        self.assertEqual([s['step'] for s in seen], ['check', 'issue'])
        self.assertTrue(all(s['pending'] for s in seen))
        release.set()
        for _ in range(100):
            if listener.status()['address']:
                break
            threading.Event().wait(0.02)
        self.assertEqual(listener.status()['step'], None)
        self.assertEqual(listener.status()['address'], f'https://mac.tail1.ts.net:{near.PORT}')

    def test_the_whole_panel_gets_its_own_https_door_with_the_same_certificate(self):
        listener, serve, certificate = self.listener()
        panel = Mock(return_value=Mock())
        listener.panel = panel
        status = listener.sync()
        self.assertEqual(status['panel'], f'https://mac.tail1.ts.net:{near.PANEL_PORT}')
        self.assertEqual(panel.call_args[0][:2], ('100.70.0.5', near.PANEL_PORT))
        self.assertEqual(serve.call_args[0][:2], ('100.70.0.5', near.PORT))  # Terminals keep their own door.
        busy, serve, certificate = self.listener()
        busy.panel = Mock(side_effect=OSError())
        status = busy.sync()
        self.assertTrue(status['address'])
        self.assertIsNone(status['panel'])
        self.assertIn(str(near.PANEL_PORT), status['panel_error'])

    def test_a_panel_off_tailscale_has_no_door(self):
        listener, serve, _ = self.listener(host='192.168.1.5')
        self.assertIn('Tailscale address', listener.sync()['error'])
        serve.assert_not_called()


class FetchTests(unittest.TestCase):
    def test_reads_plain_and_chunked_answers(self):
        for answer, expected in ((b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Type: text/html\r\n\r\nhello', b'hello'),
                                 (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nhel\r\n2\r\nlo\r\n0\r\n\r\n', b'hello')):
            ours, theirs = socket.socketpair()
            with ours, theirs:
                theirs.sendall(answer)
                theirs.shutdown(socket.SHUT_WR)
                status, headers, body = near.fetch(ours, '/t/')
                self.assertEqual((status, body), (200, expected))
                self.assertIn(b'GET /t/ HTTP/1.1', theirs.recv(4096))


class FakeTtyd:
    """Answers one request per connection; remembers what it was asked."""
    def __init__(self):
        self.requests = []

    def connect(self):
        ours, theirs = socket.socketpair()
        threading.Thread(target=self.answer, args=(theirs,), daemon=True).start()
        return ours

    def answer(self, connection):
        with connection:
            data = b''
            while b'\r\n\r\n' not in data:
                chunk = connection.recv(4096)
                if not chunk:
                    return
                data += chunk
            head = data.split(b'\r\n\r\n')[0].decode()
            self.requests.append(head)
            if 'Upgrade: websocket' in head or 'upgrade: websocket' in head.lower():
                connection.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n')
                return
            page = b'<html><head></head><body><script src="/t/app.js"></script>fetch("/t/token")</body></html>'
            connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n%s' % (len(page), page))


class NearHTTPTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(self.panel.Handler, 'log_message'))
        self.ttyd = FakeTtyd()
        self.enterContext(patch.object(self.panel, 'open_tty_backend', self.ttyd.connect))
        # The routing of the HTTPS door, on a plain socket: TLS itself is Python's.
        self.server = self.panel.ThreadingHTTPServer(('127.0.0.1', 0), self.panel.Handler)
        self.server.near, self.server.daemon_threads = True, True
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(5)))
        self.host = '127.0.0.1:%d' % self.server.server_address[1]

    def request(self, path, headers=None, method='GET'):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def link(self, name='work'):
        return near.link_path(self.panel.COOKIE_KEY, self.panel.terminal_epoch(), name, ORIGIN)

    def test_ping_and_nothing_else_of_the_panel(self):
        self.assertEqual(self.request(near.PING)[0], 204)
        for path in ('/', '/login', '/api/sessions', '/api/version', '/t/'):
            self.assertEqual(self.request(path)[0], 404, path)
        cookie = {'Cookie': 'cc_auth=' + self.panel.make_token()}
        self.assertEqual(self.request('/api/sessions', cookie)[0], 404)  # Not even signed in.
        self.assertEqual(self.request(near.PING, method='POST')[0], 405)
        self.assertEqual(self.ttyd.requests, [])

    def test_the_signed_page_is_served_for_its_session_and_framing_origin_only(self):
        link = self.link()
        status, headers, body = self.request(link)
        prefix = link.split('/t/')[0]
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Security-Policy'], f'frame-ancestors {ORIGIN}')
        self.assertEqual(headers['Referrer-Policy'], 'no-referrer')
        self.assertIn((prefix + '/t/token').encode(), body)
        self.assertIn((prefix + '/t/app.js').encode(), body)
        self.assertIn('Host: localhost', self.ttyd.requests[0])
        self.assertNotIn('/n/', self.ttyd.requests[0])
        self.assertEqual(self.request(prefix + '/t/?arg=%3Dcc-other')[0], 404)
        self.assertEqual(self.request(prefix + '/t/?arg=%3Dcc-work%3Bkill-server')[0], 404)
        self.assertEqual(self.request(self.link().replace('/n/work/', '/n/other/'))[0], 404)

    def test_websocket_needs_its_own_origin_and_session(self):
        prefix = self.link().split('/t/')[0]
        upgrade = {'Upgrade': 'websocket', 'Connection': 'Upgrade', 'Sec-WebSocket-Key': 'x', 'Sec-WebSocket-Version': '13'}
        self.assertEqual(self.request(prefix + '/t/ws?arg=%3Dcc-work', {**upgrade, 'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.request(prefix + '/t/ws', {**upgrade, 'Origin': 'https://' + self.host})[0], 404)
        self.assertEqual(self.request(prefix + '/t/ws?arg=%3Dcc-work', {**upgrade, 'Origin': 'https://' + self.host})[0], 101)
        sent = self.ttyd.requests[-1]
        self.assertIn('Origin: http://localhost', sent)
        self.assertNotIn(self.host, sent)

    def test_link_is_given_only_while_the_door_is_open_and_for_an_existing_session(self):
        self.enterContext(patch.object(self.panel, 'session_exists', return_value=True))
        with patch.object(self.panel.near_listener, 'status', return_value={'address': None}):
            self.assertEqual(self.panel.action_near_link({'name': 'work', 'origin': ORIGIN}), {'url': None})
        with patch.object(self.panel.near_listener, 'status', return_value={'address': 'https://mac.tail1.ts.net:8791'}):
            url = self.panel.action_near_link({'name': 'work', 'origin': ORIGIN})['url']
            self.assertTrue(url.startswith('https://mac.tail1.ts.net:8791/n/work/'))
            self.assertTrue(url.endswith('/t/?arg=%3Dcc-work'))
            self.assertEqual(self.panel.action_near_link({'name': '../x', 'origin': ORIGIN}), {'url': None})


if __name__ == '__main__':
    unittest.main()


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class SecurePanelTests(PanelCase):
    """The whole panel over real TLS: its pages and API, a Secure cookie, never treated as our proxy."""
    def setUp(self):
        folder = Path(tempfile.mkdtemp())  # Before the case mocks external commands.
        self.addCleanup(shutil.rmtree, folder)
        cert, key = folder / 'cert.pem', folder / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=mac.test',
                        '-addext', 'subjectAltName=DNS:mac.test', '-keyout', str(key), '-out', str(cert)],
                       input=b'', capture_output=True, check=True)
        super().setUp()
        self.enterContext(patch.object(self.panel.Handler, 'log_message'))
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(str(cert), str(key))
        self.server = self.panel.serve_near('127.0.0.1', 0, context, self.panel.SecureServer)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(5)))
        self.client = ssl.create_default_context(cafile=str(cert))

    def request(self, path, headers=None):
        connection = http.client.HTTPSConnection('mac.test', self.server.server_address[1], context=self.client, timeout=5)
        connection.sock = self.client.wrap_socket(socket.create_connection(self.server.server_address, 5),
                                                  server_hostname='mac.test')
        try:
            connection.request('GET', path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_serves_the_panel_and_its_api_not_the_terminal_door(self):
        self.assertEqual(self.request('/api/hello')[0], 200)
        self.assertEqual(self.request('/api/sessions')[0], 401)
        self.assertNotEqual(self.request(near.PING)[0], 204)  # The panel's own routes, not the terminal door's.
        handler = self.panel.Handler.__new__(self.panel.Handler)
        handler.server, handler.client_address, handler.headers = self.server, ('100.70.0.9', 1), {'X-Forwarded-For': '1.2.3.4'}
        self.assertTrue(handler.is_https())
        self.assertFalse(handler.via_proxy())
        self.assertIn('; Secure', handler.sign_in_cookie())
