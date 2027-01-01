"""The controller of a project: takes the owner's wishes and leads each through one pipeline of stages.

(place) -> (card) -> journey -> architecture -> (architecture review) -> (sample data -> the screen as it is -> mockup) -> build -> checks ->
code review -> (screenshots of the result -> design review) -> journey review -> commit on the task's own branch.
This is a program: clocks, limits, order, permissions and retries are here, and a model is asked only for judgment
(`controller_briefs.py`), so any vendor can take the next stage. Only the repository's own `ship` command publishes: on the owner's word, or by itself where they set `auto`. `features/controller.md`.
"""
import os
import re
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from . import controller_folder
from . import controller_agents as agents, controller_briefs as briefs, controller_local as launcher, controller_places as places, controller_shots as shots
from .controller_additions import Additions
from .controller_finds import Finds
from .controller_files import Files, folders, worded
from .controller_judge import Judge, named
from .controller_limits import Limits
from . import controller_signin as signin
from .controller_signin import Signin
from .controller_outbox import Outbox
from .controller_prepare import STEPS, Prepare, personal
from .controller_quality import Quality
from .controller_queue import Queue
from .controller_recovery import POLISH, NOT_PASSED, RETURNS, Recovery
from .controller_rollout import Rollout
from .controller_routing import Routing
from .controller_rules import FAILS, HUNG, LONGEST, OPEN, branch, checked, clean, commit_message, following, given, later_of, notes_of, pages_of
from . import controller_windows as windows
from .controller_runs import Runs, git
from .controller_seen import WAIT, WAIT_LOOKING, Seen
from .controller_store import Store
from .controller_view import View
from .controller_watch import Watch
from . import controller_watch_requests as watch_requests

EVERY, PLAN_ROUNDS = 3, 2
REVIEWS = ('code_review', 'design_review', 'journey_review')
SEEING = ('samples', 'mockup', 'build', 'design_review', 'journey_review')  # Stages that are given the pictures.
COMMANDS = ('card', 'before', 'checks', 'show', 'commit', 'ship')
RED = 65  # EX_DATAERR from the ship command: the work does not pass its checks on the newest main branch.
OWNER = 78  # EX_CONFIG from a project's own command: the computer is at fault, not the work; the owner decides.
REFIT = 75  # EX_TEMPFAIL from the rollout: the branch has moved on and the work no longer fits it.
REFITS = 3
class Controller(Signin, Rollout, Quality, Queue, View, Prepare, Files, Judge, Additions, Routing, Limits, Recovery, Outbox):
    def __init__(self, directory, tmux, usage, language, tr=str, notify=None, clock=time.time, local=lambda: None, models=list, projects=None, vault=None):
        self.store, self.runs = Store(Path(directory) / 'controllers.sqlite3', clock), Runs(Path(directory) / 'controller', tmux)
        self.usage, self.language, self.tr, self.clock = usage, language, tr, clock
        self.local = local  # The local model's state, only shown: agents are chosen by `usage`.
        self.models = models  # () -> the local models that answer now, this computer's first; it asks other computers.
        self.notify = notify or (lambda text, task: None)  # A notification of this computer; Telegram comes for the news itself.
        self.lock, self.thread, self.crowded = threading.RLock(), None, {}
        self.watch = Watch(self, vault)
        self.finds = Finds(self)
        self.projects = projects or (lambda: self.runs.directory / 'projects')
        self.looked_back = False  # Questions of an earlier version are looked through once after a start.
        self.thinking = {}  # {project: the agent and model asked right now, {} until one is}

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.loop, name='deckaway-controller', daemon=True)
            self.thread.start()
            self.watch.start()
            for project in self.store.rows("""SELECT * FROM projects p WHERE EXISTS
                    (SELECT 1 FROM messages m WHERE m.project=p.id AND m.source<>'' AND m.id>p.heard
                     AND NOT EXISTS (SELECT 1 FROM messages r WHERE r.project=p.id AND r.who='controller' AND r.id>m.id))"""):
                self.start_talk(project)
            if self.finds.root:
                threading.Thread(target=self.finds.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                self.tick()
            except Exception as error:  # The next round tries again; the panel goes on.
                print(f'Controller: {type(error).__name__}', flush=True)
            time.sleep(EVERY)

    def tick(self):
        # Recovery can turn an unanswered question into runnable work before the limits snapshot.
        if not self.looked_back:
            with self.lock:
                if not self.looked_back:
                    self.answered_by_itself()
                    self.looked_back = True
        # Record the queue before an earlier writer can finish during this tick.
        with self.lock:
            waiting = self.store.rows("SELECT id, repo, data FROM tasks WHERE state='running' AND stage='build' ORDER BY id")
            for row in waiting:
                if row['data'].get('model_wait') and (other := self.writer(row)):
                    self.wait_for_writer(row, other)
        if any(0 < row['data'].get('model_wait', 0) <= self.clock() for row in waiting):
            self.catalog = self.borrow()
        candidates = self.store.rows("SELECT * FROM tasks WHERE state='running' AND stage='build'")
        if any(self.lends(row) and not row['data'].get('run') and not self.writer(row) for row in candidates):
            self.automatic_catalog = self.borrow() or {}
        signin.refresh()
        self.usage_read = self.look()  # Before the lock: it may be slow.
        try:
            with self.lock:
                if isinstance(self.usage_read, dict):
                    self.last_usage = self.usage_read
                if self.usage_read is not False:
                    self.renew()
                if self.usage_read is False:
                    # A queued rollout needs no agent quota and looks idle to look().
                    for row in self.store.rows("SELECT DISTINCT project FROM tasks WHERE state='done' AND stage='ship_wait' AND start_after<=?", self.clock()):
                        self.retry_rollouts({'id': row['project']})
                    return
                for project in self.store.rows('SELECT * FROM projects'):
                    self.advance(project)
        finally:
            self.usage_read = self.catalog = self.automatic_catalog = None

    def guard(self, task, step, *arguments):
        try:
            step(*arguments)
        except Exception as error:  # Whatever it is, the other tasks go on.
            if self.stumbled(task, error):
                return
            self.ask(self.as_left(task), self.tr('Не могу продолжить: {0}. Продолжить ещё раз?').replace('{0}', str(error)[:300] if isinstance(error, ValueError) else type(error).__name__))

    def begin(self, project, task):
        if task['stage'] == 'place':  # Repository selection needs no worktree.
            if self.store.move(task['id'], ('queued',), 'running'):
                self.launch(project, self.store.one('tasks', task['id']))
            return
        repo = self.store.one('repos', task['repo'])
        if repo['own']:
            root = self.projects()
            try:
                controller_folder.prepare(self.store, repo, root)
                task['data'].pop('folder_error', None)
            except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as error:
                task['data']['folder_error'] = True
                why = self.tr('Не удалось открыть папку проекта. Проверьте путь, права, свободное место и Git, затем повторите.')
                return self.ask(task, f"{why}\n{repo['path'] or root}\n{error}", 'again')
        wait, own = {}, self.runs.tree(task['id'])
        place = places.take(repo, own, branch(task['id']), self.held(), self.runs.terminals(), wait)
        if place is None:  # Every fixed tree is busy.
            self.wait_tree(task, repo, wait)
            return
        self.clear_pool(task)
        stage = 'card' if repo['settings']['card'] and not task['data'].get('needs_fix') else 'journey'
        data = {**task['data'], 'tree': str(place[0]), 'base': place[1], 'stand': bool(repo['settings']['show'])}
        data.pop('pool_wait', None)
        if places.needs_setup(repo, own, place[0]):
            if data.get('needs_fix'):
                data['setup_after_fix'] = True
            else:
                data['resume'], stage = stage, 'setup'
            data['temporary'] = place[0] == own
        if self.store.move(task['id'], ('queued',), 'running', started=self.clock(), stage=stage, data=data):
            self.launch(project, self.store.one('tasks', task['id']))

    def held(self):
        return {row['data'].get('tree') for row in self.store.rows("SELECT data FROM tasks WHERE state IN ('running', 'asks')")}

    # One stage.
    def launch(self, project, task):
        stage, data = task['stage'], task['data']
        if data.get('needs_fix') and stage not in ('place','journey','architecture','arch_review'):
            plan = data.get('reports',{}).get('architecture',{})
            steps = plan.get('plan')
            steps = steps[:6] if isinstance(steps,list) else [steps or '']
            question = '\n'.join([str(plan.get('summary','')), *map(str,steps)])[:1300]
            return self.ask(task,question+'\n'+self.tr('Исправить?'),'fix')
        if data.get('model_wait', 0) > self.clock() and stage == 'build':
            return None
        if stage == 'rollout' and self.rollout_ready(project, task):
            return None
        if not self.turn(task):
            return None
        self.renewed(task)
        settings, repo, tree = self.store.settings(project), self.store.one('repos', task['repo']), data.get('tree')
        if stage == 'ship' and repo['own']:
            controller_folder.refresh(self.store, repo)
        if stage in ('rollout', 'ship') and self.rollout_command(project, task, repo):
            return None
        if stage in STEPS:
            line, tree = self.prepare_step(project, task)
            if line is None:
                return None
            if not line:
                return self.next_step(project, task)
            agent, chosen, argv, text = 'code', '', windows.shell_argv('-c', line), ''
        elif stage in COMMANDS:
            line = {'checks': self.checks(project, repo), 'before': repo['settings']['show'], 'commit': repo['settings']['commit'] or places.COMMIT}.get(stage) or repo['settings'].get(stage)
            if not line:
                return self.skip(project, task)
            agent, chosen, argv, text = 'code', '', windows.shell_argv('-c', line), commit_message(task) if stage == 'commit' else ''
        else:
            ready, lent = self.lent_model(task)
            if not ready:
                return None
            if not lent:
                self.signin_absent(project, stage, task)
            agent = 'local' if lent else self.choose(stage, data)
            if agent is None:
                return self.nobody(task)
            chosen, pictures = lent['model'] if lent else agents.model(agent, stage), self.runs.shots(task['id'], 'x').parent
            seen = [*([str(pictures)] if stage in SEEING and pictures.is_dir() else []), *folders(self.paths(data))]
            tree, seen, words = self.scout(project, task) if stage == 'place' else (tree, seen, self.brief(stage, task, repo, settings))
            argv, text = agents.command(agent, stage, chosen, tree, seen, self.checks(project, repo) if stage == 'build' else ''), agents.stdin_text(agent, words)
            if lent:
                argv, text = launcher.wrap(lent, argv), f'{briefs.LOCAL_NOTE}\n\n{text}'
        run = self.store.add('runs', task=task['id'], stage=stage, round=data.get('round', 1), agent=agent, model=chosen, state='running',
                             started=self.clock(), report={}, local=named(lent) if agent == 'local' else {})
        self.store.update('tasks', task['id'], data={**data, 'run': run})
        try:
            self.runs.start(run, argv, tree, text, agents.FOLDERS, {**given(task), **({} if agent == 'code' else agents.NO_PUSH)})
        except Exception:
            if agent != 'local' or data.get('local'):
                raise
            self.runs.stop(run)
            return self.local_failed(project, self.store.one('tasks', task['id']), self.store.one('runs', run), launcher.BROKEN)

    def skip(self, project, task):
        """A step the project has no command for: the history says so where its absence matters."""
        why = {'checks': 'У проекта не указана команда проверки', 'show': 'У репозитория не указана команда снимков'}.get(task['stage'])
        if why and not self.store.one('repos', task['repo'])['own']:
            self.store.add('runs', task=task['id'], stage=task['stage'], round=task['data'].get('round', 1), agent='code', model='', state='skipped',
                           started=self.clock(), finished=self.clock(), report={'summary': self.tr(why)})
        return self.enter(project, task, following(task['stage'], task['data']))

    def brief(self, stage, task, repo, settings):
        data = task['data']
        diff = places.change(data['tree'], data['base'])[0] if stage in REVIEWS else ''
        reports = {name: value for name, value in data.get('reports', {}).items() if name != stage and name not in REVIEWS}
        earlier = data.get('earlier_plan') if stage == 'architecture' else None
        work = places.written(data['tree'], data['base'], data['aside']) if earlier and data.get('aside') else ''
        return briefs.brief(stage, task, repo, settings['memory'], self.language, reports, earlier=earlier, work=work,
                            notes=data.get('notes', ()) if stage in ('architecture', 'samples', 'build') else (), told=self.told(task) if stage == 'code_review' else (0, ()), diff=diff,
                            shots=data.get('shots', {}) if stage in SEEING else {}, answers=data.get('answers', ()), card=data.get('card', ''), files=self.paths(data),
                            repos=self.neighbours(task) if stage in briefs.PLACED else (), checks=self.checks(self.store.one('projects', task['project']), repo))

    def follow(self, project, task):
        if task['data'].get('until', 0) > self.clock():  # The program's own trouble is tried again after a pause.
            return None
        if task['data'].get('leaving'):
            return self.finish_move(task)
        if task['data'].get('fresh'):  # Something was added since the last look, or while the task waited for an answer.
            return self.revise(task)
        run = task['data'].get('run')
        if not run:
            return self.launch(project, task)
        code, row = self.runs.code(run), self.store.one('runs', run)
        if code is None and self.runs.alive(run):
            if self.hung(row):
                self.runs.end(run)  # Another agent goes on in this very tree.
                return self.finish(project, task, row, HUNG)
            if self.clock() - row['started'] < LONGEST:
                return None
        if code is None:
            code = self.runs.code(run)  # It may have ended between the two looks.
        if code is None and task['stage'] in STEPS:
            self.runs.end(run)
        else:
            self.runs.stop(run)
        return self.finish(project, task, self.store.one('runs', run), code)

    def finish(self, project, task, run, code):
        stage, output = run['stage'], self.runs.text(run['id'], 'out')
        if stage in STEPS:
            return self.prepared(project, task, run, code, output)
        if code == OWNER and stage in ('before', 'checks', 'show', 'commit', 'ship'):
            words = (output + self.runs.text(run['id'], 'err')).strip()[-1000:]
            self.store.update('runs', run['id'], state='failed', finished=self.clock(), report={'summary': (words.splitlines() or [''])[-1][:300]})
            why = self.tr('Команда проекта не может работать на этом компьютере')
            if stage == 'ship' and self.store.one('repos', task['repo'])['own']:
                why = self.tr('Результат в ветке задачи. Сохраните свои изменения, завершите операции Git, откройте main и повторите.')
                if words.startswith('DECKAWAY_FILES\n'):
                    words = words.split('\n', 1)[1]
                    why = self.tr('Перенесите добавленные файлы из папки проекта или сохраните свои правки и верните прежние версии файлов. Затем повторите сохранение.')
                return self.ask(task, f'{why}\n{words}', 'again')
            return self.ask(task, f'{why}:\n{words}' if words else why)
        if stage == 'rollout':
            return self.rollout_finished(project, task, run, code, output)
        if stage == 'ship':
            return self.shipped(project, task, run, code, output)
        if stage in ('card', 'before', 'show'):
            return self.shown(project, task, run, code, output)
        if stage in COMMANDS:
            tail = (output + '\n' + self.runs.text(run['id'], 'err')).strip()[-3000:]
            report = {'verdict': 'ok' if code == 0 else 'changes', 'notes': [] if code == 0 else [tail or f'exit {code}'],
                      'summary': (tail.splitlines() or [''])[-1][:300]}
        else:
            report = agents.report(agents.answer(run['agent'], output))
            if run['agent'] == 'local' and (code != 0 or not report or not isinstance(report.get('summary'), str)):
                return self.local_failed(project, task, run, code)
        if code is None or not isinstance(report, dict) or not isinstance(report.get('summary'), str):
            return self.failed(project, task, run, code, output)
        if stage in ('samples', 'mockup') and not self.drawn(task, stage):
            return self.failed(project, task, run, code, output, 'Агент не подготовил файл')
        self.signin_worked(project['id'], run['agent'])
        state = 'changes' if report.get('verdict') == 'changes' else 'ok'
        self.store.update('runs', run['id'], state=state, finished=self.clock(), report=report, local={**run['local'], 'end': 'done'} if run['agent'] == 'local' else {})
        data = {name: value for name, value in task['data'].items() if name not in ('spent', 'limit', 'signin')} | {'run': None, 'tried': [], 'fails': 0}
        if stage not in COMMANDS:
            data['reports'] = {**data.get('reports', {}), stage: report}
            data['author'] = {**data.get('author', {}), stage: run['agent']}
        fitting = data.pop('fitting', {}) if stage == 'build' else {}
        if fitting.get('run') == run['id']:
            # A stop after Git moved the tree but before the transition must not stage conflict markers as code.
            tree = data['tree']
            head = git(tree, 'rev-parse', 'HEAD').strip()
            if head == fitting.get('target'):
                data['base'] = head
                conflicts = git(tree, 'diff', '--name-only', '--diff-filter=U').splitlines()
                if conflicts:
                    return self.conflicted(project, {**task, 'data': data}, conflicts)
        if stage == 'commit' and state == 'ok':
            self.store.update('tasks', task['id'], data=data)
        return self.after(project, {**task, 'data': data}, stage, report, state)

    def shown(self, project, task, run, code, output):
        """The project's own commands around the work. Only missing pictures of the result can hold a task."""
        stage, data = run['stage'], {**task['data'], 'run': None}
        tail = (output + '\n' + self.runs.text(run['id'], 'err')).strip()[-3000:]
        if stage == 'card':
            data['card'] = output.strip()[:8000] if code == 0 else ''
        else:
            if code is None:
                return self.failed(project, task, run, code, output)
            kind = 'before' if stage == 'before' else 'after'
            found = shots.take_shots(data['tree'], self.runs.shots(task['id'], kind))
            data['shots'] = {**data.get('shots', {}), kind: found}
            if stage == 'show' and not found:
                return self.failed(project, task, run, code, output, 'Команда не сделала ни одного снимка', tail)
        state = 'ok' if code == 0 else 'changes' if stage == 'show' else 'failed'
        report = {'verdict': state, 'summary': (tail.splitlines() or [''])[0 if stage == 'card' else -1][:300], 'notes': [tail or f'exit {code}'] if code else []}
        self.store.update('runs', run['id'], state=state, finished=self.clock(), report=report)
        return self.after(project, {**task, 'data': {**data, 'fails': 0}}, stage, report, state)

    def drawn(self, task, stage):
        """The mockup or the sample data leave the tree; anything else their maker touched is undone."""
        data = task['data']
        if stage == 'samples':
            found = shots.take_samples(data['tree'], self.runs.shots(task['id'], 'samples.json'))
            made = {'samples': [found] if found else []}
        else:
            data['notes'] = []
            pages, pictures = shots.take_mockups(data['tree'], self.runs.shots(task['id'], 'mockup'))
            made = {'mockup': pictures, 'pages': pages}
        places.undo(data['tree'], data['base'])
        data['shots'] = {**data.get('shots', {}), **made}
        return bool(made.get('pages') or made.get('samples'))

    def failed(self, project, task, run, code, output, why='', tail=''):
        """No usable answer: another vendor takes the same stage."""
        by_agent = run['agent'] != 'code' and code is not None
        errors = self.runs.text(run['id'], 'err')
        auth = agents.signed_out(run['agent'], output, errors, code) if by_agent else ''
        if code == HUNG and not auth and not agents.steps(run['agent'], output):
            auth = 'silent'  # It never began: the next step would wait for it just as long.
        if code == HUNG:
            why = 'Агент перестал отвечать'
        spent = by_agent and agents.spent(output, errors)
        why = self.tr('Прервано' if code is None else 'Лимит исчерпан' if spent else why or 'Агент не дал ответа в нужном виде')
        if auth:
            why = self.signin_failed(project['id'], run['agent'], auth, task)
        outcome = {**run['outcome'], 'reason': 'signin' if auth else 'limit' if spent else 'failure'} if run['outcome'] else {}
        self.store.update('runs', run['id'], state='failed', finished=self.clock(), outcome=outcome,
                          report={'summary': why, 'notes': [tail] if tail else []})
        data = {**task['data'], 'run': None, 'fails': task['data'].get('fails', 0) + (0 if auth else 1)}
        if by_agent:
            data['tried'] = [*data.get('tried', []), run['agent']]
        if spent:
            data['spent'] = [*data.get('spent', []), run['agent']]
        self.store.update('tasks', task['id'], data=data)
        if not auth and data['fails'] >= FAILS:
            if self.by_limit({**task, 'data': data}):
                return self.limited({**task, 'data': data})
            return self.ask({**task, 'data': data}, self.tr('Три попытки подряд не дали результата. Попробовать ещё раз?') + f' ({why})')
        return self.launch(project, {**task, 'data': data})

    # What comes after a stage.
    def after(self, project, task, stage, report, state):
        data = task['data']
        if stage == 'place':
            return self.placed(project, task, report)
        if stage == 'build' and str(report.get('elsewhere') or '').strip():
            data['size_of_change'] = places.change(data['tree'], data['base'])[1]
        if stage in briefs.PLACED and self.misplaced(task, report):
            return None
        if stage == 'architecture':
            data.update(size=report.get('size') if report.get('size') in ('S', 'M', 'L') else 'M', ui=report.get('ui') is True, notes=[], pages=pages_of(report))
            if not data['ui']:  # An earlier plan may have had a screen, and its pictures.
                data['shots'] = {}
            question = report.get('question')
            if isinstance(question, str) and question.strip():
                return self.ask(task, question.strip()[:1000])
        if stage == 'before':
            self.decide(task, 'samples', 'accepted' if state == 'ok' else 'notes' if data.get('again') else 'sent_back')
        if stage == 'arch_review':
            self.decide(task, 'architecture', 'accepted' if state == 'ok' else 'notes' if data.get('plans', 1) >= PLAN_ROUNDS else 'sent_back')
        if stage == 'before' and state != 'ok' and not data.get('again'):  # Errors on the page: the invented data did not fit it.
            data.update(again=True, notes=notes_of(report))
            return self.enter(project, task, 'samples')
        if stage == 'arch_review' and state == 'changes' and data.get('plans', 1) < PLAN_ROUNDS:
            data.update(plans=data.get('plans', 1) + 1, notes=notes_of(report))
            if data.get('earlier_plan'):  # The notes are about the plan made since, not about that one.
                data['earlier_plan'] = data['reports']['architecture']
            return self.enter(project, task, 'architecture')
        if stage == 'mockup':
            self.tell(task, self.tr('Так будет выглядеть: {0}').replace('{0}', task['title']) + f"\n{report['summary']}", can_stop=True, pictures=data['shots']['mockup'])
        if stage == 'build':
            return self.built(project, task)
        if stage == 'checks' and state == 'ok':
            data['checked'] = places.change(data['tree'], data['base'])[2]  # The rollout may trust these checks for this very content only.
            data['sent'] = {name: times for name, times in data.get('sent', {}).items() if name != 'checks'}
        if stage == 'checks' and not self.store.one('repos', task['repo'])['settings']['show']:
            self.own_shots(task)  # The project's checks may have made screenshots.
        if state == 'changes' and stage in ('checks', 'show', 'commit', *REVIEWS):
            return self.back(project, task, report)
        if stage == 'code_review' and (later := later_of(report)):
            self.left(task, {'notes': later})
        return self.enter(project, task, following(stage, data)) if stage != 'commit' else self.committed(project, task)

    def own_shots(self, task):
        data = task['data']
        if found := shots.take_shots(data['tree'], self.runs.shots(task['id'], 'after')):
            data['shots'] = {**data.get('shots', {}), 'after': found}
        return found

    def built(self, project, task):
        data, fresh = task['data'], self.own_shots(task)
        _, data['size_of_change'], exact = places.change(data['tree'], data['base'])
        if data.pop('resolving', False):
            self.decide(task, 'build', 'void', 'base')
        if not data['size_of_change']:
            self.decide(task, 'build', 'void', 'empty')
            return self.empty(project, task)
        data.update(notes=[], emptied=False)
        # Only the commit message was wrong: the reviews have seen this very content.
        seen = exact == data.get('reviewed')
        if data.pop('redo', False) and not (seen or fresh):  # The pictures left are of the work before it was redone.
            data['shots'] = {**data.get('shots', {}), 'after': []}
        if seen:
            self.decide(task, 'build', 'void', 'commit')
            return self.enter(project, task, 'commit')
        if self.fitted(project, task):
            return None
        data['size_of_change'] = places.change(data['tree'], data['base'])[1]
        return self.enter(project, task, 'checks')

    def back(self, project, task, report):
        data = task['data']
        data['notes'] = notes_of(report) + (later_of(report) if task['stage'] == 'code_review' else [])
        data['reviewed'] = places.change(data['tree'], data['base'])[2] if task['stage'] == 'commit' else ''
        retry = self.sent_back(task)
        notes = not retry and task['stage'] in POLISH
        self.decide(task, 'build', 'notes' if notes else 'sent_back')
        if not retry:
            if task['stage'] in POLISH:
                self.left(task, report)
                data['notes'] = []
                return self.enter(project, task, following(task['stage'], data))
            words, reviewed = self.tr(NOT_PASSED).replace('{0}', str(RETURNS[task['stage']])), task['stage'] == 'code_review'
            task['stage'], data['stuck'] = 'build', True
            if reviewed:
                return self.unsettled(task, report)
            return self.ask(task, f"{words}\n{data['notes'][0][-600:]}", self.choice(data))
        if data.get('refitted'):
            data['refitted'] = 'conflicts'  # The code changes again: the short way is no longer without a review.
        data.update(round=data.get('round', 1) + 1, redo=not data.get('refitted'))  # Until it is built again, the page shows no result.
        return self.enter(project, task, 'build')

    def enter(self, project, task, stage):
        if stage == 'build':
            self.bring_back(task['data'])
        task['data'].pop('stumbles', None)  # A step was made: trouble of the next one is counted anew.
        if stage == 'commit':
            self.decide(task, 'build', 'accepted')
        if not self.transition(task, stage, task['data']):
            return None
        return self.launch(project, {**task, 'stage': stage})

    def committed(self, project, task):
        repo = self.store.one('repos', task['repo'])
        if not task.get('origin') and not task['data'].get('prepare') and not repo['settings'].get('ship'):
            if self.rollout_remote(repo):
                return self.enter(project, task, 'rollout')
            task['data']['rollout_unavailable'] = True
            self.store.update('tasks', task['id'], data=task['data'])
            self.store.say(task['project'], 'event', self.tr('Выкат невозможен: у основной ветки нет удалённого репозитория'), task['id'])
        if task.get('origin') or task['data'].get('prepare') or not (repo['settings'].get('auto') and repo['settings'].get('ship')):
            return self.done(task)
        self.hear(repo, task)
        return self.enter(project, task, 'ship')

    def hear(self, repo, task):
        if repo['settings']['note']:
            threading.Thread(target=self.note, args=(repo, task), daemon=True).start()

    def done(self, task):
        repo, data = self.store.one('repos', task['repo']), task['data']
        places.give_back(repo, data['tree'], data['base'], branch(task['id']))
        if self.store.move(task['id'], ('running',), 'done', finished=self.clock()):
            built, pictures = data.get('reports', {}).get('build', {}), data.get('shots', {})
            lines = [self.tr('Готово, ждёт в ветке {1}: {0}').replace('{0}', task['title']).replace('{1}', branch(task['id'])), built.get('summary') or '']
            if data.get('ui') and not pictures.get('after'):
                lines.append(self.tr('Снимков результата нет'))
            if not repo['own'] and not data.get('prepare') and not self.checks(self.store.one('projects', task['project']), repo):
                lines.append(self.tr('Проверки не запускались: у проекта нет команды проверки'))
            lines.append(self.leftovers(task))
            self.tell(task, '\n'.join(line for line in lines if line), pictures=[*pictures.get('before', []), *pictures.get('after', [])])
            self.hear(repo, task)

    def shipping(self, task):
        rows = self.store.rows("SELECT id, data FROM tasks WHERE repo=? AND state='running' AND stage='ship' AND id<>?", task['repo'], task['id'])
        return any(row['data'].get('run') for row in rows)

    def ship(self, task):
        """The rollout: the owner's word, the project's own command, the task's branch."""
        repo = self.store.one('repos', task['repo'])
        if not repo['settings'].get('ship') and not self.rollout_remote(repo):
            raise ValueError(self.tr('Выкат невозможен: у основной ветки нет удалённого репозитория'))
        if task['data'].get('shipped') or task['data'].get('prepare'):
            raise ValueError('Состояние задачи уже изменилось')
        project = self.store.one('projects', task['project'])
        if len(self.holders(project)) >= self.store.settings(project)['together']:
            if task['stage'] == 'ship_wait':
                return
            raise ValueError('Все места заняты')
        wait = {}
        own = self.runs.tree(task['id'])
        place = places.reopen(repo, own, branch(task['id']), self.held(), self.runs.terminals(), wait)
        if place is None:
            if wait.get('stuck') and any(row['reason'] == 'git' for row in wait['blocked']):
                raise ValueError(self.tr('Ошибка Git') + ': ' + ', '.join(row['name'] for row in wait['blocked'] if row['reason'] == 'git'))
            return self.wait_tree(task, repo, wait)
        self.clear_pool(task)
        data = {**task['data'], 'tree': str(place[0]), 'base': place[1], 'run': None, 'fails': 0}
        data.pop('pool_wait', None)
        stage = 'ship' if repo['settings'].get('ship') else 'rollout'
        if not repo['settings'].get('ship'):
            data['release_requested'] = True
        if places.needs_setup(repo, own, place[0]):
            data.update(resume='ship', temporary=place[0] == own, restore_branch=place[0] != own)
            stage = 'setup'
        self.store.move(task['id'], ('done',), 'running', stage=stage, data=data)

    def refit(self, project, task):
        """Others' work reached the branch first: an agent settles the conflicts, and every check looks at it again."""
        repo, data = self.store.one('repos', task['repo']), {**task['data'], 'run': None}
        data['refits'] = data.get('refits', 0) + 1
        # Remember the original HEAD before Git changes it. Replaying a completed squash would discard the work.
        head = git(data['tree'], 'rev-parse', 'HEAD').strip()
        fitting = data.pop('fitting', {})
        if fitting.get('run') == task['data']['run'] and fitting.get('head') != head:
            data['base'] = head
            conflicts = git(data['tree'], 'diff', '--name-only', '--diff-filter=U').splitlines()
        else:
            fitting = {'run': task['data']['run'], 'head': head}
            self.store.update('tasks', task['id'], data={**task['data'], 'fitting': fitting})
            data['base'], conflicts = places.refit(self.rollout_repo(repo), data['tree'], task['id'])
        data['notes'], data['redo'] = [briefs.REFIT_NOTE + '\n'.join(conflicts)] if conflicts else [], False
        data['refitted'] = 'conflicts' if conflicts else 'clean'
        data['resolving'] = bool(conflicts)
        self.decide(task, 'build', 'refit', 'base')
        self.store.say(task['project'], 'event', self.tr('Основная ветка изменилась, подгоняю под неё: {0}').replace('{0}', task['title']), task['id'])
        return self.enter(project, {**task, 'data': data}, 'build' if conflicts else 'checks')

    def shipped(self, project, task, run, code, output):
        tail = (output + '\n' + self.runs.text(run['id'], 'err')).strip()[-3000:]
        self.store.update('runs', run['id'], state='ok' if code == 0 else 'failed', finished=self.clock(),
                          report={'summary': (tail.splitlines() or [''])[-1][:300], 'notes': [tail] if code else []})
        if code == REFIT and task['data'].get('refits', 0) < REFITS:
            return self.refit(project, task)
        if code == RED and self.store.one('repos', task['repo'])['settings']['base']:
            data = {**task['data'], 'run': None, 'refitted': 'conflicts'}
            data['base'] = places.uncommit(self.store.one('repos', task['repo']), data['tree'])
            return self.back(project, {**task, 'data': data}, {'notes': [tail]})
        if code != 0:
            return self.ask(task, self.tr('Выкат не прошёл. Попробовать ещё раз?') + f'\n{tail[-600:]}')
        repo, data = self.store.one('repos', task['repo']), {**task['data'], 'run': None, 'shipped': True}
        places.give_back(repo, data['tree'], data['base'], branch(task['id']))
        self.store.update('tasks', task['id'], data=data)
        if self.store.move(task['id'], ('running',), 'done', finished=self.clock()):
            built = data.get('reports', {}).get('build', {}).get('summary') or ''
            heading = self.tr('Готово: {0}').replace('{0}', repo['path']) if repo['own'] else self.tr('Выкачено: {0}').replace('{0}', task['title'])
            self.tell(task, f"{heading}\n{built}\n{self.leftovers(task)}".strip(), pictures=data.get('shots', {}).get('after', []))

    def note(self, repo, task):
        """The project's own tracker hears of the result; its trouble does not undo the work."""
        try:
            subprocess.run(windows.shell_argv('-c', repo['settings']['note']), input='', capture_output=True, text=True, timeout=120, cwd=repo['path'],
                           env={**os.environ, **given(task)}, check=True, **windows.options())
        except (OSError, subprocess.SubprocessError) as error:
            print(f'Controller tracker: {type(error).__name__}', flush=True)
            self.store.say(task['project'], 'event', self.tr('Не получилось отметить результат в трекере проекта'), task['id'])

    def ask(self, task, question, choice='', known=False, signin_wait=False):
        """`choice`: what the page offers to press. local: again or a cloud agent; place: the project's repositories, also
        whenever the search for one stops; merge: the earlier task or a new one; limit: now or wait (`Limits`); again: only that.
        `known`: the owner has heard of it already, so only the conversation says it."""
        choice = choice or ('place' if task['stage'] == 'place' else '')
        # Any other question ends the waiting for limits, also a quiet one: it must be seen.
        data = {name: value for name, value in task['data'].items() if name not in ('spent', 'writing', 'behind', 'stumbles', 'until', 'signin') and (name != 'limit' or choice == 'limit')}
        # `asked` numbers the questions of a task: an answer counts only for the very question it was given to.
        repeat = signin_wait and bool(task['data'].get('signin'))
        data.update(question=question, choice=choice, run=None, asked=data.get('asked', 0) + (0 if repeat else 1))
        if signin_wait:
            data['signin'] = True
        if self.transition(task, task['stage'], data, asking=True) and task.get('state') != 'asks' and not repeat:
            self.alert(task, f"{task['title']}\n{self.explained(question, choice)}", known)

    # What the owner does.
    def save_project(self, d):
        settings = d.get('settings') if isinstance(d.get('settings'), dict) else {}
        with self.lock:
            if d.get('id'):
                project = self.store.one('projects', d['id'])
                if settings.get('paused'):
                    with self.store.connect() as db:
                        db.execute('UPDATE watchers SET version=version+1 WHERE project=?',(project['id'],))
                self.store.update('projects', project['id'], settings=checked({**self.store.settings(project), **settings}))
                return {'id': project['id']}
            name = clean(d.get('name'), 60, 'Название проекта')
            if self.store.rows('SELECT id FROM projects WHERE name=?', name):
                raise ValueError('Проект с таким названием уже есть')
            return {'id': self.store.add('projects', name=name, settings=checked(settings), created=self.clock())}

    def add_repo(self, d):
        with self.lock:
            return self.edit_repo(d)

    def edit_repo(self, d):
        if d.get('id'):
            repo = self.store.one('repos', d['id'])
            about = {'note': str(d['about'] or '').strip()[:300]} if 'about' in d else {}
            if repo['own']:
                if about:
                    self.store.update('repos', repo['id'], **about)
                return {'id': repo['id']}
            self.store.update('repos', repo['id'], settings=places.checked({**repo['settings'], **(d.get('settings') or {})}), **about)
            return {'id': repo['id']}
        project, deck, path = self.store.one('projects', d.get('project')), str(d.get('deck') or ''), clean(d.get('path'), 1000, 'Папка')
        if not deck and windows.native():
            windows.shell()
        if not deck:
            path = git(Path(path).expanduser(), 'rev-parse', '--show-toplevel').strip()
            if personal(path):
                raise ValueError('Папка не найдена')
        if (windows.native() and not deck and windows.duplicate(self.store, project['id'], path)
                or self.store.rows('SELECT id FROM repos WHERE project=? AND deck=? AND path=?', project['id'], deck, path)):
            raise ValueError('Этот репозиторий уже в проекте')
        identity = self.store.add('repos', project=project['id'], name=Path(path).name, deck=deck, path=path,
                                  note=str(d.get('note') or '')[:300], settings=places.checked(d.get('settings') or {}))
        self.finds.connected(project['id'], identity, deck, path)
        return {'id': identity}

    def add_task(self, project, repo, title, body='', card='', now=False, files=(), local=False, place=False, more=None):
        """The owner hears of it and can say no. `now`: the owner's own wish, begun at once whatever the hour;
        anything else waits `hold` seconds and its turn. `local`: the owner asked that a local model writes the code.
        `place`: `repo` is only a stand-in, and "taking on" is said once the right one is found."""
        repo = self.store.one('repos', repo)
        if repo['project'] != project or repo['deck']:
            raise ValueError('Задачи пока выполняются только на этом компьютере')
        hold = 0 if now else self.store.settings(self.store.one('projects', project))['hold']
        task = self.store.add('tasks', project=project, repo=repo['id'], title=clean(title, 200, 'Задача'), body=str(body)[:8000], state='queued',
                              stage='place' if place else 'journey', start_after=self.clock() + hold, created=self.clock(), data={**(more or {}), **({'number': card} if card else {}), **({'force': True} if now else {}), **({'files': list(files)} if files else {}), **({'local': True} if local else {})})
        if not place or not now and not (more or {}).get('like'):
            named = title if place else f"{repo['name']} · {title}"
            self.tell(self.store.one('tasks', task), self.tr('Беру в работу: {0}' if now and not self.crowd(project, task) else 'В очереди: {0}').replace('{0}', named), can_stop=True)
        return task

    def act(self, d):
        """stop: also in the middle of a run; go: now, whatever the hour; answer: to the task's question;
        mark: a local model's work as bad, or not; cloud: a cloud agent goes on instead of the local model;
        accept: the work as it is, whatever the code review still says;
        place, merge, new, split: `Routing.route`; now, wait: `Limits.press`."""
        with self.lock:
            task, what = self.store.one('tasks', d.get('id')), d.get('do')
            if what == 'cancel_ship' and task['state'] == 'done' and task['stage'] == 'ship_wait':
                self.cancel_ship_wait(task)
                return {'ok': True}
            if what == 'stop' and task['stage'] == 'rollout' and task['data'].get('release_requested'):
                self.stop_rollout(task)
                return {'ok': True}
            if what == 'stop' and task['stage'] == 'ship' and task['state'] == 'running':
                raise ValueError('Выкат уже идёт, его нельзя прервать')
            cleaning = task['stage'] in STEPS and task['state'] in OPEN
            if what == 'stop' and cleaning and self.stop_preparation(task):
                return {'ok': True}
            if what == 'stop' and self.store.move(task['id'], OPEN, 'cancelled', finished=self.clock()):
                if run := task['data'].get('run'):
                    if not cleaning or not task['data'].get('tree'):
                        self.runs.stop(run)
                    self.stopped(run)
                if task['data'].get('tree') and not cleaning:
                    self.abandon(task)
                    places.park(self.store.one('repos', task['repo']), task['data']['tree'], task['data']['base'], task['id'])
                self.store.say(task['project'], 'event', self.tr('Отменено: {0}').replace('{0}', task['title']), task['id'])
            elif what == 'fix' and task['state']=='asks' and task['data'].get('choice')=='fix':
                data = task['data']
                if d.get('asked',data['asked']) != data['asked']:
                    raise ValueError('Состояние задачи уже изменилось')
                stage = task['stage']
                if data.pop('setup_after_fix', False):
                    data['resume'], stage = stage, 'setup'
                data.update(needs_fix=False, choice='', question='')
                self.store.move(task['id'], ('asks',), 'running', stage=stage, data=data)
            elif what == 'mark':
                self.mark(task, d.get('run'), d.get('bad'))
            elif what == 'cloud' and task['state'] == 'asks' and task['data'].get('choice') == 'local':
                self.to_cloud(task)
            elif what == 'accept' and task['state'] == 'asks' and task['data'].get('choice') == 'stuck':
                self.accept(task)
            elif what in ('place', 'merge', 'new', 'split'):
                self.route(task, what, d)
            elif what in ('now', 'wait'):
                self.press(task, what)
            elif what == 'again':
                self.prepare_again(task)
            elif what == 'go' and task['state'] == 'queued':
                return self.request_start(task, d)
            elif what == 'ship' and task['state'] == 'done':
                self.ship(task)
            elif what == 'answer' and task['state'] == 'asks' and task['data'].get('choice') != 'fix':
                files = self.received(task['project'], d.get('attachments'))
                self.answered(task, worded(d.get('text'), 4000, 'Ответ', files), files)
            else:
                raise ValueError('Состояние задачи уже изменилось')
        return {'ok': True}

    def refuse(self, task, message):
        """The button under a Telegram notice sent before 3.8; only the message that carries this very task counts."""
        found = self.store.one('tasks', task)
        if message not in found['notices']:
            raise ValueError('Эта кнопка недоступна')
        self.act({'id': task, 'do': 'stop'})

    def say(self, d, *, source=""):
        project = self.store.one('projects', d.get('project'))
        files = self.received(project['id'], d.get('attachments'))
        text = worded(d.get('text'), 8000, 'Сообщение', files)
        if not source and self.finds.root and not files and re.fullmatch(r'(?i)\s*(?:найди|поищи|find|search for) (?:остальные |все |другие |other |all |missing )?(?:репозитории(?: этого проекта| проекта)?|repositories(?: for this project)?)[.!? ]*', text):
            self.store.say(project['id'], 'owner', text, task=0)
            return self.finds.act({'project': project['id']})
        self.say_with(project['id'], text, files, source=source)
        return self.start_talk(project)

    def start_talk(self, project):
        with self.lock:
            busy = project['id'] in self.thinking
            self.thinking.setdefault(project['id'], {})
        if not busy:
            threading.Thread(target=self.think, args=(project,), name='deckaway-controller-talk', daemon=True).start()
        return {'ok': True}

    def think(self, project):
        messages = []
        try:
            while True:
                project = self.store.one('projects', project['id'])
                messages = self.store.rows('SELECT * FROM messages WHERE project=? AND (id>? OR id IN (SELECT id FROM messages WHERE project=? ORDER BY id DESC LIMIT 20)) ORDER BY id',
                                           project['id'], project['heard'], project['id'])
                self.reply(project, messages)
                with self.lock:  # Something said meanwhile is answered too.
                    if not self.store.rows("SELECT id FROM messages WHERE project=? AND who='owner' AND task IS NULL AND id>?", project['id'], messages[-1]['id']):
                        self.thinking.pop(project['id'], None)
                        return
        except Exception as error:
            print(f'Controller talk: {type(error).__name__}', flush=True)
            self.store.say(project['id'], 'controller', self.tr('Лимиты исчерпаны, ответить сейчас некому. Напишите, когда они обновятся.' if isinstance(error, agents.Spent)
                                                                else 'Не получилось ответить. Напишите ещё раз.'))
            with self.lock:
                self.thinking.pop(project['id'], None)
                if messages and self.store.rows("SELECT 1 FROM messages WHERE project=? AND source<>'' AND id>? LIMIT 1",
                                                project['id'], messages[-1]['id']):
                    self.start_talk(project)

    def reply(self, project, messages):
        for message in messages:
            if message.get('model_text'):
                message['text'] = message['model_text']
        repos = self.repos_of(project['id'])
        # Every open task, however old: a message may belong to any of them.
        tasks = self.store.rows("""SELECT * FROM tasks WHERE project=? AND (state IN ('queued', 'running', 'asks') OR id IN
            (SELECT id FROM tasks WHERE project=? AND state NOT IN ('queued', 'running', 'asks') AND stage<>'merged' ORDER BY id DESC LIMIT 30)) ORDER BY id DESC""", project['id'], project['id'])
        states = agents.standing(self.usage(), self.clock())
        seen, memory = Seen(messages, project['heard'], self.runs.directory / 'files'), self.store.settings(project)['memory']

        def ask(agent, folder, plain=False):
            section, files = seen.section(agent, folder, plain)
            return briefs.talk(project, repos, tasks, messages, memory, self.language, states, section, watch_requests.summary(self.watch,project['id'])), files, bool(seen.files)
        report, author = self.quick(project['id'], ask, states, seen)
        requests = [item for key in ('tasks', 'unsure', 'additions') if isinstance(report.get(key), list)
                    for item in report[key] if isinstance(item, dict)]
        if requests and all(item.get('kind') == 'computer' for item in requests) and not report.get('waits'):
            report['reply'] = ''
        missed = seen.remember(self.store, seen.opened)
        if missed:
            note = self.tr('Не удалось открыть: {0}. Файлы сохранены и будут доступны исполнителям задачи.').replace('{0}', ', '.join(missed))
            if any(file.get('kind') == 'pdf' and file['number'] in seen.required and file['number'] not in seen.opened
                   for file in seen.files):
                note += ' ' + self.tr('Чтобы показать содержимое PDF, пришлите снимки нужных страниц.')
            reply = report.get('reply')
            report['reply'] = ((reply[:max(0, 3998 - len(note))] + '\n\n') if isinstance(reply, str) and reply else '') + note
        # Before anything is done: a stop in the middle may lose a wish, which the owner sees, but never does one twice.
        text = report['reply'].strip()[:4000] if isinstance(report.get('reply'), str) else ''
        self.store.answered(project['id'], messages[-1]['id'], text, **author, waits=report.get('waits') is True,
                            watch=watch_requests.actions(report,messages,project['heard']))
        self.carry_out(project, repos, messages, report, project['heard'])
        search = report.get('find')
        if self.finds.root and (search is True or isinstance(search, str) and search.strip()):
            self.finds.act(dict(project=project['id'], org='' if search is True else search.strip()))

    def quick(self, project, ask, states, seen):
        """A light model that can only look at the files of the conversation; the next vendor when one does not answer.
        `ask(agent, folder, plain)` -> its brief, copies and whether the conversation has attachments.
        -> its report and who gave it; the page is told whom it asks before every attempt."""
        report, author, seen.opened = self.attempts(project, ask, states, seen)
        return report, author

    def attempts(self, project, ask, states, seen):
        signin.refresh()
        start, readers, best = time.monotonic(), seen.readers(), None
        available = [agent for agent in agents.PROGRAMS if agents.program(agent) and signin.ready(agent, self.clock())]
        spent = {agent for agent in available if states.get(agent) == 'blocked'}
        # Try every reader before accepting an answer without the pictures.
        retry = set(available) - readers
        for plain, candidates in ((False, readers), (True, retry)):
            if plain and best and best[2]:
                return best
            deadline = start + (300 if plain else 240)
            tried = []
            while agent := agents.pick('talk', states, candidates.intersection(available), tried=tried):
                tried.append(agent)
                if not signin.claim(agent, self.clock()):
                    continue
                author = {'agent': agent, 'model': agents.model(agent, 'talk')}
                with self.lock:
                    self.thinking[project] = author
                if time.monotonic() >= deadline:
                    break
                try:
                    result, files = self.put(author, ask, deadline, plain=plain)
                except (OSError, subprocess.SubprocessError) as error:
                    if not plain:
                        retry.add(agent)
                        reason = 'timeout' if isinstance(error, subprocess.TimeoutExpired) else 'launch error'
                        print(f'Controller files: {agent} {len(seen.required)} {reason}', flush=True)
                    continue
                report = agents.report(agents.answer(agent, result.stdout))
                if report:
                    self.signin_worked(project, agent)
                    if plain:
                        return report, author, set()
                    opened, errors = agents.opened_copies(agent, result.stdout, files)
                    opened.intersection_update(seen.required)
                    missing = seen.required.keys() - opened
                    if not missing:
                        return report, author, opened
                    reason = 'read error' if errors & missing else 'no read'
                    print(f'Controller files: {agent} {len(missing)} {reason}', flush=True)
                    # A usable interpretation of the request matters more than a count of pictures.
                    if best is None or self.answer_rank(report, opened) > self.answer_rank(best[0], best[2]):
                        best = report, author, opened
                if not report and (auth := agents.signed_out(agent, result.stdout, result.stderr, result.returncode)):
                    self.signin_failed(project, agent, auth)
                    available.remove(agent)
                elif agents.spent(result.stdout, result.stderr):
                    spent.add(agent)
                elif files:
                    retry.add(agent)
        if best:
            report, author, opened = best
            # A reader that never looked may have mistaken a missed Read for a failed upload.
            if not opened and re.search(r'upload (?:has )?failed|failed to upload|не загрузил(?:ся|ась|ось|ись)|не удалось загрузить',
                                        str(report.get('reply', '')), re.I):
                report['waits'] = not self.answer_rank(report, opened)[1]
                report['reply'] = self.tr('Что изменить?') if report['waits'] else ''
            return report, author, opened
        raise agents.Spent if available and spent == set(available) else RuntimeError('no agent answered')

    @staticmethod
    def answer_rank(report, opened):
        return bool(opened), any(report.get(k) for k in ('tasks', 'answers', 'additions', 'unsure', 'watch')), len(opened)

    @staticmethod
    def put(author, ask, deadline, plain=False):
        """One question to one program, in a folder with nothing but the files it may look at."""
        agent = author['agent']
        with tempfile.TemporaryDirectory(prefix='deckaway-talk-') as folder:
            folder = str(Path(folder).resolve())
            prompt, files, attached = ask(agent, folder, plain)
            timeout = min(WAIT_LOOKING if files else WAIT, deadline - time.monotonic())
            if timeout <= 0:
                raise subprocess.TimeoutExpired(agent, 0)
            result = subprocess.run(agents.command(agent, 'talk', author['model'], folder, files=files, attached=attached), input=agents.stdin_text(agent, prompt),
                                    capture_output=True, text=True, errors='replace', timeout=timeout, cwd=folder, **windows.options())
        return result, files
