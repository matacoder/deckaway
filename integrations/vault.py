"""Secrets and environment values for agents, kept per computer, never shown in a chat.

The owner keeps named values on each computer (Settings -> Agents -> Secrets). An agent uses them by name only:
`run` puts them into one command's environment and `write` into a project's `.env` (0600), so the values stay
out of its conversation. A value this computer lacks is asked for with `need`: a decision with the key
`secret.<NAME>` that the owner answers in the Questions tab by giving it from another computer (the gateway
copies it panel to panel, never through the page) or by pasting it. The answer comes to the session as a message.
Run as a command from a DeckAway pane: `vault.py list | need NAME... [--why TEXT] | run NAME[,NAME] -- COMMAND |
write FILE NAME... | set NAME (value on stdin)`.
"""
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    from .private_files import read_json, write_json, write_private
except ImportError:  # Run as a script from the pane.
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from integrations.private_files import read_json, write_json, write_private

PATH = '~/.config/cc-panel/vault.json'
NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,127}\Z')
VALUE_LIMIT = 64 * 1024
COUNT_LIMIT = 500
PREFIX = 'secret.'


def command():
    return shlex.join([sys.executable, os.path.abspath(__file__)])


def check_name(name):
    if not isinstance(name, str) or not NAME.match(name):
        raise ValueError('Имя: латинские буквы, цифры и _, не с цифры (как переменная окружения)')
    return name


def watch_key(name):
    return bool(re.fullmatch(r'WATCH_[0-9a-f]{32}', name))


class Vault:
    def __init__(self, path=PATH, clock=time.time):
        self.path, self.clock = Path(os.path.expanduser(path)), clock
        self.lock = threading.Lock()

    def _read(self):
        data = read_json(self.path, {})
        return data if isinstance(data, dict) else {}

    def names(self):
        """Names and when each was set: the values never leave through this."""
        with self.lock:
            data = self._read()
        return [{'name': name, 'updated': entry.get('updated', 0)} for name, entry in sorted(data.items())
                if not watch_key(name) and isinstance(entry, dict) and isinstance(entry.get('value'), str)]

    def set(self, name, value):
        check_name(name)
        if not isinstance(value, str) or not value or len(value.encode()) > VALUE_LIMIT or '\0' in value:
            raise ValueError(f'Значение {name}: непустой текст до {VALUE_LIMIT // 1024} КБ')
        with self.lock:
            data = self._read()
            if name not in data and len(data) >= COUNT_LIMIT:
                raise ValueError(f'Уже {COUNT_LIMIT} секретов: удалите ненужные')
            data[name] = {'value': value, 'updated': self.clock()}
            write_json(self.path, data)
        return {'names': self.names()}

    def remove(self, name):
        check_name(name)
        with self.lock:
            data = self._read()
            if data.pop(name, None) is not None:
                write_json(self.path, data)
        return {'names': self.names()}

    def values(self, names, *, watcher=False):
        if not isinstance(names, list) or not names or len(names) > 50:
            raise ValueError('names: a list of up to 50')
        with self.lock:
            data = self._read()
        missing = [name for name in names if not isinstance(data.get(check_name(name)), dict) or watch_key(name) != watcher]
        if missing:
            raise KeyError(', '.join(missing))
        return {name: data[name]['value'] for name in names}


def dotenv_value(value):
    if re.fullmatch(r'[A-Za-z0-9_./:@%+=,-]*', value):
        return value
    escaped = value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('$', '\\$')
    return f'"{escaped}"'


def write_dotenv(path, values):
    """Set these names in a `.env`, keeping its other lines; the file stays readable by its owner only."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f'{path} is a symbolic link')
    lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    left = dict(values)
    for index, line in enumerate(lines):
        match = re.match(r'\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=', line)
        if match and match.group(1) in left:
            lines[index] = f'{match.group(1)}={dotenv_value(left.pop(match.group(1)))}'
    lines += [f'{name}={dotenv_value(value)}' for name, value in left.items()]
    write_private(path, '\n'.join(lines) + '\n')


def need(vault, names, why, environ, decisions=None):
    missing = [name for name in names if name not in {item['name'] for item in vault.names()}]
    if not missing:
        return f"Here already: {', '.join(names)}. Use: {command()} run {','.join(names)} -- <command>"
    from integrations.decisions import Decisions, identity
    session, created, folder = identity(environ)
    decisions = decisions or Decisions()
    told, filed = [], {item['key']: item for item in decisions.pending(session, created)}
    for name in missing:
        item = filed.get(PREFIX + name)
        # Asked again without a reason: the first one's stays.
        item = item if item and item['status'] == 'open' and not why else decisions.ask(session, created, folder, {
            'key': PREFIX + name, 'question': f'{name}: give this secret to session {session}?',
            'context': why or ''})
        if item['status'] == 'open':
            told.append(f'[{PREFIX}{name}] asked; the owner gives it in DeckAway, the answer comes here as a message.')
        else:
            told.append(f'[{PREFIX}{name}] the owner answered "{item["answer"]}" but the value is not here: '
                        f'run `done {PREFIX}{name}` with decisions.py and ask again only if it is still needed.')
    return '\n'.join(told)


def run(vault, names, argv):
    values = vault.values(names)
    # The command's own input and output are the pane's: it may be interactive.
    return subprocess.run(argv, env={**os.environ, **values}, stdin=None, check=False).returncode


def main(argv, stdin=sys.stdin, environ=os.environ, vault=None, decisions=None):
    vault = vault or Vault()
    try:
        if argv[:1] == ['list'] and len(argv) == 1:
            names = [item['name'] for item in vault.names()]
            print('\n'.join(names) if names else f'No secrets on this computer; ask with: {command()} need NAME')
            return 0
        if argv[:1] == ['need'] and len(argv) > 1:
            rest, why = argv[1:], ''
            if '--why' in rest:
                at = rest.index('--why')
                rest, why = rest[:at] + rest[at + 2:], ' '.join(rest[at + 1:at + 2])
            print(need(vault, [check_name(name) for name in rest], why, environ, decisions))
            return 0
        if argv[:1] == ['run'] and len(argv) > 3 and argv[2] == '--':
            return run(vault, [check_name(name) for name in argv[1].split(',')], argv[3:])
        if argv[:1] == ['write'] and len(argv) > 2:
            write_dotenv(argv[1], vault.values([check_name(name) for name in argv[2:]]))
            print(f'{argv[1]}: set {", ".join(argv[2:])} (mode 0600).')
            return 0
        if argv[:1] == ['set'] and len(argv) == 2:
            vault.set(argv[1], stdin.read().rstrip('\n'))
            print(f'{argv[1]} kept on this computer.')
            return 0
        print('usage: vault.py list | need NAME... [--why TEXT] | run NAME[,NAME] -- COMMAND... | '
              'write FILE NAME... | set NAME (value on stdin)', file=sys.stderr)
        return 2
    except KeyError as error:
        print(f'vault: not on this computer: {error.args[0]}; ask the owner with: {command()} need NAME',
              file=sys.stderr)
        return 1
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f'vault: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
