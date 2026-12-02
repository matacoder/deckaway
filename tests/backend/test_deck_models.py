import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[2] / 'skills' / 'deck-models' / 'scripts' / 'models.py'
spec = importlib.util.spec_from_file_location('deck_models', SCRIPT)
models = importlib.util.module_from_spec(spec)
spec.loader.exec_module(models)


class Server(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def reply(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get('Authorization') != 'Bearer k1':
            return self.reply({}, 401)
        self.reply({'data': [{'id': 'qwen'}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        Server.seen.append(body)
        self.reply({'choices': [{'message': {'content': 'answer: ' + body['messages'][0]['content']}}]})


class DeckModelsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.catalog = Path(self.dir.name) / '.deckaway' / 'models.json'
        patcher = mock.patch.object(models, 'CATALOG', self.catalog)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1'

    def run_main(self, argv, stdin=''):
        out = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO(stdin)), redirect_stdout(out):
            code = models.main(argv)
        return code, out.getvalue()

    def test_an_entry_is_saved_private_replaced_by_name_and_removed(self):
        entry = {'name': 'RED', 'computer': 'RED', 'url': self.url, 'model': 'qwen', 'key_env': 'TEST_KEY'}
        self.assertEqual(self.run_main(['add'], json.dumps(entry))[0], 0)
        self.assertEqual(self.run_main(['add'], json.dumps(dict(entry, name='red', notes='x')))[0], 0)
        saved = json.loads(self.catalog.read_text())['models']
        self.assertEqual([m['name'] for m in saved], ['red'])
        if os.name != 'nt':
            self.assertEqual(self.catalog.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.catalog.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.run_main(['remove', 'RED'])[0], 0)
        self.assertEqual(json.loads(self.catalog.read_text())['models'], [])

    def test_a_key_is_never_stored_and_fields_are_checked(self):
        for bad in ({'name': 'a', 'url': self.url, 'key': 'secret'}, {'name': 'a', 'url': 'ftp://x'},
                    {'name': 'a', 'url': self.url, 'key_env': 'lower'}, {'name': 'a/b', 'url': self.url}):
            with self.assertRaises(models.Failure):
                models.check(bad)
        self.assertFalse(self.catalog.exists())

    def test_status_and_a_question_use_the_key_from_the_environment(self):
        entry = {'name': 'red', 'url': self.url, 'model': 'qwen', 'key_env': 'TEST_KEY'}
        models.save([entry])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TEST_KEY', None)
            self.assertEqual(models.status(entry), 'TEST_KEY is not set in this environment')
        with mock.patch.dict(os.environ, {'TEST_KEY': 'wrong'}):
            self.assertIn('wrong or missing key', models.status(entry))
        with mock.patch.dict(os.environ, {'TEST_KEY': 'k1'}):
            self.assertEqual(models.status(entry), 'up')
            self.assertIn('serves qwen instead', models.status(dict(entry, model='other')))
            code, out = self.run_main(['ask', 'RED'], 'hello')
        self.assertEqual((code, out), (0, 'answer: hello\n'))
        self.assertEqual(Server.seen[-1]['model'], 'qwen')

    def test_list_reports_a_model_that_does_not_answer(self):
        models.save([{'name': 'gone', 'computer': 'Mac', 'url': 'http://127.0.0.1:9/v1'}])
        with mock.patch.object(models, 'managed', return_value=None):
            code, out = self.run_main(['list'])
        self.assertEqual(code, 0)
        self.assertIn('gone · Mac · ? · http://127.0.0.1:9/v1 · not answering', out)


if __name__ == '__main__':
    unittest.main()
