"""Vendor authentication errors are computer failures, never model grades."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from integrations import controller_agents as agents, controller_signin as signin, controller_watch_model as watch_model
from integrations.controller_seen import Seen
from support import PanelCase
from test_controller import said
from test_controller_limits import LimitCase

ENTERED = signin.entered
EXPIRED = 'Failed to authenticate: OAuth session expired and could not be refreshed'
NETWORK = 'ERROR codex_login::auth::manager: Failed to refresh token: error sending request for url (https://auth.openai.com/oauth/token)'


def error(text=EXPIRED):
    return json.dumps({'type': 'result', 'is_error': True, 'result': text})


class Isolation:
    def isolate(self):
        for name, empty in (('_blocked', {}), ('_stamps', {}), ('_absent', set())):
            mocked = patch.object(signin, name, empty)
            mocked.start()
            self.addCleanup(mocked.stop)


class DetectionTest(Isolation, unittest.TestCase):
    def setUp(self):
        self.isolate()

    def test_real_errors_and_known_wordings(self):
        for text in (EXPIRED, 'Please run /login', 'Invalid API key', 'authentication_error'):
            self.assertEqual(agents.signed_out('claude', error(text), '', 1), 'signed_out')
        for text in ('Not logged in', 'unexpected status 401 Unauthorized: url: https://chatgpt.com/backend-api/codex/responses', 'Failed to refresh token: 401 Unauthorized', 'refresh token refused'):
            self.assertEqual(agents.signed_out('codex', '', text, 1), 'signed_out')
        self.assertEqual(agents.signed_out('codex', '', NETWORK, 1), 'unreachable')
        self.assertEqual(agents.signed_out('codex', '', 'mcp: tools.example.com answered 401 Unauthorized', 1), '')

    def test_last_assistant_error_only_on_failed_exit(self):
        output = json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': EXPIRED}]}})
        self.assertEqual(agents.signed_out('claude', output, '', 1), 'signed_out')
        self.assertFalse(agents.signed_out('claude', output, '', 0))

    def test_prose_tools_and_local_are_never_signout(self):
        for agent in ('claude', 'codex'):
            self.assertFalse(agents.signed_out(agent, said(agent, {'summary': EXPIRED}), NETWORK, 1))
        for event in ({'type': 'user', 'message': {'content': EXPIRED}},
                      {'type': 'item.completed', 'item': {'type': 'command_execution', 'aggregated_output': NETWORK}},
                      {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'I read: ' + EXPIRED}]}}):
            self.assertFalse(agents.signed_out('claude', json.dumps(event), '', 1))
        self.assertFalse(agents.signed_out('local', error(), NETWORK, 1))
        self.assertFalse(agents.signed_out('claude', error(), '', None))
        self.assertFalse(agents.signed_out('codex', '', 'compiler failed', 1))

    def test_retry_is_reserved_once_per_fifteen_minutes(self):
        self.assertTrue(signin.failed('claude', 100))
        self.assertFalse(signin.failed('claude', 101))
        self.assertFalse(signin.ready('claude', 1000))
        self.assertTrue(signin.claim('claude', 1001))
        self.assertFalse(signin.claim('claude', 1001))
        self.assertTrue(signin.known('claude'))
        self.assertTrue(signin.worked('claude'))
        self.assertFalse(signin.worked('claude'))

    def test_credential_change_allows_trial_without_probe(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, 'home', return_value=Path(folder)), \
                patch('subprocess.run', side_effect=AssertionError('no probe')):
            signin.refresh()
            signin.failed('codex', 100)
            path = Path(folder) / '.codex/auth.json'
            path.parent.mkdir()
            path.write_text('{}')
            signin.refresh()
            self.assertTrue(signin.claim('codex', 101))
            signin.refresh()
            self.assertFalse(signin.claim('codex', 102))
            self.assertTrue(signin.known('codex'))


class PipelineTest(Isolation, LimitCase):
    def setUp(self):
        super().setUp()
        self.isolate()
        self.bad = {'claude': EXPIRED, 'codex': NETWORK}
        self.control.save_project({'id': self.project, 'settings': {'together': 5}})
        self.control.notice = lambda task, text: self.notices.append((text, task['id']))

    def run_stage(self, run, *args, **kwargs):
        row = self.control.store.one('runs', run)
        agent = row['agent']
        before = self.answers.get(row['stage'])
        if agent in self.bad:
            self.answers[row['stage']] = [None]
        try:
            super().run_stage(run, *args, **kwargs)
        finally:
            if before is None:
                self.answers.pop(row['stage'], None)
            else:
                self.answers[row['stage']] = before
        if agent in self.bad:
            folder = self.control.runs.folder(run)
            (folder / 'out').write_text(error(self.bad[agent]) if agent == 'claude' else '')
            (folder / 'err').write_text(self.bad[agent] if agent == 'codex' else '')
            (folder / 'exit').write_text('1')

    def test_four_tasks_one_notice_per_agent_and_automatic_recovery(self):
        ids = [self.begun(str(i)) for i in range(4)]
        self.turn()
        for task in ids:
            self.assertEqual((self.state(task)['state'], self.shown(task)['choice']), ('asks', 'again'))
            self.assertEqual(self.state(task)['data']['fails'], 0)
        news = self.control.store.rows('SELECT * FROM news')
        auth_news = [n for n in news if 'Настройки → Агенты → Войти' in n['text'] or 'VPN' in n['text']]
        self.assertEqual(len(auth_news), 2)
        self.assertTrue(any('не может связаться' in n['text'] for n in auth_news))
        self.assertTrue(all('Компьютер:' in n['text'] for n in auth_news))
        before = len(self.events()), len(self.notices)
        self.turn(3)
        self.assertEqual(before, (len(self.events()), len(self.notices)))
        failed = self.control.store.rows("SELECT * FROM runs WHERE state='failed'")
        self.assertGreaterEqual(len(failed), 2)
        self.assertTrue(all(r['outcome']['reason'] == 'signin' for r in failed))
        self.assertFalse(any('нужном виде' in r['report']['summary'] for r in failed))
        self.bad.clear()
        self.now += signin.WAIT
        self.turn()
        self.assertTrue(all(self.state(task)['state'] == 'done' for task in ids))
        self.assertEqual(sum('Codex снова работает' in text for text in self.events()), 1)

    def test_another_fit_agent_takes_stage_immediately(self):
        self.bad = {'claude': EXPIRED}
        task = self.begun()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(self.stages[:2], [('journey', 'claude'), ('journey', 'antigravity')])

    def test_ordinary_failure_still_counts(self):
        self.bad.clear()
        self.answers['journey'] = [None]
        task = self.begun()
        self.turn()
        self.assertEqual(self.state(task)['data']['fails'], 3)
        self.assertIn('Три попытки', self.shown(task)['question'])
        self.assertFalse(signin._blocked)

    def test_a_trial_claimed_by_another_thread_uses_the_next_agent(self):
        with patch.object(signin, 'claim', side_effect=[False, True]) as claim:
            self.assertEqual(self.control.choose('place', {}), 'codex')
            self.assertEqual(claim.call_count, 2)

    def test_all_projects_and_place_exclude_known_failure(self):
        signin.failed('claude', self.now)
        for stage in agents.FIT:
            self.assertNotIn('claude', self.control.able(stage))
        other = self.control.save_project({'name': 'Other'})['id']
        self.assertNotEqual(other, self.project)
        self.assertNotEqual(self.control.choose('place', {}), 'claude')

    def test_talk_detects_failure_and_uses_next_agent(self):
        def put(author, ask, deadline, plain=False):
            agent = author['agent']
            return SimpleNamespace(stdout=error() if agent == 'claude' else said(agent, {'reply': 'hello'}),
                                   stderr='', returncode=1 if agent == 'claude' else 0), []
        with patch.object(self.control, 'put', side_effect=put):
            report, author = self.control.quick(self.project, None, {}, Seen([], 0, self.root))
        self.assertEqual(author['agent'], 'codex')
        self.assertEqual(report['reply'], 'hello')
        self.assertTrue(signin.known('claude'))
        self.assertEqual(self.control.waiting()['news'][-1]['task_id'], 0)

    def test_watch_detects_and_excludes_failure(self):
        with patch.object(agents, 'standing', return_value={'claude': 'plenty'}), \
                patch.object(watch_model.subprocess, 'run', return_value=SimpleNamespace(stdout=error(), stderr='', returncode=1)) as run:
            with self.assertRaises(RuntimeError):
                watch_model.cloud(self.control, self.project, 'claude', 'test')
            with self.assertRaises(RuntimeError):
                watch_model.cloud(self.control, self.project, 'claude', 'test')
            self.assertEqual(run.call_count, 1)

    def test_credential_change_resumes_waiting_task_without_waiting_fifteen_minutes(self):
        home = self.root / 'home'
        with patch.object(Path, 'home', return_value=home):
            task = self.begun()
            self.turn()
            self.assertEqual(self.state(task)['state'], 'asks')
            self.bad.clear()
            path = home / '.codex/auth.json'
            path.parent.mkdir(parents=True)
            path.write_text('{}')
            self.turn()
            self.assertEqual(self.state(task)['state'], 'done')

    def test_successful_answer_mentioning_authentication_is_not_blocked(self):
        self.bad.clear()
        self.answers['journey'] = [{'summary': EXPIRED, 'verdict': 'ok'}]
        task = self.begun()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertFalse(signin.known('claude'))

    def test_waiting_trial_failure_does_not_repeat_the_signout_notice(self):
        task = self.begun()
        self.turn()
        news = len(self.control.store.rows('SELECT id FROM news'))
        asked, events = self.state(task)['data']['asked'], len(self.events())
        self.now += signin.WAIT
        self.turn()
        self.assertEqual(self.state(task)['state'], 'asks')
        self.assertEqual(len(self.control.store.rows('SELECT id FROM news')), news)
        self.assertEqual(self.state(task)['data']['asked'], asked)
        self.assertEqual(len(self.events()), events)

    def test_credential_stats_are_outside_the_engine_lock(self):
        original = signin.refresh
        calls = []
        def refresh():
            calls.append(True)
            self.assertFalse(self.control.lock._is_owned())
            return original()
        with patch.object(signin, 'refresh', side_effect=refresh):
            self.control.tick()
        self.assertTrue(calls)


class StatusTest(Isolation, PanelCase):
    def setUp(self):
        super().setUp()
        self.isolate()
        self.panel.subprocess.run.side_effect = None
        self.panel.subprocess.run.return_value = SimpleNamespace(stdout='1.0.0')

    def test_settings_offer_signin_until_a_real_success(self):
        for agent, filename in (('claude', '.claude/.credentials.json'), ('codex', '.codex/auth.json')):
            path = self.home / filename
            path.parent.mkdir(exist_ok=True)
            path.write_text('{}')
            self.assertTrue(self.panel.agent_status(agent)['logged_in'])
            signin.failed(agent, 100)
            self.assertFalse(self.panel.agent_status(agent)['logged_in'])
            signin.worked(agent)
            self.assertTrue(self.panel.agent_status(agent)['logged_in'])

    def test_keychain_signin_can_recover_without_a_credential_file(self):
        with patch.object(self.panel.sys, 'platform', 'darwin'), \
                patch.object(self.panel.shutil, 'which', return_value='/bin/sh'), \
                patch.object(self.panel, 'cached', return_value={'claudeAiOauth': {'accessToken': 'test-only'}}):
            self.assertTrue(self.panel.agent_status('claude')['logged_in'])
            signin.failed('claude', 100)
            self.assertFalse(self.panel.agent_status('claude')['logged_in'])
            self.assertTrue(signin.claim('claude', 100 + signin.WAIT))
            self.assertFalse(self.panel.agent_status('claude')['logged_in'])
            signin.worked('claude')
            self.assertTrue(self.panel.agent_status('claude')['logged_in'])


class AbsentTest(Isolation, LimitCase):
    """Codex without a sign-in on this computer hangs for ever: it gets no work, and its owner hears of it once."""
    def setUp(self):
        super().setUp()
        self.isolate()
        (self.root / 'home/.codex/sessions').mkdir(parents=True)
        home = patch.object(Path, 'home', return_value=self.root / 'home')
        home.start()
        self.addCleanup(home.stop)

    def test_another_agent_works_until_the_owner_signs_in(self):
        signin.entered.return_value = False
        self.begun()
        for _ in range(12):
            self.turn()
        used = [agent for _, agent in self.stages]
        self.assertIn('claude', used)
        self.assertNotIn('codex', used)
        told = [row for row in self.control.store.rows('SELECT * FROM news') if row['text'].startswith('Codex')]
        self.assertEqual(len(told), 1)
        signin.entered.return_value = True
        signin.refresh()
        self.assertTrue(signin.ready('codex', self.now + signin.WAIT))

    def test_what_counts_as_a_sign_in(self):
        entered, home = ENTERED, self.root / 'home/.codex'
        with patch.dict('os.environ', clear=True):
            self.assertFalse(entered())
            (home / 'config.toml').write_text('model = "gpt-6-astra"\n')
            self.assertFalse(entered())
            (home / 'config.toml').write_text('cli_auth_credentials_store = "keyring"\n')
            self.assertTrue(entered())
            (home / 'config.toml').unlink()
            (home / 'auth.json').write_text('{}')
            self.assertTrue(entered())


class HangingTest(Isolation, LimitCase):
    """An agent that keeps running and says nothing: another one takes the step long before the hour is over."""
    def setUp(self):
        super().setUp()
        self.isolate()
        self.hanging, self.written, self.ended = 'claude', '', []
        for name, stand_in in (('alive', lambda run: True), ('end', self.ended.append), ('heard', lambda run: self.at)):
            patched = patch.object(self.control.runs, name, stand_in)
            patched.start()
            self.addCleanup(patched.stop)
        self.at = 0

    def run_stage(self, run, *args, **kwargs):
        super().run_stage(run, *args, **kwargs)
        if self.control.store.one('runs', run)['agent'] == self.hanging:
            folder = self.control.runs.folder(run)
            (folder / 'exit').unlink()
            (folder / 'out').write_text(self.written)

    def runs_of(self, task):
        return self.control.store.rows('SELECT * FROM runs WHERE task=? ORDER BY id', task)

    def test_one_that_never_began_gives_way_and_is_told_once(self):
        task = self.begun()
        self.turn()
        first = self.runs_of(task)[0]
        self.assertEqual((first['agent'], first['state']), ('claude', 'running'))
        self.now += 599
        self.turn()
        self.assertEqual(len(self.runs_of(task)), 1)
        self.now += 1
        self.turn()
        rows = self.runs_of(task)
        self.assertEqual((rows[0]['state'], self.ended), ('failed', [first['id']]))
        self.assertNotIn(rows[1]['agent'], ('claude', 'code'))
        self.assertEqual(self.state(task)['data']['fails'], 0)
        self.assertEqual(len([n for n in self.control.store.rows('SELECT * FROM news') if 'VPN' in n['text']]), 1)
        self.assertFalse(signin.ready('claude', self.now))

    def test_one_at_work_has_more_time(self):
        self.written = json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Looking'}]}})
        task = self.begun()
        self.turn()
        self.now += 1799
        self.turn()
        self.assertEqual(len(self.runs_of(task)), 1)
        self.at = self.now  # It has just written something.
        self.now += 1799
        self.turn()
        self.assertEqual(len(self.runs_of(task)), 1)
        self.now += 1
        self.turn()
        self.assertEqual(self.runs_of(task)[0]['state'], 'failed')
        self.assertGreater(len(self.runs_of(task)), 1)
        self.assertTrue(signin.ready('claude', self.now))  # It works here: only this run got stuck.


class MigrationTest(Isolation, unittest.TestCase):
    def test_existing_news_keep_ids_cursors_and_foreign_keys(self):
        import sqlite3
        import tempfile
        from integrations.controller_store import Store, SCHEMA
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'controllers.sqlite3'
            with sqlite3.connect(path) as db:
                db.executescript(SCHEMA.replace('task INTEGER NOT NULL, text TEXT',
                                              'task INTEGER NOT NULL REFERENCES tasks(id), text TEXT'))
                db.execute("INSERT INTO projects(id,name,created,settings) VALUES(1,'old',1,'{}')")
                db.execute("INSERT INTO repos VALUES(1,1,'repo','','/test','','{}')")
                db.execute("INSERT INTO tasks(id,project,repo,title,body,state,stage,start_after,created,data) "
                           "VALUES(1,1,1,'old','','done','checks',0,1,'{}')")
                db.execute("INSERT INTO news VALUES(1,1,1,'kept',0,'[]',1)")
                db.execute("INSERT INTO news VALUES(75,1,1,'old',0,'[]',1)")
                db.execute('DELETE FROM news WHERE id=75')
            store = Store(path, clock=lambda: 2)
            number = store.report(1, 0, 'sign in', False, [])
            self.assertGreater(number, 75)
            self.assertEqual([r['text'] for r in store.rows('SELECT * FROM news ORDER BY id')], ['kept', 'sign in'])
            with store.connect() as db:
                self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
                self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            Store(path)  # Idempotent.
