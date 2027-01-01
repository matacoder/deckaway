"""Bounded local inventory and paged GitHub metadata. No clone or fetch."""
import json
from pathlib import Path
import re
import subprocess

from . import controller_windows as windows
from . import controller_prepare as prep


class UnsafeRoot(PermissionError):
    pass


def folders(roots, limit=5000, missed=None):
    home = Path.home().resolve()
    seen = set()
    missed = set() if missed is None else missed
    unsafe = False
    for index, root in enumerate(roots):
        root = Path(root).resolve()
        if root == home or root in home.parents:
            unsafe |= index == 0
            continue
        if (root / '.git').exists():
            missed.add(root)
            continue
        queue = [(root, 0)]
        while queue:
            parent, depth = queue.pop()
            try:
                children = parent.iterdir()
                for path in children:
                    if path.name.startswith('.') or path.name == 'node_modules' or path in seen:
                        continue
                    try:
                        if windows.linked(path) or not path.is_dir():
                            continue
                        seen.add(path)
                        if len(seen) > limit:
                            missed.clear()  # The unvisited part of the tree is unknown.
                            raise OverflowError()
                        git = path / '.git'
                        if git.exists() or windows.linked(git):
                            if git.is_dir() and not windows.linked(git):
                                yield path
                        elif depth < 2:
                            queue.append((path, depth + 1))
                    except OSError:
                        missed.add(path)
            except OSError:
                missed.add(parent)
    if unsafe:
        raise UnsafeRoot()
    if missed:
        raise PermissionError()


def api(gh, route):
    try:
        result = gh('api', route)
    except FileNotFoundError:
        raise PermissionError() from None
    if result.returncode:
        if re.search(r'401|404|login|authenticate|403', result.stderr, re.I) and 'rate limit' not in result.stderr.lower():
            raise PermissionError()
        raise OSError()
    return json.loads(result.stdout)


def pages(gh, route):
    page = 1
    while True:
        rows = api(gh, f'{route}?per_page=100&page={page}')
        if not isinstance(rows, list):
            raise ValueError()
        yield from rows
        if len(rows) < 100:
            return
        page += 1


def metadata(row):
    return dict(name=prep.slug(row['full_name']), github=str(int(row['id'])), about=(row.get('description') or '')[:300],
                private=row.get('private') is not False, archived=bool(row.get('archived')), fork=bool(row.get('fork')),
                organization=row.get('owner', {}).get('type') == 'Organization')


def references(path):
    try:
        lines = prep.places.git(path, 'grep', '--no-textconv', '-IhoiE', r'github\.com[:/][a-z0-9-]+/[a-z0-9_.-]+', 'HEAD', check=False)
        return {line[11:].lower().removesuffix('.git') for line in lines.splitlines()}
    except (OSError, ValueError, subprocess.SubprocessError):
        return set()
