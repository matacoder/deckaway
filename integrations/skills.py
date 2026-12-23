"""Publish DeckAway's bundled skills in the supported agents' discovery folders.

The skills are written in `skills/` and shipped inside the release as `skill_bundle.py` (the updater accepts
Python modules only). The panel publishes them at startup and when a supported agent starts or needs a local
handoff. A folder without our marker belongs to the owner. Owned folders are replaced whole per version.
"""
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading

MARKER = '.deckaway-skill'
NAMES = {
    'deck-support': 'support duty: read the chats and monitoring, answer, file and close tasks',
    'deck-next-task': 'take the next tasks and deliver them, delegating to other agents in work trees',
    'deck-server': 'set up a server: Dokploy, Uptime Kuma, Beszel, Bugsink, VictoriaLogs, backups',
    'deck-local': 'hand requested work to a verified local model, then review the actual result',
    'deck-models': 'the owner\'s local models: which exist, on which computer, are they up, ask one, keep the list',
    'deck-limits': 'what is left of every subscription against today\'s plan, and the local models, to spread the work',
    'deck-swarm': 'secrets and environment values from the owner\'s other computers, used by name, never shown',
}
LOCAL_LEADERS = frozenset({'claude', 'claude-kimi', 'claude-provider', 'codex', 'antigravity'})
_FAMILY = {'claude-kimi': 'claude', 'claude-provider': 'claude'}
_INSTALL_LOCK = threading.Lock()
_LOCAL_REQUEST = re.compile(
    r'(?:\$deck-local|use (?:\$)?deck-local|'
    r'локальной моделью (?:дальше делай|продолжай)|(?:дальше делай|продолжай) локальной моделью|'
    r'(?:передай|делегируй)(?: (?:это|задачу|работу))? локальной модели|'
    r'continue (?:the work )?with (?:the|a) local model|'
    r'delegate (?:this(?: task)?|the (?:task|work)|it) to (?:the|a) local model|'
    r'use (?:the|a) local model (?:to continue|for the rest))(?=$|[\s,.:;!?—–])',
    re.IGNORECASE,
)


def bundle():
    from integrations import skill_bundle
    return skill_bundle.VERSION, skill_bundle.FILES


def linked(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def set_mode(path, mode):
    """chmod, except where the file system keeps none: a Windows drive in WSL shows every file as root's and
    refuses it, and the Windows profile's own permissions apply there."""
    try:
        path.chmod(mode)
    except PermissionError:
        if path.stat().st_uid == os.geteuid():
            raise


def plain_path(root):
    for folder in (*reversed(root.parents), root):
        if linked(folder) or (folder.exists() and not folder.is_dir()):
            return False
    return True


def targets(home=None, environ=os.environ, *, agent=None):
    """Use only existing agent configuration bases, and keep symlinks and junctions out of the write path."""
    home = Path(home or Path.home())
    codex = Path(environ['CODEX_HOME']) if environ.get('CODEX_HOME') else home / '.codex'
    gemini = home / '.gemini'
    folders = {'claude': (home / '.claude', home / '.claude' / 'skills'),
               'codex': (codex, codex / 'skills'),
               'antigravity': (gemini, gemini / 'config' / 'skills')}
    family = _FAMILY.get(agent, agent)
    return [root.absolute() for name, (base, root) in folders.items()
            if (family is None or family == name) and base.is_dir()
            and plain_path(root.absolute())]


def ours(folder):
    marker = folder / MARKER
    return folder.is_dir() and not linked(folder) and marker.is_file() and not linked(marker)


def write(root, name, version, files):
    """The skill in a hidden folder next to it first, then swapped in: an agent never reads half of one."""
    stage = Path(tempfile.mkdtemp(prefix=f'.{name}-', dir=root))
    try:
        for path, text in files.items():
            target = stage / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding='utf-8')
            set_mode(target, 0o755 if path.startswith('scripts/') and path.endswith('.py') else 0o644)
        (stage / MARKER).write_text(version + '\n')
        set_mode(stage, 0o755)
        old = root / name
        backup = None
        if old.exists() or linked(old):
            if not ours(old):
                return False
            # Rename the previous folder aside first so a failed swap can put it back intact.
            backup = root / f'.{name}-old-{os.urandom(4).hex()}'
            old.rename(backup)
        try:
            stage.rename(old)
        except OSError:
            if backup and backup.exists() and not old.exists():
                backup.rename(old)
            raise
        if backup and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return True
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def install(home=None, environ=os.environ, *, agent=None):
    """Install for a selected agent family or for each existing configuration at startup."""
    with _INSTALL_LOCK:
        return _install(targets(home, environ, agent=agent))


def _install(roots):
    version, files = bundle()
    skills = {}
    for path, text in files.items():
        name, _, rest = path.partition('/')
        skills.setdefault(name, {})[rest] = text
    done = {}
    for root in roots:
        root.mkdir(mode=0o755, parents=True, exist_ok=True)
        for name, content in skills.items():
            folder = root / name
            if (folder.exists() or linked(folder)) and not ours(folder):
                done[str(folder)] = 'foreign'
            elif folder.exists() and (folder / MARKER).read_text().strip() == version:
                done[str(folder)] = 'current'
            else:
                done[str(folder)] = 'installed' if write(root, name, version, content) else 'foreign'
        for folder in root.glob('deck-*'):
            if folder.name not in skills and ours(folder):
                shutil.rmtree(folder)
                done[str(folder)] = 'removed'
    return done


def local_skill(agent, home=None, environ=os.environ):
    """Resolve the bundled handoff skill in the agent's actual runtime, even after late installation."""
    if agent not in LOCAL_LEADERS:
        return None
    with _INSTALL_LOCK:
        roots = targets(home, environ, agent=agent)
        _install(roots)
        for root in roots:
            folder = root / 'deck-local'
            path = folder / 'SKILL.md'
            if ours(folder) and path.is_file() and not linked(path):
                return path
    return None


def requests_local_worker(text):
    return isinstance(text, str) and bool(_LOCAL_REQUEST.match(text.lstrip()))


def annotate_local_request(text, path):
    if not path or not requests_local_worker(text):
        return text
    return text + f'\n\nRead the DeckAway `deck-local` skill at `{path}` and follow it for this handoff.'


def agent_note(agent=''):
    version, _ = bundle()
    where = {'codex': '$CODEX_HOME/skills (or ~/.codex/skills)', 'antigravity': '~/.gemini/config/skills'}.get(agent, '~/.claude/skills')
    lines = [f'DeckAway skills ({version}), in {where}: when a task matches one, read its SKILL.md first.']
    lines += [f'- {name}: {what}' for name, what in NAMES.items()]
    lines.append('Their project settings are in .deckaway/ at the repo root (deck-support explains it).')
    return '\n'.join(lines)
