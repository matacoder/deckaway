import json
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from support import PNG, ROOT
from test_http import HTTPTests as _HTTP
import sys

sys.path.insert(0, str(ROOT))
from integrations import pages

ID = 'a' * 24


class PageTests(_HTTP):
    """HTML files shown as pages: a signed, sandboxed address that opens the page's own files and no secrets."""

    def setUp(self):
        super().setUp()
        self.site = self.home / 'dev/site/Отчёт 1'
        self.site.mkdir(parents=True)
        self.page = self.site / 'index.html'
        self.page.write_text('<meta charset="utf-8"><img src="img/a.png"><img src="/outside/b.png">'
                             '<script type="module" src="/app.js"></script><img src="//cdn.example/c.png">'
                             '<a href="file:///tmp/x.html">x</a><style>i{background:url(/d.png)}</style>')
        (self.site / 'img').mkdir()
        (self.site / 'img/a.png').write_bytes(PNG)
        (self.site / 'app.js').write_text('1')
        (self.site / 'data.json').write_text('{}')
        (self.site / '.env').write_text('TOKEN=1')
        (self.site / '.hidden.json').write_text('{}')
        self.other = self.home / 'other'
        self.other.mkdir()
        (self.other / 'b.png').write_bytes(PNG)
        (self.other / 'fake.png').write_text('TOKEN=1')
        (self.other / 'key.json').write_text('{}')

    def link(self, path=None, **query):
        status, _, body = self.request('GET', '/api/page_link?' + urlencode({'path': str(path or self.page), **query}),
                                       headers={'Cookie': self.login()})
        return status, json.loads(body)

    def at(self, url, path):
        return self.request('GET', url.split(str(pages.url_path(str(self.page))))[0] + pages.url_path(str(path)))

    def test_a_page_opens_by_its_signed_address_without_a_cookie_in_a_sandbox(self):
        status, data = self.link()
        self.assertEqual((status, data['path']), (200, str(self.page)))
        status, headers, body = self.request('GET', data['url'])
        self.assertEqual((status, headers['Content-Type']), (200, 'text/html; charset=utf-8'))
        self.assertTrue(headers['Content-Security-Policy'].startswith('sandbox allow-scripts'))
        self.assertNotIn('allow-same-origin', headers['Content-Security-Policy'])
        prefix = data['url'].split(pages.url_path(str(self.page)))[0]
        for expected in ('src="img/a.png"', f'src="{prefix}/outside/b.png"', f'src="{prefix}/app.js"',
                         'src="//cdn.example/c.png"', f'href="{prefix}/tmp/x.html"', f'url({prefix}/d.png)'):
            self.assertIn(expected, body.decode())
        status, headers, body = self.at(data['url'], self.site / 'img/a.png')
        self.assertEqual((status, headers['Content-Type'], body), (200, 'image/png', PNG))
        # A module script needs CORS; what a page could read out of a data file stays unreadable to it.
        status, headers, _ = self.request('GET', prefix + '/app.js')
        self.assertEqual((status, headers['Access-Control-Allow-Origin']), (200, '*'))
        self.assertNotIn('Access-Control-Allow-Origin', self.at(data['url'], self.site / 'data.json')[1])

    def test_away_from_the_page_only_pictures_open_and_secrets_never(self):
        url = self.link()[1]['url']
        self.assertEqual(self.at(url, self.other / 'b.png')[0], 200)
        for path in (self.other / 'fake.png', self.other / 'key.json', self.site / '.env', self.site / '.hidden.json',
                     self.home / '.config/cc-panel/env', self.site / 'missing.png'):
            with self.subTest(path=path):
                self.assertEqual(self.at(url, path)[0], 404)

    def test_a_repository_is_one_site_and_a_home_folder_is_not(self):
        (self.home / 'dev/site/.git').mkdir()
        (self.home / 'dev/site/shared.json').write_text('{}')
        self.assertEqual(self.at(self.link()[1]['url'], self.home / 'dev/site/shared.json')[0], 200)
        self.page = self.home / 'page.html'
        self.page.write_text('x')
        url = self.link()[1]['url']
        self.assertEqual(self.request('GET', url)[0], 200)
        self.assertEqual(self.at(url, self.other / 'key.json')[0], 404)

    def test_the_signature_holds_the_computer_the_folder_and_the_time(self):
        url = self.link()[1]['url']
        site = pages.pack(str(self.other))
        _, _, _, token, packed, rest = url.split('/', 5)
        stale = self.panel.terminal_capability('page::' + packed, now=1)
        for path in (f'/h/here/{token}/{site}/{rest}', f'/h/{ID}/{token}/{packed}/{rest}', f'/h/here/{stale}/{packed}/{rest}'):
            self.assertEqual(self.request('GET', path)[0], 404)
        self.assertNotIn(token, self.panel.hide_capabilities('GET ' + url))
        self.assertNotEqual(self.request('GET', '/api/page_file?' + urlencode({'site': str(self.site), 'path': str(self.page)}))[0], 200)

    def test_only_html_is_a_page_and_a_relative_path_starts_at_the_agent(self):
        self.assertEqual(self.link(self.site / 'data.json')[0], 400)
        self.panel.session_folder = Mock()
        self.panel.tmux = Mock(return_value=str(self.site) + '\n')
        self.assertEqual(self.link('index.html', name='demo')[1]['path'], str(self.page))

    def test_a_page_of_another_computer_comes_through_its_gateway(self):
        service = self.enterContext(patch.object(self.panel, 'remote_decks'))
        place = json.dumps({'path': 'C:\\out\\r.html', 'site': 'C:\\out'}).encode()
        service.request.return_value = (200, {'Content-Type': 'application/json'}, place)
        status, data = self.link('r.html', deck=ID, name='demo')
        self.assertEqual(status, 200)
        self.assertTrue(data['url'].endswith('/C:/out/r.html'))
        service.request.return_value = (200, {'Content-Type': 'text/html'}, b'<img src="/a.png">')
        status, headers, body = self.request('GET', data['url'])
        self.assertIn(urlencode({'site': 'C:\\out', 'path': 'C:/out/r.html'}), service.request.call_args.args[2])
        self.assertIn(b'<img src="/h/' + ID.encode(), body)
        self.assertIn('sandbox', headers['Content-Security-Policy'])
        service.request.return_value = (200, {'Content-Type': 'application/x-evil'}, b'x')
        self.assertEqual(self.request('GET', data['url'])[0], 404)
        service.request.return_value = (404, {}, b'{"error":"x"}')
        self.assertEqual(self.link('r.html', deck=ID)[0], 400)


# Only this class's own tests: the base is here for its server and sign-in.
for _name in [name for name in dir(_HTTP) if name.startswith('test_')]:
    setattr(PageTests, _name, None)
del _HTTP
