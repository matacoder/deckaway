"""What the page shows of a controller: projects, the tasks of one with every run, pictures and logs. Only reads."""
from pathlib import Path

from . import controller_agents as agents
from .controller_rules import branch, card_number, pictures_of, takes


class View:
    def overview(self):
        counts = {}
        for row in self.store.rows("SELECT project, state, COUNT(*) AS n FROM tasks WHERE stage<>'merged' GROUP BY project, state"):
            counts.setdefault(row['project'], {})[row['state']] = row['n']
        # What a list or the board says about a project: the task that waits for the owner, else the one worked on.
        now = {}
        for row in self.store.rows("SELECT project, title, stage, state, data FROM tasks WHERE state IN ('asks', 'running') ORDER BY state DESC, id DESC"):
            now[row['project']] = {'title': row['title'], 'stage': row['stage'], 'question': row['data'].get('question') or '' if row['state'] == 'asks' else ''}
        return {'projects': [{'id': p['id'], 'name': p['name'], 'counts': counts.get(p['id'], {}), 'now': now.get(p['id'])} for p in self.store.rows('SELECT * FROM projects ORDER BY name')]}

    def payload(self, identity):
        project = self.store.one('projects', identity)
        settings, usage = self.store.settings(project), self.usage()
        tasks = self.store.rows("SELECT * FROM tasks WHERE project=? AND stage<>'merged' ORDER BY id DESC LIMIT 100", project['id'])
        runs = self.store.rows("SELECT * FROM runs WHERE task IN (SELECT id FROM tasks WHERE project=? AND stage<>'merged' ORDER BY id DESC LIMIT 100) ORDER BY id", project['id'])
        repos = self.store.rows('SELECT * FROM repos WHERE project=? ORDER BY id', project['id'])
        unready = self.preparing(project)
        ships = {repo['id'] for repo in repos if repo['settings'].get('ship')}
        for run in runs:
            if run['state'] == 'running' and run['agent'] == 'code':  # What a long command says meanwhile.
                run['tail'] = next((line.strip()[:200] for line in reversed(self.runs.text(run['id'], 'out').splitlines()) if line.strip()), '')
        for task in tasks:
            data = task.pop('data')
            placed = task['stage'] != 'place'  # Until then the task's repository is only a stand-in.
            task['ships'], task['prepare'] = placed and task['repo'] in ships and not data.get('prepare'), data.get('prepare') is True
            task['held'] = placed and task['state'] == 'queued' and task['repo'] in unready
            task['added'] = [{**one, 'files': [file['name'] for file in one['files']]} for one in data.get('added', [])]  # Never where they lie.
            task['like'] = self.earlier(data) if data.get('choice') == 'merge' else None
            # Being redone: the earlier result is no result. It stands last, so the numbers `shot` takes stay right.
            pictures = [(kind, path) for kind, path in pictures_of(data) if kind != 'after' or not data.get('redo')]
            task.update({name: data.get(name) for name in ('size', 'ui', 'stand', 'shipped', 'round', 'question', 'choice', 'candidates', 'size_of_change')}, number=data.get('number') or card_number(data), branch=branch(task['id']) if data.get('base') and not data.get('prepare') else '',
                        shots=[{'kind': kind, 'name': Path(path).stem} for kind, path in pictures], runs=[run for run in runs if run['task'] == task['id']])
        messages = self.store.rows('SELECT * FROM messages WHERE project=? ORDER BY id DESC LIMIT 60', project['id'])[::-1]
        for message in messages:
            message['files'] = [file['name'] for file in message['files']]  # Never where they lie.
        thinker = self.thinking.get(project['id'])  # Without the lock: a page does not wait for a task's git.
        return {'id': project['id'], 'name': project['name'], 'settings': settings, 'tasks': tasks, 'usage': usage,
                'standing': agents.standing(usage, self.clock()), 'workers': agents.workers(), 'waits': self.waits(project, settings, self.clock()),
                'repos': repos, 'messages': messages, 'attaches': True,  # The page offers no files to a computer that would lose them.
                'thinking': thinker is not None, 'thinker': thinker or None, 'local': self.local()}

    def earlier(self, data):
        """The task a card asks about, and whether it can still be added to."""
        goal = self.store.one('tasks', data['like'])
        return {'id': goal['id'], 'title': goal['title'], 'open': takes(goal)}

    def shot(self, task, number):
        pictures = pictures_of(self.store.one('tasks', task)['data'])
        if not 0 <= number < len(pictures):
            raise ValueError('Запись не найдена')
        return Path(pictures[number][1]).read_bytes()

    def log(self, identity):
        run = self.store.one('runs', identity)
        output, errors = self.runs.text(run['id'], 'out'), self.runs.text(run['id'], 'err')
        steps = (output + errors).splitlines()[-200:] if run['agent'] == 'code' else agents.steps(run['agent'], output)
        return {'id': run['id'], 'steps': steps, 'brief': '' if run['agent'] == 'code' else self.runs.text(run['id'], 'in')[:20000],
                'errors': errors[-2000:] if run['state'] == 'failed' else ''}
