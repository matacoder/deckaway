"""A project out of a GitHub repository in one tap: found or cloned, prepared, and its checks tried on a clean copy.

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
from .controller_rules import branch, checked, clean

STEPS = ('clone', 'setup', 'trial')
TEXTS = {'name': 60, 'about': 300, 'checks': 500, 'memory': 12000}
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


def place(root, name):
    """(folder, whether the clone is there already). A folder of another project is never touched."""
    root = Path(root)
    try:
        beside = sorted(path for path in root.iterdir() if path.is_dir())
    except OSError:
        beside = []
    if found := next((path for path in beside if origin(path) == name.lower()), None):
        return found, True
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


def offer(gh, root, name):
    """What the page shows before anything is downloaded."""
    name = slug(name)
    found = gh('api', f'repos/{name}', '--jq', '.default_branch')
    if found.returncode:
        raise ValueError('GitHub не открыл этот репозиторий')
    file = gh('api', '-H', 'Accept: application/vnd.github.raw', f'repos/{name}/contents/.deckaway/project.json')
    if file.returncode and '404' not in file.stderr:
        raise ValueError('GitHub не ответил, попробуйте ещё раз')
    texts, settings = described('' if file.returncode else file.stdout)
    folder, there = place(root, name)
    settings['base'] = settings['base'] or 'origin/' + found.stdout.strip()
    return {'repo': name, 'folder': str(folder), 'there': there, 'described': not file.returncode, **texts, 'name': texts['name'] or name.partition('/')[2], 'settings': settings}


class Prepare:
    """The part of the controller that makes a project ready for its first task."""

    def prepare(self, d, root):
        name, title = slug(d.get('git')), clean(d.get('name'), 60, 'Название проекта')
        settings, own = checked(d.get('settings') if isinstance(d.get('settings'), dict) else {}), places.checked(d.get('repo') if isinstance(d.get('repo'), dict) else {})
        with self.lock:
            folder, _ = place(root, name)
            if any(row['path'] == str(folder) and not row['deck'] for row in self.store.rows('SELECT path, deck FROM repos')):
                raise ValueError('Этот репозиторий уже в проекте')
            Path(root).mkdir(parents=True, exist_ok=True)
            project = self.save_project({'name': title, 'settings': settings})['id']
            repo = self.store.add('repos', project=project, name=folder.name, deck='', path=str(folder), note=str(d.get('about') or '')[:300], settings=own)
            # `base` is there from the start: an answer then goes on with the step instead of queueing the task.
            self.store.add('tasks', project=project, repo=repo, title=self.tr('Подготовка проекта'), body='', state='running', stage='clone', start_after=self.clock(),
                           created=self.clock(), started=self.clock(), data={'prepare': True, 'base': 'HEAD', 'git': f'https://github.com/{name}.git'})
        return {'id': project}

    def prepare_again(self, task):
        if not task['data'].get('prepare') or not self.store.move(task['id'], ('cancelled',), 'running', stage='clone', finished=None):
            raise ValueError('Состояние задачи уже изменилось')
        self.store.update('tasks', task['id'], data={name: task['data'][name] for name in ('prepare', 'git')} | {'base': 'HEAD'})

    def preparing(self, project):
        """Nothing else begins in a project that is not ready yet."""
        return any(row['data'].get('prepare') for row in self.store.rows("SELECT data FROM tasks WHERE project=? AND state IN ('running', 'asks')", project['id']))

    def prepare_step(self, project, task):
        """The command of a step, or '' when the project has none for it."""
        repo, data = self.store.one('repos', task['repo']), task['data']
        if task['stage'] == 'clone':
            data['folder'] = repo['path']
            return CLONE, str(Path(repo['path']).parent)
        if not data.get('tree'):
            found = places.take(repo, self.runs.tree(task['id']), branch(task['id']), self.held(), self.runs.terminals())
            if found is None:
                raise ValueError('Все рабочие деревья заняты')
            data.update(tree=str(found[0]), base=found[1])
            self.store.update('tasks', task['id'], data=data)
        return repo['settings']['setup'] if task['stage'] == 'setup' else self.store.settings(project)['checks'], data['tree']

    def prepared(self, project, task, run, code, output):
        stage, data = run['stage'], {**task['data'], 'run': None}
        tail = (output + '\n' + self.runs.text(run['id'], 'err')).strip()[-3000:]
        self.store.update('runs', run['id'], state='ok' if code == 0 else 'failed', finished=self.clock(),
                          report={'summary': (tail.splitlines() or [''])[-1][:300], 'notes': [tail or f'exit {code}'] if code != 0 else []})
        task = {**task, 'data': data}
        if code != 0:
            words = {'clone': 'Не получилось скачать репозиторий.', 'setup': 'Команда подготовки не прошла.', 'trial': 'Проверки не проходят на чистой копии проекта.'}[stage]
            # The preparation may be what the checks lacked.
            return self.ask({**task, 'stage': 'setup' if stage == 'trial' else stage}, self.tr(words) + f'\n{tail[-600:]}')
        self.store.update('tasks', task['id'], data=data)
        return self.next_step(project, task)

    def next_step(self, project, task):
        if task['stage'] != STEPS[-1]:
            return self.enter(project, task, STEPS[STEPS.index(task['stage']) + 1])
        repo, data = self.store.one('repos', task['repo']), task['data']
        places.give_back(repo, data['tree'], data['base'], branch(task['id']))
        try:
            places.git(repo['path'], 'branch', '-d', branch(task['id']), check=False)  # Nothing was written in it.
        except (OSError, subprocess.SubprocessError):
            pass
        if self.store.move(task['id'], ('running',), 'done', finished=self.clock()):
            checks = self.store.settings(project)['checks']
            self.tell(task, self.tr('Проект готов: проверки проходят на чистой копии. Напишите, что должно измениться.' if checks else 'Проект скачан, но команды проверки нет: задайте её в настройках проекта.'))
