"""How a task goes on by itself: what the program decides without the owner.

One writer: where finished work rolls out by itself, tasks of one repository are planned beside each other, but only one at a
time writes code, passes the checks and rolls out (`writing` in its data); the others wait before the building, and the oldest
of them is the next. So nobody's finished work has to be fitted to somebody else's, and every building starts from the main
branch as it is by then.
Sent back: every kind of check has its own count (`sent`), so a slip a test finds takes nothing from the reviews. The
design and the journey reviews are asked for the last polish only so many times: then the task goes on and names what is left.
A code review knows what was sent back before it (`told`) and tells apart what must be fixed and what can stay (`later`).
Trouble: an error of the program's own work (network, git) is tried again after a pause before the owner hears of it.
"""
from pathlib import Path
import re
import subprocess
import traceback

from . import controller_agents as agents, controller_briefs as briefs, controller_places as places
from .controller_limits import everywhere
from .controller_rules import following, notes_of

WRITING = ('build', 'checks', 'code_review', 'show', 'design_review', 'journey_review', 'commit', 'rollout', 'ship')
RETURNS = {'checks': 4, 'show': 3, 'commit': 3, 'ship': 2, 'code_review': 4, 'design_review': 2, 'journey_review': 2}  # Times one may send the work back.
POLISH = ('design_review', 'journey_review')
UNBEGUN, SILENT = 600, 1800  # Seconds without a word: before the first step, and after it (a long test run is silent too).
PAUSES = (60, 300)  # Seconds before the program's own failed work is tried again.
# Questions of earlier versions that nobody has to answer any more.
FAULT = 'Код исправляли {0} раза, но серьёзная ошибка осталась. Исправлять дальше или принять как есть?'
NOT_PASSED = 'Исправляли {0} раза, но проверка всё ещё не проходит. Попробовать иначе? Можно подсказать словами.'
EMPTY, ROUNDS_OVER = 'Агент ничего не изменил. Попробовать ещё раз?', 'Переделывали {0} раза, замечания остались. Продолжить?'


NO_CHANGE = 'Агент не смог ничего изменить. Что делать дальше?'
DISPUTE = (r'(?:неверн\w+|неправильн\w+|не тот|не в том|другом) репозитор\w*|wrong repo(?:sitory)?|'
           r'должн[оаы] делаться в|это не здесь,? а в|'
           r'(?:задач\w+|работ\w+) (?:относится к|должна быть в|нужно делать в)|'
           r'(?:доработайте|перенесите|переделайте) (?:план|задачу|работу) (?:для|в)|'
           r'(?:task|work) belongs in|move (?:the )?(?:task|work) to|(?:нужно|надо) (?:делать|реализовать) в')
PLACE_QUESTION = (r'в каком репозитор|какой репозитор|перенести (?:задачу|работу|в)|сменить репозитор|'
                  r'which repo|move the task|switch repos|wrong repo|не тот репозитор')


class Recovery:
    def hung(self, run):
        """Has nothing come from this agent for too long? Every one of them tells each step as it goes; a program without
        a network may wait for ever and say nothing. A local model's launcher watches over its own agent."""
        if run['agent'] in ('code', 'local'):
            return False
        quiet = self.clock() - max(run['started'], self.runs.heard(run['id']))
        return quiet >= SILENT or quiet >= UNBEGUN and not agents.steps(run['agent'], self.runs.text(run['id'], 'out'))

    # One writer in a repository.
    def writer(self, task):
        """The task that writes in this repository now, None when this one may."""
        settings = self.store.one('repos', task['repo'])['settings']
        if task['data'].get('writing') or not (settings.get('auto') and settings.get('ship')):
            return None
        rows = self.store.rows("SELECT id, title, data FROM tasks WHERE repo=? AND state='running' AND id<>? ORDER BY id", task['repo'], task['id'])
        # One tick looks at the tasks in turn: without the second line a turn set free always went to a later task, never to an earlier one.
        return next((row for row in rows if row['data'].get('writing')), None) or next(
            (row for row in rows if row['id'] < task['id'] and row['data'].get('behind') and row['data'].get('until', 0) <= self.clock()), None)

    def wait_for_writer(self, task, other):
        data = task['data']
        if data.pop('model_wait', None) or data.get('behind') != other['id']:
            data['behind'] = other['id']
            self.store.update('tasks', task['id'], data=data)

    def turn(self, task):
        """Does the task go on now? One that waits for its turn is looked at again at every tick."""
        data = task['data']
        if task['stage'] not in WRITING or data.get('prepare'):
            return True
        other = self.writer(task)
        if other:
            self.wait_for_writer(task, other)
            return False
        if data.get('behind'):
            data['behind'] = 0
            self.store.update('tasks', task['id'], data=data)
        data['writing'] = True
        return True

    def renewed(self, task):
        """Before anything is written the task moves to the main branch as it is now: its copy may have waited for hours."""
        data = task['data']
        if task['stage'] not in ('journey', 'architecture', 'build') or not data.get('tree') or not data.get('base') or data.get('aside'):
            return
        base = places.freshen(self.store.one('repos', task['repo']), data['tree'], data['base'])
        data['newer'] = task['stage'] == 'build' and (data.get('newer', False) or base != data['base'])
        if base != data['base']:  # The tree has moved already: a stop before the start of the stage must not forget it.
            data['base'] = base
            self.store.update('tasks', task['id'], data=data)

    def fitted(self, project, task):
        """The main branch moved while this was being written: laid over it before anyone checks -> were there conflicts."""
        data = task['data']
        def remember(target):
            # Keep the running step intact until its transition succeeds.
            saved = self.store.one('tasks', task['id'])['data']
            fitting = {'run': saved['run'], 'target': target}
            self.store.update('tasks', task['id'], data={**saved, 'fitting': fitting})

        base, conflicts = places.follow(self.store.one('repos', task['repo']), data['tree'], data['base'], task['id'], remember)
        data['base'] = base
        if not conflicts:
            return False
        self.conflicted(project, task, conflicts)
        return True

    def conflicted(self, project, task, conflicts):
        data = task['data']
        self.decide(task, 'build', 'void', 'base')
        self.decide(task, 'build', 'refit', 'base')
        data.update(resolving=True, notes=[briefs.REFIT_NOTE + '\n'.join(conflicts)], redo=True)
        self.store.say(task['project'], 'event', self.tr('Основная ветка изменилась, подгоняю под неё: {0}').replace('{0}', task['title']), task['id'])
        return self.enter(project, task, 'build')

    # Work sent back.
    def sent_back(self, task):
        """-> may it be sent back once more. The count of the checks begins anew once they pass, those of the reviews do not."""
        sent = dict(task['data'].get('sent', {}))
        sent[task['stage']] = sent.get(task['stage'], 0) + 1
        task['data']['sent'] = sent
        return sent[task['stage']] <= RETURNS[task['stage']]

    def told(self, task):
        """What the code reviews of the present plan have sent back so far -> (how many times, the notes)."""
        times, notes = 0, []
        for run in self.store.rows("SELECT stage, state, report FROM runs WHERE task=? AND stage IN ('architecture', 'code_review') ORDER BY id", task['id']):
            if run['stage'] == 'architecture':
                times, notes = 0, []
            elif run['state'] == 'changes':
                times, notes = times + 1, [*notes, *notes_of(run['report'])]
        return times, notes[-20:]

    def unsettled(self, task, report):
        """A serious fault the builder could not get rid of: said as a person would notice it, with two buttons."""
        words = self.tr(FAULT).replace('{0}', str(RETURNS['code_review']))
        fault = report.get('owner') if isinstance(report.get('owner'), str) and report['owner'].strip() else notes_of(report)[0]
        return self.ask(task, f"{words}\n{fault.strip()[:600]}", self.choice(task['data']) or 'stuck')

    def accept(self, task):
        """The owner takes the work as it is: what the review still says is kept for later, and a later review is told so."""
        answers = [*task['data'].get('answers', []), {'question': task['data'].get('question', ''), 'answer': self.tr('Принять как есть')}]
        data = {**task['data'], 'answers': answers, 'sent': {}, 'question': '', 'choice': '', 'run': None, 'tried': [], 'fails': 0, 'stuck': False}
        self.left({'data': data}, {'notes': data.get('notes')})
        data['notes'] = []
        self.store.move(task['id'], ('asks',), 'running', stage=following('code_review', data), data=data)

    def left(self, task, report):
        """The last wishes of a review that is about polish: kept for the owner, in the way of nothing."""
        known = task['data'].get('left', [])
        task['data']['left'] = [*known, *(note for note in notes_of(report) if note not in known)][:20]

    def leftovers(self, task):
        notes = task['data'].get('left')
        return self.tr('Осталось на потом:') + '\n' + '\n'.join(f'- {note[:300]}' for note in notes[:5]) if notes else ''

    # Nothing was written.
    def empty(self, project, task):
        """The builder changed nothing: the plan was wrong, or the place, or it is there already. The architect looks at its
        reason once; then the owner decides, and sees the reason too."""
        data, report = task['data'], task['data'].get('reports', {}).get('build', {})
        if not data.get('local') and data.get('author', {}).get('build') == 'local':
            return self.automatic_failed(project, task)
        if data.get('local'):
            return self.ask(task, self.tr(EMPTY), 'local')
        why = '\n'.join([str(report.get('summary') or ''), *(str(one) for one in report.get('left') or [] if isinstance(report.get('left'), list))]).strip()[:1500]
        if data.get('emptied'):
            data['replan'] = True
            return self.ask(task, f"{self.tr(NO_CHANGE)}\n{why}".strip())
        data.update(emptied=True, notes=[briefs.EMPTY_NOTE + why], plans=1, refitted='')
        return self.enter(project, task, 'architecture')

    # The program's own trouble.
    def as_left(self, task):
        """The task as the failed step left it. What that step had put aside in Git is known only to `task` itself."""
        found = self.store.one('tasks', task['id'])
        if not found['data'].get('fresh'):  # Only putting aside for a new plan is written down last.
            return found
        return {**found, 'data': {**found['data'], **{name: task['data'][name] for name in ('aside', 'kept_notes', 'redo') if name in task['data']}}}

    def stumbled(self, task, error):
        """-> will it be tried again by itself."""
        found = self.as_left(task)
        times = found['data'].get('stumbles', 0)
        place = [f'{Path(step.filename).name}:{step.lineno}' for step in traceback.extract_tb(error.__traceback__)[-3:]]
        print(f"Controller task {task['id']} at {found['stage']}: {type(error).__name__} ({' > '.join(place)})", flush=True)
        if times >= len(PAUSES) or found['state'] not in ('queued', 'running'):
            return False
        until = self.clock() + PAUSES[times]
        more = {'start_after': until} if found['state'] == 'queued' else {}
        self.store.update('tasks', task['id'], data={**found['data'], 'stumbles': times + 1, 'until': until}, **more)
        return True

    # Questions an earlier version left open.
    def disputed(self, task, question, rounds, unchanged):
        """A plan review can send work on to the builder even after two objections."""
        plan = task['stage'] == 'architecture'
        if not plan and not unchanged and not task['data'].get('stuck') and question not in rounds:
            return False
        # Filter by stage only after finding the last return. A red rollout is recorded as failed.
        rows = self.store.rows("""SELECT id, stage, report FROM runs WHERE task=? AND
            (state='changes' OR (stage='ship' AND state='failed')) ORDER BY id DESC LIMIT 1""", task['id'])
        if not rows or rows[0]['stage'] not in ('arch_review', 'code_review', 'journey_review'):
            return False
        last = rows[0]
        if task['data'].get('choice') == 'stuck' and last['stage'] != 'code_review':
            return False
        if plan and last['stage'] != 'arch_review':
            return False
        report = last['report']
        lines = [str(report.get('summary') or ''), *notes_of(report)]
        review = '\n'.join(lines)
        if unchanged:
            builds = self.store.rows("""SELECT report FROM runs WHERE task=? AND id>? AND stage='build'
                AND state='ok' ORDER BY id DESC LIMIT 1""", task['id'], last['id'])
            if builds:
                lines.extend(str(builds[0]['report'].get(key) or '') for key in ('summary', 'left', 'elsewhere_why'))
            lines.append(question.partition('\n')[2])

        def named(name):
            return r'(?<![\w./\\-])' + re.escape(name) + r'(?![\w/\\-]|\.\w)'

        current = named(self.store.one('repos', task['repo'])['name'])
        for repo in self.neighbours(task):
            if repo['id'] == task['repo']:
                continue
            name = named(repo['name'])
            if plan and not (re.search(name, question, re.I) and re.search(PLACE_QUESTION, question, re.I)):
                continue
            # The two locations can be described in separate sentences of the same review.
            there = r'\bв\s+[`«"]?' + name
            existing = there + r'[`»"]?\s+уже есть\b|\bуже есть\s+' + there
            if re.search(current, review, re.I) and re.search(existing, review, re.I):
                return report, review
            pattern = r'(?:' + DISPUTE + r')[^.!?\n]{0,100}' + name
            for line in lines:
                if re.search(pattern, line, re.I):
                    return report, line
        return False

    def answered_by_itself(self):
        """At startup, recheck disputed placements once, keeping the tree reserved until the decision."""
        empty, no_change = everywhere(EMPTY), everywhere(NO_CHANGE)
        rounds = {words.replace('{0}', '3') for words in everywhere(ROUNDS_OVER)}
        for task in self.store.rows("SELECT * FROM tasks WHERE state='asks' AND stage IN ('build','architecture') ORDER BY id"):
            data, question = task['data'], task['data'].get('question') or ''
            if data.get('choice') and not (data['choice'] == 'stuck' and task['stage'] == 'build' and data.get('stuck')):
                continue
            if data.get('fixed') or data.get('rechecked') or data.get('leaving'):
                continue
            unchanged = task['stage'] == 'build' and (question in empty or question.partition('\n')[0] in no_change)
            if dispute := self.disputed(task, question, rounds, unchanged):
                review, reason = dispute
                data['placement_reason'] = list(dict.fromkeys([reason, str(review.get('summary') or ''), *notes_of(review)]))
                resume = 'architecture'
                if not unchanged and task['stage'] == 'build' and self.can_resume(task) and data.get('base'):
                    try:
                        tree = data['tree']
                        if (places.git(tree, 'diff', '--name-only', data['base'], '--') or
                                places.git(tree, 'ls-files', '--others', '--exclude-standard')):
                            resume = 'checks'
                    except (ValueError, OSError, subprocess.SubprocessError):
                        continue  # Leave the question open if the tree cannot be inspected.
                data.pop('replan', None)
                data.update(rechecked=True, resume_stage=resume, choice='', question='', run=None, tried=[], fails=0, sent={})
                data.pop('stuck', None)
                if resume == 'architecture':
                    data['notes'] = notes_of(review)
                if self.store.move(task['id'], ('asks',), 'running', stage='place', data=data):
                    self.store.say(task['project'], 'event', self.tr('Продолжаю сам: {0}').replace('{0}', task['title']), task['id'])
                continue
            if data.get('choice') or task['stage'] != 'build' or not (question in empty | rounds or self.over_notes(data)):
                continue
            data = {**data, 'question': '', 'stuck': False, 'run': None, 'tried': [], 'fails': 0, 'sent': {}}
            data.update(round=data.get('round', 1) + 1, redo=True)
            if question in empty:
                why = str(data.get('reports', {}).get('build', {}).get('summary') or '')
                data.update(emptied=True, plans=1, notes=[briefs.EMPTY_NOTE + why])
                task['stage'] = 'architecture'
            if self.store.move(task['id'], ('asks',), 'running', stage=task['stage'], data=data):
                self.store.say(task['project'], 'event', self.tr('Продолжаю сам: {0}').replace('{0}', task['title']), task['id'])

    @staticmethod
    def over_notes(data):
        """3.11 to 3.13 stopped at the fifth code review, also for a trifle."""
        asked = tuple(words.replace('{0}', str(RETURNS['code_review'])) for words in everywhere(NOT_PASSED))
        return data.get('sent', {}).get('code_review', 0) > RETURNS['code_review'] and str(data.get('question')).startswith(asked)
