"""A repository joins a project in one tap: found here or cloned, prepared, and its checks tried on a clean copy.

What a repository says about itself is `.deckaway/project.json` (name, about, checks, memory and the settings of
`controller_places.EMPTY`). Its commands are only shown until the owner presses the button, and what was shown is
what is kept: the file is never read again behind their back. The three steps are runs of an ordinary task, so they
have a log, survive a restart of the panel and ask the owner when something fails.
"""
import json
from pathlib import Path
import re
import subprocess

from . import controller_places as places
from .controller_rules import OPEN, branch

STEPS = ('clone', 'setup', 'trial')
TEXTS = {'name': 60, 'about': 300, 'memory': 12000}
MEMORY = 12288
CLONE = 'test -e "$DECKAWAY_FOLDER/.git" || GIT_TERMINAL_PROMPT=0 git clone -q -- "$DECKAWAY_GIT" "$DECKAWAY_FOLDER"'


def slug(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,99}/[A-Za-z0-9_.-]{1,100}', value) or value.endswith(('/.', '/..')):
        raise ValueError('Выберите репозиторий GitHub')
    return value


def origin(folder):
    """`owner/name` on GitHub of a clone, '' for anything else; reads its config only."""
    try:
        config = (Path(folder) / '.git/config').read_text(errors='replace')
    except OSError:
        return ''
    found = re.search(r'\[remote "origin"\][^\[]*?\n\s*url\s*=\s*\S*github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?\s*\n', config + '\n')
    return found[1].lower() if found else ''


def found(root):
    """Repositories lying in the projects folder, the last worked in first."""
    rows = []
    try:
        folders = [path for path in Path(root).iterdir() if not path.name.startswith('.') and (path / '.git').is_dir()]
    except OSError:
        return []
    for path in folders:
        index = path / '.git/index'
        rows.append({'name': path.name, 'path': str(path), 'github': origin(path), 'changed': int((index if index.exists() else path).stat().st_mtime)})
    return sorted(rows, key=lambda row: -row['changed'])


def start(folder):
    """The branch work starts from: what the clone's remote calls its main one, '' without a remote."""
    head = places.git(folder, 'symbolic-ref', '--short', '-q', 'refs/remotes/origin/HEAD', check=False).strip()
    known = places.git(folder, 'for-each-ref', '--format=%(refname:short)', 'refs/remotes/origin', check=False).split()
    return head or next((name for name in ('origin/main', 'origin/master') if name in known), '')


def local(root, path):
    if not any(row['path'] == path for row in found(root)):
        raise ValueError('Папка не найдена')
    return Path(path)


def place(root, name):
    """(folder, whether the clone is there already). A folder of another project is never touched."""
    root = Path(root)
    try:
        beside = sorted(path for path in root.iterdir() if path.is_dir())
    except OSError:
        beside = []
    if here := next((path for path in beside if origin(path) == name.lower()), None):
        return here, True
    for folder in (root / name.partition('/')[2], root / name.replace('/', '-')):
        if not folder.exists():
            return folder, False
    raise ValueError('Папка для этого репозитория уже занята')


def described(text):
    """What the repository's own file offers; anything of a wrong kind is left out."""
    try:
        data = json.loads(text or '{}')
    except ValueError:
        raise ValueError('Файл .deckaway/project.json в репозитории с ошибкой') from None
    data = data if isinstance(data, dict) else {}
    texts = {name: data[name].strip()[:limit] if isinstance(data.get(name), str) else '' for name, limit in TEXTS.items()}
    return texts, places.checked({name: data[name] for name in places.EMPTY if name in data})


def offer(gh, root, name, path=''):
    """What the page shows before anything is downloaded or run."""
    if path:
        folder = local(root, path)
        file = folder / '.deckaway/project.json'
        texts, settings = described(file.read_text(errors='replace') if file.is_file() else '')
        settings['base'] = settings['base'] or start(folder)
        return {'repo': '', 'path': path, 'folder': path, 'there': True, 'described': file.is_file(), **texts, 'name': texts['name'] or folder.name, 'settings': settings}
    name = slug(name)
    main = gh('api', f'repos/{name}', '--jq', '.default_branch')
    if main.returncode:
        raise ValueError('GitHub не открыл этот репозиторий')
    file = gh('api', '-H', 'Accept: application/vnd.github.raw', f'repos/{name}/contents/.deckaway/project.json')
    if file.returncode and '404' not in file.stderr:
        raise ValueError('GitHub не ответил, попробуйте ещё раз')
    texts, settings = described('' if file.returncode else file.stdout)
    folder, there = place(root, name)
    settings['base'] = settings['base'] or 'origin/' + main.stdout.strip()
    return {'repo': name, 'path': '', 'folder': str(folder), 'there': there, 'described': not file.returncode, **texts, 'name': texts['name'] or name.partition('/')[2], 'settings': settings}


class Prepare:
    """The part of the controller that makes a project ready for its first task."""

    def prepare(self, d, root):
        """Adds the repository to its project and begins with it; the rest of the project goes on."""
        path, own = d.get('path'), places.checked(d.get('repo') if isinstance(d.get('repo'), dict) else {})
        name = '' if path else slug(d.get('git'))
        with self.lock:
            project = self.store.one('projects', d.get('project'))
            folder = local(root, path) if path else place(root, name)[0]
            if self.store.rows("SELECT id FROM repos WHERE project=? AND deck='' AND path=?", project['id'], str(folder)):
                raise ValueError('Этот репозиторий уже в проекте')
            Path(root).mkdir(parents=True, exist_ok=True)
            self.remember(project, d.get('memory'))
            repo = self.store.add('repos', project=project['id'], name=folder.name, deck='', path=str(folder), note=str(d.get('about') or '')[:300], settings=own)
            # `base` is there from the start: an answer then goes on with the step instead of queueing the task.
            self.store.add('tasks', project=project['id'], repo=repo, title=self.tr('Подготовка: {0}').replace('{0}', folder.name), body='', state='running', stage='clone', start_after=self.clock(),
                           created=self.clock(), started=self.clock(), data={'prepare': True, 'base': 'HEAD', 'git': f'https://github.com/{name}.git' if name else str(folder)})
        return {'id': project['id']}

    def remember(self, project, text):
        """What the repository wants kept in mind joins the project's own memory, once and while there is room."""
        settings, text = self.store.settings(project), text.strip() if isinstance(text, str) else ''
        joined = '\n'.join(part for part in (settings['memory'], text) if part)
        if text and text not in settings['memory'] and len(joined.encode()) <= MEMORY:
            self.store.update('projects', project['id'], settings={**settings, 'memory': joined})

    def prepare_again(self, task):
        if not task['data'].get('prepare') or not self.store.move(task['id'], ('cancelled',), 'running', stage='clone', finished=None):
            raise ValueError('Состояние задачи уже изменилось')
        self.store.update('tasks', task['id'], data={name: task['data'][name] for name in ('prepare', 'git', 'asked') if name in task['data']} | {'base': 'HEAD'})

    def preparing(self, project):
        """Repositories that are not ready yet: nothing else begins in them."""
        rows = self.store.rows("SELECT repo, data FROM tasks WHERE project=? AND state IN ('running', 'asks')", project['id'])
        return {row['repo'] for row in rows if row['data'].get('prepare')}

    def stop_preparation(self, task):
        """Stop the command before cleanup. Leave a changed checkout for inspection."""
        data = dict(task['data'])
        run = data.pop('run', None)
        if data.get('tree') and task['state'] == 'running' and (run or task['stage'] == 'trial'):
            if run:
                self.runs.end(run)
            try:
                if data.get('setup_ref') == places.git(data['tree'], 'rev-parse', '--abbrev-ref', 'HEAD').strip():
                    places.clean_setup(data['tree'], data['base'])
            except (ValueError, OSError, subprocess.SubprocessError):
                # A different HEAD or an inaccessible folder must not prevent cancellation.
                pass
        if data.get('resume') != 'ship':
            return False
        if run:
            self.stopped(run)
        if data.pop('temporary', False):
            places.give_back(self.store.one('repos', task['repo']), data['tree'], data['base'], branch(task['id']))
        for key in ('resume', 'release_requested', 'restore_branch', 'removed_files', 'question', 'choice', 'setup_ref'):
            data.pop(key, None)
        self.store.move(task['id'], OPEN, 'done', stage='commit', start_after=0, data=data)
        return True

    def prepare_step(self, project, task):
        """The command of a step, or '' when the project has none for it."""
        repo, data = self.store.one('repos', task['repo']), task['data']
        if task['stage'] == 'clone':
            data['folder'] = repo['path']
            return CLONE, str(Path(repo['path']).parent)
        if not data.get('tree'):
            if self.capacity_wait(task, self.queue_state(project)):
                return None, None
            found = places.take(repo, self.runs.tree(task['id']), branch(task['id']), self.held(), self.runs.terminals())
            if found is None:
                self.busy_pool(task)
                return None, None
            data.update(tree=str(found[0]), base=found[1])
            self.store.update('tasks', task['id'], data=data)
        if task['stage'] == 'setup':
            # Nothing has run yet, or the owner just had the checkout while a question stood.
            # Do not erase work that appeared in the meantime.
            if places.git(data['tree'], 'status', '--porcelain', '--untracked-files=all'):
                raise ValueError(self.tr('Есть несохранённые изменения'))
            places.check_setup_head(data['tree'], data['base'])
            # A temporary rollout checkout already holds the finished task branch.
            if data.get('asked') and not (data.get('temporary') and data.get('resume') == 'ship'):
                data['base'] = places.refresh_setup(repo, data['tree'], data['base'])
                self.store.update('tasks', task['id'], data=data)
            data['setup_ref'] = places.git(data['tree'], 'rev-parse', '--abbrev-ref', 'HEAD').strip()
            self.store.update('tasks', task['id'], data=data)
            data.pop('removed_files', None)
            return repo['settings']['setup'], data['tree']
        removed = places.clean_setup(data['tree'], data['base'])
        if removed:
            data['removed_files'] = removed
            self.store.update('tasks', task['id'], data=data)
        return self.checks(project, repo), data['tree']

    def checks(self, project, repo):
        """Each repository has its own; a project from before 3.2 has one for all."""
        return repo['settings'].get('checks') or self.store.settings(project)['checks']

    def prepared(self, project, task, run, code, output):
        stage, data = run['stage'], {**task['data'], 'run': None}
        tail = (output + '\n' + self.runs.text(run['id'], 'err')).strip()[-3000:]
        self.store.update('runs', run['id'], state='ok' if code == 0 else 'failed', finished=self.clock(),
                          report={'summary': (tail.splitlines() or [''])[-1][:300], 'notes': [tail or f'exit {code}']} if code != 0 else {'summary': ''})
        task = {**task, 'data': data}
        if code != 0:
            words = {'clone': 'Не получилось скачать репозиторий.', 'setup': 'Команда подготовки не прошла.', 'trial': 'Проверки не проходят на чистой копии проекта.'}[stage]
            # The preparation may be what the checks lacked.
            if stage != 'clone':
                places.clean_setup(data['tree'], data['base'])
            question = self.tr(words) + f'\n{tail[-600:]}'
            if stage == 'trial' and data.get('removed_files'):
                question += '\n' + self.tr('При очистке удалены файлы: {0}. Добавьте нужные в .gitignore или создавайте их вне репозитория.').replace('{0}', data['removed_files'])
            return self.ask({**task, 'stage': 'setup' if stage == 'trial' else stage}, question)
        self.store.update('tasks', task['id'], data=data)
        return self.next_step(project, task)

    def next_step(self, project, task):
        if task['stage'] != STEPS[-1] and not task['data'].get('temporary'):
            return self.enter(project, task, STEPS[STEPS.index(task['stage']) + 1])
        repo, data = self.store.one('repos', task['repo']), task['data']
        places.clean_setup(data['tree'], data['base'])
        places.marker(self.runs.tree(task['id']), Path(data['tree'])).unlink(missing_ok=True)
        data.pop('removed_files', None)
        if resume := data.pop('resume', None):
            data.pop('temporary', None)
            return self.enter(project, task, resume)
        places.give_back(repo, data['tree'], data['base'], branch(task['id']))
        try:
            places.git(repo['path'], 'branch', '-d', branch(task['id']), check=False)  # Nothing was written in it.
        except (OSError, subprocess.SubprocessError):
            pass
        if self.store.move(task['id'], ('running',), 'done', finished=self.clock()):
            words = 'Репозиторий {0} готов: проверки проходят на чистой копии. Напишите, что должно измениться.' if self.checks(project, repo) else 'Репозиторий {0} добавлен, но команды проверки нет: задайте её в настройках проекта.'
            self.tell(task, self.tr(words).replace('{0}', repo['name']))
