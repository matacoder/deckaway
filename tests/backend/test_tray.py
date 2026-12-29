import http.client
import json
from pathlib import Path
import plistlib
import re
import struct
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from integrations import tray, tray_linux, tray_macos, tray_windows
from support import PNG, PanelCase

plain = str


def session(name, agent='claude', running=True, activity=0, **more):
    return {'name': name, 'agent': agent, 'running': running, 'activity': activity, **more}


class MenuTests(unittest.TestCase):
    def test_counts_agents_not_terminals_and_a_waiting_session_once(self):
        sessions = [session('a', activity=998), session('b', decisions=2), session('c', agent='shell', activity=999), session('d', running=False)]
        shown = tray.menu('2.7.0', sessions, {'b', 'a'}, {}, plain, now=1000)
        self.assertEqual(shown['title'], 'DeckAway 2.7.0 работает')
        self.assertEqual(shown['groups'], [['Агентов запущено: 2, сейчас работают: 1', 'Ждут вашего ответа: 2'], []])
        self.assertEqual(shown['waiting'], 2)

    def test_limits_say_what_is_left_and_when_it_resets(self):
        usage = {'claude': {'windows': [{'label': 'неделя', 'percent': 41.6, 'resets_at': 1000 + 2 * 86400 + 3 * 3600}]},
                 'codex': {'windows': [{'label': '5 ч', 'percent': 130, 'resets_at': None}, {'label': 'x', 'percent': None}]},
                 'kimi': {'error': 'нет входа'}, 'antigravity': None}
        self.assertEqual(tray.limit_lines(usage, plain, 1000), [
            'Claude · неделя: осталось 58%, сброс через 2 д 3 ч', 'Codex · 5 ч: осталось 0%', 'Kimi: нет входа'])

    def test_a_slow_or_failing_provider_never_holds_the_menu(self):
        gate, clock = threading.Event(), [0.0]
        answers = [{'claude': 1}, OSError('secret')]

        def fetch():
            gate.wait(5)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        limits = tray.Limits(fetch, clock=lambda: clock[0])

        def settle():
            deadline = time.monotonic() + 5
            while limits.running and time.monotonic() < deadline:
                time.sleep(.01)
        self.assertEqual(limits.get(), {})
        self.assertEqual(limits.get(), {})  # One request at a time.
        gate.set()
        settle()
        self.assertEqual(limits.get(), {'claude': 1})
        self.assertEqual(len(answers), 1)
        clock[0] = tray.LIMITS_TTL
        with patch('builtins.print') as log:
            limits.get()
            settle()
        self.assertNotIn('secret', str(log.call_args))
        self.assertEqual(limits.get(), {'claude': 1})


class ProofTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(directory.cleanup)
        self.config = Path(directory.name)
        self.now = [1_000_000]
        self.tray = tray.Tray(self.config, self.config, clock=lambda: self.now[0])

    def test_nothing_is_allowed_before_there_is_a_key(self):
        self.assertFalse(self.tray.allowed('1000000.' + 'a' * 64, '/api/tray'))

    def test_a_proof_fits_one_path_for_a_minute_and_the_key_survives_a_restart(self):
        self.tray.prepare(8790, plain)
        saved = json.loads((self.config / 'tray.json').read_text())
        self.assertEqual((self.config / 'tray.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual((saved['port'], set(saved['labels'])), (8790, set(tray.LABELS)))
        header = '1000000.' + tray.proof(saved['key'], '1000000', '/api/tray')
        self.assertTrue(self.tray.allowed(header, '/api/tray'))
        for wrong, path in ((header, '/api/tray_link'), (header[:-1] + '!', '/api/tray'), ('', '/api/tray'), (None, '/api/tray'), ('é.x', '/api/tray')):
            self.assertFalse(self.tray.allowed(wrong, path))
        self.now[0] += tray.PROOF_TTL + 1
        self.assertFalse(self.tray.allowed(header, '/api/tray'))
        self.tray.prepare(9000, plain)
        self.assertEqual(json.loads((self.config / 'tray.json').read_text())['key'], saved['key'])

    def test_a_removed_icon_is_not_started(self):
        (self.config / 'tray-off').touch()
        with patch.object(tray_macos, 'launch', side_effect=AssertionError), patch.object(tray_windows, 'launch', side_effect=AssertionError), \
             patch.object(tray_linux, 'launch', side_effect=AssertionError):
            self.tray.launch()


class PanelTrayTests(PanelCase):
    def test_the_icon_reads_the_menu_and_signs_a_window_in_once(self):
        service, limits = self.panel.tray_service()
        service.prepare(0, plain)
        with patch.object(self.panel.Handler, 'log_message'), \
             patch.object(self.panel, 'list_sessions', return_value=[session('a', activity=time.time())]), \
             patch.object(self.panel, 'local_questions', return_value=[SimpleNamespace(session='a')]), \
             patch.object(limits, 'get', return_value={}):
            server = self.panel.PanelHTTPServer(('127.0.0.1', 0), self.panel.Handler)
            server.daemon_threads = server.local = True
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            port = server.server_address[1]

            def ask(method, path, headers=None, body=None):
                link = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                try:
                    link.request(method, path, body, headers or {})
                    answer = link.getresponse()
                    return answer.status, answer.getheader('Set-Cookie'), answer.read()
                finally:
                    link.close()

            def signed(path):
                stamp = str(int(time.time()))
                return {tray.HEADER: stamp + '.' + tray.proof(service.key, stamp, path)}
            for path in tray.PATHS:
                self.assertEqual(ask('GET', path)[0], 401)
                self.assertEqual(ask('GET', path, {**signed(path), 'X-Forwarded-For': '1.2.3.4'})[0], 401)
            status, _, body = ask('GET', '/api/tray', signed('/api/tray'))
            self.assertEqual((status, json.loads(body)['waiting']), (200, 1))
            token = json.loads(ask('GET', '/api/tray_link', signed('/api/tray_link'))[2])['token']
            spend = ('POST', '/api/direct_login', {'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{port}'}, json.dumps({'token': token}))
            status, cookie, _ = ask(*spend)
            self.assertEqual(status, 200)
            self.assertEqual(ask('GET', '/api/network', {'Cookie': cookie.split(';')[0]})[0], 200)
            self.assertNotEqual(ask(*spend)[0], 200)

    def test_only_a_system_with_an_icon_serves_the_panel_on_loopback(self):
        from integrations import here
        with patch.object(self.panel, 'BIND_HOST', '100.64.0.1'), patch.object(here, 'start') as question, \
             patch.object(self.panel, 'PanelHTTPServer') as serve, patch('builtins.print'), \
             patch.object(self.panel.tray_service()[0], 'start') as start:
            with patch.object(tray, 'supported', return_value=False):
                self.panel.start_loopback()
            question.assert_called_once()
            serve.assert_not_called()
            with patch.object(tray, 'supported', return_value=True):
                self.panel.start_loopback()
                serve.assert_called_once()
                self.assertIs(serve.return_value.local, True)
                self.assertEqual(start.call_args.args[0], self.panel.BIND_PORT)
                serve.side_effect = [OSError('in use'), serve.return_value]
                self.panel.start_loopback()
                self.assertEqual(start.call_args.args[0], self.panel.BIND_PORT + 20)
        question.assert_called_once()


class NativeTests(unittest.TestCase):
    def test_every_label_the_native_parts_ask_for_exists(self):
        swift = set(re.findall(r'(?:label\(|action\(\w+, )"(\w+)"', tray_macos.SOURCE))
        shell = set(re.findall(r'labels\.(\w+)', tray_windows.SCRIPT))
        self.assertEqual(swift | shell, set(tray.LABELS))
        for source in (tray_macos.SOURCE, tray_windows.SCRIPT):
            self.assertIn(tray.HEADER, source)

    def test_the_windows_script_fits_a_command_line_in_ascii(self):
        from integrations.windows import encoded
        tray_windows.SCRIPT.encode('ascii')
        self.assertLess(len(encoded(tray_windows.SCRIPT)), 32000)  # CreateProcess takes 32767 characters.

    def test_the_icon_file_wraps_the_png(self):
        data = tray_windows.ico(PNG)
        size, offset = struct.unpack('<II', data[14:22])
        self.assertEqual(data[offset:offset + size], PNG)


class MacAppTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.app = self.home / 'Applications/DeckAway.app'
        self.calls = []
        self.running = False
        for change in (patch.object(Path, 'home', return_value=self.home), patch.object(tray_macos, 'run', side_effect=self.run_command),
                       patch.object(tray_macos, 'compiler', return_value=['/swiftc']), patch('builtins.print')):
            change.start()
            self.addCleanup(change.stop)

    def run_command(self, *arguments, timeout=30):
        self.calls.append(Path(arguments[0]).name)
        if arguments[0] == '/swiftc':
            Path(arguments[-1]).write_text('binary')
        return SimpleNamespace(returncode=1 if self.calls[-1] == 'pgrep' and not self.running else 0, stdout='')

    def test_builds_once_and_leaves_a_running_icon_alone(self):
        tray_macos.launch(self.home)
        self.assertEqual(self.calls, ['sips', 'swiftc', 'codesign', 'pgrep', 'open'])
        self.assertTrue(plistlib.loads((self.app / 'Contents/Info.plist').read_bytes())['NSMicrophoneUsageDescription'])
        self.assertEqual([path.name for path in self.app.parent.iterdir()], ['DeckAway.app'])
        self.calls.clear()
        self.running = True
        tray_macos.launch(self.home)
        self.assertEqual(self.calls, ['pgrep'])
        with patch.object(tray_macos, 'SOURCE', 'new'):
            tray_macos.launch(self.home)
            self.assertEqual(tray_macos.information(self.app)['DeckAwaySource'], tray_macos.revision())

    def test_another_application_of_the_same_name_is_not_touched(self):
        (self.app / 'Contents').mkdir(parents=True)
        (self.app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'other'}))
        tray_macos.launch(self.home)
        self.assertEqual(self.calls, [])

    def test_without_the_compiler_there_is_no_icon_and_no_error(self):
        with patch.object(tray_macos, 'compiler', return_value=None):
            tray_macos.launch(self.home)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.app.exists())


class LinuxTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        for change in (patch.object(Path, 'home', return_value=self.home), patch.object(tray_linux, 'CONFIG', self.home), patch('builtins.print')):
            change.start()
            self.addCleanup(change.stop)

    def test_only_a_desktop_of_this_machine_has_an_icon(self):
        from integrations import windows
        with patch.object(tray_linux, 'SESSIONS', (str(self.home / 'none'), str(self.home))), patch.object(windows, 'in_wsl', return_value=False) as wsl, \
             patch.object(tray_linux.importlib.util, 'find_spec', return_value=object()) as found, patch.dict('os.environ'):
            tray_linux.os.environ.pop('AGENT_DECK_CONTAINER', None)
            self.assertFalse(tray_linux.supported())  # A server.
            (self.home / 'plasma.desktop').touch()
            self.assertTrue(tray_linux.supported())
            found.return_value = None
            self.assertFalse(tray_linux.supported())
            found.return_value, wsl.return_value = object(), True
            self.assertFalse(tray_linux.supported())
            wsl.return_value = False
            tray_linux.os.environ['AGENT_DECK_CONTAINER'] = '1'
            self.assertFalse(tray_linux.supported())

    def test_the_panel_icon_becomes_pixels(self):
        width, height, pixels = tray_linux.pixmap((Path(tray.__file__).parents[1] / 'panel/icon-192.png').read_bytes())
        self.assertEqual((width, height, len(pixels)), (192, 192, 192 * 192 * 4))
        self.assertEqual(set(pixels[::4]), {255})
        self.assertGreater(len(set(zip(pixels[1::4], pixels[2::4], pixels[3::4]))), 1)

    def test_png_filters(self):
        above = bytearray((10, 20, 30, 40, 50, 60))
        for kind, expected in enumerate(((1, 1, 1, 1, 1, 1), (1, 1, 1, 2, 2, 2), (11, 21, 31, 41, 51, 61), (6, 11, 16, 24, 31, 39), (11, 21, 31, 41, 51, 61))):
            self.assertEqual(tuple(tray_linux.unfilter(kind, bytearray((1,) * 6), above)), expected, kind)

    def test_the_menu_is_the_panels_or_says_it_does_not_answer(self):
        menu = {'title': 'T', 'groups': [['a', 'b'], []]}
        names = tray.LABELS
        end = [('separator', ''), ('open', names['open']), ('hide', names['hide'])]
        self.assertEqual(tray_linux.rows(menu, names), [('', 'T'), ('separator', ''), ('', 'a'), ('', 'b'), *end])
        self.assertEqual(tray_linux.rows(None, names), [('', names['offline']), *end])

    def test_the_window_is_a_browser_in_app_mode_with_the_display_of_the_desktop(self):
        write = {'port': 8790, 'key': 'a' * 64}
        (self.home / 'tray.json').write_text(json.dumps(write))
        shown = SimpleNamespace(stdout='WAYLAND_DISPLAY=wayland-0\nSECRET=1\n')
        with patch.object(tray_linux, 'ask', return_value={'token': 'b' * 64}) as ask, patch.object(tray_linux.subprocess, 'run', return_value=shown), \
             patch.object(tray_linux.shutil, 'which', side_effect=lambda name, path: f'/usr/bin/{name}' if name == 'chromium' else None), \
             patch.object(tray_linux.subprocess, 'Popen') as start:
            self.assertTrue(tray_linux.open_window())
            self.assertEqual(start.call_args.args[0], ['/usr/bin/chromium', '--no-first-run', f"--app=http://127.0.0.1:8790/direct#{'b' * 64}"])
            self.assertEqual(start.call_args.kwargs['env']['WAYLAND_DISPLAY'], 'wayland-0')
            self.assertNotIn('SECRET', start.call_args.kwargs['env'])
            ask.return_value = None
            self.assertFalse(tray_linux.open_window())
            start.assert_called_once()
        with patch.object(tray_linux.shutil, 'which', return_value=None):
            self.assertEqual(tray_linux.browser_command('u'), ['xdg-open', 'u'])

    def test_opening_brings_a_removed_icon_back_and_keeps_a_foreign_entry(self):
        (self.home / 'tray-off').touch()
        entry = self.home / '.local/share/applications/deckaway.desktop'
        with patch.object(tray_linux, 'open_or_tell') as window, patch.object(tray_linux, 'running', return_value=False) as running, \
             patch.object(tray_linux.shutil, 'which', return_value='/usr/bin/systemd-run'), patch.object(tray_linux.subprocess, 'Popen') as start:
            tray_linux.launch(self.home, mode='open')
            window.assert_called_once()
            self.assertFalse((self.home / 'tray-off').exists())
            self.assertEqual(start.call_args.args[0][:2], ['systemd-run', '--user'])
            self.assertIn('-m integrations.tray\n', entry.read_text())
            running.return_value = True
            tray_linux.launch(self.home, mode='open')
            start.assert_called_once()
            entry.write_text('[Desktop Entry]\nName=Other\n')
            tray_linux.launch(self.home)
        self.assertIn('Name=Other', entry.read_text())


if __name__ == '__main__':
    unittest.main()
