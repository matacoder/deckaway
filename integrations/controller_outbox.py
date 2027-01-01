"""What the owner has to hear of the projects of this computer: open questions and news.

Nothing is sent from here: the computer with the Telegram bot, this one or another, comes for both
(`telegram_projects.py`) and brings the answers back. A question is read from the state it stands for, so it is there
exactly as long as it is open. News wait in a table for a week. Reading takes no lock of the engine.
"""
import hashlib
import re
from pathlib import Path
import threading

from . import controller_windows as windows
from .controller_limits import GOES_ON
from .controller_rules import clean, quiet
from .controller_shots import PNG

RETRIED = ('setup', 'trial', 'checks', 'show', 'commit', 'ship')  # A failed command: the page offers only to run it again.
PICTURES, LARGEST = 10, 10 * 1024 * 1024
BATCH, FIRST = 50, 3600  # News in one answer; at most so many seconds back for a computer that comes for the first time.
CLOSED = 'Этот вопрос уже закрыт, ответ не передан. Остальное можно написать на странице проекта.'


def accepts(task):
    """(buttons, whether the owner's own words are taken), as `ctlQuestion` on the page has it."""
    if task['data'].get('choice') == 'fix':
        return ['fix', 'stop'], False
    if task['data'].get('choice') == 'limit':
        return ['now', 'wait'], False
    if task['data'].get('choice') == 'again':
        return ['again'], False
    if task['data'].get('choice') == 'local':
        return ['again', 'cloud'], False
    if task['data'].get('choice') == 'stuck':
        return ['again', 'accept'], True
    if task['data'].get('choice') == 'merge':
        return ['merge', 'new'], False
    if task['data'].get('prepare') or task['stage'] in RETRIED:
        return ['again'], False
    return [], True


def described(path):
    """A picture as it is now: made anew under the same name later, it is no longer the one the news speak of."""
    return {'path': str(path), 'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}


class Outbox:
    watch = None

    def tell(self, task, text, can_stop=False, pictures=()):
        self.store.say(task['project'], 'event', text, task['id'])
        kept = []
        for path in list(pictures)[:PICTURES]:
            try:
                kept.append(described(path))
            except OSError:
                continue
        self.store.report(task['project'], task['id'], text, can_stop, kept)
        self.notice(task, text)

    def alert(self, task, text, known=False):
        """A question: Telegram reads it from the task itself. `known`: no notification, the owner has had one."""
        self.store.say(task['project'], 'event', text, task['id'])
        if not known:
            self.notice(task, text)

    def explained(self, question, choice):
        """Where there is no card to say it: a task out of limits needs no answer to go on."""
        return f'{question}\n{self.tr(GOES_ON)}' if choice == 'limit' else question

    def notice(self, task, text):
        threading.Thread(target=self.notify, args=(text, task['id']), daemon=True).start()

    def questions(self):
        """Every open question; its name is never given to another one. A task told to wait for the limits asks nothing."""
        mark, names = self.store.mark(), {project['id']: project['name'] for project in self.store.rows('SELECT id, name FROM projects')}
        found = list(self.watch.questions(names)) if self.watch else []
        for task in self.store.rows("SELECT * FROM tasks WHERE state='asks' ORDER BY id"):
            if (question := task['data'].get('question')) and not quiet(task):
                actions, free = accepts(task)
                found.append({'name': f"{mark}.{task['id']}.{task['data'].get('asked', 0)}", 'project': names[task['project']], 'project_id': task['project'],
                              'task': task['title'], 'task_id': task['id'], 'text': self.explained(question, task['data'].get('choice')), 'actions': actions, 'free': free})
        # Of a conversation only the last question, until the owner writes there; what they wrote while it was being made counts too.
        for row in self.store.rows("""SELECT * FROM messages AS q WHERE asks<>'' AND id=(SELECT MAX(id) FROM messages WHERE project=q.project AND asks<>'')
                AND NOT EXISTS (SELECT 1 FROM messages WHERE project=q.project AND who='owner' AND task IS NULL AND id>CAST(q.asks AS INTEGER)) ORDER BY id"""):
            found.append({'name': f"{mark}.m{row['id']}", 'project': names[row['project']], 'project_id': row['project'], 'task': '', 'task_id': None,
                          'text': row['text'], 'actions': [], 'free': True})
        return found

    def waiting(self, mark='', after=0, back=FIRST, talk=None, watch_actions=True):
        """Open questions, and the news after number `after` of the database `mark`; of another one only those of the
        last `back` seconds (how long Telegram has been on), and never more than the last hour's."""
        own = self.store.mark()
        if mark != own:
            after = self.store.rows('SELECT COALESCE(MAX(id), 0) AS id FROM news WHERE at<=?', self.clock() - (back if 0 <= back <= FIRST else FIRST))[0]['id']
        news = self.store.rows('SELECT news.*, projects.name FROM news JOIN projects ON projects.id=news.project WHERE news.id>? ORDER BY news.id LIMIT ?', after, BATCH)
        result = {'subscriptions': self.watch.subscriptions() if self.watch else [], 'mark': own, 'after': after, 'questions': self.questions(),
                'news': [{'id': row['id'], 'project': row['name'], 'task_id': row['task'], 'text': row['text'], 'can_stop': bool(row['can_stop']),
                          'pictures': len(row['pictures'])} for row in news]}  # How many pictures, never where they lie.

        if talk is not None:
            if mark != own or talk < 0:
                cutoff = self.clock() - (back if 0 <= back <= FIRST else FIRST)
                talk = self.store.rows("SELECT COALESCE(MAX(id),0) AS id FROM messages WHERE at<=?", cutoff)[0]['id']
            result['talk_after'] = talk
            result['talk'] = self.store.rows("""SELECT m.id, p.name AS project, m.text FROM messages m
                JOIN projects p ON p.id=m.project WHERE m.who='controller' AND m.id>? ORDER BY m.id LIMIT 20""", talk)
            # Old open questions do not consume a batch slot or advance the stream.
            result['open_talk'] = []
            for question in result['questions'][:]:
                if question['name'].startswith(own + '.m'):
                    result['questions'].remove(question)
                    number = int(question['name'].split('.m')[1])
                    if number <= talk:
                        result['open_talk'].append(dict(id=number, project=question['project'], text=question['text']))
        if not watch_actions:
            for question in result['questions']:
                actions = question['actions']
                if any(a in ('approve','fix','stop') for a in actions):
                    question['actions'] = [a for a in actions if a not in ('approve','fix','stop')]
                    question['text'] = self.tr('Откройте вкладку «Работа», чтобы прочитать всё и разрешить задачу.')+'\n'+question['text']
        return result

    def take_reply(self, d):
        address = clean(d.get('address'), 128, 'Адрес')
        source = clean(d.get('source'), 160, 'Telegram')
        text = clean(d.get('text'), 4000, 'Ответ')
        target = re.fullmatch(re.escape(self.store.mark()) + r'\.([mt])([1-9][0-9]{0,17})', address)
        if not target:
            raise ValueError('Запись не найдена')
        with self.lock:
            if self.store.rows('SELECT id FROM messages WHERE source=?', source):
                return {'ok': True}
            number = int(target[2])
            quote = ''
            if target[1] == 't':
                task = self.store.one('tasks', number)
                project, quote = task['project'], task['title']
            else:
                message = self.store.one('messages', number)
                if message['who'] != 'controller':
                    raise ValueError('Запись не найдена')
                project = message['project']
                if self.store.rows("SELECT 1 FROM messages WHERE project=? AND id>? AND who='controller' LIMIT 1", project, number):
                    quote = message['text'][:200]
            if quote:
                text = '> ' + ' '.join(quote.split()) + '\n\n' + text
            return self.say({'project': project, 'text': text}, source=source)

    def news_picture(self, news, number):
        rows = self.store.rows('SELECT pictures FROM news WHERE id=?', news)
        if not rows or not 0 <= number < len(rows[0]['pictures']):
            raise ValueError('Запись не найдена')
        kept, root = rows[0]['pictures'][number], (self.runs.directory / 'shots').resolve()
        path = Path(kept['path'])
        try:
            known = not windows.linked(path) and root in path.resolve().parents and path.stat().st_size <= LARGEST
            data = path.read_bytes() if known else b''
        except OSError:
            data = b''
        if not data.startswith(PNG) or hashlib.sha256(data).hexdigest() != kept['sha256']:
            raise ValueError('Запись не найдена')
        return data

    def take_answer(self, d):
        """An answer from Telegram: `do` is text or a button of `accepts`. The same steps as the page's, for this very question only."""
        what = d.get('do')
        with self.lock:
            found = next((question for question in self.questions() if question['name'] == d.get('question')), None)
            if found is None:
                raise ValueError(CLOSED)
            if what not in found['actions'] and not (what == 'text' and found['free']):
                raise ValueError('Неверный вариант ответа')
            text = clean(d.get('text'), 4000, 'Ответ') if what == 'text' else self.tr('Попробовать ещё раз')
            if found.get('proposal'):
                return self.watch.act(dict(project=found['project_id'],id=found['proposal'],mark=found['mark'],do=what))
            if found.get('watch'):
                self.store.update('watchers',found['watch'],due=self.clock())
                return
            if found['task_id'] is None:
                return self.say({'project': found['project_id'], 'text': text})
            return self.act({'id': found['task_id'], 'do': what} if what in ('fix', 'stop', 'cloud', 'accept', 'merge', 'new', 'now', 'wait') else {'id': found['task_id'], 'do': 'answer', 'text': text})
