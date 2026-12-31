"""Scheduling and the reasons shown beside queued tasks."""
import time

from . import controller_agents as agents

CROWDED = 15


class Queue:
    def advance(self, project):
        running = self.store.rows("SELECT * FROM tasks WHERE project=? AND state='running' ORDER BY id", project['id'])
        for task in running:
            self.guard(task, self.follow, project, task)
        if task := self.returned(project):
            self.guard(task, self.follow, project, task)
        queue = self.store.rows("SELECT * FROM tasks WHERE project=? AND state='queued' ORDER BY id", project['id'])
        if not queue:
            return
        state = self.queue_state(project, self.usage_read)
        for task in sorted(queue, key=lambda row: not row['data'].get('force')):
            if not self.queue_wait(task, state)['reason']:
                self.guard(task, self.begin, project, task)
                if self.store.one('tasks', task['id'])['state'] != 'queued':
                    break

    def holders(self, project):
        rows = self.store.rows("SELECT id,title,repo,state,stage,data FROM tasks WHERE project=? AND state IN ('running','asks') ORDER BY id", project['id'])
        return [row for row in rows if row['data'].get('tree')]

    def busy_pool(self, task):
        self.crowded[task['repo']] = self.clock(), self.pool_users(task['repo'])

    def pool_users(self, repo):
        return {row['id'] for row in self.store.rows("SELECT id,data FROM tasks WHERE repo=? AND state IN ('running','asks')", repo) if row['data'].get('tree')}

    def crowd(self, project, task):
        row = self.store.one('projects', project)
        current = self.store.one('tasks', task)
        if self.preflight(current, dict(usage=self.last_usage, now=self.clock())):
            return True
        urgent = self.store.rows("SELECT data FROM tasks WHERE project=? AND id<>? AND state='queued' AND stage<>'place'", project, task)
        ahead = sum(bool(other['data'].get('force')) for other in urgent)
        return ahead + len(self.holders(row)) >= self.store.settings(row)['together'] or bool(self.follows(current))

    def waits(self, project, settings, now):
        """Why nothing new starts now, '' when it may."""
        start, end = settings['hours']
        if settings['paused']:
            return 'paused'
        if not start <= time.localtime(now).tm_hour < end:
            return 'hours'
        return ''

    def follows(self, task):
        first = task['data'].get('after')
        if first and first != task['id']:
            rows = self.store.rows("SELECT id,title FROM tasks WHERE project=? AND id=? AND state IN ('queued','running','asks')", task['project'], first)
            if rows:
                return rows[0]

    def queue_state(self, project, usage=None):
        now, settings = self.clock(), self.store.settings(project)
        return dict(unready=self.preparing(project), now=now, holders=self.holders(project), total=settings['together'],
                    usage=usage or {}, policy=self.waits(project, settings, now))

    def capacity_wait(self, task, state):
        if task['stage'] in ('place', 'clone') or task['data'].get('tree'):
            return None
        rows, total = state['holders'], state['total']
        reason = 'places'
        if len(rows) < total:
            stamp, held = self.crowded.get(task['repo'], (float('-inf'), None))
            if stamp <= state['now'] - CROWDED or held != {row['id'] for row in rows if row['repo'] == task['repo']}:
                return None
            reason = 'trees'
            rows = [row for row in rows if row['repo'] == task['repo']]
            total = len(self.store.one('repos', task['repo'])['settings']['trees'])
        holders = [dict(title=row['title'], stage=row['stage'], asks=row['state'] == 'asks' and not row['data'].get('limit'),
                        model=bool(row['data'].get('model_wait') and not row['data'].get('behind')), limits=row['state'] == 'asks' and bool(row['data'].get('limit'))) for row in rows]
        return dict(reason=reason, holders=holders, total=total, outside=max(0, total-len(rows)) if reason == 'trees' else 0)

    def preflight(self, task, state):
        if state['usage']:
            stage = 'place' if task['stage'] == 'place' else 'journey'
            if stage not in state:
                state[stage] = self.able(stage)
            here = state[stage]
            states = agents.standing(state['usage'], state['now'])
            if here and all(states.get(agent) == 'blocked' for agent in here):
                return dict(reason='limits', at=agents.returns(state['usage'], here, state['now']))

    def queue_wait(self, task, state):
        unready, now, policy = state['unready'], state['now'], state['policy']
        data = task['data']
        urgent = bool(data.get('force'))
        wait = dict(reason='', at=None, task=None, urgent=urgent, accepted=bool(data.get('requested')))
        if task['stage'] != 'place' and task['repo'] in unready:
            wait.update(reason='repo')
        elif first := self.follows(task):
            wait.update(reason='after', task=first)
        elif data.get('until', 0) > now:
            wait.update(reason='pause', at=data['until'])
        elif task['start_after'] > now:
            wait.update(reason='hold', at=task['start_after'])
        elif not urgent and policy:
            wait.update(reason=policy)
        else:
            wait.update(self.capacity_wait(task, state) or self.preflight(task, state) or {})
        return wait

    def request_start(self, task, action):
        data = dict(task['data'])
        if 'without' in action:
            without = action['without']
            if type(without) is not int or without < 0:
                raise ValueError('Неверный номер задачи')
            first = self.follows(task)
            if first and first['id'] != without:
                return {'ok': False, 'task': first}
            data.pop('after', None)
            data['requested'] = True
        data.pop('until', None)
        self.store.update('tasks', task['id'], start_after=self.clock(), data={**data, 'force': True})
        return {'ok': True}
