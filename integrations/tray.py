"""The icon in the macOS menu bar, the Windows notification area or a Linux desktop's tray: what it shows and how it signs in.

The native part (`tray_macos.py`, `tray_windows.py`, `tray_linux.py`) only draws the lines made here and opens a window on the
loopback address, which browsers treat as secure, so dictation works there without a certificate. It proves
itself with a key only this user can read; the key itself is never sent.
"""
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

from .private_files import read_json, write_json

HEADER = 'X-DeckAway-Tray'
PATHS = ('/api/tray', '/api/tray_link')
PROOF_TTL = 60
BUSY_SECONDS = 6  # As BUSY_SEC of the page.
LIMITS_TTL = 300  # The icon asks every minute all day; the providers are not asked that often for it.
NAMES = {'claude': 'Claude', 'codex': 'Codex', 'kimi': 'Kimi', 'antigravity': 'Antigravity'}
# What the native part shows by itself, also while the panel does not answer.
LABELS = {'open': 'Открыть DeckAway', 'browser': 'Открыть в браузере', 'hide': 'Убрать значок',
          'offline': 'DeckAway не отвечает', 'edit': 'Правка', 'undo': 'Отменить',
          'redo': 'Вернуть', 'cut': 'Вырезать', 'copy': 'Копировать', 'paste': 'Вставить из буфера',
          'select_all': 'Выбрать всё', 'reload': 'Обновить страницу', 'close': 'Закрыть окно'}


def supported():
    if os.environ.get('AGENT_DECK_TRAY') == '0':
        return False
    if sys.platform == 'linux':
        from . import tray_linux
        return tray_linux.supported()
    return sys.platform in ('darwin', 'win32')


def native():
    if sys.platform == 'darwin':
        from . import tray_macos as part
    elif sys.platform == 'win32':
        from . import tray_windows as part
    else:
        from . import tray_linux as part
    return part


def proof(key, stamp, path):
    return hmac.new(bytes.fromhex(key), f'{stamp}|{path}'.encode(), hashlib.sha256).hexdigest()


class Limits:
    """The last known limits at once; a slow provider never holds the menu."""
    def __init__(self, fetch, clock=time.monotonic):
        self.fetch, self.clock = fetch, clock
        self.lock = threading.Lock()
        self.value, self.at, self.running = {}, None, False

    def get(self):
        with self.lock:
            due = not self.running and (self.at is None or self.clock() - self.at >= LIMITS_TTL)
            self.running = self.running or due
            value = self.value
        if due:
            threading.Thread(target=self.refresh, name='deckaway-tray-limits', daemon=True).start()
        return value

    def refresh(self):
        value = None
        try:
            value = self.fetch()
        except Exception as error:  # The icon keeps the previous figures.
            print(f'Tray limits: {type(error).__name__}', flush=True)
        finally:
            with self.lock:
                self.value = value if isinstance(value, dict) else self.value
                self.at, self.running = self.clock(), False


def fill(text, *values):
    for index, value in enumerate(values):
        text = text.replace('{%d}' % index, str(value))
    return text


def remaining(seconds, tr):
    minutes = max(0, round(seconds / 60))
    if minutes < 60:
        return fill(tr('{0} мин'), minutes)
    if minutes < 1440:
        return fill(tr('{0} ч {1} мин'), minutes // 60, minutes % 60)
    return fill(tr('{0} д {1} ч'), minutes // 1440, minutes % 1440 // 60)


def limit_lines(usage, tr, now):
    lines = []
    for agent, data in usage.items():
        name, windows = NAMES.get(agent, agent), (data or {}).get('windows') or []
        for window in windows:
            used, reset = window.get('percent'), window.get('resets_at')
            if not isinstance(used, (int, float)):
                continue
            left, label = round(max(0, min(100, 100 - used))), tr(str(window.get('label') or ''))
            if isinstance(reset, (int, float)) and reset > now:
                lines.append(fill(tr('{0} · {1}: осталось {2}%, сброс через {3}'), name, label, left, remaining(reset - now, tr)))
            else:
                lines.append(fill(tr('{0} · {1}: осталось {2}%'), name, label, left))
        if not windows and (data or {}).get('error'):
            lines.append(f"{name}: {tr(str(data['error']))}")
    return lines


def menu(version, sessions, asking, usage, tr, now=None):
    """The whole menu as text. `asking`: names of the sessions with a question on the screen."""
    now = time.time() if now is None else now
    agents = [s for s in sessions if s['running'] and s['agent'] != 'shell']
    busy = sum(now - s['activity'] < BUSY_SECONDS for s in agents)
    waiting = len({s['name'] for s in sessions if s.get('decisions')} | set(asking))
    status = [fill(tr('Агентов запущено: {0}, сейчас работают: {1}'), len(agents), busy)]
    if waiting:
        status.append(fill(tr('Ждут вашего ответа: {0}'), waiting))
    return {'title': fill(tr('DeckAway {0} работает'), version), 'groups': [status, limit_lines(usage, tr, now)],
            'waiting': waiting}


class Tray:
    def __init__(self, config, panel, clock=time.time):
        self.file, self.off = Path(config) / 'tray.json', Path(config) / 'tray-off'
        self.panel, self.clock = Path(panel), clock
        self.key = None

    def prepare(self, port, tr):
        """The key survives restarts, so an icon that is already there keeps working."""
        try:
            saved = read_json(self.file, {})
        except ValueError:
            saved = {}  # A damaged file is made again.
        key = saved.get('key') if isinstance(saved, dict) else None
        self.key = key if isinstance(key, str) and re.fullmatch(r'[0-9a-f]{64}', key) else secrets.token_hex(32)
        write_json(self.file, {'key': self.key, 'port': port, 'labels': {name: tr(text) for name, text in LABELS.items()}})

    def allowed(self, header, path):
        match = re.fullmatch(r'(\d{1,12})\.([0-9a-f]{64})', header or '')
        if not self.key or not match or abs(self.clock() - int(match[1])) > PROOF_TTL:
            return False
        return hmac.compare_digest(match[2], proof(self.key, match[1], path))

    def launch(self):
        """Start the native part unless its owner removed the icon."""
        if self.off.exists():
            return
        native().launch(self.panel)

    def start(self, port, tr):
        self.prepare(port, tr)
        threading.Thread(target=self.launch_safely, name='deckaway-tray', daemon=True).start()

    def launch_safely(self):
        try:
            self.launch()
        except Exception as error:  # The panel does not depend on its icon.
            print(f'The DeckAway icon could not start: {type(error).__name__}', flush=True)


if __name__ == '__main__':
    # The Start menu shortcut on Windows and the application entry on Linux, where the panel's files lie beside this package.
    root = Path(__file__).resolve().parents[1]
    native().launch(root / 'panel' if (root / 'panel').is_dir() else root, mode='open')
