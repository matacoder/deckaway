from http.cookies import SimpleCookie
from io import BytesIO
import json
from urllib.parse import parse_qs, urlencode
from unittest.mock import Mock, patch

from integrations.decks import RemoteDecks
from support import PanelCase, ROOT


class NativeCookieTests(PanelCase):
    def handler(self, path, payload=b'', cookie=''):
        handler = object.__new__(self.panel.Handler)
        handler.path = path
        handler.client_address = ('127.0.0.1', 10000)
        handler.headers = {'Content-Length': str(len(payload)), 'Cookie': cookie}
        handler.rfile = BytesIO(payload)
        handler.wfile = BytesIO()
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        return handler

    def post(self, path, payload=b'', cookie=''):
        handler = self.handler(path, payload, cookie)
        handler.post_request()
        return handler.send_response.call_args.args[0], dict(args.args for args in handler.send_header.call_args_list)

    def login(self, browser=False):
        data = {'username': self.panel.PANEL_USER, 'password': self.panel.PANEL_PASSWORD}
        if browser:
            data['browser'] = '1'
        code, headers = self.post('/login', urlencode(data).encode())
        self.assertEqual(code, 303)
        return headers['Set-Cookie'].split(';', 1)[0]

    def test_native_and_wsl_browser_cookies_coexist_and_logout_revokes_only_native(self):
        source = (ROOT / 'panel/login.html').read_text()
        self.assertIn('type="hidden" name="browser" value="1"', source)
        with patch.object(self.panel, 'COOKIE_KEY', b'legacy-cookie-secret'), \
                patch.object(self.panel, 'NATIVE_WINDOWS', False):
            legacy = self.login(browser=True)
        with patch.object(self.panel, 'NATIVE_WINDOWS', True), patch.object(self.panel, 'BIND_PORT', 8791):
            native = self.login(browser=True)
            self.assertTrue(native.startswith('cc_auth_8791='))
            jar = legacy + '; ' + native
            token = native.split('=', 1)[1]
            self.assertEqual(self.handler('/api/sessions', cookie=jar).authenticated_token(), token)
            code, headers = self.post('/logout', cookie=jar)
            self.assertEqual(code, 303)
            self.assertEqual(set(SimpleCookie(headers['Set-Cookie'])), {'cc_auth_8791'})
            self.assertIn('Max-Age=0', headers['Set-Cookie'])
            self.assertFalse(self.panel.token_valid(token))
        with patch.object(self.panel, 'COOKIE_KEY', b'legacy-cookie-secret'), \
                patch.object(self.panel, 'NATIVE_WINDOWS', False):
            self.assertEqual(self.handler('/api/sessions', cookie=jar).authenticated_token(), legacy.split('=', 1)[1])

    def test_existing_gateway_password_and_pair_signins_keep_the_service_cookie(self):
        with patch.object(self.panel, 'NATIVE_WINDOWS', True), patch.object(self.panel, 'BIND_PORT', 8791):
            def exchange(url, method, path, body, headers, **options):
                self.assertEqual((method, path), ('POST', '/login'))
                self.assertEqual(set(parse_qs(body.decode())), {'username', 'password'})
                return (*self.post(path, body), b'')

            old = object.__new__(RemoteDecks)
            with patch('integrations.deck_transport.http_request', side_effect=exchange):
                cookie = old.login({'url': 'http://100.64.0.7:8791', 'username': self.panel.PANEL_USER,
                                    'password': self.panel.PANEL_PASSWORD})
            self.assertTrue(cookie.startswith('cc_auth='))
            self.assertTrue(self.handler('/api/sessions', cookie='cc_auth_8791=invalid; ' + cookie).authorized())
            token = cookie.split('=', 1)[1]
            browser = self.login(browser=True)
            self.assertEqual(self.handler('/api/sessions', cookie=cookie + '; ' + browser).authenticated_token(),
                             browser.split('=', 1)[1])
            self.post('/logout', cookie=cookie + '; ' + browser)
            self.assertTrue(self.panel.token_valid(token))

            with patch.object(self.panel.pairs, 'accept', return_value=True):
                code, headers = self.post('/api/pair_login', b'{"id":"i","nonce":"n","proof":"p"}')
            self.assertEqual(code, 200)
            self.assertEqual(set(SimpleCookie(headers['Set-Cookie'])), {'cc_auth'})

    def test_direct_browser_sign_in_uses_native_namespace_and_stays_one_time(self):
        for native, expected in ((True, 'cc_auth_8791'), (False, 'cc_auth')):
            with self.subTest(native=native), patch.object(self.panel, 'NATIVE_WINDOWS', native), \
                    patch.object(self.panel, 'BIND_PORT', 8791):
                body = json.dumps({'token': self.panel.direct_links.create()}).encode()
                code, headers = self.post('/api/direct_login', body)
                self.assertEqual(code, 200)
                self.assertEqual(set(SimpleCookie(headers['Set-Cookie'])), {expected})
                self.assertEqual(self.post('/api/direct_login', body)[0], 401)
