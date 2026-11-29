"""Small file browser for project folders: list, read, create folders and save text files
(e.g. moving a secret into .env), preview images and PDF documents, and download any file.

Any folder the OS user can access is reachable — home, external drives, Windows drives under /mnt,
/opt, /tmp, etc. The panel's own folder (~/.config/cc-panel: password, keys, integration tokens)
is never listed, read or written. Saves are atomic, keep the file's mode, create new files as 0600
and refuse to overwrite a file that changed since it was opened.
"""
import base64
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import threading
import weakref

MAX_TEXT = 1024 * 1024
MAX_ENTRIES = 2000
MAX_PREVIEW = 10 * 1024 * 1024
# Fits under the gateway's relay limit, so a file on another computer downloads the same way.
MAX_DOWNLOAD = 40 * 1024 * 1024
PRIVATE = ('.config/cc-panel',)
_SAVE_LOCKS = weakref.WeakValueDictionary()
_SAVE_GUARD = threading.Lock()


def _save_lock(path):
    # Keep a lock alive while any request uses it, without retaining every path ever saved.
    with _SAVE_GUARD:
        return _SAVE_LOCKS.setdefault(path, threading.Lock())


def _private(home):
    """Both the literal location and where it really is: ~/.config is often a symlink (stow, dotfiles)."""
    return {home / p for p in PRIVATE} | {Path(os.path.realpath(home / p)) for p in PRIVATE}


def _same(path, other):
    try:
        return os.path.samefile(path, other)
    except OSError:
        return False


def _blocked(real, home, private=None):
    """By identity as well as by name: a file system that ignores case reaches the folder as ~/.Config too."""
    private = _private(home) if private is None else private
    if any(real == blocked or blocked in real.parents for blocked in private):
        return True
    inside = [folder for folder in (real, *real.parents) if home in folder.parents]
    return any(_same(folder, blocked) for folder in inside for blocked in private)


def _resolve(home, path, extra_roots=()):
    del extra_roots  # Kept for signature compatibility; any OS-readable path is allowed outside ~/.config/cc-panel.
    primary = Path(os.path.realpath(home))
    if not isinstance(path, str) or not path or len(path) > 4096 or '\x00' in path:
        raise ValueError('Неверный путь')
    if path == '~':
        expanded = str(primary)
    elif path.startswith('~/'):
        expanded = str(primary / path[2:])
    else:
        expanded = os.path.expanduser(path) if path.startswith('~') else path
    if not os.path.isabs(expanded):
        raise ValueError('Укажите полный путь (начинающийся с / или ~)')
    real = Path(os.path.realpath(expanded))
    if _blocked(real, primary):
        raise ValueError('Эта папка хранит настройки и ключи панели и недоступна здесь')
    return primary, real


def digest(data):
    return hashlib.sha256(data).hexdigest()


def listing(home, path, extra_roots=()):
    primary, real = _resolve(home, path, extra_roots=extra_roots)
    if not real.is_dir():
        raise FileNotFoundError('Папка не найдена')
    entries, private = [], _private(primary)
    with os.scandir(real) as items:
        for item in items:
            if len(entries) >= MAX_ENTRIES:
                break
            try:
                info = item.stat(follow_symlinks=True)
            except OSError:
                continue  # Broken symlink or no permission: not shown.
            child = real / item.name
            resolved = child.resolve()
            if _blocked(child, primary, private) or _blocked(resolved, primary, private):
                continue
            entries.append({'name': item.name, 'dir': stat.S_ISDIR(info.st_mode), 'size': info.st_size,
                            'mtime': int(info.st_mtime)})
    entries.sort(key=lambda e: (not e['dir'], e['name'].lower()))
    parent = str(real.parent) if real != real.parent else None
    return {'path': str(real), 'home': str(primary), 'parent': parent,
            'entries': entries, 'truncated': len(entries) >= MAX_ENTRIES}


def read_text(home, path, extra_roots=()):
    _, real = _resolve(home, path, extra_roots=extra_roots)
    if not real.is_file():
        raise FileNotFoundError('Файл не найден')
    if real.stat().st_size > MAX_TEXT:
        raise ValueError('Файл больше 1 МБ; откройте его в терминале')
    data = real.read_bytes()
    if b'\x00' in data:
        raise ValueError('Это не текстовый файл')
    try:
        content = data.decode('utf-8')
    except UnicodeDecodeError:
        raise ValueError('Файл не в кодировке UTF-8; откройте его в терминале') from None
    return {'path': str(real), 'content': content, 'hash': digest(data), 'size': len(data)}


def preview_type(data):
    """Only formats a browser shows without running anything from them; never SVG or HTML."""
    from integrations.images import image_type
    return 'application/pdf' if data.startswith(b'%PDF-') else image_type(data)


def read_preview(home, path, extra_roots=()):
    """An image or PDF as base64 inside JSON: the gateway relays it like any other answer, and the browser
    builds a Blob of exactly the checked type."""
    _, real = _resolve(home, path, extra_roots=extra_roots)
    if not real.is_file():
        raise FileNotFoundError('Файл не найден')
    if real.stat().st_size > MAX_PREVIEW:
        raise ValueError('Файл больше 10 МБ; откройте его в терминале')
    data = real.read_bytes()
    kind = preview_type(data)
    if not kind:
        raise ValueError('Просмотр доступен для PNG, JPEG, WebP, GIF и PDF')
    return {'path': str(real), 'type': kind, 'size': len(data), 'data': base64.b64encode(data).decode('ascii')}


def read_download(home, path, extra_roots=()):
    """Any reachable file, as bytes for a download (served as an attachment, never shown inline)."""
    _, real = _resolve(home, path, extra_roots=extra_roots)
    if not real.is_file():
        raise FileNotFoundError('Файл не найден')
    if real.stat().st_size > MAX_DOWNLOAD:
        raise ValueError('Файл больше 40 МБ; скачайте его другим способом')
    with open(real, 'rb') as stream:
        data = stream.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError('Файл больше 40 МБ; скачайте его другим способом')
    return real.name, data


def make_dir(home, path, extra_roots=()):
    """Create a new folder anywhere outside ~/.config/cc-panel."""
    _, real = _resolve(home, path, extra_roots=extra_roots)
    if not real.parent.is_dir():
        raise FileNotFoundError('Родительская папка не найдена')
    if real.exists() or os.path.lexists(real):
        raise FileExistsError('Такая папка или файл уже есть')
    real.mkdir()
    return {'path': str(real)}


def save_text(home, path, content, expected, extra_roots=()):
    """expected: hash from read_text, or None to create a new file that must not exist yet."""
    if not isinstance(content, str):
        raise ValueError('Неверное содержимое файла')
    data = content.encode('utf-8')
    if len(data) > MAX_TEXT:
        raise ValueError('Файл больше 1 МБ')
    _, real = _resolve(home, path, extra_roots=extra_roots)
    with _save_lock(real):
        return _save_text(real, data, expected)


def _save_text(real, data, expected):
    if not real.parent.is_dir():
        raise FileNotFoundError('Папка не найдена')
    exists = real.exists()
    if expected is None and exists:
        raise FileExistsError('Такой файл уже есть; откройте его, чтобы изменить')
    if expected is not None:
        if not real.is_file():
            raise FileNotFoundError('Файл не найден')
        if digest(real.read_bytes()) != expected:
            raise FileExistsError('Файл изменился после открытия; откройте его заново')
    mode = stat.S_IMODE(real.stat().st_mode) if exists else 0o600
    fd, temporary = tempfile.mkstemp(prefix='.agent-deck-', dir=real.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.chmod(temporary, mode)
        os.replace(temporary, real)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {'path': str(real), 'hash': digest(data), 'size': len(data)}
