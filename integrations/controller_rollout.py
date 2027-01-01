"""Discover a repository's release procedure once; only the program executes it."""
import json
import re
import shlex
import subprocess

from . import controller_agents as agents, controller_places as places
from . import controller_windows as windows
from .controller_runs import git
from .controller_rules import OPEN, branch

SAVED = 'Выкат для {0}: {1}. Команду можно изменить в настройках проекта.'


def valid_line(line):
    if not isinstance(line, str) or not line.strip() or len(line) > 500 or any(c in line for c in '\r\n\x00'):
        return False
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
        # Tokenize punctuation so a trailing semicolon cannot hide a prohibited push flag.
        unsafe = any('--force' in word or '--no-verify' in word or word.startswith('+') for word in words)
        force = re.search(r'\bpush\b', line) and (any(re.fullmatch(r'-[A-Za-z]*f[A-Za-z]*', word) for word in words)
                 or re.search(r"(?:^|[\s;'\"|&])-[A-Za-z]*f[A-Za-z]*(?=$|[\s;'\"|&])", line))
        return not unsafe and not force and subprocess.run(windows.shell_argv('-n'), input=line, capture_output=True, text=True, timeout=5, **windows.options()).returncode == 0
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def destination(repo):
    if repo.get('deck'):
        return None
    path, base = repo['path'], repo['settings'].get('base') or ''
    remotes = git(path, 'remote').splitlines()
    if not remotes:
        return None
    remote, slash, branch = base.partition('/')
    if slash and remote in remotes:
        return remote, branch
    branch = base or git(path, 'symbolic-ref', '--short', 'HEAD', check=False).strip()
    if branch == 'HEAD':
        branch = git(path, 'symbolic-ref', '--short', 'HEAD', check=False).strip()
    branch = branch.removeprefix('refs/heads/')
    remote = git(path, 'config', '--get', f'branch.{branch}.remote', check=False).strip()
    merge = git(path, 'config', '--get', f'branch.{branch}.merge', check=False).strip()
    if remote in remotes:
        return remote, merge.removeprefix('refs/heads/') or branch
    if 'origin' in remotes:
        if not base:
            head = git(path, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD', check=False).strip()
            branch = head.removeprefix('origin/') or branch
        if branch and (git(path, 'rev-parse', '--verify', f'{branch}^{{commit}}', check=False).strip()
                       or git(path, 'rev-parse', '--verify', f'origin/{branch}^{{commit}}', check=False).strip()):
            return 'origin', branch
    return None


def default_line(remote, branch):
    remote, ref = shlex.quote(remote), shlex.quote('refs/heads/' + branch)
    # FETCH_HEAD names precisely what was fetched, including branches containing slashes.
    return (f'git fetch -- {remote} {ref} && '
            f'{{ git rebase FETCH_HEAD || {{ git rebase --abort; exit 75; }}; }} && '
            # Only a branch that has moved on is worth fitting again; a refusal or a red hook would just repeat.
            f'{{ git push -- {remote} HEAD:{ref} || {{ git fetch -- {remote} {ref} && '
            f'git merge-base --is-ancestor FETCH_HEAD HEAD && exit 1; exit 75; }}; }}')


class Rollout:
    def rollout_remote(self, repo):
        return destination(repo)

    def rollout_ready(self, project, task):
        repo = self.store.one('repos', task['repo'])
        if repo['settings'].get('ship'):
            self.committed(project, task) if not task['data'].get('release_requested') else self.enter(project, task, 'ship')
            return True
        if not self.rollout_remote(repo):
            self.store.say(task['project'], 'event', self.tr('Выкат невозможен: у основной ветки нет удалённого репозитория'), task['id'])
            self.done(task)
            return True
        # A question or a quota wait still owns discovery; a later task must not ask another agent.
        rows = self.store.rows("SELECT id,state,data FROM tasks WHERE repo=? AND stage='rollout' AND state IN ('running','asks') ORDER BY id", task['repo'])
        if any(row['id'] != task['id'] and (row['data'].get('run') or row['state'] == 'asks') for row in rows):
            return True
        if task['data'].get('run') or task['state'] == 'asks':
            return False
        return bool(rows and rows[0]['id'] != task['id'])

    def rollout_command(self, project, task, repo):
        data = task['data']
        if task['stage'] == 'ship':
            if not repo['settings'].get('ship'):
                self.enter(project, task, 'rollout')
                return True
            if self.shipping(task):
                return True
        if data.get('restore_branch'):
            git(data['tree'], 'reset', '-q', '--hard', branch(task['id']))
            data.pop('restore_branch')
            self.store.update('tasks', task['id'], data=data)
        return False

    def rollout_finished(self, project, task, run, code, output):
        report = agents.report(agents.answer(run['agent'], output))
        if code != 0 or not isinstance(report, dict) or not isinstance(report.get('summary'), str):
            return self.failed(project, task, run, code, output)
        self.signin_worked(project['id'], run['agent'])
        question, line = report.get('question'), report.get('ship')
        if not isinstance(question, str) or not isinstance(line, str) or (line != '' and not valid_line(line)):
            return self.failed(project, task, run, code, output)
        if not question.strip():
            repo = self.store.one('repos', task['repo'])
            target = self.rollout_remote(repo)
            line = line if line.strip() else default_line(*target) if target else ''
            if not valid_line(line):
                return self.failed(project, task, run, code, output)
        self.store.update('runs', run['id'], state='ok', finished=self.clock(), report=report)
        data = {key: value for key, value in task['data'].items() if key not in ('spent', 'limit')}
        data.update(run=None, fails=0, tried=[])
        task = {**task, 'data': data}
        self.store.update('tasks', task['id'], data=data)
        if question.strip():
            return self.ask(task, question.strip()[:1000])
        self.save_rollout(task, line)
        return self.enter(project, task, 'ship') if data.get('release_requested') else self.committed(project, task)

    def save_rollout(self, task, line):
        # Owner edits take the same engine lock; reread so a slow discovery never overwrites them.
        with self.lock:
            repo = self.store.one('repos', task['repo'])
            if repo['settings'].get('ship'):
                return
            settings = json.dumps({**repo['settings'], 'ship': line, 'auto': 'yes'}, ensure_ascii=False)
            words = self.tr(SAVED).replace('{0}', repo['name']).replace('{1}', line)
            with self.store.connect() as db:
                db.execute('UPDATE repos SET settings=? WHERE id=?', (settings, repo['id']))
                db.execute("INSERT INTO messages (project,who,text,task,at,files,agent,model,asks) VALUES (?,'event',?,?,?,'[]','','','')",
                           (task['project'], words, task['id'], self.clock()))

    def rollout_repo(self, repo):
        line = repo['settings'].get('ship') or ''
        try:
            parts = shlex.split(line)
        except ValueError:
            return repo
        if len(parts) < 5 or parts[:3] != ['git', 'fetch', '--'] or not parts[4].startswith('refs/heads/'):
            return repo
        target = parts[3], parts[4].removeprefix('refs/heads/')
        if line == default_line(*target):
            # Refitting uses the saved destination even when the checkout's current branch has changed since discovery.
            return {**repo, 'settings': {**repo['settings'], 'base': '/'.join(target)}}
        return repo

    def stop_rollout(self, task):
        data = {**task['data'], 'run': None}
        if run := task['data'].get('run'):
            self.runs.stop(run)
            self.stopped(run)
        places.give_back(self.store.one('repos', task['repo']), data['tree'], data['base'], branch(task['id']))
        for key in ('release_requested', 'question', 'choice'):
            data.pop(key, None)
        self.store.move(task['id'], OPEN, 'done', stage='commit', data=data)
