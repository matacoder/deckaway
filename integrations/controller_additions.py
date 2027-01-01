"""What the owner says after a task was made: more of the same, an answer to its question, or "no, that is another thing".

The model of the conversation only names the task; whether it can still be changed is decided here, at the moment of the
change. An addition is kept in the task (`added`). Work already begun is planned again (`revise`, at the next look of the
engine, marked by `fresh`): its code is put aside under a ref of its own and is back in the tree when the building begins.
"""
from pathlib import Path
import re
import subprocess

from . import controller_briefs as briefs, controller_places as places, controller_shots as shots
from .controller_files import asked, kept, numbered, request_messages
from .controller_rules import branch, takes

PLANNING = ('journey', 'architecture')  # Begun again where they are; from any later stage a task returns to its plan.
WORKED = ('build', 'checks', 'code_review', 'show', 'design_review', 'journey_review')  # The tree holds the task's code.
LONGEST = 8000  # As a message of the owner.


def number(value):
    found = re.search(r'\d{1,9}', str(value))
    return int(found[0]) if found else 0


def words(value, limit):
    text = value.strip() if isinstance(value, str) else ''
    return text if len(text) <= limit else text[:limit - 4].rstrip() + ' […]'


def titled(item, text):
    return words(item.get('title'), 200) or words(text.splitlines()[0], 80)


class Additions:
    def carry_out(self, project, repos, messages, report, heard):
        """What the model made of the messages after `heard`. One mistaken step does not stop the others."""
        files = numbered(messages)
        steps = {name: [item for item in report[name][:10] if isinstance(item, dict)] if isinstance(report.get(name), list) else []
                 for name in ('separate', 'additions', 'answers', 'tasks', 'unsure')}
        wishes, additions, answers, unsure = steps['tasks'], steps['additions'], steps['answers'], steps['unsure']
        # With a new task among them the usual rule holds: `begin_tasks` gives it what nobody named.
        loose = [] if wishes or unsure else self.loose(project, files, request_messages(messages, heard), [*additions, *answers])
        for item in steps['separate']:
            self.tried(project, self.separate, item)
        unknown = [self.tried(project, self.addition, item, files, loose) for item in additions]
        for item in answers:
            self.tried(project, self.answer, item, files, [] if additions else loose)
        self.begin_tasks(project, repos, messages, [*wishes, *(wish for wish in unknown if wish)], unsure, heard)

    def tried(self, project, step, *arguments):
        try:
            with self.lock:
                return step(project, *arguments)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f'Controller addition: {type(error).__name__}', flush=True)
            self.store.say(project['id'], 'controller', self.tr('Не получилось изменить задачу. Напишите ещё раз.'))
            return None

    def loose(self, project, files, fresh, items):
        """Files of the new messages that nobody named and no task has."""
        rows = self.store.rows('SELECT data FROM tasks WHERE project=?', project['id'])
        taken = {file['file'] for given in (*(asked(item, files) for item in items), *(kept(row['data']) for row in rows)) for file in given}
        return [file for file in files.values() if file['file'].split('/')[0] in fresh and file['file'] not in taken]

    def named(self, project, item):
        found = self.store.rows('SELECT * FROM tasks WHERE id=? AND project=?', number(item.get('task')), project['id'])
        return found[0] if found else None

    def addition(self, project, item, files, loose):
        """-> a new wish when there is no such task."""
        task, own = self.named(project, item), [*asked(item, files), *loose]
        text = words(item.get('text'), LONGEST) or ', '.join(file['name'] for file in own)
        if not text:
            return None
        if task is None or item.get('kind') == 'computer':
            return {'kind': item.get('kind'), 'title': titled(item, text), 'body': text, 'files': item.get('files'), 'local': item.get('local')}
        if takes(task):
            self.add(task, text, own, words(item.get('retitle'), 200), item.get('now') is True, item.get('local') is True)
        else:
            self.late(project, task, titled(item, text), text, own, item.get('local') is True)
        return None

    def add(self, task, text, files=(), retitle='', now=False, local=False):
        """`local`: the owner says only now that a local model is to write the code."""
        data, said = dict(task['data']), task['data'].get('added', [])
        mine = {file['file'] for file in kept(data)}
        new, same = [file for file in files if file['file'] not in mine], next((one for one in said if one['text'] == text), None)
        lent = local and not data.get('local')
        if lent:
            data['local'] = True
        if same and not new and not lent:  # The owner wrote it again, or an answer was lost on the way.
            return self.tell(task, self.tr('Это уже есть в задаче „{0}“').replace('{0}', task['title']))
        if same:
            data['added'] = [{**one, 'files': [*one['files'], *new]} if one is same else one for one in said]
        else:
            data['last_added'] = data.get('last_added', 0) + 1  # Never given twice: the owner names an addition by it.
            data['added'] = [*said, {'n': data['last_added'], 'text': text, 'at': self.clock(), 'files': new}]
        data['removed'] = [one for one in data.get('removed', []) if one != text]
        begins = {}
        if now and task['state'] == 'queued':
            data['force'], begins = True, {'start_after': self.clock()}
        self.changed(task, data, retitle, 'Пришло дополнение', **begins)
        lines = [self.worded('Добавлено к задаче „{0}“: {1}', task, text)]
        if retitle and retitle != task['title']:
            lines.append(self.tr('Теперь она называется „{0}“').replace('{0}', retitle))
        if task['state'] == 'asks':
            lines.append(self.tr('Она ждёт лимитов и продолжится сама.' if data.get('choice') == 'limit' else 'Она всё ещё ждёт вашего ответа.'))
        return self.tell(task, '\n'.join(lines))

    def worded(self, notice, task, text):
        return self.tr(notice).replace('{0}', task['title']).replace('{1}', words(text, 300))

    def changed(self, task, data, retitle, why, **values):
        """Another thing is asked for now. A task not begun, or only opening its card, will read it by itself."""
        if data.get('base') and task['stage'] not in ('card', 'setup', 'trial') or task['stage'] == 'place' and data.get('run'):
            data['fresh'] = why
        self.store.update('tasks', task['id'], title=retitle or task['title'], data=data, **values)

    def late(self, project, task, title, text, files, local):
        """Too late to add: a task of its own, and the owner is told what it can build on."""
        begun = task['data'].get('base') and not task['data'].get('prepare') and task['state'] != 'cancelled'
        lines = [self.tr('К задаче „{0}“ добавить уже нельзя, завожу новую: {1}').replace('{0}', task['title']).replace('{1}', title)]
        if begun:
            text += '\n\n' + self.tr('Продолжает задачу „{0}“, её работа в ветке {1}.').replace('{0}', task['title']).replace('{1}', branch(task['id']))
            if not task['data'].get('shipped'):
                lines.append(self.tr('Прежняя работа пока только в своей ветке: новая задача начнётся без неё.'))
        self.tell(task, '\n'.join(lines))
        self.new_task(project['id'], title, text, now=True, files=files, local=local)

    def separate(self, project, item):
        """The owner's correction: an addition leaves its task, for a task of its own when it has a title."""
        task, wanted = self.named(project, item), number(item.get('addition'))
        found = next((one for one in task['data'].get('added', []) if one['n'] == wanted), None) if task else None
        if found is None:
            return self.store.say(project['id'], 'controller', self.tr('Не нашёл такого дополнения. Напишите, из какой задачи его убрать.'))
        if not takes(task):
            return self.store.say(project['id'], 'controller', self.tr('Убрать дополнение из задачи „{0}“ уже нельзя: она сохраняется, выкатывается или закрыта.').replace('{0}', task['title']))
        self.take_out(task, found, words(item.get('title'), 200), words(item.get('retitle'), 200))

    def take_out(self, task, found, title, retitle='', local=False):
        data = {**task['data'], 'added': [one for one in task['data']['added'] if one is not found]}
        if data.get('base') and task['stage'] not in ('card', 'setup', 'trial'):
            data['removed'] = [*data.get('removed', []), found['text']]
        self.changed(task, data, retitle, 'Дополнение убрано')
        self.tell(task, self.worded('Вынесено из задачи „{0}“: {1}' if title else 'Убрано из задачи „{0}“: {1}', task, found['text']))
        if title:
            self.new_task(task['project'], title, found['text'], now=task['state'] != 'queued' or bool(data.get('force')), files=found['files'], local=local)

    # Answers.
    def answer(self, project, item, files, loose):
        """An answer written into the conversation instead of the task's card."""
        task, own = self.named(project, item), [*asked(item, files), *loose]
        text = words(item.get('text'), LONGEST) or ', '.join(file['name'] for file in own)
        if not text:
            return
        # Between the local model and a cloud agent the owner chooses with a button only; a repository may be told in words.
        if task is None or not takes(task) or task['data'].get('choice') not in ('', None, 'place'):
            self.store.say(project['id'], 'controller', self.tr('Ответ не передан: эта задача его не ждёт или принимает только в своей карточке.'))
        elif task['state'] == 'asks':
            self.resolve(task, text, own)
            self.tell(task, self.worded('Ответ передан задаче „{0}“: {1}', task, text))
        else:  # Answered in the card meanwhile: what was said is not lost.
            self.add(task, text, own)

    def answered(self, task, text, files=()):
        """From the card: the message is written here, and its files lie under its number."""
        message = self.say_with(task['project'], text, list(files), task['id'])
        self.resolve(task, text, [{'name': file['name'], 'file': f"{message}/{file['file']}"} for file in files])

    def resolve(self, task, text, files):
        answer = {'question': task['data'].get('question', ''), 'answer': text, **({'files': [file['name'] for file in files]} if files else {})}
        data = {**task['data'], 'answers': [*task['data'].get('answers', []), answer], 'question': '', 'choice': '', 'tried': [], 'fails': 0, 'run': None,
                'files': [*task['data'].get('files', []), *files]}
        if task['data'].get('choice') in ('place', 'merge'):
            return self.answered_where(task, data)
        stopped = task['data'].get('choice') in ('limit', 'again')  # Only an agent was missing: the same step in the same round.
        if not stopped:
            data.update(sent={}, refits=0)  # Everything may be tried anew.
        if data.pop('stuck', False):
            data.update(round=data.get('round', 1) + 1, redo=True, refitted='')  # Their words may change the work: the whole way again.
        stage = 'architecture' if data.pop('replan', False) else task['stage']  # The owner's words change the plan, not the same step again.
        self.store.update('tasks', task['id'], stage=stage, data=data)
        # Never begun: it goes back to the queue, where its tree is made. The search for a repository needs none.
        self.store.move(task['id'], ('asks',), 'running' if data.get('base') or (stopped and not task['data'].get('folder_error')) else 'queued')

    # Work already begun.
    def revise(self, task):
        """The owner changed what is asked for: planned again, without counting as a round. The next look starts the stage.
        `task` is changed in place: when git fails here, the question to the owner keeps what is already put aside."""
        data, stage = task['data'], task['stage']
        if run := data.get('run'):
            self.runs.end(run)
            self.stopped(run)
            self.store.update('runs', run, report={'summary': self.tr(data['fresh'])})
            data['run'] = None
        if stage == 'place':  # Restart the search. A recovered task may still hold its earlier work.
            if data.get('resume_stage'):
                data['replan_after_place'] = data['fresh']
            data.pop('fresh')
            return self.store.update('tasks', task['id'], data=data)
        self.put_aside(task)
        reports, pictures = data.get('reports', {}), data.get('shots', {})
        if reports.get('architecture'):
            data['earlier_plan'] = reports['architecture']
        # What later stages said and drew belongs to the plan that is no more.
        data['reports'] = {name: report for name, report in reports.items() if name == 'journey' and stage != 'journey'}
        data['shots'] = {'before': pictures['before']} if pictures.get('before') else {}
        data['notes'] = data.get('notes', []) if stage == 'architecture' else []
        for name in ('fresh', 'tried', 'fails', 'spent', 'again', 'reviewed', 'plans', 'size_of_change', 'sent', 'left', 'refitted', 'fitting', 'resolving', 'emptied', 'replan', 'stuck', 'writing', 'behind', 'model_wait'):
            data.pop(name, None)
        for target in ('architecture', 'samples', 'build'):
            self.decide(task, target, 'void', 'addition')
        self.transition(task, stage if stage in PLANNING else 'architecture', data)

    def put_aside(self, task):
        data, tree = task['data'], task['data']['tree']
        shots.sweep(tree)
        if task['stage'] in WORKED and not data.get('aside'):  # There is one already only when git failed after this.
            if work := places.keep(tree, data['base'], f"refs/deckaway/aside/{task['id']}"):
                data.update(aside=work, redo=True)
        if task['stage'] == 'build':
            data['kept_notes'] = list(dict.fromkeys([*data.get('kept_notes', []), *data.get('notes', [])]))
        places.undo(tree, data['base'])

    def bring_back(self, data):
        """The building begins: the code put aside is in the tree again, with what was still to be fixed in it."""
        if data.get('aside'):
            places.lay(data['tree'], data['aside'])
            data['notes'] = list(dict.fromkeys([briefs.ASIDE_NOTE, *data.get('kept_notes', []), *data.get('notes', [])]))
        data.pop('aside', None)
        data.pop('kept_notes', None)

    def abandon(self, task):
        """A task cancelled while it was planned again: its tree holds its code once more, to be kept as any other."""
        data = task['data']
        if data.get('aside') and Path(data['tree']).exists():
            places.undo(data['tree'], data['base'])
            places.lay(data['tree'], data['aside'])
