from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from integrations import local_search

_ID = 'a' * 64
_RESULT = {'title': 'Python docs', 'url': 'https://docs.python.org/3/', 'content': 'Reference material.'}



class ReadySearchTests(unittest.TestCase):
    def test_saved_search_endpoint_is_verified_once_before_agent_activation(self):
        with tempfile.TemporaryDirectory() as directory:
            url = 'http://127.0.0.1:8888'
            probe = Mock(return_value=True)
            initial = local_search.LocalSearch(directory, probe=probe)
            initial._save(kind='external', url=url)
            restored = local_search.LocalSearch(directory, probe=probe)
            self.assertEqual(restored.status()['state'], 'unchecked')
            self.assertEqual(restored.selected_url(), url)
            self.assertEqual(restored.status()['state'], 'ready')
            self.assertEqual(restored.selected_url(), url)
            probe.assert_called_once_with(url)

    def test_offline_or_stopping_service_is_never_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            url = 'http://127.0.0.1:8888'
            probe = Mock(return_value=False)
            initial = local_search.LocalSearch(directory, probe=probe)
            initial._save(kind='managed', url=url)
            restored = local_search.LocalSearch(directory, probe=probe)
            self.assertEqual(restored.selected_url(), '')
            self.assertEqual(restored.status()['state'], 'offline')
            self.assertEqual(restored.selected_url(), '')
            probe.assert_called_once_with(url)
            restored._status('ready')
            restored.job = {'action': 'stop', 'state': 'running'}
            self.assertEqual(restored.selected_url(), '')

class SearchToolTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.response = {'results': [_RESULT]}
        self.code = 200
        test = self

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                test.requests.append(self.path)
                raw = json.dumps(test.response).encode('utf-8')
                self.send_response(test.code)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Server)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_search_returns_titles_snippets_and_links_and_never_follows_them(self):
        self.response = {'results': [
            {'title': 'Private', 'url': 'http://100.65.0.2/private'},
            {'title': 'Credentials', 'url': 'https://user:secret@example.com/path'},
            dict(_RESULT, content='first line\n' + 'x' * 500),
            {'title': 'Other', 'url': 'https://example.org/'},
        ]}
        results = local_search.web_search(self.url, 'язык Python & docs', 1)
        self.assertEqual(results, [
            {'title': 'Python docs', 'url': _RESULT['url'], 'snippet': 'first line ' + 'x' * 289},
        ])
        request = urlsplit(self.requests[0])
        self.assertEqual(request.path, '/search')
        self.assertEqual(parse_qs(request.query), {'q': ['язык Python & docs'], 'format': ['json']})
        self.assertEqual(len(self.requests), 1)

    def test_scanner_requires_real_results_and_a_local_json_endpoint(self):
        self.response = {'results': []}
        self.assertFalse(local_search._probe(self.url))
        self.assertEqual(len(self.requests), 2)
        self.response = {'online': True}
        self.assertFalse(local_search._probe(self.url))
        self.code = 302
        with self.assertRaisesRegex(local_search.SearchError, 'allow JSON search'):
            local_search.web_search(self.url, 'query')
        for url in ('http://127.0.0.1:99999', 'http://localhost:8888', 'https://example.invalid:8888',
                    'http://127.0.0.1:8888@outside.com', self.url + '/path'):
            with self.subTest(url=url), self.assertRaises(local_search.SearchError):
                local_search.web_search(url, 'query')

    def test_mcp_stdio_initializes_and_marks_only_search_text_as_untrusted(self):
        requests = [
            {'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
            {'method': 'notifications/initialized'},
            {'id': 2, 'method': 'tools/list'},
            {'id': 3, 'method': 'tools/call', 'params': {'name': 'web_search', 'arguments': {'query': 'пример'}}},
        ]
        source = io.BytesIO(b'\n'.join(json.dumps(dict(message, jsonrpc='2.0')).encode() for message in requests))
        target = io.BytesIO()
        local_search.mcp_stdio(self.url, source, target)
        answers = [json.loads(line) for line in target.getvalue().splitlines()]
        self.assertEqual([answer['id'] for answer in answers], [1, 2, 3])
        self.assertEqual(answers[0]['result']['protocolVersion'], '2025-06-18')
        self.assertEqual([tool['name'] for tool in answers[1]['result']['tools']], ['web_search'])
        result = answers[2]['result']
        self.assertFalse(result['isError'])
        text = result['content'][0]['text']
        self.assertTrue(text.startswith(local_search.UNTRUSTED))
        self.assertIn(_RESULT['url'], text)
        self.assertNotIn('пример', text)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Pi extension fixture')
    def test_pi_extension_uses_utf8_stdin_and_the_shared_search(self):
        with tempfile.TemporaryDirectory() as directory:
            extension = Path(directory) / 'web-search.mjs'
            extension.write_text(local_search.pi_extension(self.url), encoding='utf-8')
            script = (
                f'import init from {json.dumps(extension.as_uri())};\n'
                'let tool;\n'
                'init({registerTool(registered){tool=registered}});\n'
                'if(tool.name!=="web_search")throw new Error("tool missing");\n'
                'process.stdout.write(JSON.stringify(await tool.execute("tool", {query:"поиск"}, undefined)));\n'
            )
            done = subprocess.run(
                ['node', '--input-type=module'], input=script,
                text=True, encoding='utf-8', capture_output=True, timeout=10, check=True,
            )
        answer = json.loads(done.stdout)
        self.assertFalse(answer['isError'])
        self.assertTrue(answer['content'][0]['text'].startswith(local_search.UNTRUSTED))
        self.assertIn(_RESULT['url'], answer['content'][0]['text'])
        self.assertEqual(parse_qs(urlsplit(self.requests[0]).query)['q'], ['поиск'])


class DockerFixture:
    def __init__(self):
        self.container = None
        self.calls = []

    def run(self, args, *, input, capture_output, timeout, env):
        self.calls.append((args, input, env))
        command = args[3:]
        if command[0] == 'info':
            return subprocess.CompletedProcess(args, 0, b'linux\n', b'')
        action = command[1]
        if action == 'inspect':
            if not self.container:
                return subprocess.CompletedProcess(args, 1, b'', b'Error: No such object')
            return subprocess.CompletedProcess(args, 0, json.dumps(self.container).encode(), b'')
        if action == 'create':
            owner = command[command.index('--label') + 1].split('=', 1)[1]
            self.container = {
                'id': _ID, 'owner': owner, 'image': command[-1], 'running': False,
                'bindings': {'8080/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '8888'}]}, 'ports': {},
            }
        elif action == 'start':
            self.container['running'] = True
            self.container['ports'] = {'8080/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '49155'}]}
        elif action == 'stop':
            self.container['running'] = False
        return subprocess.CompletedProcess(args, 0, b'', b'')


class SearchServiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / 'search'
        self.docker = DockerFixture()
        self.probe = Mock(side_effect=lambda url: url == 'http://127.0.0.1:49155')
        self.service = local_search.LocalSearch(
            self.directory, run=self.docker.run, probe=self.probe, native_windows=True,
        )
        binary = patch.object(local_search, '_docker_binary', return_value='C:\\Docker\\docker.exe')
        binary.start()
        self.addCleanup(binary.stop)
        context = patch.dict(os.environ, {'DOCKER_HOST': 'ssh://other', 'DOCKER_CONTEXT': 'remote', 'DOCKER_TLS_VERIFY': '1'})
        context.start()
        self.addCleanup(context.stop)

    def finish(self, state='done'):
        self.service.thread.join(5)
        self.assertFalse(self.service.thread.is_alive())
        status = self.service.status()
        self.assertEqual(status['job']['state'], state, status)
        return status

    def test_install_pins_image_and_uses_private_stdin_on_the_explicit_local_pipe(self):
        with patch.object(local_search, '_preferred_binding', return_value='127.0.0.1::8080'):
            self.service.install()
            status = self.finish()
        self.assertTrue(status['owned'])
        self.assertEqual(status['state'], 'ready')
        self.assertEqual(status['url'], 'http://127.0.0.1:49155')
        for args, _, env in self.docker.calls:
            self.assertEqual(args[1:3], ['--host', local_search.DOCKER_PIPE])
            self.assertFalse({'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY'}.intersection(env))
        create = next(args for args, _, _ in self.docker.calls if args[3:5] == ['container', 'create'])
        self.assertEqual(create[-1], local_search.IMAGE)
        self.assertRegex(create[-1], r'@sha256:[0-9a-f]{64}$')
        self.assertEqual(create[create.index('--publish') + 1], '127.0.0.1::8080')
        copy = next((args, payload) for args, payload, _ in self.docker.calls if args[3:5] == ['container', 'cp'])
        with tarfile.open(fileobj=io.BytesIO(copy[1])) as archive:
            self.assertEqual(archive.getnames(), ['settings.yml'])
            self.assertEqual(archive.getmember('settings.yml').mode, 0o600)
            config = archive.extractfile('settings.yml').read().decode()
        secret = re.search(r'secret_key: "([0-9a-f]+)"', config)[1]
        self.assertIn('formats: [html, json]', config)
        self.assertIn('limiter: false', config)
        self.assertIn('engines:\n  - name: bing\n    disabled: false', config)
        self.assertNotIn(secret, ' '.join(copy[0]))
        self.assertNotIn(secret, self.service.path.read_text())
        self.assertNotIn(secret, json.dumps(status))
        self.service.stop()
        stopped = self.finish()
        self.assertEqual(stopped['state'], 'stopped')
        self.assertEqual(stopped['url'], '')
        stop = next(args for args, _, _ in self.docker.calls if args[3:5] == ['container', 'stop'])
        self.assertEqual(stop[-1], _ID)

    def test_external_compatible_search_is_preserved_and_reused_even_without_docker(self):
        self.probe.side_effect = lambda url: url == local_search.DEFAULT_URL
        with patch.object(local_search, '_docker_binary', return_value=None):
            self.service.install()
            reused = self.finish()
        self.assertEqual(reused['url'], local_search.DEFAULT_URL)
        self.assertFalse(reused['owned'])
        self.assertFalse(reused['docker']['available'])
        self.service.stop()
        stopped = self.finish('error')
        self.assertEqual(stopped['url'], local_search.DEFAULT_URL)
        self.assertEqual(self.docker.calls, [])

    def test_name_collision_cannot_create_start_stop_or_remove_a_foreign_container(self):
        self.docker.container = {'id': _ID, 'owner': 'foreign', 'image': local_search.IMAGE, 'running': True}
        self.service.install()
        collision = self.finish('error')
        self.assertIn('already uses', collision['job']['error'])
        self.assertEqual([args[3:5] for args, _, _ in self.docker.calls], [
            ['info', '--format'], ['container', 'inspect'],
        ])

    def test_retries_configured_owned_container_without_replacing_its_settings(self):
        self.service.install()
        self.finish()
        self.service.stop()
        self.finish()
        self.service = local_search.LocalSearch(
            self.directory, run=self.docker.run, probe=self.probe, native_windows=True,
        )
        self.service.install()
        self.finish()
        commands = [args[3:5] for args, _, _ in self.docker.calls]
        self.assertEqual(commands.count(['container', 'create']), 1)
        self.assertEqual(commands.count(['container', 'cp']), 1)
        self.assertEqual(commands.count(['container', 'start']), 2)

    def test_docker_desktop_offer_never_assumes_wsl(self):
        with patch.object(local_search, '_hyper_v_supported', return_value=True):
            command = local_search.docker_desktop_command()
        self.assertIn('--backend=hyper-v', command)
        self.assertIn('--interactive', command)
        self.assertNotIn('wsl', command)
        with patch.object(local_search, '_hyper_v_supported', return_value=False):
            with self.assertRaisesRegex(local_search.SearchError, 'Hyper-V is unavailable'):
                local_search.docker_desktop_command()
