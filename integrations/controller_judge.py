"""A stage done by the owner's local model: which one, how it ended, and the mark "bad result" on its work.

A run keeps in `local` the model's name and computer, its end (done, unavailable, late, stopped, error) and the mark
(who set it, a word for the reason, when). A model that did not start, was cut off or ran out of time is not bad
work. A mark stays whatever happens to the task afterwards; only the owner takes it back.
"""
import sqlite3

from . import controller_local as launcher
from .controller_rules import FAILS, LONGEST

# Exit code of the launcher -> how it ended, in the page's words and in the owner's.
ENDS = {launcher.UNAVAILABLE: ('unavailable', 'Локальная модель недоступна или занята'),
        launcher.NO_AGENT: ('unavailable', 'На компьютере проекта нет Claude Code, а локальная модель работает через него'),
        launcher.LATE: ('late', 'Локальная модель не успела за отведённое время'),
        launcher.LOST: ('stopped', 'Связь с локальной моделью прервалась')}
BROKEN = ('error', 'Работа локальной модели прервалась из-за ошибки')
NEXT = 'Попробуйте ещё раз или передайте шаг «Код» облачному агенту.'
BLAMES = {'checks': 'checks', 'show': 'show', 'code_review': 'review', 'design_review': 'review', 'journey_review': 'review'}


def named(model):
    return {'name': model.get('name', ''), 'computer': model.get('computer', ''), 'end': '', 'mark': None}


class Judge:
    def borrow(self):
        """The model for this start, {} when none answers. Chosen anew every time: the owner may have replaced it."""
        try:
            return next(iter(self.models()), {})
        except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            print(f'Controller local model: {type(error).__name__}', flush=True)
            return {}

    def nothing_lent(self, task):
        why = self.tr('Ни одна локальная модель сейчас не отвечает')
        self.store.add('runs', task=task['id'], stage=task['stage'], round=task['data'].get('round', 1), agent='local', model='', state='failed',
                       started=self.clock(), finished=self.clock(), report={'summary': why}, local={**named({}), 'end': 'unavailable'})
        self.ask(task, f'{why}. {self.tr(NEXT)}', 'local')

    def choice(self, data):
        return 'local' if data.get('local') else ''

    def local_failed(self, project, task, run, code):
        """Only a lost connection is tried again by itself; a cloud agent never takes over without the owner's word."""
        if code is None:  # It was cut off, by the time limit or with the whole computer.
            code = launcher.LATE if self.clock() - run['started'] >= LONGEST else launcher.LOST
        end, why = ('done', 'Агент не дал ответа в нужном виде') if code == 0 else ENDS.get(code, BROKEN)
        why = self.tr(why)
        local = {**run['local'], 'end': end, 'mark': self.bad('program', 'answer') if end == 'done' else None}
        self.store.update('runs', run['id'], state='failed', finished=self.clock(), report={'summary': why}, local=local)
        data = {**task['data'], 'run': None, 'fails': task['data'].get('fails', 0) + 1}
        self.store.update('tasks', task['id'], data=data)
        if end == 'stopped' and data['fails'] < FAILS:
            return self.launch(project, {**task, 'data': data})
        return self.ask({**task, 'data': data}, f'{why}. {self.tr(NEXT)}', 'local')

    def bad(self, who, reason=''):
        return {'by': who, 'reason': reason, 'at': self.clock()}

    def blame(self, task):
        """The work was sent back: a mark for the local model that wrote it. Not after the main branch moved under the
        work: whose mistake it is cannot be told then."""
        reason = BLAMES.get(task['stage'])
        if not reason or task['data'].get('refits'):
            return
        built = self.store.rows("SELECT * FROM runs WHERE task=? AND stage='build' AND state IN ('ok', 'changes') ORDER BY id DESC LIMIT 1", task['id'])
        if built and built[0]['agent'] == 'local' and not built[0]['local'].get('mark'):
            self.store.update('runs', built[0]['id'], local={**built[0]['local'], 'mark': self.bad('program', reason)})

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
        self.store.update('tasks', task['id'], stage='build', data={**task['data'], 'local': False, 'choice': '', 'question': '', 'round': 1,
                                                                   'fails': 0, 'tried': [], 'run': None, 'redo': True, 'sent': {}})
        if self.store.move(task['id'], ('asks',), 'running'):
            self.store.say(task['project'], 'event', self.tr('Передано облачному агенту: {0}').replace('{0}', task['title']), task['id'])
