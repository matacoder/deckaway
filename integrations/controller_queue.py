"""Scheduling and the reasons shown beside queued tasks."""
import time

AT_ONCE = 2  # What the owner asks for does not wait for a task already running.
CROWDED = 60  # Seconds before a busy pool of trees is looked at again.


class Queue:
    def advance(self, project):
        running = self.store.rows("SELECT * FROM tasks WHERE project=? AND state='running'", project['id'])
        for task in running:
            self.guard(task, self.follow, project, task)
        running = self.occupied(running)
        if len(running) < AT_ONCE and (task := self.returned(project)):  # Before those in the queue, whatever the hour and the pace.
            running.append(task)
            self.guard(task, self.follow, project, task)
        if len(running) < AT_ONCE and (task := self.due(project, running)):
            self.guard(task, self.begin, project, task)

    @staticmethod
    def occupied(running):
        behind = [task for task in running if task['data'].get('behind')]  # Planned, waiting to write: they take nobody's place, but no more are planned ahead.
        return [task for task in running if task not in behind] if len(behind) < AT_ONCE else running

    def crowd(self, project, task):
        """Does something else have to end before this task begins?"""
        rows = self.store.rows("SELECT * FROM tasks WHERE project=? AND id<>? AND state IN ('queued', 'running')", project, task)
        ahead = [row for row in rows if not row['data'].get('behind') and (row['state'] == 'running' or row['data'].get('force'))]
        return len(ahead) >= AT_ONCE or bool(self.follows(self.store.one('tasks', task)))

    def waits(self, project, settings, now):
        """Why nothing new starts now, '' when it may."""
        start, end = settings['hours']
        if settings['paused']:
            return 'paused'
        if not start <= time.localtime(now).tm_hour < end:
            return 'hours'
        recent = self.store.rows('SELECT id FROM tasks WHERE project=? AND started>?', project['id'], now - 3600)
        if len(recent) >= settings['per_hour']:
            return 'pace'
        return 'trees' if self.crowded.get(project['id'], 0) > now - CROWDED else ''

    def follows(self, task):
        first = task['data'].get('after')
        if first and first != task['id']:
            rows = self.store.rows("SELECT id,title FROM tasks WHERE project=? AND id=? AND state IN ('queued','running','asks')", task['project'], first)
            if rows:
                return rows[0]

    def queue_state(self, project, running=None):
        if running is None:
            running = self.occupied(self.store.rows("SELECT data FROM tasks WHERE project=? AND state='running'", project['id']))
        now = self.clock()
        return (self.preparing(project), now, len(running), self.waits(project, self.store.settings(project), now))

    def queue_wait(self, task, state):
        unready, now, count, policy = state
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
        elif urgent:
            if count >= AT_ONCE:
                wait.update(reason='places')
            elif self.crowded.get(('task', task['id']), 0) > now - CROWDED:
                wait.update(reason='trees')
        elif policy in ('paused', 'hours'):
            wait.update(reason=policy)
        else:
            wait.update(reason='turn' if count else policy)
        return wait

    def due(self, project, running):
        state = self.queue_state(project, running)
        queue = self.store.rows("SELECT * FROM tasks WHERE project=? AND state='queued' ORDER BY id", project['id'])
        retry = None
        for task in sorted(queue, key=lambda row: not row['data'].get('force')):
            wait = self.queue_wait(task, state)
            if not wait['reason']:
                return task
            # Probe a busy pool only when no other task can start.
            if retry is None and wait['urgent'] and wait['reason'] == 'trees':
                retry = task
        return retry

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
