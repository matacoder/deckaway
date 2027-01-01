"""Where a task is done: a work tree of its own, or a free one of the project's fixed pool, given back afterwards.

A fixed tree belongs to the project and to whoever works there: it is taken only when it is clean, has no commits
of its own and nobody's terminal is in it, and it is left as it was. The work itself stays in `deckaway/task-N`;
what a cancelled task had written is kept under `refs/deckaway/parked/N`, and code put aside while its task is planned
again under `refs/deckaway/aside/N`, both on no branch.
"""
import hashlib
from pathlib import Path
import subprocess

from . import controller_windows as windows
from .controller_runs import git

EMPTY = {'trees': [], 'base': '', 'show': '', 'card': '', 'note': '', 'commit': '', 'ship': '', 'setup': '', 'each': '', 'checks': '', 'auto': ''}
COMMIT = 'git add -A && git commit -q -F -'


def checked(given):
    """A repository's settings: its fixed trees, the branch work starts from, and the project's own commands."""
    values = {**EMPTY, **{name: given[name] for name in EMPTY if name in given}}
    trees = values.pop('trees')
    if not isinstance(trees, list) or len(trees) > 20 or not all(isinstance(tree, str) and 0 < len(tree.strip()) <= 1000 for tree in trees):
        raise ValueError('Проверьте список рабочих деревьев')
    if not all(isinstance(value, str) and len(value) <= 2000 for value in values.values()):
        raise ValueError('Слишком длинный текст')
    values['each'] = 'yes' if values['each'].strip() == 'yes' else ''
    if values['base'].strip().startswith('-'):
        raise ValueError('Проверьте название ветки')
    return {'trees': [tree.strip() for tree in trees], **{name: value.strip() for name, value in values.items()}}


def fetch(repo, base):
    """`origin/main` is asked from its remote first; a local branch as it is."""
    remote = base.partition('/')[0]
    if '/' in base and remote in git(repo, 'remote').split():
        git(repo, 'fetch', '-q', remote, timeout=180)


def marker(own, tree):
    return own.parent.parent / 'unprepared' / hashlib.sha256((windows.path_key(tree) if windows.native() else str(tree)).encode()).hexdigest()


def registered(path):
    records = {}
    for block in git(path, 'worktree', 'list', '--porcelain').split('\n\n'):
        fields = dict(line.partition(' ')[::2] for line in block.split('\n') if line)
        if 'worktree' in fields:
            records[Path(fields['worktree']).resolve()] = fields
    return records


def in_progress(admin):
    return any((admin / name).exists() for name in ('index.lock', 'HEAD.lock', 'MERGE_HEAD', 'CHERRY_PICK_HEAD',
                                                     'REVERT_HEAD', 'rebase-apply', 'rebase-merge', 'sequencer', 'BISECT_START'))


def inspect_tree(path, tree, record, base, taken, terminals):
    if (any(tree == Path(name) for name in taken) if windows.native() else str(tree) in taken):
        return 'busy'
    if any(tree == folder or tree in folder.parents for folder in terminals):
        return 'terminal'
    if tree == path or '.git' in tree.parts:
        return 'folder'
    if 'locked' in record:
        return 'locked'
    try:
        tree.lstat()
    except FileNotFoundError:
        if path not in tree.parents and not tree.parent.is_dir():
            return 'unavailable'
        if record:
            # Git keeps the index and HEAD even when the checkout is gone.
            if not record.get('HEAD') or git(path, 'rev-list', '--count', base + '..' + record['HEAD']).strip() != '0':
                return 'unpushed'
            admin = Path(git(path, 'rev-parse', '--path-format=absolute', '--git-common-dir').strip()) / 'worktrees'
            entry = next((d for d in admin.iterdir() if windows.admin_matches((d / 'gitdir').read_text(**windows.text_options()).rstrip('\n'), tree / '.git')), None)
            if not entry or not (entry / 'index').is_file() or in_progress(entry):
                return 'git'
            args = ('--git-dir=' + str(entry), '--work-tree=' + str(path))
            if git(path, *args, 'diff-index', '--cached', '--name-only', record['HEAD']):
                return 'dirty'
            # Branch reflogs are shared. Only this checkout's HEAD history disappears with its entry.
            heads = git(path, *args, 'reflog', 'show', '--format=%H', 'HEAD').splitlines()
            for start in range(0, len(heads), 256):
                if git(path, 'rev-list', '-1', *heads[start:start + 256], '--not', '--branches', '--tags', '--remotes').strip():
                    return 'unpushed'
        return 'missing'
    if not record or not (tree / '.git').is_file() or windows.linked(tree / '.git'):
        return 'folder'
    if not Path(git(tree, 'rev-parse', '--path-format=absolute', '--git-common-dir').strip()).samefile(
            git(path, 'rev-parse', '--path-format=absolute', '--git-common-dir').strip()):
        return 'folder'
    admin = Path(git(tree, 'rev-parse', '--absolute-git-dir').strip())
    if not (admin / 'gitdir').is_file() or Path((admin / 'gitdir').read_text(**windows.text_options()).rstrip('\n')).resolve() != tree / '.git':
        return 'folder'
    if in_progress(admin) or git(tree, 'status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none'):
        return 'dirty'
    if git(tree, 'rev-list', '--count', f'{base}..HEAD').strip() != '0':
        return 'unpushed'
    return 'ready'


def pool(path, names, base, own, taken, terminals, wait, refresh=None):
    taken = {str(Path(name).resolve()) for name in taken if name}
    records = registered(path)
    folders = [Path(p).resolve() for p in terminals]
    blocked, busy, options = [], False, []
    for name in names:
        tree = Path(name)
        try:
            tree = (path / tree.expanduser()).resolve()
            if any(parent in records and parent != path for parent in tree.parents):
                state = 'folder'
            else:
                state = inspect_tree(path, tree, records.get(tree, {}), base, taken, folders)
                if state == 'ready' and marker(own, tree).exists():
                    state = 'setup'
        except OSError:
            state = 'unavailable'
        except (ValueError, RuntimeError, subprocess.SubprocessError):
            state = 'git'
        if state == 'busy':
            busy = True
        elif state in ('ready', 'setup', 'missing'):
            options.append((state, tree))
        else:
            blocked.append(dict(name=tree.name, path=str(tree), reason=state))
    if refresh and (options or any(row['reason'] == 'unpushed' for row in blocked)):
        fetch(path, refresh)
        base = git(path, 'rev-parse', '--verify', f'{refresh}^{{commit}}').strip()
        return pool(path, names, base, own, taken, terminals, wait)
    for state, tree in sorted(options, key=lambda pair: ('ready', 'setup', 'missing').index(pair[0])):
        try:
            if state == 'missing':
                flag = marker(own, tree)
                flag.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                flag.touch(mode=0o600)
                if path in tree.parents:
                    tree.parent.mkdir(parents=True, exist_ok=True)
                if tree.exists() or windows.linked(tree):
                    raise FileExistsError
                force = ['-f'] if tree in records else []
                git(path, 'worktree', 'add', '--detach', *force, str(tree), base, timeout=300)
            else:
                git(tree, 'merge', '-q', '--ff-only', '--no-overwrite-ignore', base, timeout=300)
            return tree, base
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            blocked.append(dict(name=tree.name, path=str(tree), reason='unavailable' if isinstance(error, OSError) else 'git'))
    if wait is not None:
        wait.update(blocked=blocked, stuck=not busy)


def check_setup_head(tree, base):
    if Path(git(tree, 'rev-parse', '--show-toplevel').strip()).resolve() != Path(tree).resolve() or git(tree, 'rev-parse', 'HEAD').strip() != base:
        raise ValueError('Проверьте рабочую копию')


def refresh_setup(repo, tree, base, local=False):
    """Retry from the current main branch without overwriting ignored local settings."""
    path, branch = repo['path'], repo['settings']['base'] or 'HEAD'
    fetch(path, branch)
    new = git(path, 'rev-parse', '--verify', f'{branch}^{{commit}}').strip()
    if new != base:
        if local:
            # The owner's branch can have moved sideways. Only move the clean
            # preparation checkout, never reset a branch in the owner's folder.
            git(tree, 'checkout', '-q', '--detach', '--no-overwrite-ignore', new, timeout=300)
        else:
            git(tree, 'merge', '-q', '--ff-only', '--no-overwrite-ignore', new, timeout=300)
        check_setup_head(tree, new)
    return new


def clean_setup(tree, base):
    """Only clean a previously clean checkout. Never stage generated credentials."""
    check_setup_head(tree, base)
    git(tree, 'reset', '-q', '--hard', base)
    removed = git(tree, 'ls-files', '--others', '--exclude-standard', '-z').split('\0')
    git(tree, 'clean', '-fdq')
    if git(tree, 'status', '--porcelain', '--untracked-files=all'):
        raise ValueError('В рабочем дереве осталось несохранённое')
    return ', '.join(filter(None, removed[:10]))[:500]


def needs_setup(repo, own, tree):
    if tree == own:
        return bool(repo['settings'].get('each') and repo['settings']['setup'])
    return marker(own, tree).exists()


def take(repo, own, branch, taken, terminals, wait=None):
    """(tree, the commit the task starts from), or None while every fixed tree is busy."""
    settings, path = repo['settings'], Path(repo['path'])
    if not settings['trees']:
        if settings['base']:
            fetch(path, settings['base'])
        if not own.exists():
            own.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            git(path, 'worktree', 'add', '-b', branch, str(own), settings['base'] or 'HEAD', timeout=300)
        return own, git(own, 'rev-parse', 'HEAD').strip()
    base = git(path, 'rev-parse', '--verify', 'HEAD^{commit}').strip()
    return pool(path.resolve(), settings['trees'], base, own, taken, terminals, wait, settings['base'])



def reopen(repo, own, branch, taken, terminals, wait=None):
    """A tree holding a finished task's branch again, for its rollout; None while every fixed tree is busy."""
    path = Path(repo['path'])
    if not repo['settings']['trees']:
        if not own.exists():
            git(path, 'worktree', 'add', str(own), branch, timeout=300)
        return own, git(own, 'rev-parse', 'HEAD').strip()
    place = take(repo, own, branch, taken, terminals, wait)
    if place and not marker(own, place[0]).exists():
        git(place[0], 'reset', '-q', '--hard', branch)
    return place


def refit(repo, tree, task):
    """The task's work laid over the branch as it is now -> (the new start, files with conflict marks). Nothing is committed."""
    tree, base, path = Path(tree), repo['settings']['base'], repo['path']
    if base:
        fetch(path, base)
    work, new = git(tree, 'rev-parse', 'HEAD').strip(), git(path, 'rev-parse', '--verify', f"{base or 'HEAD'}^{{commit}}").strip()
    git(tree, 'update-ref', f'refs/deckaway/parked/{task}', work)
    return new, laid(tree, new, work)


def laid(tree, new, work):
    """`work`, a commit, over the start `new` -> files with conflict marks. When git cannot do it at all, nothing has changed."""
    before, dirty = git(tree, 'rev-parse', 'HEAD').strip(), git(tree, 'status', '--porcelain').strip()
    git(tree, 'reset', '-q', '--hard', new)
    try:
        git(tree, '-c', 'merge.ff=true', 'merge', '-q', '--squash', work, timeout=300)
    except (ValueError, OSError, subprocess.SubprocessError):
        if conflicts := git(tree, 'diff', '--name-only', '--diff-filter=U').split('\n')[:-1]:
            return conflicts
        git(tree, 'reset', '-q', '--hard', before)
        if dirty:
            lay(tree, work)
        raise
    return []


def newest(repo, base):
    """The main branch as it is now, None when it cannot be told or is no continuation of `base`."""
    branch, path = repo['settings']['base'], repo['path']
    if not branch:
        return None
    try:
        fetch(path, branch)
        new = git(path, 'rev-parse', '--verify', f'{branch}^{{commit}}').strip()
        return new if git(path, 'merge-base', base, new).strip() == base else None
    except (ValueError, OSError, subprocess.SubprocessError):  # No network: the work goes on from where it is, the rollout looks again.
        return None


def freshen(repo, tree, base):
    """A tree nothing was written in yet moves to the main branch as it is now -> its new start."""
    if git(tree, 'status', '--porcelain').strip() or git(tree, 'rev-parse', 'HEAD').strip() != base:
        return base
    new = newest(repo, base)
    if new and new != base:
        git(tree, 'reset', '-q', '--hard', new)
    return new or base


def follow(repo, tree, base, task, remember=None):
    """What was written, not committed yet, laid over the main branch as it is now -> (its new start, files with conflict marks)."""
    new = newest(repo, base)
    if not new or new == base or git(tree, 'rev-parse', 'HEAD').strip() != base:
        return base, []
    work = keep(tree, base, f'refs/deckaway/parked/{task}')
    if remember:
        remember(new)
    return new, laid(tree, new, work)


def uncommit(repo, tree):
    """The rollout found the committed work wrong: it is in the tree again, over the main branch it was laid on -> that start."""
    start = git(tree, 'merge-base', 'HEAD', repo['settings']['base']).strip()
    git(tree, 'reset', '-q', '--soft', start)
    return start


def give_back(repo, tree, base, branch):
    """After the commit. The branch keeps the work; a fixed tree returns to where the task found it."""
    tree = Path(tree)
    if not tree.exists():
        return
    if not repo['settings']['trees']:
        git(repo['path'], 'worktree', 'remove', str(tree), check=False, timeout=120)  # Git refuses one with anything unsaved.
        return
    if git(tree, 'status', '--porcelain').strip():
        raise ValueError('В рабочем дереве осталось несохранённое')
    git(tree, 'branch', '-f', branch, 'HEAD')
    git(tree, 'reset', '-q', '--hard', base)


def park(repo, tree, base, task):
    """A cancelled task leaves its fixed tree clean; what was written stays reachable in Git."""
    if not repo['settings']['trees'] or not Path(tree).exists():
        return
    keep(tree, base, f'refs/deckaway/parked/{task}')
    git(tree, 'reset', '-q', '--hard', base)


def release(repo, tree, base, own, branch, task):
    """The task goes to another repository: nothing of it stays here but what was written, under `refs/deckaway/parked`.
    Its own copy leaves with its branch, or choosing this repository again would fail. Can be repeated."""
    tree = Path(tree)
    if tree.exists():
        keep(tree, base, f'refs/deckaway/parked/{task}')
        if tree != Path(own):
            git(tree, 'reset', '-q', '--hard', base)
            return
        git(repo['path'], 'worktree', 'remove', '--force', str(tree), check=False, timeout=120)
        if tree.exists():
            raise ValueError('Не получилось убрать рабочую копию')
    if tree == Path(own):
        if tree.resolve() in registered(repo['path']):
            git(repo['path'], 'worktree', 'remove', str(tree.resolve()))
        git(repo['path'], 'branch', '-D', branch, check=False)


def keep(tree, base, ref):
    """Everything written since `base`, new and deleted files too, as one commit under `ref`, on no branch -> it, '' when
    nothing was written. The tree itself stays as it is."""
    git(tree, 'add', '-A')
    if not git(tree, 'diff', '--cached', '--name-only', base).strip():
        return ''
    kept = git(tree, 'commit-tree', git(tree, 'write-tree').strip(), '-p', base, '-m', f'Unfinished DeckAway task {ref.rpartition("/")[2]}').strip()
    git(tree, 'update-ref', ref, kept)
    return kept


def lay(tree, kept):
    """What `keep` took is in the tree again, uncommitted, over a clean start."""
    git(tree, 'read-tree', '--reset', '-u', kept)


def written(tree, base, kept):
    """What a kept commit changes, as a diff."""
    return git(tree, 'diff', base, kept)


def undo(tree, base):
    """What the maker of a mockup changed in the project itself is not wanted."""
    git(tree, 'add', '-A')
    git(tree, 'reset', '-q', '--hard', base)


def change(tree, base):
    """(diff, "3 files changed, ...", the exact content as one hash) against the start, new files included."""
    git(tree, 'add', '-A')
    return git(tree, 'diff', '--cached', base), git(tree, 'diff', '--cached', '--shortstat', base).strip(), git(tree, 'write-tree').strip()
