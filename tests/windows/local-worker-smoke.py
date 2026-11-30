"""Exercise the PowerShell 5.1 worker with a fake harness and local model."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from integrations.lmstudio import LMStudio
from integrations.relay import LoopbackHTTPServer, Relay, private_write, read_json


def main():
    shell = Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    arrivals = []
    claims = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            arrivals.append((payload['model'], self.headers.get('Authorization'), self.path))
            body = b'{"content":[{"type":"text","text":"fixture model"}]}'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    @contextmanager
    def claim(profile):
        claims.append(profile['id'])
        try:
            yield
        finally:
            claims.remove(profile['id'])

    with tempfile.TemporaryDirectory(prefix='DeckAway No Python Worker ') as temporary:
        fixture = Path(temporary)
        upstream = LoopbackHTTPServer(('127.0.0.1', 0), Model)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        store = fixture / 'relay control'
        models = LMStudio(store)
        identity = models.register_managed('b' * 24, 'Windows fixture',
                                           f'http://127.0.0.1:{upstream.server_port}', 'fixture/model',
                                           'fixture-model-key', 131072)
        compact = models.register_managed('c' * 24, 'Compact fixture',
                                          f'http://127.0.0.1:{upstream.server_port}', 'fixture/compact',
                                          'fixture-model-key', 8192)
        relay = Relay(store, models, claim=claim, worker_profiles=lambda: [models.get(identity), models.get(compact)])
        try:
            relay.start()
            win_data = fixture / 'app data'
            locator = win_data / 'DeckAway' / 'worker' / 'model-relay.json'
            config = read_json(relay.config, {})
            private_write(locator, config)
            environment = dict(os.environ, LOCALAPPDATA=str(win_data))
            ps_script = ROOT / 'tests' / 'windows' / 'local-worker.tests.ps1'
            result = subprocess.run(
                [str(shell), '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                 '-File', str(ps_script), '-Fixture', str(fixture),
                 '-ClientSource', str(ROOT / 'skills' / 'deck-local' / 'scripts')],
                input=b'', capture_output=True, timeout=85, env=environment,
            )
            result.check_returncode()
            assert b'WINDOWS_NO_PYTHON_WORKER_PASS' in result.stdout
            project = fixture / 'project with spaces'
            assert (project / 'worker-proof.txt').read_text(encoding='utf-8') == 'fixture-worker-\u0416'
            reported = Path((project / 'worker-cwd.txt').read_text(encoding='utf-8'))
            assert reported.samefile(project)
            assert arrivals == [('fixture/model', 'Bearer fixture-model-key', '/v1/messages')]
            deadline = time.monotonic() + 6
            while relay.workers.leases and time.monotonic() < deadline:
                time.sleep(0.1)
            assert not claims and not relay.workers.leases
            assert not list((store / 'live-requests').glob('worker-*.json'))
        except subprocess.CalledProcessError as error:
            # These are synthetic fixtures. The real relay token must never leave the private locator.
            output = (error.stdout + error.stderr).decode('utf-8', 'replace')
            raise AssertionError(output.replace(config['token'], '[redacted]')) from None
        finally:
            relay.close()
            upstream.shutdown()
            upstream.server_close()
    print('Windows PowerShell 5.1 worker passed stdin, scoped relay, working directory and child cleanup')


if __name__ == '__main__':
    main()
