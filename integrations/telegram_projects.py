"""Questions and news of projects (controller_outbox.py), of this computer and of every connected one, in the owner's chat.

A question is one message while it is open: the owner answers with a button or a reply, and the answer goes to the
computer of its project, which takes it for that very question only. So an answer whose fate is not known may be given
again. A message whose question is no longer open is deleted; a computer that did not answer a scan keeps its messages.
News go in their order, each once: a row is written before its message is sent, what Telegram clearly did not take is
sent again later, and what may have arrived never is. A button carries the numbers of the row and of the action, so it
works after a restart and in another language.
"""
import json
import re
import time
import threading

from .telegram_talk import Talk, TALK, HINT, parts

EVERY = 10
TRIES = 3  # For a message Telegram refuses for what is in it; one it had no chance to read is tried until it goes.
QUESTION_CHARS, NEWS_CHARS = 1500, 3000
PICTURES, LARGEST, PNG = 10, 10 * 1024 * 1024, b'\x89PNG\r\n\x1a\n'
QUESTIONS, NEWS = 'project_questions', 'project_news'
ANSWER, STOP = re.compile(r'p:(\d{1,12}):([0-3])'), re.compile(r'n:(\d{1,12})')
ACTIONS = {'fix': 'Исправить', 'stop': 'Не исправлять', 'approve': 'Разрешить', 'reject': 'Не брать', 'again': 'Попробовать ещё раз', 'cloud': 'Передать облачному агенту', 'accept': 'Принять как есть', 'merge': 'Дополнить задачу', 'new': 'Новая задача',
           'now': 'Сделать сейчас', 'wait': 'Ждать лимитов'}


def shortened(text, limit):
    """The question stands first and the reason of a failure last, so the middle of a long output goes."""
    if len(text) <= limit:
        return text
    head = limit // 3
    return f'{text[:head].rstrip()}\n[…]\n{text[-(limit - head):].lstrip()}'


class ProjectRelay(Talk):
    def __init__(self, telegram, scan, answer, stop, picture, names=lambda deck: '', clock=time.monotonic, send_reply=None):
        """scan({computer: (mark, news[, talk])}, seconds since Telegram was switched on) -> ({computer id ('' here): what `Outbox.waiting` says} for those that answered,
        {id: name} of those whose version cannot be asked, ids of all); answer(deck, question, action, text);
        stop(deck, task); picture(deck, news, number) -> bytes; names(deck): the computer's name."""
        self.telegram, self.scan, self.answer, self.stop, self.picture = telegram, scan, answer, stop, picture
        self.names, self.clock = names, clock
        self.send_reply, self.reply_lock, self.talkless = send_reply, threading.Lock(), {}
        self.checked, self.outdated = None, {}

    def deliver(self):
        """-> False when it was too early to look."""
        with self.telegram.lock:
            c = self.telegram.config.copy()
        if not self.telegram.eligible(c):
            self.outdated, self.talkless = {}, {}
            return None
        if self.checked is not None and self.clock() - self.checked < EVERY:
            return False
        self.checked = self.clock()
        db = self.telegram.database()
        # What was told while Telegram was off went to notifications and must not come again now. A length of time,
        # not a moment: the clocks of two computers differ.
        since = c.get('enabled_at', 0)
        db.begin_projects(since)
        found, outdated, known = self.scan(db.scan_cursors() if self.send_reply else db.project_cursors(), max(0, time.time() - since))
        with self.telegram.lock:
            if self.telegram.config != c:
                return False
        # A computer that is only silent now is as old as it was.
        self.outdated = {**{deck: name for deck, name in self.outdated.items() if deck in known and deck not in found}, **outdated}
        self.clear(c, db, found, known)
        self.talkless = {deck: name for deck, name in self.talkless.items() if deck in known and deck not in found and deck not in outdated}
        self.talkless.update({deck: self.names(deck) for deck, data in found.items() if deck and 'talk' not in data})
        if self.send_reply:
            self.flush(c, db)
        problem = None
        for deck, data in found.items():
            problem = self.one_by_one(c, db, deck, data) or problem
        if problem:
            raise problem
        return None

    def clear(self, c, db, found, known):
        for row in db.project_questions():
            if 'talk' in found.get(row['deck'], {}) and self.migrate(db, row):
                continue
            gone = row['deck'] not in known or (row['deck'] in found and row['name'] not in {q['name'] for q in found[row['deck']]['questions']})
            if gone and row['status'] != 'answering':  # The one being answered is taken away by its answer.
                if row['message_id'] and row['status'] == 'sent':
                    self.telegram.retire(c, row['message_id'])
                db.forget_project_question(row['id'])
        db.forget_project_cursors([deck for deck in db.project_cursors() if deck not in known])

    def one_by_one(self, c, db, deck, data):
        """-> the last refusal of a message for what is in it; it holds nobody else's. Any other trouble is everybody's and raised."""
        problem = None
        for item in data['questions']:
            try:
                self.ask(c, db, deck, item)
            except Exception as error:
                if not getattr(error, 'refused', False):
                    raise
                problem = error
        if db.project_cursors().get(deck, ('',))[0] != data['mark']:
            db.move_project_cursor(deck, data['mark'], data['after'])
        if 'talk' in data:
            try:
                self.conversation(c, db, deck, data)
            except Exception as error:
                problem = error
        for item in data['news']:
            try:
                self.tell(c, db, deck, data['mark'], item)
            except Exception as error:
                if not getattr(error, 'refused', False):
                    raise
                return error  # The news after it wait for their turn: until it goes or its tries are over.
            db.move_project_cursor(deck, data['mark'], item['id'])
        return problem

    # Sending.
    def ask(self, c, db, deck, item):
        row = db.claim_project(QUESTIONS, deck=deck, name=item['name'], project=item['project'], task=item['task'],
                               actions=json.dumps(item['actions']), free=int(item['free']))
        if row:
            how = 'Чтобы ответить, отправьте текст ответом на это сообщение.' if item['free'] else 'Чтобы ответить, нажмите кнопку.'
            text = '\n\n'.join((shortened(item['text'], QUESTION_CHARS), self.where(item['project'], deck, item['task'], talk=not item['task'], watcher=item['name'].startswith(('proposal.', 'watch.'))), self.telegram.translate(how)))
            buttons = [[{'text': self.telegram.translate(ACTIONS[action]), 'callback_data': f"p:{row['id']}:{i}"}] for i, action in enumerate(item['actions']) if action in ACTIONS]
            self.send(c, db, QUESTIONS, row, text, buttons)

    def tell(self, c, db, deck, mark, item):
        row = db.claim_project(NEWS, deck=deck, mark=mark, news=item['id'], task=item['task_id'], project=item['project'])
        if row:
            self.show(c, db, deck, row, item['pictures'])
            text = item['text']
            buttons = [[{'text': self.telegram.translate('Подожди, не бери'), 'callback_data': f"n:{row['id']}"}]] if item['can_stop'] else []
            footer = '\n\n' + self.where(item['project'], deck)
            if self.send_reply and deck not in self.talkless:
                footer += '\n\n' + self.telegram.translate(HINT)
            if len(text) > NEWS_CHARS or len((text + footer).encode('utf-16-le')) > 8192:
                footer = ' …\n' + self.telegram.translate('Продолжение на странице проекта.') + footer
                text = text[:NEWS_CHARS].rstrip()
            self.send(c, db, NEWS, row, next(parts(text, footer)), buttons)
            db.news_arrived()

    def show(self, c, db, deck, row, count):
        """The pictures first. Without them, or when Telegram does not take them, the words and the button still go."""
        if row['pictured'] or not count:
            return
        pictures = []
        for number in range(min(count, PICTURES)):
            try:
                data = self.picture(deck, row['news'], number)
            except Exception as error:
                print(f'Telegram pictures: {type(error).__name__}', flush=True)
                continue
            if data.startswith(PNG) and len(data) <= LARGEST:
                pictures.append(data)
        try:
            if pictures:
                self.telegram.api.photos(c['token'], c['chat_id'], pictures)
        except Exception as error:
            if not getattr(error, 'uncertain', True) and not getattr(error, 'refused', False):
                db.project_status(NEWS, row['id'], 'pending')
                raise
            print(f'Telegram pictures: {type(error).__name__}', flush=True)
        db.project_status(NEWS, row['id'], 'sending', pictured=1)

    def send(self, c, db, table, row, text, buttons):
        try:
            result = self.telegram.api.call(c['token'], 'sendMessage', chat_id=c['chat_id'], text=text,
                                            **({'reply_markup': {'inline_keyboard': buttons}} if buttons else {}))
            message_id = result['message_id']
        except Exception as error:
            refused = getattr(error, 'refused', False)
            tries = row['tries'] + int(refused)
            # A lost answer may hide a sent message; only a clear refusal is tried again.
            status = 'uncertain' if getattr(error, 'uncertain', True) else 'refused' if tries >= TRIES else 'pending'
            db.project_status(table, row['id'], status, tries=tries)
            raise
        db.project_status(table, row['id'], 'sent', message_id=message_id)
        self.telegram.went('finished')  # Messages go through again.

    def worded(self, text, value):
        return self.telegram.translate(text).replace('{0}', value)

    def where(self, project, deck, task='', talk=False, watcher=False):
        lines = [self.worded('Проект: {0}, переписка' if talk else 'Проект: {0}', project)]
        if task:
            lines.append(self.worded('Наблюдатель: {0}' if watcher else 'Задача: {0}', task))
        if name := self.names(deck):
            lines.append(self.worded('Компьютер: {0}', name))
        return '\n'.join(lines)

    # Answers.
    def callback(self, c, callback):
        """A tap -> what to show in Settings, or None when the button is not a project's."""
        data, message_id = callback.get('data') or '', callback.get('message', {}).get('message_id')
        if match := STOP.fullmatch(data):
            said, done = self.refuse(c, int(match[1]), message_id), 'Задача отменена'
            return self.tapped(c, callback, said or done, bool(said))
        if not (match := ANSWER.fullmatch(data)):
            return None
        row = self.telegram.database().project_row(QUESTIONS, 'id', int(match[1]))
        actions = json.loads(row['actions']) if row else []
        if not row or row['message_id'] != message_id or int(match[2]) >= len(actions):
            return self.tapped(c, callback, 'Эта кнопка недоступна', True)
        action = actions[int(match[2])]
        said = self.pass_on(c, row, action, '')
        problem = self.tapped(c, callback, said or 'Ответ передан', bool(said))
        return problem if said else self.confirm(c, row, action=action) or problem

    def tapped(self, c, callback, text, alert):
        return self.telegram.notify(c['token'], 'answerCallbackQuery', callback_query_id=callback['id'],
                                    text=self.telegram.translate(text)[:200], show_alert=alert)

    def reply(self, c, message, text):
        """A reply to a question's message -> what to show in Settings, or None when it is not one."""
        db = self.telegram.database()
        mid = message['reply_to_message'].get('message_id')
        if not mid:
            return None
        if self.send_reply:
            link = db.project_row(TALK, 'message_id', mid) or db.project_row(NEWS, 'message_id', mid)
            if link:
                return self.queue_reply(c, message, text, link)
        row = db.project_row(QUESTIONS, 'message_id', mid)
        if not row:
            return None
        if not row['free']:
            said = 'У этого вопроса нет варианта для своего ответа; нажмите кнопку'
        elif not text.strip():
            said = 'Здесь принимается только текст. Напишите ответ словами или откройте проект в панели.'
        elif len(text) > 4000:
            said = 'Ответ длиннее 4000 символов'
        else:
            said = self.pass_on(c, row, 'text', text)
        return self.say(c, self.telegram.translate(said), message.get('message_id')) if said else self.confirm(c, row, message.get('message_id'))

    def say(self, c, text, reply_to=None):
        return self.telegram.notify(c['token'], 'sendMessage', chat_id=c['chat_id'], text=text, **({'reply_to_message_id': reply_to} if reply_to else {}))

    def confirm(self, c, row, reply_to=None, *, action=''):
        if row['name'].startswith(('proposal.', 'watch.')):
            if row['name'].startswith('proposal.'):
                result = 'Предложение разрешено. Задача в очереди.' if action == 'approve' else 'Предложение отклонено.'
            else:
                result = 'Повторная проверка запланирована.'
            where = self.where(row['project'], row['deck'], row['task'], watcher=True)
            return self.say(c, self.telegram.translate(result) + '\n\n' + where, reply_to)
        told = self.worded('Ответ передан задаче «{0}».', row['task']) if row['task'] else self.telegram.translate('Ответ передан в переписку проекта.')
        return self.say(c, f"{told}\n\n{self.where(row['project'], row['deck'])}", reply_to)

    def pass_on(self, c, row, action, text):
        """-> '' once the project's computer took the answer, else why not; the question then stays to be answered again."""
        db = self.telegram.database()
        if not db.project_status(QUESTIONS, row['id'], 'answering', before='sent'):
            return 'Этот вопрос не найден или уже закрыт'
        try:
            self.answer(row['deck'], row['name'], action, text)
        except ValueError as error:
            db.project_status(QUESTIONS, row['id'], 'sent')
            return str(error)
        except Exception:
            db.project_status(QUESTIONS, row['id'], 'sent')
            return (self.worded('Ответ не передан: компьютер «{0}» недоступен.', self.names(row['deck'])) + '\n\n'
                    + self.telegram.translate('Вопрос остаётся открытым. Когда компьютер включится, ответьте на него ещё раз.'))
        db.project_status(QUESTIONS, row['id'], 'answered')
        self.telegram.retire(c, row['message_id'])
        return ''

    def refuse(self, c, identity, message_id):
        """"Do not take it" under the news of a task -> '' or why not."""
        db = self.telegram.database()
        row = db.project_row(NEWS, 'id', identity)
        # The number of a task means nothing in a database made anew.
        if not row or row['message_id'] != message_id or db.project_cursors().get(row['deck'], ('',))[0] != row['mark']:
            return 'Эта кнопка недоступна'
        try:
            self.stop(row['deck'], row['task'])
        except ValueError as error:
            return str(error)
        except Exception:
            return self.worded('Задача не отменена: компьютер «{0}» недоступен. Нажмите ещё раз, когда он включится.', self.names(row['deck']))
        self.telegram.retire(c, message_id)
        return ''

    def warning(self):
        """What the owner should know of messages that will not be sent again; '' when there is nothing."""
        troubles = self.telegram.database().project_troubles()
        if 'uncertain' in troubles:
            return 'Неизвестно, дошло ли сообщение проекта до Telegram: повторно оно не отправляется. Проверьте проект в панели.'
        return 'Telegram не принял сообщение проекта. Откройте проект в панели.' if 'refused' in troubles else ''
