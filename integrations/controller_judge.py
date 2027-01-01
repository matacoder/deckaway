"""A stage done by the owner's local model: which one, how it ended, and the mark "bad result" on its work.

A run keeps in `local` the model's name and computer, its end (done, unavailable, late, stopped, error) and the mark
(who set it, a word for the reason, when). A model that did not start, was cut off or ran out of time is not bad
work. A mark stays whatever happens to the task afterwards; only the owner takes it back.
"""
import json
import shutil
import sqlite3

from . import controller_windows as windows
from . import controller_local as launcher
from .controller_rules import FAILS, LONGEST

# Exit code of the launcher -> how it ended, in the page's words and in the owner's.
ENDS = {launcher.BUSY: ('unavailable', 'Локальная модель недоступна или занята'),
        launcher.UNAVAILABLE: ('unavailable', 'Локальная модель недоступна или занята'),
        launcher.NO_AGENT: ('unavailable', 'На компьютере проекта нет Claude Code, а локальная модель работает через него'),
        launcher.LATE: ('late', 'Локальная модель не успела за отведённое время'),
        launcher.LOST: ('stopped', 'Связь с локальной моделью прервалась')}
BROKEN = ('error', 'Работа локальной модели прервалась из-за ошибки')
NEXT = 'Попробуйте ещё раз или передайте шаг «Код» облачному агенту.'
BLAMES = {'checks': 'checks', 'show': 'show', 'code_review': 'review', 'design_review': 'review', 'journey_review': 'review'}


def named(model):
    return {'name': model.get('name', ''), 'computer': model.get('computer', ''), 'end': '', 'mark': None}


class Judge:
    catalog = None
    automatic_catalog = None

    def lends(self, task):
        """Only a fresh small plan may experiment; repairs and preserved work need a cloud builder."""
        data = task['data']
        if task['stage'] != 'build' or 'local' in data or data.get('size') != 'S':
            return False
        if any(data.get(key) for key in ('sent', 'fitting', 'resolving', 'refitted', 'aside', 'fresh', 'redo', 'fails')):
            return False
        rows = self.store.rows("SELECT stage FROM runs WHERE task=? AND stage IN ('architecture','build') ORDER BY id DESC LIMIT 1", task['id'])
        return not rows or rows[0]['stage'] == 'architecture'

    def automatic_failed(self, project, task):
        # As with failed cloud builds, keep partial work for the next builder and retain the writer turn.
        data = {**task['data'], 'run': None}
        self.store.update('tasks', task['id'], stage='build', data=data)
        return self.launch(project, {**task, 'stage': 'build', 'data': data})

    def lent_model(self, task):
        data, lent = task['data'], None
        retry = data.pop('model_wait', None)
        if self.lends(task):
            if self.automatic_catalog is None:
                # Keep the writer turn until the next tick can read the network outside the lock.
                self.store.update('tasks', task['id'], data=data)
                return False, None
            model = self.automatic_catalog
            lent = model if model and model.get('leases', True) and not model.get('busy') else None
        if task['stage'] == 'build' and data.get('local'):
            lent = self.catalog if retry else self.borrow()
            if lent is None:
                self.wait_model(task)
                return False, None
            if not lent or not lent.get('leases', True):
                self.nothing_lent(task, outdated=bool(lent))
                return False, None
        return True, lent

    def borrow(self):
        """The model for this start, {} when none answers. Chosen anew every time: the owner may have replaced it."""
        try:
            rows = list(self.models())
            ready = [row for row in rows if row.get('leases', True)]
            if not ready:
                return rows[0] if rows else {}  # A provider that needs an update, or no model.
            return next((row for row in ready if not row.get('busy')), None)
        except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            print(f'Controller local model: {type(error).__name__}', flush=True)
            return {}

    def wait_model(self, task, busy_run=None):
        data = {**task['data'], 'run': None, 'model_wait': self.clock() + 30, 'writing': False}
        with self.store.connect() as db:
            db.execute('UPDATE tasks SET data=? WHERE id=?', (json.dumps(data, ensure_ascii=False), task['id']))
            if busy_run is not None:
                db.execute('DELETE FROM runs WHERE id=? AND task=?', (busy_run, task['id']))
        if busy_run is not None:
            # SQLite may reuse the last id. Its launcher files must not survive the retry.
            (windows.remove if windows.native() else shutil.rmtree)(self.runs.folder(busy_run))

    def nothing_lent(self, task, outdated=False):
        why = self.tr('Для работы с этой моделью обновите DeckAway на её компьютере' if outdated else 'Ни одна локальная модель сейчас не отвечает')
        self.store.add('runs', task=task['id'], stage=task['stage'], round=task['data'].get('round', 1), agent='local', model='', state='failed',
                       started=self.clock(), finished=self.clock(), report={'summary': why}, local={**named({}), 'end': 'unavailable'})
        self.ask(task, f'{why}. {self.tr(NEXT)}', 'local')

    def choice(self, data):
        return 'local' if data.get('local') else ''

    def local_failed(self, project, task, run, code):
        """Explicit requests retain their retry policy; automatic loans fall back without spending a cloud attempt."""
        if code == launcher.BUSY and task['data'].get('local'):
            return self.wait_model(task, run['id'])
        if code is None:  # It was cut off, by the time limit or with the whole computer.
            code = launcher.LATE if self.clock() - run['started'] >= LONGEST else launcher.LOST
        end, why = ('done', 'Агент не дал ответа в нужном виде') if code == 0 else ENDS.get(code, BROKEN)
        why = self.tr(why)
        local = {**run['local'], 'end': end, 'mark': self.bad('program', 'answer') if end == 'done' else None}
        self.store.update('runs', run['id'], state='failed', finished=self.clock(), report={'summary': why}, local=local)
        if not task['data'].get('local'):
            return self.automatic_failed(project, task)
        data = {**task['data'], 'run': None, 'fails': task['data'].get('fails', 0) + 1}
        self.store.update('tasks', task['id'], data=data)
        if end == 'stopped' and data['fails'] < FAILS:
            return self.launch(project, {**task, 'data': data})
        return self.ask({**task, 'data': data}, f'{why}. {self.tr(NEXT)}', 'local')

    def bad(self, who, reason=''):
        return {'by': who, 'reason': reason, 'at': self.clock()}

    def blame(self, stage, local):
        """Only a review that actually returned this attempt can add an automatic mark."""
        reason = BLAMES.get(stage)
        if reason and not local.get('mark'):
            return {**local, 'mark': self.bad('program', reason)}
        return local

    def mark(self, task, run, bad):
        found = isinstance(run, int) and self.store.rows("SELECT * FROM runs WHERE id=? AND task=? AND agent='local'", run, task['id'])
        if not found or found[0]['local'].get('end') != 'done' or not isinstance(bad, bool):
            raise ValueError('Этот шаг нельзя отметить')
        local = found[0]['local']
        if bad != bool(local.get('mark')):
            self.store.update('runs', found[0]['id'], local={**local, 'mark': self.bad('owner') if bad else None})

    def stopped(self, run):
        row = self.store.one('runs', run)
        self.store.update('runs', run, state='stopped', finished=self.clock(), **({'local': {**row['local'], 'end': 'stopped'}} if row['agent'] == 'local' else {}))

    def to_cloud(self, task):
        """What was asked to be fixed goes along; pictures of the local model's work are no result any more."""
        number = task['data'].get('round', 1) + int(bool(task['data'].get('stuck')))
        self.store.update('tasks', task['id'], stage='build', data={**task['data'], 'local': False, 'choice': '', 'question': '', 'round': number, 'stuck': False,
                                                                   'fails': 0, 'tried': [], 'run': None, 'redo': True, 'sent': {}})
        if self.store.move(task['id'], ('asks',), 'running'):
            self.store.say(task['project'], 'event', self.tr('Передано облачному агенту: {0}').replace('{0}', task['title']), task['id'])
