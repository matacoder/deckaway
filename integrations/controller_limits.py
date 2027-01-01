"""A task that stopped because the agents' limits are used up: who is out, when to go on, and the owner's two buttons.

Such a task is in the state `asks` with `choice: 'limit'` and goes on by itself, from the same step, once an agent fit for
that step is free. Its `limit` keeps: quiet (the owner chose to wait: no question any more), force (the owner said "now":
every fit agent is tried once, whatever its limit), agents (whose limit is used up), tried (who was tried on that word),
held (agents the limits call free but which have just failed: not before `next`), tries (how many times that happened).
The limits are read before the engine's lock is taken: reading may be slow, and the owner's buttons need that lock.
"""
import subprocess

try:
    import locales
except ModuleNotFoundError:
    locales = None

from . import controller_agents as agents, controller_signin as signin
from .controller_additions import PLANNING
from .controller_rules import quiet

WAITS = (15 * 60, 30 * 60, 60 * 60)  # Until an agent that refused although its limit looked free is tried again.
# What the question was before 3.10: such tasks begin to wait by themselves too.
NOBODY = 'Ни один агент сейчас не может взять этот шаг: лимиты исчерпаны или агенты не отвечают. Попробовать ещё раз?'
THREE, SPENT = 'Три попытки подряд не дали результата. Попробовать ещё раз?', 'Лимит исчерпан'
GOES_ON = 'Когда лимит вернётся, задача продолжится сама.'


def everywhere(*parts, joined='{}'):
    """These words in every language: the panel's own may have been changed since the question was asked."""
    known = [locales.messages(language['code']) for language in locales.available()] if locales else []
    return {joined.format(*(said.get(part, part) for part in parts)) for said in ({}, *known)}


def earlier_questions():
    return everywhere(NOBODY) | everywhere(THREE, SPENT, joined='{} ({})')


class Limits:
    last_usage = None  # Last successful read for notices between ticks.
    usage_read = None  # The limits as read for this look of the engine; None when no task needs them.
    old_questions = None  # Questions of an earlier version still to be looked for, once after a start.

    # Reading, without the engine's lock.
    def look(self):
        tasks = self.store.rows("SELECT state, stage, data FROM tasks WHERE state IN ('asks', 'running')")
        if self.old_questions is None:
            self.old_questions = earlier_questions() if any(task['state'] == 'asks' for task in tasks) else ()
        queued = self.store.rows("SELECT id FROM tasks WHERE state='queued' AND start_after<=? LIMIT 1", self.clock())
        if not queued and not any(task['state'] == 'running' or task['data'].get('limit') or task['data'].get('signin') or self.asked_before(task) for task in tasks):
            return False  # Idle snapshot. Work arriving before the lock needs a fresh look.
        try:
            return self.usage() or {}
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:  # The other tasks go on.
            print(f'Controller limits: {type(error).__name__}', flush=True)
            return None

    def limits(self):
        return agents.standing(self.usage_read or {}, self.clock())

    # Who takes a step.
    def able(self, stage):
        here = agents.workers()
        return [agent for agent in agents.PROGRAMS if agent in agents.FIT.get(stage, ()) and agent in here and signin.ready(agent, self.clock())]

    def choose(self, stage, data):
        """The agent for this start, None when nobody is left. One that gave no answer is asked again only after all others."""
        author = data.get('author', {}).get('architecture' if stage == 'arch_review' else 'build')
        avoid = (author,) if stage.endswith('_review') else ()
        states, here, tried, spent = self.limits(), self.able(stage), data.get('tried', []), data.get('spent', [])
        agent = agents.pick(stage, states, here, avoid=avoid, tried=tried)
        if agent is None and (data.get('limit') or {}).get('force'):
            agent = agents.pick(stage, {}, here, avoid=avoid, tried=tried)
        if agent is None and (agent := agents.pick(stage, states, here, avoid=avoid, tried=spent)):
            data['tried'] = list(spent)
        while agent and not signin.claim(agent, self.clock()):
            here.remove(agent)  # A conversation or watcher took the trial meanwhile.
            agent = agents.pick(stage, {} if (data.get('limit') or {}).get('force') else states, here, avoid=avoid, tried=data.get('tried', []))
        return agent

    def nobody(self, task):
        """No agent for the step: none on this computer, or all of them out of their limits."""
        if self.signin_question(task):
            return None
        if self.able(task['stage']):
            return self.limited(task)
        missing = [agent for agent in agents.PROGRAMS if agent in agents.FIT[task['stage']]]
        return self.ask(task, self.tr('На этом компьютере нет агента, который может взять этот шаг: {0} не установлены или не могут здесь работать.')
                        .replace('{0}', self.listing(missing)), 'again')

    def by_limit(self, task):
        """Are several failures in a row about limits? A forced start counts an agent whose limit is known to be used up,
        in whatever words it refused."""
        data = task['data']
        if data.get('spent') or not (data.get('limit') or {}).get('force'):
            return bool(data.get('spent'))
        states = self.limits()
        return any(states.get(agent) == 'blocked' for agent in data.get('tried', ()))

    def limited(self, task):
        data, states, here = dict(task['data']), self.limits(), self.able(task['stage'])
        before = data.get('limit') or {}
        free = [agent for agent in here if states.get(agent) != 'blocked']
        out = [agent for agent in here if agent not in free or agent in data.get('spent', ())] or here
        tried = [agent for agent in here if agent in data.get('tried', ())] if before.get('force') else []
        held = free if data.get('fails') else []
        tries = before.get('tries', 0) + bool(held)
        data['limit'] = {'quiet': bool(before.get('quiet')), 'agents': out, 'tried': tried, 'held': held, 'tries': tries,
                         'next': self.clock() + (WAITS[min(tries, len(WAITS)) - 1] if held else 0)}
        words = 'Сейчас пробовали {0}: лимит ещё не вернулся.' if tried else 'Лимит кончился у {0}, поэтому этот шаг сейчас взять некому.'
        # What came of the program's own attempt is no news, and one who chose to wait is not called again.
        known = bool(before) and (not before.get('force') or before.get('quiet'))
        return self.ask({**task, 'data': data}, self.tr(words).replace('{0}', self.listing(tried or out)), 'limit', known)

    def listing(self, names):
        names = [agents.TITLES[name] for name in names]
        return ', '.join(names) if len(names) < 2 else self.tr('{0} и {1}').replace('{0}', ', '.join(names[:-1])).replace('{1}', names[-1])

    # Going on by itself.
    def returned(self, project):
        """The oldest waiting task of the project that can go on, already going: one at a look."""
        if self.usage_read is None or self.store.settings(project)['paused']:
            return None
        if task := self.signin_returned(project):
            return task
        states = self.limits()
        for task in self.store.rows("SELECT * FROM tasks WHERE project=? AND state='asks' ORDER BY id", project['id']):
            if task['data'].get('choice') != 'limit':
                continue
            able, limit = [agent for agent in self.able(self.coming(task)) if states.get(agent) != 'blocked'], task['data']['limit']
            again = all(agent in limit['held'] for agent in able)  # Only those that refused: a try, not a returned limit.
            if able and (not again or self.clock() >= limit['next']):
                words = 'Пробую ещё раз, хотя агент недавно отказал: {0}' if again else 'Лимиты вернулись, продолжаю: {0}'
                self.store.say(project['id'], 'event', self.tr(words).replace('{0}', task['title']), task['id'])
                return self.go_on(task)
        return None

    def coming(self, task):
        """The step the task begins with: words added meanwhile return it to its plan (`Additions.revise`)."""
        stage = task['stage']
        return 'architecture' if task['data'].get('fresh') and stage not in (*PLANNING, 'place') else stage

    def go_on(self, task, **limit):
        data = {**task['data'], 'question': '', 'choice': '', 'run': None, 'tried': [], 'spent': [], 'fails': 0, 'limit': {**task['data']['limit'], **limit}}
        self.store.move(task['id'], ('asks',), 'running', data=data)
        return self.store.one('tasks', task['id'])

    # The owner's buttons: they only write the decision down, the engine's next look does the rest.
    def press(self, task, what):
        if task['state'] != 'asks' or task['data'].get('choice') != 'limit':
            raise ValueError('Состояние задачи уже изменилось')
        if what == 'now':
            self.go_on(task, force=True)
        elif quiet(task):
            return
        else:
            self.store.update('tasks', task['id'], data={**task['data'], 'limit': {**task['data']['limit'], 'quiet': True}})
        self.store.say(task['project'], 'owner', self.tr('Сделать сейчас' if what == 'now' else 'Ждать лимитов'), task['id'])

    # Tasks an earlier version left with a question that waited for an answer.
    def asked_before(self, task):
        return bool(self.old_questions) and task['state'] == 'asks' and task['stage'] in agents.FIT and task['data'].get('question') in self.old_questions

    def renew(self):
        if not self.old_questions:
            return
        rows = [task for task in self.store.rows("SELECT * FROM tasks WHERE state='asks' ORDER BY id") if self.asked_before(task)]
        if rows and self.usage_read is None:
            return  # The limits could not be read: at the next look.
        for task in rows:
            self.nobody({**task, 'data': {**task['data'], 'tried': [], 'spent': [], 'fails': 0}})
        self.old_questions = ()

    # What the page shows.
    def limit_shown(self, data, usage):
        if data.get('choice') != 'limit':
            return None
        limit = data['limit']
        return {'quiet': limit['quiet'], 'agents': limit['agents'], 'tried': limit['tried'], 'at': agents.returns(usage, limit['agents'], self.clock())}
