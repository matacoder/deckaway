"""What the gateway asks its connected computers: questions, session lists and Telegram state.

Computers are asked in parallel, so an offline one costs one timeout instead of one per computer.
A computer that fails keeps its last answer for a while: a network blip must not look like its
questions were answered (Telegram would retire and later re-send them, notifications would fire
twice) or like every session finished.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
from urllib.parse import urlencode

from .decks import POLL_LIMIT
from .questions import Question

FAILURES = (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError)
QUESTIONS_STALE_FOR = 300
QUESTION_BACKOFF = 30
SESSIONS_EVERY = 10
NEWS_PICTURE = 10 * 1024 * 1024


def get_json(decks, identity, path, timeout=5, method='GET', body=None):
    """One call to a connected computer -> (status, dict); anything but a JSON object raises ValueError."""
    args = () if body is None else (body,)
    status, _, raw = decks.request(identity, method, path, *args, timeout=timeout, limit=POLL_LIMIT)
    try:
        data = json.loads(raw)
    except ValueError:
        raise ValueError('Remote DeckAway returned invalid JSON') from None
    if not isinstance(data, dict):
        raise ValueError('Remote DeckAway returned an unexpected answer')
    return status, data


def each(decks, fetch):
    """Runs fetch(deck) for every computer in parallel -> [(deck, result, error)]."""
    if not decks:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(decks))) as pool:
        futures = [(deck, pool.submit(fetch, deck)) for deck in decks]
    results = []
    for deck, future in futures:
        try:
            results.append((deck, future.result(), None))
        except FAILURES as error:
            results.append((deck, None, error))
    return results


class Gateway:
    def __init__(self, decks, clock=time.monotonic):
        self.decks = decks  # Callable returning the connected-decks service, which the panel may replace.
        self.clock = clock
        self.lock = threading.Lock()
        self.backoff = {}     # deck id -> monotonic time before which questions are not asked again
        self.snapshot = {}    # deck id -> (asked_at, questions)
        self.sessions_at = None
        self.session_items = []
        self.sessions_lock = threading.Lock()  # One refresh at a time; network calls stay outside self.lock.

    def connected(self):
        return [deck for deck in self.decks().status().get('decks', []) if deck.get('id')]

    def fetch_questions(self, deck):
        status, data = get_json(self.decks(), deck['id'], '/api/questions')
        if status != 200:
            raise ValueError('questions unavailable')  # Older releases have no /api/questions.
        # The remote fingerprint travels as `instance`: it is what the remote checks on answer.
        return [Question(item['session'], item['agent'], item['id'], item['title'],
                         tuple(o['label'] for o in item['options']), item['selected'],
                         item.get('progress', ''), deck=deck['id'], origin=deck.get('name', ''),
                         label=str(item.get('label') or ''))
                for item in data.get('questions', [])]

    def questions(self):
        """Questions of connected computers, so one Telegram bot on the gateway serves every machine."""
        decks, now = self.connected(), self.clock()
        with self.lock:
            due = [deck for deck in decks if self.backoff.get(deck['id'], 0) <= now]
        for deck, items, error in each(due, self.fetch_questions):
            with self.lock:
                if error:
                    self.backoff[deck['id']] = self.clock() + QUESTION_BACKOFF
                else:
                    self.snapshot[deck['id']] = (self.clock(), items)
        result = []
        with self.lock:
            present = {deck['id'] for deck in decks}
            for identity in list(self.snapshot):
                at, items = self.snapshot[identity]
                if identity not in present or self.clock() - at >= QUESTIONS_STALE_FOR:
                    del self.snapshot[identity]  # Removed computers and answers too old to trust.
                else:
                    result.extend(items)
            self.backoff = {key: until for key, until in self.backoff.items() if key in present}
        return result

    def fetch_sessions(self, deck):
        status, data = get_json(self.decks(), deck['id'], '/api/sessions')
        if status != 200:
            raise ValueError('sessions unavailable')
        sessions = data.get('sessions', [])
        # One malformed entry must not stop notifications for every computer.
        return [{**s, 'deck': deck['id'], 'deck_name': deck.get('name', '')} for s in sessions
                if isinstance(s, dict) and isinstance(s.get('name'), str)]

    def sessions(self):
        """Connected computers' session lists for notification events, refreshed every 10 s."""
        with self.sessions_lock:
            return self.refresh_sessions()

    def refresh_sessions(self):
        if self.sessions_at is None or self.clock() - self.sessions_at > SESSIONS_EVERY:
            previous = {}
            for item in self.session_items:
                previous.setdefault(item['deck'], []).append(item)
            remote = []
            for deck, items, error in each(self.connected(), self.fetch_sessions):
                remote += previous.get(deck['id'], []) if error else items
            self.session_items, self.sessions_at = remote, self.clock()
        return list(self.session_items)

    def telegram_states(self):
        """(computer id, name, its Telegram status) for every connected computer that answered."""
        def fetch(deck):
            status, data = get_json(self.decks(), deck['id'], '/api/integrations', timeout=3)
            return data.get('telegram', {}) if status == 200 else {}
        return [(deck['id'], deck.get('name', ''), state) for deck, state, error in each(self.connected(), fetch)
                if not error and isinstance(state, dict)]

    def decisions(self):
        """{computer id: its decisions} for every connected computer that answered; one that did not is left out,
        so its questions are not taken for answered."""
        def fetch(deck):
            status, data = get_json(self.decks(), deck['id'], '/api/decisions?name=', timeout=5)
            if status != 200 or not isinstance(data.get('decisions'), list):
                raise ValueError('no decisions')
            return data['decisions']
        return {deck['id']: items for deck, items, error in each(self.connected(), fetch) if not error}

    def answer_decision(self, deck, identity, text):
        """Keeps the answer on that computer, then has it typed into the session there."""
        self.confirmed(deck, '/api/decisions_answer', {'id': identity, 'answer': text}, 'answer')
        self.confirmed(deck, '/api/decisions_send', {'ids': [identity]}, 'answer')

    def projects(self, cursors, back):
        """What the projects of connected computers have for their owner -> ({computer id: `Outbox.waiting`}, {id: name} of
        those with a version that cannot say). One that did not answer is in neither."""
        def fetch(deck):
            mark, news, *talk = cursors.get(deck['id'], ('', 0, -1))
            status, data = get_json(self.decks(), deck['id'], '/api/controller_waiting?' + urlencode({'mark': mark, 'after': news, 'back': back, 'watch_actions': 1, **({'talk': talk[0]} if talk else {})}))
            if status == 404:
                return None
            if status != 200:
                raise ValueError('projects unavailable')
            # Taken apart here: one malformed answer must not stop the messages of every computer.
            conversation = {}
            if 'talk' in data:
                conversation['talk_after'] = int(data['talk_after'])
                for key in ('talk', 'open_talk'):
                    conversation[key] = [dict(id=int(m['id']), project=str(m['project']), text=str(m['text'])) for m in data.get(key, [])]
            return {**conversation, **({'subscriptions':data['subscriptions']} if 'subscriptions' in data else {}), 'mark': str(data['mark']), 'after': int(data['after']),
                    'questions': [{'name': str(q['name']), 'project': str(q['project']), 'task': str(q['task']), 'text': str(q['text']), 'free': q['free'] is True,
                                   'actions': [action for action in q['actions'] if action in ('again', 'cloud', 'accept', 'merge', 'new', 'now', 'wait', 'reject', 'approve', 'fix', 'stop')]} for q in data['questions']],
                    'news': [{'id': int(n['id']), 'project': str(n['project']), 'task_id': int(n['task_id']), 'text': str(n['text']), 'can_stop': n['can_stop'] is True,
                              'pictures': int(n['pictures'])} for n in data['news']]}
        asked = [(deck, data) for deck, data, error in each(self.connected(), fetch) if not error]
        return {deck['id']: data for deck, data in asked if data}, {deck['id']: deck.get('name', '') for deck, data in asked if data is None}

    def news_picture(self, deck, news, number):
        status, _, data = self.decks().request(deck, 'GET', f'/api/controller_news_picture?id={int(news)}&n={int(number)}', timeout=20, limit=NEWS_PICTURE)
        if status != 200:
            raise ValueError('no picture')
        return data

    def answer_project(self, deck, question, action, text, language='en'):
        self.confirmed(deck, '/api/controller_answer', {'question': question, 'do': action, 'text': text}, 'answer', language)

    def stop_task(self, deck, task, language='en'):
        self.confirmed(deck, '/api/controller_act', {'id': task, 'do': 'stop'}, 'message', language)

    def answer(self, question, index, text=None):
        request = {'name': question.session, 'id': question.instance, 'index': index}
        if text is not None:
            request['text'] = text
        self.confirmed(question.deck, '/api/answer', request, 'answer')

    def send(self, deck, name, text):
        """Types a message into a session of a connected computer; an unconfirmed send is reported, never repeated."""
        self.confirmed(deck, '/api/send', {'name': name, 'text': text}, 'message')

    def session_info(self, deck, name, language, fresh=False):
        """A connected computer's summary of its own session; earlier versions answer in their own language."""
        query = urlencode({'name': name, 'language': language, **({'fresh': '1'} if fresh else {})})
        status, data = get_json(self.decks(), deck, '/api/session_info?' + query)
        return data if status == 200 else {}

    def confirmed(self, deck, path, request, what, language='en'):
        try:
            status, _, payload = self.decks().request(deck, 'POST', path, json.dumps(request).encode(), timeout=15, language=language)
        except Exception:
            # Transport failure after sending is ambiguous: report it, never resend.
            raise RuntimeError(f'Remote DeckAway did not confirm the {what}') from None
        if status == 200:
            return
        if status in (401, 429) and path == '/api/controller_reply':
            raise RuntimeError(f'Remote DeckAway temporarily unavailable ({status})')
        if status == 404 and path == '/api/controller_reply':
            raise ValueError('Обновите DeckAway на компьютере проекта и ответьте ещё раз.')
        try:
            message = json.loads(payload).get('error')
        except (ValueError, AttributeError):
            message = None
        if 400 <= status < 500 and message:
            raise ValueError(message)
        raise RuntimeError(f'Remote DeckAway did not confirm the {what}')
