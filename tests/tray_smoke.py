"""The real icon and its window on a disposable CI runner, against a stand-in panel."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integrations import tray, tray_windows

if os.environ.get('CI') != 'true':
    raise SystemExit('This smoke test only runs on disposable CI runners')
if sys.platform == 'linux':
    from tray_host import Host

MENU = {'title': 'DeckAway smoke', 'groups': [['Agents started: 2, working now: 1', 'Waiting for your answer: 1'],
                                               ['Claude: 58% left']], 'waiting': 1}
PAGE = b"""<!doctype html><title>DeckAway</title><body style="font:32px system-ui">DeckAway window<script>
fetch("/report?secure="+isSecureContext+"&microphone="+(typeof navigator.mediaDevices?.getUserMedia)+"&token="+location.hash.slice(1));
</script>"""
TOKEN = 'a' * 64
asked, reported, report = threading.Event(), threading.Event(), {}
config = Path.home() / '.config/cc-panel'
config.mkdir(parents=True, exist_ok=True)
icon = tray.Tray(config, ROOT / 'panel')


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        address = urlsplit(self.path)
        kind, status, body = 'application/json', 200, b'{}'
        if address.path in tray.PATHS:
            if icon.allowed(self.headers.get(tray.HEADER), address.path):
                asked.set()
                body = json.dumps(MENU if address.path == '/api/tray' else {'token': TOKEN}).encode()
            else:
                status = 401
        elif address.path == '/direct':
            kind, body = 'text/html', PAGE
        elif address.path == '/report':
            report.update({name: values[0] for name, values in parse_qs(address.query).items()})
            reported.set()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def open_window():
    if sys.platform == 'darwin':
        subprocess.run(['open', str(Path.home() / 'Applications/DeckAway.app')], check=True, stdin=subprocess.DEVNULL)
    else:
        tray_windows.launch(ROOT / 'panel', mode='open')


def main():
    host = Host() if sys.platform == 'linux' else None
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    icon.prepare(server.server_address[1], lambda text: text)
    icon.launch()
    assert asked.wait(60), 'The icon never asked the panel for its menu'
    assert not reported.is_set(), 'The icon opened a window by itself'
    host.click('Открыть DeckAway') if host else open_window()
    opened = reported.wait(60)
    if host and not opened:
        subprocess.run(['import', '-window', 'root', 'tray-smoke.png'], stdin=subprocess.DEVNULL)
    assert opened, 'The window did not open the panel'
    print(report)
    assert report == {'secure': 'true', 'microphone': 'function', 'token': TOKEN}, report
    if host:
        host.check([MENU['title'], *MENU['groups'][0], *MENU['groups'][1]])
        host.click('Убрать значок')
        host.gone()
        assert icon.off.exists()
    if sys.platform == 'darwin':
        threading.Event().wait(2)  # The window has just been told to draw.
        subprocess.run(['screencapture', '-x', 'tray-smoke.png'], stdin=subprocess.DEVNULL)


main()
