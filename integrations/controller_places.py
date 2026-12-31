"""Where a task is done: a work tree of its own, or a free one of the project's fixed pool, given back afterwards.

A fixed tree belongs to the project and to whoever works there: it is taken only when it is clean, has no commits
of its own and nobody's terminal is in it, and it is left as it was. The work itself stays in `deckaway/task-N`;
what a cancelled task had written is kept under `refs/deckaway/parked/N`, and code put aside while its task is planned
again under `refs/deckaway/aside/N`, both on no branch.
"""
from pathlib import Path
import subprocess

from .controller_runs import git

EMPTY = {'trees': [], 'base': '', 'show': '', 'card': '', 'note': '', 'commit': '', 'ship': '', 'setup': '', 'checks': '', 'auto': ''}
COMMIT = 'git add -A && git commit -q -F -'


def checked(given):
    """A repository's settings: its fixed trees, the branch work starts from, and the project's own commands."""
    values = {**EMPTY, **{name: given[name] for name in EMPTY if name in given}}
    trees = values.pop('trees')
    if not isinstance(trees, list) or len(trees) > 20 or not all(isinstance(tree, str) and 0 < len(tree.strip()) <= 1000 for tree in trees):
        raise ValueError('Проверьте список рабочих деревьев')
    if not all(isinstance(value, str) and len(value) <= 2000 for value in values.values()):
        raise ValueError('Слишком длинный текст')
    if values['base'].strip().startswith('-'):
        raise ValueError('Проверьте название ветки')
    return {'trees': [tree.strip() for tree in trees], **{name: value.strip() for name, value in values.items()}}


def fetch(repo, base):
    """`origin/main` is asked from its remote first; a local branch as it is."""
    remote = base.partition('/')[0]
    if '/' in base and remote in git(repo, 'remote').split():
        git(repo, 'fetch', '-q', remote, timeout=180)


def free(tree, base, taken, terminals):
    if str(tree) in taken or not (tree / '.git').exists() or any(Path(path) == tree or tree in Path(path).parents for path in terminals):
        return False
    try:
        return not git(tree, 'status', '--porcelain').strip() and git(tree, 'rev-list', '--count', f'{base}..HEAD').strip() == '0'
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def take(repo, own, branch, taken, terminals):
    """(tree, the commit the task starts from), or None while every fixed tree is busy."""
    settings, path = repo['settings'], Path(repo['path'])
    if not settings['trees']:
        if settings['base']:
            fetch(path, settings['base'])
        if not own.exists():
            own.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            git(path, 'worktree', 'add', '-b', branch, str(own), settings['base'] or 'HEAD', timeout=300)
        return own, git(own, 'rev-parse', 'HEAD').strip()
    base = None
    for name in settings['trees']:
        tree = (path / Path(name).expanduser()).resolve()
        if tree == path.resolve() or not free(tree, base or 'HEAD', taken, terminals):
            continue
        if base is None:
            if settings['base']:
                fetch(path, settings['base'])
            ref = settings['base'] or 'HEAD'
            base = git(path, 'rev-parse', '--verify', f'{ref}^{{commit}}').strip()
            if not free(tree, base, taken, terminals):
                continue
        git(tree, 'merge', '-q', '--ff-only', base, timeout=300)
        return tree, base
    return None


def reopen(repo, own, branch, taken, terminals):
    """A tree holding a finished task's branch again, for its rollout; None while every fixed tree is busy."""
    path = Path(repo['path'])
    if not repo['settings']['trees']:
        if not own.exists():
            git(path, 'worktree', 'add', str(own), branch, timeout=300)
        return own, git(own, 'rev-parse', 'HEAD').strip()
    if place := take(repo, own, branch, taken, terminals):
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
        git(repo['path'], 'worktree', 'prune')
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
