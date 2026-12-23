"""The owner's own agent skills across computers: what each computer has, one shared copy on the gateway, and
installing that copy on any computer together with the settings files that hold its keys.

A skill is a folder with `SKILL.md` in an agent's skills folder (`skills.targets`). Its keys usually live in a
settings file the skill names, e.g. `$HOME/.config/dokploy/x.env` or `Path.home() / ".config/beszel/env"`; such
files under `~/.config/` travel with the skill (never DeckAway's own `cc-panel`). The shared copy lives in
`~/.config/cc-panel/shared-skills.json` (0600), small enough for the encrypted backups. Contents go computer to
computer through the gateway only (`skill_take` is refused through the page proxy); the page sees names and
hashes. Nothing is deleted: a folder or settings file being replaced is moved to `~/.config/cc-panel/skill-trash/`.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time

from . import skills
from .private_files import read_json, write_json, write_private

STORE = '.config/cc-panel/shared-skills.json'
TRASH = '.config/cc-panel/skill-trash'
SHARED_MARKER = '.deckaway-shared'
STORE_LIMIT = 256 * 1024  # The backups take files up to this size.
SKILL_LIMIT = 160 * 1024
FILE_COUNT = 80
SETTINGS_COUNT = 8
SKIP = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', '.DS_Store'}
NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z')
SETTINGS = (re.compile(r'(?:~|\$HOME|\$\{HOME\})/(\.config/[A-Za-z0-9._/-]+)'),
            re.compile(r'''Path\.home\(\)\s*/\s*["'](\.config/[A-Za-z0-9._/-]+)["']'''),
            re.compile(r'''expanduser\(\s*["']~/(\.config/[A-Za-z0-9._/-]+)["']'''))
AGENTS = {'.claude': 'Claude', 'config': 'Antigravity'}


def check_name(name):
    if not isinstance(name, str) or not NAME.match(name) or name.startswith('deck-'):
        raise ValueError('Имя скилла: буквы, цифры, . _ -, не deck-… (их ставит DeckAway)')
    return name


def agent_of(root):
    return AGENTS.get(root.parent.name, 'Codex')


def roots(home):
    return skills.targets(home)


def read_files(folder):
    """The skill's own files, links and caches left out; too big a folder is refused, not cut."""
    files, size = {}, 0
    for path in sorted(folder.rglob('*')):
        relative = path.relative_to(folder)
        if any(part in SKIP or part.startswith('.') for part in relative.parts) or skills.linked(path):
            continue
        if not path.is_file():
            continue
        data = path.read_bytes()
        size += len(data)
        if len(files) >= FILE_COUNT or size > SKILL_LIMIT:
            raise ValueError(f'Скилл {folder.name} больше {SKILL_LIMIT // 1024} КБ или {FILE_COUNT} файлов')
        files[relative.as_posix()] = {'b64': base64.b64encode(data).decode(), 'x': os.access(path, os.X_OK)}
    if 'SKILL.md' not in files:
        raise ValueError(f'В {folder.name} нет SKILL.md')
    return files


def digest(files):
    hashed = hashlib.sha256()
    for name in sorted(files):
        hashed.update(name.encode() + b'\0' + base64.b64decode(files[name]['b64']) + b'\0')
    return hashed.hexdigest()[:16]


def describe(files):
    text = base64.b64decode(files['SKILL.md']['b64']).decode('utf-8', 'replace')
    match = re.search(r'^description:\s*(.+)$', text.split('\n---', 1)[0], re.MULTILINE)
    return match.group(1).strip().strip('"\'')[:240] if match else ''


def settings_paths(home, files):
    """Settings files the skill names under ~/.config that exist here as plain files."""
    found = set()
    for entry in files.values():
        text = base64.b64decode(entry['b64']).decode('utf-8', 'ignore')
        for pattern in SETTINGS:
            found.update(match.rstrip('/.') for match in pattern.findall(text))
    return sorted(path for path in found if settings_target(home, path, existing=True))[:SETTINGS_COUNT]


def settings_target(home, relative, existing=False):
    parts = Path(relative).parts
    if len(parts) < 3 or parts[0] != '.config' or parts[1] == 'cc-panel' or '..' in parts:
        return None
    path = Path(home) / relative
    if not skills.plain_path(path.parent) or skills.linked(path):
        return None
    if existing and not (path.is_file() and path.stat().st_size <= 64 * 1024):
        return None
    return path


def installed_everywhere(homes):
    """The skills of every home this computer's agents use (on WSL also the Windows profile), as one list.
    A home whose agents lack a skill adds an empty hash, so the page offers the install; a key file counts only
    where every home with the skill has it."""
    lists = [{item['name']: item for item in installed(home, label)} for home, label in homes if roots(home)]
    merged = {}
    for name in sorted({name for items in lists for name in items}):
        found = [items[name] for items in lists if name in items]
        item = dict(found[0], agents=[a for each in found for a in each['agents']],
                    hashes=[h for each in found for h in each['hashes']])
        if not item['bundled']:
            item['hashes'] += [''] * (len(lists) - len(found))
            item['settings'] = sorted(set.intersection(*(set(each.get('settings') or ()) for each in found)))
            errors = [each['error'] for each in found if each.get('error')]
            if errors:
                item['error'] = errors[0]
        merged[name] = item
    return sorted(merged.values(), key=lambda item: (item['bundled'], item['name'].lower()))


def installed(home, label=''):
    """This computer's skills by name: which agents have one, its hash per agent, where it came from."""
    result = {}
    for root in roots(home):
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if folder.name.startswith('.') or skills.linked(folder) or not (folder / 'SKILL.md').is_file():
                continue
            item = result.setdefault(folder.name, {'name': folder.name, 'agents': [], 'hashes': [],
                                                   'bundled': skills.ours(folder)})
            item['agents'].append(label + agent_of(root))
            if item['bundled']:
                continue
            try:
                files = read_files(folder)
            except (ValueError, OSError) as error:
                item['error'] = str(error)
                continue
            item['hashes'].append(digest(files))
            item.setdefault('description', describe(files))
            item.setdefault('settings', settings_paths(home, files))
    return sorted(result.values(), key=lambda item: (item['bundled'], item['name'].lower()))


def take(home, name):
    """The whole skill with its settings files, for the gateway to keep or pass on."""
    check_name(name)
    for root in roots(home):
        folder = root / name
        if folder.is_dir() and not skills.linked(folder) and (folder / 'SKILL.md').is_file():
            files = read_files(folder)
            settings = {path: base64.b64encode((Path(home) / path).read_bytes()).decode()
                        for path in settings_paths(home, files)}
            return {'name': name, 'files': files, 'settings': settings, 'hash': digest(files),
                    'description': describe(files)}
    raise ValueError(f'Скилла {name} на этом компьютере нет')


def checked(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get('files'), dict) or 'SKILL.md' not in entry['files']:
        raise ValueError('Неверный скилл')
    for relative in list(entry['files']) + list(entry.get('settings') or {}):
        parts = Path(relative).parts
        if not parts or Path(relative).is_absolute() or '..' in parts or '\\' in relative:
            raise ValueError(f'Неверный путь в скилле: {relative[:80]}')
    return entry


def to_trash(home, path):
    trash = Path(home) / TRASH / time.strftime('%Y%m%d-%H%M%S')
    trash.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = trash / path.name
    while target.exists():
        target = trash / f'{path.name}-{os.urandom(2).hex()}'
    shutil.move(str(path), target)


def write_folder(home, root, name, files):
    stage = Path(tempfile.mkdtemp(prefix=f'.{name}-', dir=root))
    try:
        for relative, entry in files.items():
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base64.b64decode(entry['b64']))
            skills.set_mode(target, 0o755 if entry.get('x') else 0o644)
        (stage / SHARED_MARKER).write_text(digest(files) + '\n')
        skills.set_mode(stage, 0o755)
        old = root / name
        if skills.ours(old):
            raise ValueError(f'{name}: эту папку ставит DeckAway')
        if old.exists() or skills.linked(old):
            to_trash(home, old)
        stage.rename(old)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def put(home, name, entry):
    """Install the skill for every agent here and its settings files; what it replaces goes to the trash."""
    check_name(name)
    entry = checked(entry)
    targets = roots(home)
    if not targets:
        raise ValueError('На этом компьютере нет папки скиллов ни одного агента')
    for root in targets:
        root.mkdir(mode=0o755, parents=True, exist_ok=True)
        write_folder(home, root, name, entry['files'])
    written = []
    for relative, data in sorted((entry.get('settings') or {}).items()):
        path = settings_target(home, relative)
        if path is None:
            continue
        content = base64.b64decode(data)
        if path.is_file() and path.read_bytes() == content:
            continue
        if path.exists():
            to_trash(home, path)
        write_private(path, content)
        written.append(relative)
    return {'agents': [agent_of(root) for root in targets], 'settings': written}


class Store:
    """The gateway's shared copies; listing never carries contents."""

    def __init__(self, home, clock=time.time):
        self.path, self.clock = Path(home) / STORE, clock
        self.lock = threading.Lock()

    def _read(self):
        data = read_json(self.path, {})
        return data if isinstance(data, dict) else {}

    def list(self):
        with self.lock:
            data = self._read()
        return [{'name': name, 'hash': entry.get('hash', ''), 'description': entry.get('description', ''),
                 'settings': sorted(entry.get('settings') or {}), 'from': entry.get('from', ''),
                 'updated': entry.get('updated', 0)} for name, entry in sorted(data.items())]

    def get(self, name):
        with self.lock:
            entry = self._read().get(check_name(name))
        if not entry:
            raise ValueError(f'Скилла {name} нет в общих')
        return entry

    def keep(self, name, entry, source):
        check_name(name)
        entry = checked(entry)
        with self.lock:
            data = self._read()
            data[name] = {'files': entry['files'], 'settings': entry.get('settings') or {},
                          'hash': digest(entry['files']), 'description': entry.get('description', ''),
                          'from': source, 'updated': self.clock()}
            size = len(json.dumps(data))
            if size > STORE_LIMIT:
                raise ValueError(f'Общие скиллы не помещаются в {STORE_LIMIT // 1024} КБ (столько берёт бэкап): '
                                 f'выходит {size // 1024} КБ')
            write_json(self.path, data)
        return self.list()

    def forget(self, name):
        with self.lock:
            data = self._read()
            if data.pop(check_name(name), None) is not None:
                write_json(self.path, data)
        return self.list()
