"""A controller's code step on a local model: who does it, how it ends, the mark on its work, and its launcher."""
import contextlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from support import ROOT, PanelCase
from test_controller import OK, PLAN, ControllerCase, said
from integrations import controller_agents as agents, controller_briefs as briefs, controller_local as launcher
from integrations.controller_store import Store
from integrations.lmstudio import LMStudio
from integrations.relay import Relay, read_json

MODEL = {'id': 'a' * 24, 'model': 'qwen4-heretic', 'name': 'Qwen4 27B', 'computer': 'Office PC', 'context_length': 65536}
SMALL = {**PLAN, 'size': 'S', 'ui': False}
BACK = {'verdict': 'changes', 'summary': 'wrong sums', 'notes': ['Sums lose the cents']}


class HeartbeatTest(unittest.TestCase):
    def test_retry_until_expiry_or_an_explicit_refusal(self):
        for replies, end in (([503, OSError(), 200], None), ([429], 12), ([503] * 33, 45)):
            with self.subTest(end=end), patch.object(launcher, 'time') as clock:
                now = [0]
                clock.monotonic.side_effect = lambda: now[0]
                clock.sleep.side_effect = lambda _: now.__setitem__(0, now[0] + 1)
                relay, process = Mock(), Mock()
                relay.ask.side_effect = [(200, {'lease': 'a', 'context_length': 4096}, 'key')] + [
                    (reply, {}, None) if isinstance(reply, int) else reply for reply in replies]
                lease = launcher.Lease(relay, 'id', 'alias')
                process.poll.side_effect = lambda: None if now[0] < 46 else 0
                if end is None:
                    process.poll.side_effect = lambda: None if now[0] < 16 else 0
                    launcher.watch(process, lease)
                    self.assertEqual(lease.expires, 14 + 45)
                else:
                    with self.assertRaises(launcher.Failure) as failure:
                        launcher.watch(process, lease)
                    self.assertEqual((failure.exception.code, now[0]), (launcher.LOST, end))


class LocalCase(ControllerCase):
    def setUp(self):
        super().setUp()
        self.answers['architecture'], self.lent, self.outcomes, self.commands = [SMALL], [MODEL], [{'summary': 'built'}], []
        self.control.models = lambda: self.lent

    def run_stage(self, run, argv, tree, text, folders, given=None):
        """An outcome is a report, an exit code of the launcher, or None for an answer in no usable form."""
        row = self.control.store.one('runs', run)
        if row['agent'] != 'local':
            return super().run_stage(run, argv, tree, text, folders, given)
        self.stages.append((row['stage'], row['agent']))
        self.commands.append((argv, text, given))
        folder = self.control.runs.folder(run)
        folder.mkdir(parents=True)
        (folder / 'in').write_text(text)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, dict):
            (Path(tree) / 'a.txt').write_text(f'local {run}\n')
            (folder / 'out').write_text(said('claude', outcome))
        (folder / 'exit').write_text(str(outcome if isinstance(outcome, int) else 0))

    def local_task(self):
        task = self.control.add_task(self.project, self.place, 'Do it', now=True, local=True)
        self.turn()
        return task

    def built(self, task):
        return self.control.store.rows("SELECT * FROM runs WHERE task=? AND stage='build' ORDER BY id", task)

    def reasons(self, task):
        return [(run['local'].get('mark') or {}).get('reason') for run in self.built(task)]


class LocalStageTest(LocalCase):
    def test_an_older_model_provider_requires_an_update(self):
        self.lent = [dict(MODEL, leases=False)]
        task = self.local_task()
        self.assertIn('обновите DeckAway', self.state(task)['data']['question'])
        self.assertEqual(self.commands, [])

    def test_model_retry_waits_for_the_repository_writer_without_polling(self):
        self.control.add_repo({'id': self.place, 'settings': {'base': 'main', 'ship': 'true', 'auto': 'yes'}})
        self.lent = [dict(MODEL, busy=True)]
        task = self.local_task()
        self.assertIn('model_wait', self.state(task)['data'])
        self.answers['architecture'] = [{**SMALL, 'size': 'M'}]  # Keep the other writer outside automatic lending.
        writer = self.control.add_task(self.project, self.place, 'Other change', now=True)
        for _ in range(40):
            self.control.tick()
            if self.state(writer)['data'].get('writing'):
                break
        self.control.models = Mock(return_value=[MODEL])
        card = next(row for row in self.control.payload(self.project)['tasks'] if row['id'] == task)
        self.assertEqual(card['behind'], {'id': writer, 'title': 'Other change'})
        self.assertIsNone(card['wait'])
        self.control.tick()
        self.assertNotIn('model_wait', self.state(task)['data'])
        self.assertEqual(self.state(task)['data']['behind'], writer)
        self.control.models.assert_not_called()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(len(self.commands), 1)

    def test_writer_finishes_in_the_same_tick_as_a_model_retry(self):
        self.control.add_repo({'id': self.place, 'settings': {'base': 'main', 'ship': 'true', 'auto': 'yes'}})
        writer = self.control.add_task(self.project, self.place, 'Earlier change', now=True)
        self.control.store.update('tasks', writer, state='done')
        self.lent = [dict(MODEL, busy=True)]
        task = self.local_task()
        self.assertIn('model_wait', self.state(task)['data'])
        self.control.store.update('tasks', writer, state='running', stage='ship', data={'writing': True})
        self.now += 30
        self.lent = [MODEL]
        follow = self.control.follow

        def finish_writer(project, row):
            if row['id'] == writer:
                self.control.store.update('tasks', writer, state='done')
            else:
                follow(project, row)

        with patch.object(self.control, 'follow', finish_writer):
            self.control.tick()
        self.assertEqual(len(self.commands), 1)
        self.assertNotIn('model_wait', self.state(task)['data'])

    def test_busy_model_waits_without_a_failure_or_cloud_fallback(self):
        self.outcomes = [launcher.BUSY] * 3 + [{'summary': 'done'}]
        task = self.local_task()
        for attempt in range(1, 4):
            self.assertEqual(len(self.commands), attempt)
            self.assertEqual(self.state(task)['state'], 'running')
            self.assertFalse(self.state(task)['data']['writing'])
            self.assertEqual(self.built(task), [])
            self.assertFalse(any(row['agent'] == 'local' for row in self.control.comparison(self.project)['rows']))
            self.now += 30
            if attempt < 3:
                self.turn()
        self.lent = [dict(MODEL, busy=True)]
        self.turn(2)
        self.assertEqual(len(self.commands), 3)
        self.lent.append(MODEL)
        self.now += 30
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(len(self.commands), 4)
        self.assertEqual(self.reasons(task), [None])
        rows = self.control.comparison(self.project)['rows']
        self.assertEqual([row['unfinished'] for row in rows if row['agent'] == 'local'], [0])

    def test_explicit_local_request_writes_only_code_even_for_a_medium_plan(self):
        self.answers['architecture'] = [{**SMALL, 'size': 'M'}]
        task = self.local_task()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual([stage for stage, agent in self.stages if agent == 'local'], ['build'])
        run = self.built(task)[0]
        self.assertEqual((run['agent'], run['model'], run['local']), ('local', 'qwen4-heretic', {'name': 'Qwen4 27B', 'computer': 'Office PC', 'end': 'done', 'mark': None}))
        self.assertEqual(self.control.log(run['id'])['steps'], [])
        self.stages.clear()
        self.control.add_task(self.project, self.place, 'Another', now=True)
        self.turn()
        self.assertIn('build', self.names())
        self.assertNotIn('local', dict(self.stages).values())

    def test_the_wish_for_a_local_model_comes_from_the_conversation(self):
        for said_so, wanted in ((True, True), ('yes', None), (None, None)):
            self.control.begin_tasks(self.control.store.one('projects', self.project), [self.control.store.one('repos', self.place)], [], [{'title': 'x', 'local': said_so}])
            self.assertEqual(self.control.store.rows('SELECT data FROM tasks ORDER BY id DESC LIMIT 1')[0]['data'].get('local'), wanted)

    def test_the_command_keeps_the_sandbox_and_the_ban_on_pushing_and_may_read_the_owner_s_files(self):
        self.local_task()
        argv, text, given = self.commands[0]
        self.assertEqual(argv[:2], [sys.executable, '-I'])
        self.assertEqual(argv[3:5], [MODEL['id'], MODEL['model']])
        self.assertIn(agents.SANDBOX, argv)
        self.assertIn(','.join(agents.REFUSED), argv)
        self.assertEqual(argv[argv.index('--tools') + 1], launcher.TOOLS)
        self.assertEqual(given['GIT_CONFIG_KEY_0'], agents.NO_PUSH['GIT_CONFIG_KEY_0'])
        self.assertIn('AGENTS.md', text)
        with patch.object(agents, 'program', return_value=None):
            wrapped = launcher.wrap(MODEL, agents.command('local', 'build', 'm', '/t', ['/shots']))
        self.assertEqual(wrapped[wrapped.index('--add-dir') + 1], '/shots')
        self.assertTrue(all(isinstance(part, str) for part in wrapped))

    def test_what_kept_the_model_from_working_is_named_and_is_no_bad_result(self):
        for code, end in ((launcher.UNAVAILABLE, 'unavailable'), (launcher.NO_AGENT, 'unavailable'), (launcher.LATE, 'late'), (launcher.BROKEN, 'error'), (1, 'error')):
            with self.subTest(code=code):
                self.outcomes = [code]
                task = self.local_task()
                state, runs = self.state(task), self.built(task)
                self.assertEqual((state['state'], state['data']['choice'], len(runs)), ('asks', 'local', 1))
                self.assertEqual((runs[0]['state'], runs[0]['local']['end'], runs[0]['local']['mark']), ('failed', end, None))
                self.assertEqual(self.control.payload(self.project)['tasks'][0]['choice'], 'local')
                self.control.act({'id': task, 'do': 'stop'})

    def test_a_lost_connection_is_tried_again_by_itself_three_times(self):
        self.outcomes = [launcher.LOST, {'summary': 'built'}]
        task = self.local_task()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual([run['local']['end'] for run in self.built(task)], ['stopped', 'done'])
        self.outcomes = [launcher.LOST]
        task = self.local_task()
        self.assertEqual((self.state(task)['state'], len(self.built(task))), ('asks', 3))

    def test_without_a_model_the_owner_decides_and_another_try_takes_the_model_there_is_then(self):
        self.lent = []
        task = self.local_task()
        self.assertEqual(self.built(task)[0]['local'], {'name': '', 'computer': '', 'end': 'unavailable', 'mark': None})
        self.assertEqual(self.state(task)['state'], 'asks')
        self.lent = [{**MODEL, 'name': 'Newer'}]
        self.control.act({'id': task, 'do': 'answer', 'text': 'again'})
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['choice']), ('done', ''))
        self.assertEqual(self.built(task)[1]['local']['name'], 'Newer')

    def test_a_catalog_that_fails_counts_as_no_model(self):
        self.control.models = Mock(side_effect=OSError)
        self.assertEqual(self.state(self.local_task())['data']['choice'], 'local')

    def test_a_cloud_agent_takes_over_only_on_the_owner_s_word(self):
        self.outcomes = [launcher.UNAVAILABLE]
        task = self.local_task()
        self.turn()
        self.assertEqual({run['agent'] for run in self.built(task)}, {'local'})
        self.control.act({'id': task, 'do': 'cloud'})
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertNotEqual(self.built(task)[-1]['agent'], 'local')
        with self.assertRaises(ValueError):
            self.control.act({'id': task, 'do': 'cloud'})

    def test_a_stop_says_so_in_the_run_s_own_words(self):
        self.outcomes = [launcher.LOST]
        with patch.object(self.control.runs, 'code', return_value=None), patch.object(self.control.runs, 'alive', return_value=True):
            task = self.control.add_task(self.project, self.place, 'Do it', now=True, local=True)
            self.control.tick()
            self.control.store.update('tasks', task, stage='build', data={**self.state(task)['data'], 'run': None})
            self.control.tick()
            self.control.act({'id': task, 'do': 'stop'})
        run = self.built(task)[0]
        self.assertEqual((run['state'], run['local']['end'], run['local']['mark']), ('stopped', 'stopped', None))


class LocalAdditionTest(LocalCase):
    """What the owner says after the task was made, where a local model writes its code."""
    def hear(self, name, **item):
        self.control.carry_out(self.control.store.one('projects', self.project), [self.control.store.one('repos', self.place)], [], {name: [item]}, 0)

    def test_the_wish_for_a_local_model_may_come_after_the_task(self):
        task = self.control.add_task(self.project, self.place, 'Do it')
        self.hear('additions', task=task, text='Let the local model do it', local='yes')
        self.assertIsNone(self.state(task)['data'].get('local'))
        self.hear('additions', task=task, text='Let the local model do it', local=True, now=True)
        self.turn()
        self.assertEqual((self.state(task)['state'], [run['agent'] for run in self.built(task)]), ('done', ['local']))
        self.hear('additions', task=task, text='And in blue', local=True)  # Too late: a task of its own.
        self.assertTrue(self.state(task + 1)['data']['local'])
        self.hear('additions', task=99, text='No such task', local=True)
        self.assertTrue(self.state(task + 2)['data']['local'])

    def test_words_never_replace_the_buttons_and_an_addition_waits_for_them(self):
        self.outcomes = [launcher.UNAVAILABLE]
        task = self.local_task()
        self.hear('answers', task=task, text='Let the cloud do it')
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['choice']), ('asks', 'local'))
        self.assertIn('Ответ не передан', self.control.payload(self.project)['messages'][-1]['text'])
        self.assertIn('two buttons', briefs.listed(self.state(task), {}))
        self.hear('additions', task=task, text='And in blue')
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['choice']), ('asks', 'local'))
        self.control.act({'id': task, 'do': 'cloud'})
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names().count('architecture')), ('done', 2))
        self.assertNotEqual(self.built(task)[-1]['agent'], 'local')

    def test_a_run_an_addition_interrupts_is_cut_off_and_no_bad_result(self):
        with patch.object(self.control.runs, 'code', return_value=None), patch.object(self.control.runs, 'alive', return_value=True):
            task = self.control.add_task(self.project, self.place, 'Do it', now=True, local=True)
            self.control.tick()
            self.control.store.update('tasks', task, stage='build', data={**self.state(task)['data'], 'run': None})
            self.control.tick()
            self.hear('additions', task=task, text='And in blue')
            self.control.tick()
        run = self.built(task)[0]
        self.assertEqual((run['state'], run['local']['end'], run['local']['mark'], run['local']['name']), ('stopped', 'stopped', None, 'Qwen4 27B'))
        self.assertEqual(run['report']['summary'], 'Пришло дополнение')


class MarkTest(LocalCase):
    def test_work_sent_back_is_marked_and_the_mark_outlives_a_good_second_round(self):
        self.answers['code_review'] = [BACK, OK]
        task = self.local_task()
        self.assertEqual((self.state(task)['state'], self.reasons(task)), ('done', ['review', None]))
        first, second = self.built(task)
        self.assertEqual(first['local']['mark']['by'], 'program')
        self.control.act({'id': task, 'do': 'mark', 'run': first['id'], 'bad': False})
        self.assertEqual(self.reasons(task), [None, None])
        self.assertEqual(self.built(task)[1], second)

    def test_legacy_local_return_keeps_the_mark_without_entering_comparison(self):
        self.answers['code_review'] = [BACK, OK]
        task = self.control.add_task(self.project, self.place, 'Do it', now=True, local=True)
        for _ in range(40):
            self.control.tick()
            if 'code_review' in self.names():
                break
        self.control.store.update('runs', self.built(task)[0]['id'], outcome={})
        self.turn()
        self.assertEqual(self.reasons(task), ['review', None])
        self.assertEqual(self.built(task)[0]['outcome'], {})
        self.assertEqual([r['returned'] for r in self.control.comparison(self.project)['rows'] if r['agent'] == 'local'], [0])

    def test_comments_passed_on_do_not_mark_the_local_model(self):
        self.answers['journey_review'] = [BACK]
        task = self.local_task()
        last = self.built(task)[-1]
        self.assertEqual(last['outcome']['grade'], 'notes')
        self.assertIsNone(last['local']['mark'])
        self.assertTrue(all(self.reasons(task)[:-1]))

    def test_failed_checks_mark_the_work_too(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': 'test -f passed || { touch passed; exit 1; }'}})
        self.assertEqual(self.reasons(self.local_task()), ['checks', None])

    def test_an_answer_in_no_usable_form_is_bad_work(self):
        self.outcomes = [None]
        task = self.local_task()
        self.assertEqual((self.state(task)['state'], self.reasons(task)), ('asks', ['answer']))

    def test_after_the_last_round_the_cloud_agent_begins_anew_and_its_mistakes_are_its_own(self):
        self.answers['code_review'] = [BACK]
        task = self.local_task()
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['choice'], self.reasons(task)), ('asks', 'local', ['review'] * 5))
        self.control.act({'id': task, 'do': 'cloud'})
        data = self.state(task)['data']
        self.assertEqual((data['round'], data['redo'], data['choice']), (6, True, ''))
        self.answers['code_review'] = [BACK, OK]
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        cloud = [run for run in self.built(task) if run['agent'] != 'local']
        self.assertEqual([(run['round'], run['local']) for run in cloud], [(6, {}), (7, {})])
        self.assertIn('Sums lose the cents', self.control.log(cloud[0]['id'])['brief'])
        self.assertEqual(self.reasons(task)[:5], ['review'] * 5)
        rows = [r for r in self.control.comparison(self.project)['rows'] if r['stage'] == 'build']
        self.assertEqual(sum(r['returned'] for r in rows if r['agent'] == 'local'), 5)
        self.assertEqual(sum(r['accepted'] for r in rows if r['agent'] != 'local'), 1)

    def test_nobody_is_blamed_for_the_commit_or_after_the_main_branch_moved(self):
        task = self.local_task()
        outcome = self.built(task)[0]['outcome']
        self.assertEqual(outcome['grade'], 'accepted')
        with self.control.store.connect() as db:
            for stage in ('commit', 'checks'):
                self.control.record(db, self.state(task), 'build', 'sent_back', stage, stage)
        self.assertEqual(self.built(task)[0]['outcome']['grade'], 'accepted')
        self.assertEqual(self.reasons(task), [None])

    def test_the_owner_marks_finished_work_of_a_local_model_and_nothing_else(self):
        task = self.local_task()
        run = self.built(task)[0]['id']
        self.control.act({'id': task, 'do': 'mark', 'run': run, 'bad': True})
        kept = Store(self.root / 'config/controllers.sqlite3').one('runs', run)
        self.assertEqual(kept['local']['mark'], {'by': 'owner', 'reason': '', 'at': self.now})
        cloud = self.control.store.rows("SELECT id FROM runs WHERE task=? AND stage='journey'", task)[0]['id']
        other = self.local_task()
        self.outcomes = [launcher.UNAVAILABLE]
        off = self.local_task()
        for wrong in ({'id': task, 'run': cloud, 'bad': True}, {'id': other, 'run': run, 'bad': False}, {'id': task, 'run': run, 'bad': 'no'},
                      {'id': task, 'run': None, 'bad': True}, {'id': off, 'run': self.built(off)[0]['id'], 'bad': True}):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.control.act({'do': 'mark', **wrong})
        self.control.act({'id': task, 'do': 'mark', 'run': run, 'bad': False})
        self.assertEqual(self.reasons(task), [None])

    def test_a_database_from_before_local_models_keeps_its_runs(self):
        path = self.root / 'old.sqlite3'
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.executescript('CREATE TABLE runs (id INTEGER PRIMARY KEY, task INTEGER NOT NULL, stage TEXT NOT NULL, round INTEGER NOT NULL, agent TEXT NOT NULL, '
                             'model TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL, finished REAL, report TEXT NOT NULL);')
        insert = "INSERT INTO runs (task, stage, round, agent, model, state, started, report) VALUES (1, 'build', 1, 'codex', '', 'ok', 1, '{}')"
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.execute(insert)
        Store(path)
        with contextlib.closing(sqlite3.connect(path)) as db, db:  # An earlier panel, put back, writes as it did.
            db.execute(insert)
        self.assertEqual([row['outcome'] for row in Store(path).rows('SELECT * FROM runs')], [{}, {}])
        self.assertEqual([row['local'] for row in Store(path).rows('SELECT * FROM runs')], [{}, {}])


class LauncherTest(unittest.TestCase):
    """The real program against the real relay; only Claude Code is a script."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agent-deck-test-', dir='/tmp')
        self.addCleanup(temporary.cleanup)
        self.home, self.claims = Path(temporary.name).resolve(), []
        directory = self.home / '.config/cc-panel/integrations'
        profiles = LMStudio(directory)
        self.model = profiles.get(profiles.register_managed('a' * 24, 'Local model', 'http://127.0.0.1:4321', 'qwen/qwen3.8-27b', 'model-key', 65536))
        self.relay = Relay(directory, profiles, self.claim, worker_profiles=lambda: [self.model])
        self.relay.start()
        self.addCleanup(self.relay.close)
        self.token = read_json(self.relay.config, {})['token']

    @contextmanager
    def claim(self, profile):
        self.claims.append(profile['id'])
        try:
            yield
        finally:
            self.claims.remove(profile['id'])

    def start(self, script, alias='qwen/qwen3.8-27b', program=None):
        agent = self.home / 'claude'
        agent.write_text('#!/bin/sh\n' + script)
        agent.chmod(0o700)
        argv = [sys.executable, '-I', str(ROOT / 'integrations/controller_local.py'), self.model['id'], alias, program or str(agent), '-p']
        env = {**os.environ, 'HOME': str(self.home), 'ANTHROPIC_API_KEY': 'owner-key', 'CLAUDE_CODE_USE_BEDROCK': '1', **agents.NO_PUSH}
        process = subprocess.Popen(argv, env=env, cwd=self.home, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        return process

    def run_it(self, script, **options):
        out, err = self.start(script, **options).communicate(b'the brief', timeout=30)
        return out.decode(), err.decode()

    def code(self, script, **options):
        process = self.start(script, **options)
        process.communicate(b'', timeout=30)
        return process.returncode

    def wait_for(self, name):
        for _ in range(200):
            if (self.home / name).exists():
                return
            time.sleep(0.05)
        self.fail(f'{name} never appeared')

    def test_the_agent_gets_the_brief_and_this_very_model_and_no_key_reaches_the_log(self):
        out, err = self.run_it('cat; echo; env; echo "$ANTHROPIC_AUTH_TOKEN" >&2\n')
        self.assertTrue(out.startswith('the brief'))
        for line in ('ANTHROPIC_MODEL=qwen/qwen3.8-27b', 'ANTHROPIC_DEFAULT_HAIKU_MODEL=qwen/qwen3.8-27b', 'CLAUDE_CODE_MAX_CONTEXT_TOKENS=65536', 'ENABLE_TOOL_SEARCH=false',
                     'DECKAWAY_LOCAL_WORKER=1', 'GIT_CONFIG_COUNT=1', 'ANTHROPIC_AUTH_TOKEN=[key]'):
            self.assertIn(line, out)
        self.assertEqual(err.strip(), '[key]')
        for secret in (self.token, 'owner-key', 'CLAUDE_CODE_USE_BEDROCK'):
            self.assertNotIn(secret, out + err)
        self.assertEqual(self.claims, [])

    def test_every_trouble_has_its_own_code_and_the_model_is_given_back(self):
        refused = json.dumps({'type': 'result', 'is_error': True, 'result': 'Prompt is too long'})
        self.assertEqual(self.code('exit 0\n'), 0)
        self.assertEqual(self.code('exit 1\n'), launcher.BROKEN)
        self.assertEqual(self.code(f"echo '{refused}'\n"), launcher.BROKEN)
        self.assertEqual(self.code('exit 0\n', program=str(self.home / 'nothing')), launcher.NO_AGENT)
        self.assertEqual(self.code('exit 0\n', alias='another/model'), launcher.UNAVAILABLE)
        self.assertEqual(self.claims, [])
        self.relay.config.unlink()
        self.assertEqual(self.code('exit 0\n'), launcher.UNAVAILABLE)

    def test_a_restart_of_the_panel_is_not_the_model_s_failure(self):
        process = self.start('touch began; while [ ! -e go ]; do sleep 0.05; done; exit 1\n')
        self.wait_for('began')
        self.relay.close()
        (self.home / 'go').touch()
        process.communicate(timeout=30)
        self.assertEqual(process.returncode, launcher.LOST)

    def test_a_stopped_run_ends_its_agent_and_gives_the_model_back(self):
        process = self.start('echo $$ > pid.new; mv pid.new pid; exec sleep 60\n')
        self.wait_for('pid')
        self.assertEqual(self.claims, [self.model['id']])
        process.send_signal(signal.SIGHUP)
        process.communicate(timeout=30)
        self.assertEqual(self.claims, [])
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.home / 'pid').read_text()), 0)

    def test_a_stop_while_the_agent_starts_ends_it_too(self):
        slow = ('import runpy, subprocess, sys, time\nreal = subprocess.Popen\n'
                'def late(*a, **k):\n    process = real(*a, **k)\n    time.sleep(1)\n    return process\n'
                'subprocess.Popen = late\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name="__main__")\n')
        agent = self.home / 'claude'
        agent.write_text('#!/bin/sh\necho $$ > pid.new; mv pid.new pid; exec sleep 20\n')
        agent.chmod(0o700)
        process = subprocess.Popen([sys.executable, '-c', slow, str(ROOT / 'integrations/controller_local.py'), self.model['id'], 'qwen/qwen3.8-27b', str(agent)],
                                   env={**os.environ, 'HOME': str(self.home)}, cwd=self.home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.wait_for('pid')
        process.send_signal(signal.SIGHUP)
        process.communicate(timeout=30)
        self.assertEqual((process.returncode, self.claims), (launcher.LOST, []))
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.home / 'pid').read_text()), 0)

    def test_the_model_s_time_ends_before_the_controller_s(self):
        from integrations import controller_rules, local_worker
        self.assertLess(launcher.LONGEST, controller_rules.LONGEST)
        self.assertLessEqual(launcher.LONGEST, local_worker.MAX_RUNTIME)


class NamesTest(PanelCase):
    def test_models_carry_the_names_the_owner_knows_with_the_computer_apart(self):
        def model(alias, name):
            return {'id': alias, 'name': name, 'context_length': 65536, 'tool_tested': True}
        own = {'id': 'a' * 24, 'name': 'Qwen4 27B', 'managed_release': 'r', 'models': [model('qwen4-alias', 'qwen4-alias')]}
        paired = {'id': '', 'url': '', 'name': 'Flash-Next · Mini PC', 'models': [model('flash', 'Flash-Next')],
                  'paired_model': {'deck': 'b' * 24, 'instance': 'c' * 24, 'profile': 'd' * 24, 'model': 'flash'}}
        with patch.object(self.panel, 'model_service'), patch.object(self.panel, '_model_relay') as relay, \
                patch.object(self.panel, 'worker_profiles', return_value=[own, {'name': 'unverified'}, paired]), \
                patch.object(self.panel, 'remote_decks') as decks, patch.object(self.panel.network_settings, 'get', return_value={'name': 'Office'}):
            decks.get.return_value = {'name': 'Mini PC'}
            rows = self.panel.controller_models()
        relay.start.assert_called_once()
        self.assertEqual([(row['name'], row['computer'], row['model']) for row in rows], [('Qwen4 27B', 'Office', 'qwen4-alias'), ('Flash-Next', 'Mini PC', 'flash')])


if __name__ == '__main__':
    unittest.main()
