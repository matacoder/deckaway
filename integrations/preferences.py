"""Persistent project-directory preference shared by the installer and panel."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading


class ProjectDirectory:
    def __init__(self, home, default):
        self.home = Path(home).resolve()
        self.path = self.home / '.config/cc-panel/projects.json'
        self.lock = threading.RLock()
        self.current = str(default)
        self.custom = False
        self.windows_current = None
        if self.current == str(self.home / 'projects') and (self.home / 'dev').is_dir():
            self.current = str(self.home / 'dev')
        if self.path.exists():
            # Saved data is re-validated at startup; a stale value must not crash-loop the panel.
            try:
                self.current = self.load()
            except (ValueError, KeyError, TypeError, OSError) as error:
                print(f'DeckAway: ignoring {self.path} ({error}); using {self.current}. '
                      'Choose the project folder again in the panel settings.', file=sys.stderr)

    def load(self):
        if self.path.is_symlink():
            raise ValueError('Project settings must not be a symlink')
        saved = json.loads(self.path.read_text())
        current = self.validate(saved['directory'])
        self.custom = bool(saved.get('custom'))
        win_dir = saved.get('windows_directory')
        self.windows_current = win_dir.strip() if isinstance(win_dir, str) and win_dir.strip() else None
        if current == str(self.home / 'projects') and not self.custom and (self.home / 'dev').is_dir():
            current = str(self.home / 'dev')
        return current

    def validate(self, raw):
        from .files import _blocked
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError('Project directory must be a non-empty path')
        path = self.home if raw == '~' else self.home / raw[2:] if raw.startswith('~/') else Path(raw).expanduser()
        if not path.is_absolute():
            raise ValueError('Project directory must be an absolute path or start with ~/')
        path = path.resolve()
        if _blocked(path, self.home):
            raise ValueError('Эта папка хранит настройки и ключи панели и недоступна здесь')
        if path.exists() and not path.is_dir():
            raise ValueError('Project path is not a directory')
        return str(path)

    def get(self):
        with self.lock:
            return self.current

    def get_windows(self):
        with self.lock:
            return self.windows_current

    def _write(self, payload):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ValueError('Project settings must not be a symlink')
        fd, temporary = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, 'w') as stream:
                json.dump(payload, stream)
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def save(self, raw):
        with self.lock:
            directory = self.validate(raw)
            Path(directory).mkdir(parents=True, exist_ok=True)
            payload = {'directory': directory, 'custom': True}
            if self.windows_current:
                payload['windows_directory'] = self.windows_current
            self._write(payload)
            self.current = directory
            self.custom = True
            return directory

    def save_windows(self, raw, windows_home_linux=None, windows_home_label=None):
        from .windows import to_linux, to_windows, valid_folder
        del windows_home_linux, windows_home_label
        with self.lock:
            linux_path = valid_folder(to_linux(raw))
            os.makedirs(linux_path, exist_ok=True)
            win_path = to_windows(linux_path)
            payload = {'directory': self.current, 'custom': self.custom, 'windows_directory': win_path}
            self._write(payload)
            self.windows_current = win_path
            return win_path


def sleep_days_valid(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 90


class NetworkSettings:
    def __init__(self, home):
        self.path = Path(home) / '.config/cc-panel/network.json'
        self.lock = threading.RLock()
        self.data = {'name':'', 'public_url':'', 'isolate_terminals':False, 'show_results':True, 'lan':False, 'near':True, 'auto_titles':True, 'screen_digests':False,
                     'sleep_days':3, 'daily_restart':True, 'share_network':False}
        if self.path.exists():
            try:
                self.data.update(self.load())
            except (ValueError, KeyError, TypeError, OSError) as error:
                print(f'DeckAway: ignoring {self.path} ({error}); using default network settings. '
                      'Save the DeckAway name again in the panel settings.', file=sys.stderr)

    def load(self):
        if self.path.is_symlink():
            raise ValueError('Network settings must not be a symlink')
        saved = json.loads(self.path.read_text())
        if (not isinstance(saved, dict) or not all(isinstance(saved.get(key, ''), str) for key in ('name', 'public_url'))
                or not isinstance(saved.get('isolate_terminals', False), bool)
                or not isinstance(saved.get('show_results', True), bool)
                or not isinstance(saved.get('lan', False), bool)
                or not isinstance(saved.get('near', True), bool)
                or not isinstance(saved.get('auto_titles', True), bool)
                or not isinstance(saved.get('screen_digests', False), bool)
                or not isinstance(saved.get('daily_restart', True), bool)
                or not isinstance(saved.get('share_network', False), bool)
                or not sleep_days_valid(saved.get('sleep_days', 3))):
            raise TypeError('expected a JSON object with string name and public_url')
        return {key: saved[key] for key in self.data if key in saved}

    def get(self):
        with self.lock:return dict(self.data)

    def save(self, data):
        from urllib.parse import urlsplit
        from .relay import private_write
        name, raw = data.get('name',''), data.get('public_url','')
        isolate = data.get('isolate_terminals', self.get()['isolate_terminals'])
        if not isinstance(isolate, bool):
            raise ValueError('Terminal isolation must be on or off')
        show = data.get('show_results', self.get()['show_results'])
        if not isinstance(show, bool):
            raise ValueError('Showing results must be on or off')
        lan = data.get('lan', self.get()['lan'])
        if not isinstance(lan, bool):
            raise ValueError('Local network access must be on or off')
        close = data.get('near', self.get()['near'])
        if not isinstance(close, bool):
            raise ValueError('Direct terminals must be on or off')
        titles = data.get('auto_titles', self.get()['auto_titles'])
        if not isinstance(titles, bool):
            raise ValueError('Automatic session titles must be on or off')
        digests = data.get('screen_digests', self.get()['screen_digests'])
        if not isinstance(digests, bool):
            raise ValueError('Screen digests must be on or off')
        days = data.get('sleep_days', self.get()['sleep_days'])
        if not sleep_days_valid(days):
            raise ValueError('Days before an idle agent is stopped: a whole number from 0 to 90')
        daily = data.get('daily_restart', self.get()['daily_restart'])
        if not isinstance(daily, bool):
            raise ValueError('The daily restart must be on or off')
        share = data.get('share_network', self.get()['share_network'])
        if not isinstance(share, bool):
            raise ValueError('Sharing the network must be on or off')
        if not isinstance(name,str) or not name.strip() or len(name)>100 or not name.isprintable():
            raise ValueError('Enter a DeckAway name')
        if not isinstance(raw,str) or len(raw)>2048 or any(c in raw for c in ('\r','\n')):
            raise ValueError('Invalid public URL')
        if raw:
            parsed = urlsplit(raw)
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
                raise ValueError('Enter an http(s) address without a path')
            try:parsed.port
            except ValueError:raise ValueError('Invalid public URL port') from None
        with self.lock:
            value={'name':name.strip(),'public_url':raw.strip().rstrip('/'),'isolate_terminals':isolate,'show_results':show,'lan':lan,'near':close,'auto_titles':titles,'screen_digests':digests,
                   'sleep_days':days,'daily_restart':daily,'share_network':share}
            private_write(self.path,value)
            self.data=value
            return dict(value)
