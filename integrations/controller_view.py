"""What the page shows of a controller: projects, the tasks of one with every run, pictures and logs. Only reads."""
from pathlib import Path

from . import controller_agents as agents
from .controller_rules import branch, card_number, pictures_of, quiet, takes


class View:
    def overview(self):
        counts = {}
        for row in self.store.rows("SELECT project, state, COUNT(*) AS n FROM tasks WHERE stage<>'merged' GROUP BY project, state"):
            counts.setdefault(row['project'], {})[row['state']] = row['n']
        for row in self.store.rows('SELECT project,COUNT(*) AS n FROM proposals GROUP BY project'):
            count = counts.setdefault(row['project'], {})
            count['asks'] = count.get('asks',0) + row['n']
        for row in self.store.rows('SELECT project FROM find_state WHERE pending=1'):
            count = counts.setdefault(row['project'], {})
            count['asks'] = count.get('asks', 0) + 1
        # What a list or the board says about a project: the task that waits for the owner, else the one worked on, else
        # one that was told to wait for the limits; such tasks are counted apart (`limits`), they ask nothing.
        now, rows = {}, self.store.rows("SELECT project, title, stage, state, data FROM tasks WHERE state IN ('asks', 'running') ORDER BY id DESC")
        for row in sorted(rows, key=lambda row: 0 if quiet(row) else 1 if row['state'] == 'running' else 2):
            asks = row['state'] == 'asks' and not quiet(row)
            now[row['project']] = {'title': row['title'], 'stage': row['stage'], 'question': row['data'].get('question') or '' if asks else ''}
            if quiet(row):
                count = counts.setdefault(row['project'], {})
                count.update(asks=max(0, count.get('asks', 0) - 1), limits=count.get('limits', 0) + 1)
        return {'projects': [{'id': p['id'], 'name': p['name'], 'counts': counts.get(p['id'], {}), 'now': now.get(p['id'])} for p in self.store.rows('SELECT * FROM projects ORDER BY name')]}

    def payload(self, identity):
        project = self.store.one('projects', identity)
        settings, usage = self.store.settings(project), self.usage()
        tasks = self.store.rows("SELECT * FROM tasks WHERE project=? AND stage<>'merged' ORDER BY id DESC LIMIT 100", project['id'])
        runs = self.store.rows("SELECT * FROM runs WHERE task IN (SELECT id FROM tasks WHERE project=? AND stage<>'merged' ORDER BY id DESC LIMIT 100) ORDER BY id", project['id'])
        repos = self.store.rows('SELECT * FROM repos WHERE project=? ORDER BY id', project['id'])
        for repo in repos:
            if repo['own']:
                repo['own'] = True
                repo['ready'] = bool(repo['path'] and (Path(repo['path']) / '.git').is_dir())
                repo['settings']['ship'] = 'local' if repo['settings']['ship'] else ''
            else:
                repo.pop('own')
        queue = self.queue_state(project, usage)
        ships = {repo['id'] for repo in repos if repo['settings'].get('ship') or not repo['deck']}
        discovery = {repo['id'] for repo in repos if repo['id'] in ships and not repo['settings'].get('ship')}
        for run in runs:
            if run['state'] == 'running' and run['agent'] == 'code':  # What a long command says meanwhile.
                run['tail'] = next((line.strip()[:200] for line in reversed(self.runs.text(run['id'], 'out').splitlines()) if line.strip()), '')
        for task in tasks:
            data = task['data']
            other = self.writer(task) if task['state'] == 'running' and (data.get('behind') or data.get('model_wait')) else None
            if task['state'] == 'queued':
                task['wait'] = self.queue_wait(task, queue)
            elif task['state'] == 'running' and not task['data'].get('run'):
                task['wait'] = {'reason': 'model'} if data.get('model_wait') and not other else self.capacity_wait(task, queue)
            data = task.pop('data')
            if task.pop('origin'):
                task['watcher'] = data.get('watcher')
            if data.get('release_requested'):
                task['for_ship'] = True
            if data.get('resume'):
                task['for_ship'] = data['resume'] == 'ship'
                task['copy'] = Path(data['tree']).name
            if task['state'] == 'done' and data.get('pool_wait'):
                task['stage'], task['ship_wait'] = 'commit', data['pool_wait']
            placed = task['stage'] != 'place'  # Until then the task's repository is only a stand-in.
            task['ships'], task['prepare'] = placed and task['repo'] in ships and not data.get('prepare') and not (task['repo'] in discovery and data.get('rollout_unavailable')), data.get('prepare') is True
            task['rollout'] = task['ships'] and task['repo'] in discovery
            task['held'] = placed and task['state'] == 'queued' and task['wait']['reason'] == 'repo'
            task['added'] = [{**one, 'files': [file['name'] for file in one['files']]} for one in data.get('added', [])]  # Never where they lie.
            task['like'] = self.earlier(data) if data.get('choice') == 'merge' else None
            task['behind'] = {'id': other['id'], 'title': other['title']} if other else None
            task['pause'] = data['until'] if task['state'] == 'running' and data.get('until', 0) > self.clock() else None
            task['limit'], task['asked'] = self.limit_shown(data, usage), data.get('asked', 0)
            # Being redone: the earlier result is no result. It stands last, so the numbers `shot` takes stay right.
            pictures = [(kind, path) for kind, path in pictures_of(data) if kind != 'after' or not data.get('redo')]
            task.update({name: data.get(name) for name in ('size', 'ui', 'stand', 'shipped', 'round', 'question', 'choice', 'candidates', 'size_of_change')}, number=data.get('number') or card_number(data), branch=branch(task['id']) if data.get('base') and not data.get('prepare') else '',
                        shots=[{'kind': kind, 'name': Path(path).stem} for kind, path in pictures], runs=[run for run in runs if run['task'] == task['id']])
        messages = self.store.rows('SELECT * FROM messages WHERE project=? ORDER BY id DESC LIMIT 60', project['id'])[::-1]
        for message in messages:
            message.pop('source', None)
            message['kept'] = [self.attachment(message, i) for i in range(len(message['files']))]
            message['files'] = [file['name'] for file in message['files']]  # Never where they lie.
        thinker = self.thinking.get(project['id'])  # Without the lock: a page does not wait for a task's git.
        return {**self.watch.view(identity,tasks), 'id': project['id'], 'name': project['name'], 'settings': settings, 'tasks': tasks, 'compare': self.comparison(project['id']), 'usage': usage,
                'standing': agents.standing(usage, self.clock()), 'workers': agents.workers(), 'waits': queue['policy'], 'occupied': len(queue['holders']),
                'folders': True, 'repos': repos, 'messages': messages, 'attaches': True,  # The page offers no files to a computer that would lose them.
                'finding': project['id'] in self.finds.running,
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
