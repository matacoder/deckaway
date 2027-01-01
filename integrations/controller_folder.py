"""Private project folders. The same file is the isolated, local-only ship command."""
import ctypes
import errno
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unicodedata

# These files also run by absolute path with -I. Load only their installed sibling.
if __package__:
    from . import controller_windows as windows
else:
    import importlib.util
    _spec = importlib.util.spec_from_file_location('deckaway_controller_windows', Path(__file__).with_name('controller_windows.py'))
    windows = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(windows)


def reserve(db, project):
    from .controller_places import checked
    row = db.execute("SELECT id FROM repos WHERE project=? AND own<>''", (project,)).fetchone()
    if row:
        return row[0]
    mark = db.execute("SELECT value FROM facts WHERE name='mark'").fetchone()[0]
    name = db.execute('SELECT name FROM projects WHERE id=?', (project,)).fetchone()[0]
    return db.execute("""INSERT INTO repos(project,name,deck,path,note,settings,own)
                         VALUES(?,?,'','','',?,?)""",
                      (project, name, json.dumps(checked({'auto': 'yes', 'base': 'main'})), f'{mark}.{project}')).lastrowid


def git(path, *args, optional=False, raw=False):
    result = subprocess.run(windows.git_argv('-c', 'core.hooksPath=/dev/null', '-c', 'core.quotePath=false', *args),
                            cwd=path, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=60, **windows.options())
    if result.returncode and not (optional and result.returncode == 1):
        raise ValueError(result.stderr.strip() or str(path))
    return result.stdout if raw else result.stdout.strip()


def owned(path, mark):
    return (path.resolve() == path and not windows.linked(path) and (path / '.git').is_dir() and not windows.linked(path / '.git')
            and git(path, 'config', '--local', '--get', 'deckaway.owner', optional=True) == mark)


def exclude_metadata(path):
    info = path / '.git/info'
    exclude = info / 'exclude'
    if windows.linked(info) or windows.linked(exclude):
        raise ValueError(str(exclude))
    info.mkdir(exist_ok=True)
    with exclude.open('a+b') as file:
        file.seek(0)
        existing = file.read().splitlines()
        missing = [line for line in (b'.DS_Store', b'._*', b'Thumbs.db', b'desktop.ini') if line not in existing]
        if missing:
            file.write(b'\n' + b'\n'.join(missing) + b'\n')


def publish(source, target):
    try:
        rename_exclusive(source, target)
    except OSError as error:
        if error.errno not in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
        # Reserve the name exclusively even where exclusive rename is unavailable.
        target.mkdir(mode=0o700)
        try:
            (Path(source) / '.git').rename(target / '.git')
        except OSError:
            try:
                target.rmdir()
            except OSError:
                pass
            raise


def rename_exclusive(source, target):
    if windows.native():
        # Windows rename is exclusive even for an empty destination directory.
        os.rename(source, target)
        return
    # rename() alone may replace an empty directory created by someone else.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        result = libc.renamex_np(os.fsencode(source), os.fsencode(target), 4)  # RENAME_EXCL
    elif hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1)  # RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOSYS, str(target))
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


def prepare(store, repo, root):
    root = Path(root).expanduser().resolve()
    if windows.native():
        windows.shell()
    cleaned = ''.join(' ' if char in '/\\' or unicodedata.category(char).startswith('C') else char for char in repo['name'])
    if windows.native():
        cleaned = windows.folder_name(cleaned)
    name = cleaned.strip().lstrip('.- ')[:60] or f"project-{repo['project']}"
    if not repo['path']:
        root.mkdir(parents=True, exist_ok=True)
        path, n = root / name, 1
        while os.path.lexists(path) or store.rows('SELECT id FROM repos WHERE path=?', str(path)):
            n += 1
            path = root / f'{name} ({n})'
        repo['path'] = str(path)
        store.update('repos', repo['id'], path=str(path))
    path = Path(repo['path'])
    if path.parent.resolve() != path.parent:
        raise ValueError(str(path.parent))
    if os.path.lexists(path):
        if not owned(path, repo['own']):
            raise ValueError(str(path))
        exclude_metadata(path)
    else:
        with tempfile.TemporaryDirectory(dir=path.parent, prefix='.deckaway-') as tmp:
            git(tmp, 'init', '-q', '-b', 'main', '--template=')
            for key, default in [('user.name', 'DeckAway'), ('user.email', 'deckaway@localhost')]:
                if not git(tmp, 'config', '--get', key, optional=True):
                    git(tmp, 'config', '--local', key, default)
            git(tmp, 'config', '--local', 'deckaway.owner', repo['own'])
            exclude_metadata(Path(tmp))
            git(tmp, 'commit', '--no-gpg-sign', '--allow-empty', '-qm', 'Create project folder')
            try:
                publish(tmp, path)
            except FileExistsError:
                # The name was taken after reservation. Retry with a fresh name.
                store.update('repos', repo['id'], path='')
                raise
    refresh(store, repo)


def refresh(store, repo):
    command = shlex.join([windows.python() if windows.native() else sys.executable, '-I', str(Path(__file__).resolve()), repo['path'], repo['own']])
    if command != repo['settings']['ship']:
        repo['settings']['ship'] = command
        store.update('repos', repo['id'], settings=repo['settings'])


class DirtyFolder(ValueError):
    pass


def save(path, mark):
    if not owned(path, mark) or git(path, 'symbolic-ref', 'HEAD') != 'refs/heads/main':
        raise ValueError(f'{path} (main)')
    for operation in ('index.lock', 'HEAD.lock', 'MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD',
                      'rebase-merge', 'rebase-apply', 'sequencer', 'BISECT_LOG', 'refs/heads/main.lock'):
        if (path / '.git' / operation).exists():
            raise ValueError(operation)
    changes = git(path, '--no-optional-locks', 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', '--ignore-submodules=none', raw=True)
    if changes:
        names = [entry[3:] for entry in changes.rstrip('\0').split('\0')]
        raise DirtyFolder('\n'.join(names)[:700])
    commit = git('.', 'rev-parse', 'HEAD')
    head = git(path, 'rev-parse', 'HEAD')
    base = git(path, 'merge-base', head, commit)
    if base == commit:
        return 0
    if base != head:
        return 75
    git(path, 'merge', '--ff-only', '--no-overwrite-ignore', commit)
    return 0


if __name__ == '__main__':
    windows.speak_utf8()
    try:
        sys.exit(save(Path(sys.argv[1]), sys.argv[2]))
    except DirtyFolder as error:
        print('DECKAWAY_FILES', sys.argv[1], error, sep='\n')
        sys.exit(78)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(sys.argv[1], error)
        sys.exit(78)
