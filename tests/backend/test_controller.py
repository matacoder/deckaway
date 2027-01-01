"""The controller's pipeline with real git and a real database; agents and tmux are scripted."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from integrations import controller_agents as agents, controller_signin as signin  # noqa: E402
from integrations import controller_places as places, controller_prepare as prepare, controller_shots as shots  # noqa: E402
from integrations.controller import Controller, checked  # noqa: E402
from integrations.controller_rules import takes  # noqa: E402
from integrations.controller_store import Store  # noqa: E402

NOON = time.mktime((2026, 12, 1, 12, 0, 0, 0, 0, -1))
WEEK = 7 * 86400
OK = {'verdict': 'ok', 'summary': 'fine', 'notes': []}
PLAN = {'summary': 'plan', 'size': 'M', 'ui': True, 'plan': ['a'], 'acceptance': ['b'], 'question': ''}


def said(agent, report):
    text = 'Here it is:\n```json\n' + json.dumps(report) + '\n```'
    return json.dumps({'claude': {'type': 'result', 'result': text},
                       'codex': {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}},
                       'antigravity': {'event': 'result', 'result': {'response': text}}}[agent])


class ControllerCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='agent-deck-test-', dir='/tmp')
        self.addCleanup(temporary.cleanup)
        self.root, self.now = Path(temporary.name).resolve(), NOON
        self.repo = self.root / 'repo'
        self.git('init', '-q', '-b', 'main', str(self.repo), at=self.root)
        self.git('config', 'user.name', 'Owner')
        self.git('config', 'user.email', 'owner@example.test')
        (self.repo / 'a.txt').write_text('one\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'first')
        self.answers, self.stages, self.notices, self.killed = {}, [], [], []
        self.usage, self.samples = {}, '{"/api/list": []}'
        self.control = Controller(self.root / 'config', self.tmux, lambda: self.usage, 'en', clock=lambda: self.now,
                                  notify=lambda *notice: self.notices.append(notice))
        self.control.runs.start = self.run_stage
        patched = patch.object(agents, 'program', side_effect=lambda agent: f'/bin/{agent}')
        patched.start()
        self.addCleanup(patched.stop)
        entered = patch.object(signin, 'entered', return_value=True)
        entered.start()
        self.addCleanup(entered.stop)
        sandbox = patch.object(agents, 'sandboxed', return_value=True)
        self.sandbox = sandbox.start()
        self.addCleanup(sandbox.stop)
        def draw(page, folder, program):
            (folder / 'list-phone.png').write_bytes(shots.PNG + b'mockup')
            return [folder / 'list-phone.png']
        for name, fake in (('browser', lambda: '/bin/chrome'), ('draw', draw)):
            faked = patch.object(shots, name, fake)
            faked.start()
            self.addCleanup(faked.stop)
        self.project = self.control.save_project({'name': 'Demo'})['id']
        self.place = self.control.add_repo({'project': self.project, 'path': str(self.repo)})['id']

    def git(self, *arguments, at=None):
        return subprocess.run(['git', '-C', str(at or self.repo), *arguments], input='', capture_output=True, text=True, check=True).stdout

    def tmux(self, *arguments, check=True):
        if arguments[0] == 'kill-session':
            self.killed.append(arguments[2])
        return ''

    def run_stage(self, run, argv, tree, text, folders, given=None):
        """What a scripted stage leaves: `answers[stage]` is a list of reports, the last one repeats."""
        row = self.control.store.one('runs', run)
        folder = self.control.runs.folder(run)
        folder.mkdir(parents=True)
        (folder / 'in').write_text(text)
        self.stages.append((row['stage'], row['agent']))
        if row['agent'] == 'code':
            result = subprocess.run(argv, input=text, cwd=tree, capture_output=True, text=True, env={**os.environ, **given})
            (folder / 'out').write_text(result.stdout + result.stderr)
            (folder / 'exit').write_text(str(result.returncode))
            return
        scripted = self.answers.get(row['stage'], [OK])
        report = scripted.pop(0) if len(scripted) > 1 else scripted[0]
        if row['stage'] == 'mockup' and report is not None:
            (Path(tree) / '.deckaway-mockup').mkdir()
            (Path(tree) / '.deckaway-mockup/list.html').write_text('<p>hello')
            (Path(tree) / 'a.txt').write_text('the designer must not')
        if row['stage'] == 'samples' and report is not None:
            (Path(tree) / '.deckaway-samples.json').write_text(self.samples)
        if row['stage'] == 'build' and report is not None:
            (Path(tree) / 'a.txt').write_text(f'round {row["round"]}\n')
            shots = Path(tree) / '.deckaway-shots'
            shots.mkdir()
            (shots / 'phone.png').write_bytes(b'\x89PNG\r\n\x1a\nx')
        (folder / 'out').write_text(said(row['agent'], report) if report is not None else 'no answer')
        (folder / 'exit').write_text('0')

    def task(self, title='Do it'):
        return self.control.add_task(self.project, self.place, title)

    def turn(self, times=40):
        for _ in range(times):
            self.control.tick()

    def state(self, task):
        return self.control.store.one('tasks', task)

    def names(self):
        return [stage for stage, _ in self.stages]

    def asked(self, ask, agent='claude'):
        """The brief a program of the conversation would get."""
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            return ask(agent, folder)[0]


class TelegramConversationTest(ControllerCase):
    def test_controller_replies_to_telegram_in_the_same_stream(self):
        control, store = self.control, self.control.store
        first = store.say(self.project, 'controller', 'First')
        control.quick = lambda *args: ({'reply': 'On it', 'waits': True}, {'agent': 'claude', 'model': 'haiku'})
        with patch.object(threading.Thread, 'start'):
            control.take_reply(dict(address=f'{store.mark()}.m{first}', source='1:2:3', text='Yes'))
        control.think(store.one('projects', self.project))
        page = control.waiting(store.mark(), talk=first)
        self.assertEqual([m['text'] for m in page['talk']], ['On it'])
        self.assertEqual(page['questions'], [])
        self.assertEqual(control.waiting()['questions'][0]['text'], 'On it')

    def test_source_once_quotes_and_recovery_even_after_more_messages(self):
        control, store = self.control, self.control.store
        first = store.say(self.project, 'controller', 'First')
        store.say(self.project, 'controller', 'Second')
        data = dict(address=f'{store.mark()}.m{first}', source='1:2:3', text='Yes')
        with patch.object(control, 'start_talk') as start:
            control.take_reply(data)
            control.take_reply(data)
            start.assert_called_once()
            control.take_reply(dict(data, address=f'{store.mark()}.t{self.task("Ship")}', source='1:2:4'))
            with self.assertRaises(ValueError):
                control.take_reply(dict(data, address='other.m1'))
        self.assertEqual([r['text'] for r in store.rows("SELECT text FROM messages WHERE who='owner' ORDER BY id")],
                         ['> First\n\nYes', '> Ship\n\nYes'])
        store.say(self.project, 'owner', 'More')
        with patch('threading.Thread'), patch.object(control, 'start_talk') as resume:
            control.start()
            resume.assert_called_once()
            control.thread = None
            resume.reset_mock()
            store.say(self.project, 'controller', 'Не получилось ответить. Напишите ещё раз.')
            control.start()
            resume.assert_not_called()
        self.assertTrue(all('source' not in m for m in control.payload(self.project)['messages']))


class PipelineTest(ControllerCase):
    def test_pending_build_is_unfinished_until_reviewed(self):
        task = self.task()
        self.now += 121
        for _ in range(40):
            self.turn(1)
            if self.state(task)['stage'] == 'code_review':
                break
        self.assertEqual(self.state(task)['state'], 'running')

        def build():
            return next(row for row in self.control.comparison(self.project)['rows'] if row['stage'] == 'build')

        self.assertEqual((build()['unfinished'], build()['void']), (1, 0))
        self.turn()
        self.assertEqual((build()['unfinished'], build()['accepted']), (0, 1))

    def test_quality_follows_the_author_and_only_counts_reviewed_attempts(self):
        self.answers['architecture'] = [PLAN]
        self.answers['arch_review'] = [{'verdict': 'changes', 'summary': 'revise'}]
        self.answers['code_review'] = [{'verdict': 'changes', 'summary': 'fix'}, OK]
        self.task()
        self.now += 121
        self.turn()
        payload = self.control.payload(self.project)
        runs = payload['tasks'][0]['runs']
        plans, builds = ([r['outcome'] for r in runs if r['stage'] == stage] for stage in ('architecture', 'build'))
        self.assertEqual([o['grade'] for o in plans], ['returned', 'notes'])
        self.assertEqual([o['grade'] for o in builds], ['returned', 'accepted'])
        self.assertEqual(builds[0]['events'][0]['by'], 'code_review')
        rows = [r for r in payload['compare']['rows'] if r['stage'] == 'build']
        self.assertEqual((sum(r['accepted'] for r in rows), sum(r['returned'] for r in rows)), (1, 1))
        self.now += 31 * 86400
        self.assertEqual(self.control.comparison(self.project)['rows'], [])


    def test_a_task_passes_every_stage_and_ends_as_a_commit_on_its_own_branch(self):
        self.answers['architecture'] = [PLAN]
        self.answers['build'] = [{'summary': 'done', 'commit': 'Say it better\n\nWhy: asked'}]
        task = self.task()
        self.now += 121
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(self.names(), ['journey', 'architecture', 'arch_review', 'mockup', 'build', 'code_review', 'design_review', 'journey_review', 'commit'])
        self.assertEqual(self.git('log', '-1', '--format=%s', f'deckaway/task-{task}').strip(), 'Say it better')
        self.assertEqual(self.git('show', f'deckaway/task-{task}:a.txt'), 'round 1\n')
        self.assertNotIn('.deckaway-shots', self.git('ls-tree', '-r', '--name-only', f'deckaway/task-{task}'))
        self.assertEqual((self.repo / 'a.txt').read_text(), 'one\n')
        self.assertFalse(self.control.runs.tree(task).exists())
        self.assertEqual([shot['kind'] for shot in self.control.payload(self.project)['tasks'][0]['shots']], ['mockup', 'after'])
        self.assertEqual(self.control.shot(task, 0), shots.PNG + b'mockup')

    def test_a_reviewer_is_never_the_author(self):
        self.answers['architecture'] = [PLAN]
        self.task()
        self.now += 121
        self.turn()
        by = dict(self.stages)
        self.assertNotEqual(by['architecture'], by['arch_review'])
        for review in ('code_review', 'design_review', 'journey_review'):
            self.assertNotEqual(by['build'], by[review])

    def test_a_small_task_without_a_screen_skips_the_plan_and_design_reviews(self):
        self.answers['architecture'] = [{**PLAN, 'size': 'S', 'ui': False}]
        self.task()
        self.now += 121
        self.turn()
        self.assertNotIn('arch_review', self.names())
        self.assertNotIn('design_review', self.names())
        self.assertIn('journey_review', self.names())

    def test_a_review_sends_the_work_back_with_its_notes_and_its_last_wishes_hold_nothing(self):
        self.answers['architecture'] = [PLAN]
        self.answers['design_review'] = [{'verdict': 'changes', 'summary': 'gaps', 'notes': ['Card gap 7px, make it 12px']}]
        task = self.task()
        self.now += 121
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('done', 3))
        second = self.control.store.rows("SELECT * FROM runs WHERE stage='build' AND round=2")[0]
        grades = self.control.store.rows("SELECT outcome FROM runs WHERE stage='build' ORDER BY id")
        self.assertEqual([r['outcome']['grade'] for r in grades], ['returned', 'returned', 'notes'])
        self.assertIn('Card gap 7px', self.control.log(second['id'])['brief'])
        said = self.control.store.rows("SELECT text FROM messages WHERE task=? ORDER BY id DESC LIMIT 1", task)[0]['text']
        self.assertIn('- Card gap 7px, make it 12px', said)

    def test_work_with_real_faults_stops_with_the_reason_and_the_owner_s_word_gives_new_tries(self):
        self.answers['architecture'] = [PLAN]
        self.answers['code_review'] = [{'verdict': 'changes', 'summary': 'bug', 'notes': ['It loses the last row']}]
        task = self.task()
        self.now += 121
        self.turn(60)
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('asks', 5))
        self.assertIn('It loses the last row', self.state(task)['data']['question'])
        self.answers['code_review'] = [OK]
        self.control.act({'id': task, 'do': 'answer', 'text': 'count from the end'})
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')

    def kinds(self):
        return [shot['kind'] for shot in self.control.payload(self.project)['tasks'][0]['shots']]

    def test_a_result_being_redone_is_hidden_from_the_page_but_not_from_its_builder(self):
        self.answers['architecture'] = [PLAN]
        self.answers['design_review'] = [{'verdict': 'changes', 'summary': 'gaps', 'notes': ['Card gap']}, OK]
        task = self.task()
        self.now += 121
        for _ in range(40):
            self.control.tick()
            if self.names().count('build') == 2:
                break
        self.assertTrue(self.state(task)['data']['redo'])
        self.assertEqual(self.kinds(), ['mockup'])
        second = self.control.store.rows("SELECT id FROM runs WHERE stage='build' AND round=2")[0]['id']
        self.assertIn('the result: ', self.control.runs.text(second, 'in'))
        self.assertTrue(self.control.shot(task, 1).startswith(shots.PNG))
        self.turn()
        self.assertEqual((self.state(task)['state'], self.kinds()), ('done', ['mockup', 'after']))

    def test_another_set_of_rounds_hides_the_result_again(self):
        self.answers['architecture'] = [PLAN]
        self.answers['code_review'] = [{'verdict': 'changes', 'summary': 'gaps', 'notes': ['Card gap']}]
        task = self.task()
        self.now += 121
        self.turn()
        self.assertEqual((self.state(task)['state'], self.kinds()), ('asks', ['mockup', 'after']))
        self.control.act({'id': task, 'do': 'answer', 'text': 'yes'})
        self.assertEqual(self.kinds(), ['mockup'])

    def test_failed_checks_go_back_to_the_builder(self):
        self.answers['architecture'] = [PLAN]
        self.control.save_project({'id': self.project, 'settings': {'checks': "mkdir -p .deckaway-shots; printf '\\211PNG\\r\\n\\032\\n' > .deckaway-shots/wide.png; grep -q 'round 2' a.txt"}})
        task = self.task()
        self.now += 121
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual([Path(path).name for path in self.state(task)['data']['shots']['after']], ['wide.png'])
        self.assertEqual((self.names().count('checks'), self.names().count('build')), (2, 2))

    def test_codex_is_left_out_where_its_sandbox_cannot_start(self):
        self.sandbox.return_value = False
        self.answers['architecture'] = [PLAN]
        task = self.task()
        self.now += 121
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertNotIn('codex', dict(self.stages).values())
        self.assertEqual(self.control.payload(self.project)['workers'], ['claude', 'antigravity'])

    def test_the_local_model_is_shown_beside_the_limits_and_chooses_no_agent(self):
        self.assertIsNone(self.control.payload(self.project)['local'])
        state = {'checked': True, 'model': {'name': 'Qwen', 'state': 'generating', 'tokens_per_second': 41.6}}
        self.control.local = lambda: state
        shown = self.control.payload(self.project)
        self.assertEqual((shown['local'], shown['usage']), (state, {}))

    def test_an_agent_without_a_usable_answer_hands_the_stage_to_another_vendor(self):
        self.answers['journey'] = [None, OK]
        self.task()
        self.now += 121
        self.turn(3)
        tried = [agent for stage, agent in self.stages if stage == 'journey']
        self.assertEqual(len(set(tried)), 2)

    def test_an_architect_s_question_waits_for_the_owner_and_the_answer_reaches_the_plan(self):
        self.answers['architecture'] = [{**PLAN, 'question': 'Which club?'}, PLAN]
        task = self.task()
        self.now += 121
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['question']), ('asks', 'Which club?'))
        self.control.act({'id': task, 'do': 'answer', 'text': 'The first one'})
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        last = self.control.store.rows("SELECT * FROM runs WHERE stage='architecture' ORDER BY id DESC")[0]
        self.assertIn('The first one', self.control.log(last['id'])['brief'])


class PushTest(ControllerCase):
    def test_git_refuses_a_push_from_an_agent_s_stage_but_not_from_the_program(self):
        remote = self.root / 'remote.git'
        self.git('init', '-q', '--bare', str(remote), at=self.root)
        self.git('remote', 'add', 'origin', str(remote))
        push = ['git', '-C', str(self.repo), 'push', '-q', 'origin', 'main']
        self.assertNotEqual(subprocess.run(push, capture_output=True, env={**os.environ, **agents.NO_PUSH}).returncode, 0)
        self.assertEqual(self.git('branch', at=remote), '')
        self.assertEqual(subprocess.run(push, capture_output=True).returncode, 0)

    def test_only_agents_stages_carry_the_refusal(self):
        given = {}
        run = self.control.runs.start
        self.control.runs.start = lambda *arguments: (given.update({self.control.store.one('runs', arguments[0])['stage']: arguments[5]}), run(*arguments))
        self.task()
        self.now += 121
        self.turn()
        self.assertIn('GIT_CONFIG_COUNT', given['build'])
        self.assertNotIn('GIT_CONFIG_COUNT', given['commit'])


class PrepareTest(ControllerCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / 'dev'
        self.told = lambda: [row['text'] for row in self.control.store.rows("SELECT text FROM messages ORDER BY id")]
        # `git clone https://github.com/...` is answered by the local repository.
        rewrite = patch.dict(os.environ, {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': f'url.{self.repo}.insteadOf', 'GIT_CONFIG_VALUE_0': 'https://github.com/me/Site.git'})
        rewrite.start()
        self.addCleanup(rewrite.stop)

    def ready(self, **more):
        made = self.control.save_project({'name': 'Site'})
        self.control.prepare({'project': made['id'], 'git': 'me/Site', 'memory': 'Ask first', 'repo': {'base': 'origin/main', 'setup': 'touch made', 'checks': 'test -e made', **more}}, self.home)
        return made['id'], self.control.store.rows('SELECT * FROM tasks WHERE project=?', made['id'])[0]['id']

    def test_setup_waits_for_a_project_slot_without_asking(self):
        project, task = self.ready()
        self.control.save_project({'id': project, 'settings': {'together': 1}})
        repo = self.control.add_repo({'project': project, 'path': str(self.repo)})['id']
        active = self.control.add_task(project, repo, 'First', now=True)
        self.turn(2)
        self.assertEqual(self.state(task)['stage'], 'setup')
        self.assertNotIn('tree', self.state(task)['data'])
        shown = next(row for row in self.control.payload(project)['tasks'] if row['id'] == task)
        self.assertEqual(shown['wait']['reason'], 'places')
        self.assertFalse(any(run["state"] == "running" for run in shown["runs"]))
        self.control.act({'id': active, 'do': 'stop'})
        self.control.tick()
        self.assertIn('tree', self.state(task)['data'])
        shown = next(row for row in self.control.payload(project)["tasks"] if row["id"] == task)
        self.assertIsNone(shown.get("wait"))
        self.assertEqual((shown["runs"][-1]["stage"], shown["runs"][-1]["state"]), ("setup", "running"))

    def test_a_repository_is_cloned_prepared_and_checked_on_a_clean_copy(self):
        (self.repo / '.gitignore').write_text('made\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'ignore')
        project, task = self.ready(ship='true')
        self.turn(10)
        self.assertEqual((self.state(task)['state'], self.names()), ('done', ['clone', 'setup', 'trial']))
        self.assertTrue((self.home / 'Site/a.txt').is_file())
        self.assertFalse((self.home / 'Site/made').exists())
        self.assertFalse(self.control.runs.tree(task).exists())
        self.assertNotIn('deckaway/', self.git('branch', '--list', at=self.home / 'Site'))
        shown = self.control.payload(project)['tasks'][0]
        self.assertEqual((shown['prepare'], shown['ships'], shown['branch']), (True, False, ''))
        with self.assertRaises(ValueError):
            self.control.act({'id': task, 'do': 'ship'})
        self.assertIn('Репозиторий Site готов', self.told()[-1])
        self.assertEqual(self.control.payload(project)['settings']['memory'], 'Ask first')
        with self.assertRaises(ValueError):  # The same repository twice.
            self.control.prepare({'project': project, 'git': 'me/Site', 'repo': {}}, self.home)

    def test_onboarding_prepares_one_fixed_copy_and_cleans_both_commands(self):
        _, task = self.ready(trees=['.pool/w1', '.pool/w2'], setup='touch generated; echo changed > a.txt',
                             checks='test ! -f generated && grep -q one a.txt && touch trial-output')
        self.turn(6)
        self.assertEqual(self.state(task)['state'], 'done')
        tree = self.home / 'Site/.pool/w1'
        self.assertEqual(self.git('status', '--porcelain', at=tree), '')
        self.assertFalse(places.marker(self.control.runs.tree(task), tree).exists())
        self.assertFalse((tree.parent / 'w2').exists())

    def test_failed_checks_ask_the_owner_and_try_again_with_the_preparation(self):
        _, task = self.ready(checks='echo "no node here"; exit 1')
        self.turn(10)
        self.assertEqual((self.state(task)['state'], self.state(task)['stage']), ('asks', 'setup'))
        self.assertIn('no node here', self.state(task)['data']['question'])
        self.control.add_repo({'id': self.state(task)['repo'], 'settings': {'checks': 'true'}})
        self.control.act({'id': task, 'do': 'answer', 'text': 'again'})
        self.turn(10)
        self.assertEqual(self.names(), ['clone', 'setup', 'trial', 'setup', 'trial'])

    def test_a_clone_that_fails_can_be_cancelled_and_begun_again(self):
        with patch.dict(os.environ, {'GIT_CONFIG_KEY_0': 'url./nowhere.insteadOf'}):
            project, task = self.ready()
            self.turn(5)
        self.assertEqual((self.state(task)['state'], self.state(task)['stage']), ('asks', 'clone'))
        (self.home / 'mine.txt').write_text('stays')
        self.control.act({'id': task, 'do': 'stop'})
        self.assertEqual((self.home / 'mine.txt').read_text(), 'stays')
        self.control.act({'id': task, 'do': 'again'})
        self.turn(10)
        self.assertTrue((self.home / 'Site/a.txt').is_file())

    def test_nothing_else_begins_in_a_repository_before_it_is_ready(self):
        project, task = self.ready(checks='exit 1')
        repo = self.control.store.rows('SELECT id FROM repos WHERE project=?', project)[0]['id']
        wish = self.control.add_task(project, repo, 'Now', now=True)
        self.turn(10)
        self.assertEqual(self.state(wish)['state'], 'queued')
        self.assertTrue(next(row for row in self.control.payload(project)['tasks'] if row['id'] == wish)['held'])
        listed = next(row for row in self.control.overview()['projects'] if row['id'] == project)['now']
        self.assertEqual((listed['title'], listed['stage']), ('Подготовка: Site', 'setup'))
        self.assertTrue(listed['question'])

    def test_a_repository_beside_an_unready_one_goes_on(self):
        project, _ = self.ready(checks='exit 1')
        other = self.control.add_repo({'project': project, 'path': str(self.repo)})['id']
        wish = self.control.add_task(project, other, 'Now', now=True)
        self.turn(10)
        self.assertNotEqual(self.state(wish)['state'], 'queued')

    def test_repositories_of_the_projects_folder_are_found_and_added_where_they_are(self):
        self.git('clone', '-q', 'https://github.com/me/Site.git', str(self.home / 'here'), at=self.root)
        (self.home / 'plain').mkdir()
        self.assertEqual([(row['name'], row['path'], row['github']) for row in prepare.found(self.home)], [('here', str(self.home / 'here'), 'me/site')])
        self.assertEqual(prepare.found(self.home / 'nowhere'), [])
        shown = prepare.offer(None, self.home, '', str(self.home / 'here'))
        self.assertEqual((shown['path'], shown['there'], shown['settings']['base']), (str(self.home / 'here'), True, 'origin/' + self.git('branch', '--show-current').strip()))
        project = self.control.save_project({'name': 'Two'})['id']
        self.control.prepare({'project': project, 'path': shown['path'], 'repo': {**shown['settings'], 'checks': 'test -e a.txt'}}, self.home)
        self.turn(10)
        self.assertEqual([row['state'] for row in self.control.payload(project)['tasks']], ['done'])
        for foreign in (str(self.root), '/etc', str(self.home / 'plain')):
            with self.assertRaises(ValueError):
                prepare.offer(None, self.home, '', foreign)

    def test_a_clone_already_here_is_found_and_a_foreign_folder_is_left_alone(self):
        for name, url in (('other-name', 'git@github.com:Me/Site.git'), ('Tool', 'https://github.com/someone/Tool')):
            self.git('init', '-q', str(self.home / name), at=self.root)
            self.git('remote', 'add', 'origin', url, at=self.home / name)
        self.assertEqual(prepare.place(self.home, 'me/Site'), (self.home / 'other-name', True))
        self.assertEqual(prepare.place(self.home, 'me/Tool'), (self.home / 'me-Tool', False))
        (self.home / 'me-Tool').mkdir()
        with self.assertRaises(ValueError):
            prepare.place(self.home, 'me/Tool')

    def test_the_page_is_offered_what_the_repository_says_about_itself(self):
        said = {'name': 'Site', 'checks': 'npm test', 'show': 'just shots', 'memory': 5, 'odd': 1}
        def gh(*arguments):
            return subprocess.CompletedProcess(arguments, 0, 'main\n' if '--jq' in arguments else json.dumps(said), '')
        shown = prepare.offer(gh, self.home, 'me/Site')
        self.assertEqual((shown['settings']['checks'], shown['memory'], shown['there'], shown['described']), ('npm test', '', False, True))
        self.assertEqual((shown['settings']['base'], shown['settings']['show'], shown['settings']['ship']), ('origin/main', 'just shots', ''))
        none = prepare.offer(lambda *a: subprocess.CompletedProcess(a, 0, 'dev\n', '') if '--jq' in a else subprocess.CompletedProcess(a, 1, '', 'HTTP 404'), self.home, 'me/Site')
        self.assertEqual((none['described'], none['name'], none['settings']['base']), (False, 'Site', 'origin/dev'))
        for wrong in ('Site', '../x', 'me/..', '-u/x', 'me/x y', None):
            with self.assertRaises(ValueError):
                prepare.slug(wrong)

    def test_deckaway_describes_itself(self):
        texts, settings = prepare.described((Path(__file__).resolve().parents[2] / '.deckaway/project.json').read_text())
        self.assertEqual({name for name, value in settings.items() if value}, {'setup', 'show', 'ship', 'checks', 'auto'})  # The words about it are no command.
        self.assertTrue(texts['about'])
        for command in (settings['checks'], settings['setup'], settings['show'], settings['ship']):
            self.assertTrue((Path(__file__).resolve().parents[2] / command.split()[1]).is_file())


class PoolTest(ControllerCase):
    """A project with fixed trees, its own screenshot command and a tracker, like the pilot."""
    SHOW = "mkdir -p $DECKAWAY_SHOTS; printf '\\211PNG\\r\\n\\032\\n%s' \"$DECKAWAY_PAGES $(cat a.txt $DECKAWAY_SAMPLES)\" > $DECKAWAY_SHOTS/page.png"

    def setUp(self):
        super().setUp()
        self.trees = [self.repo / '.trees' / name for name in ('w1', 'w2')]
        (self.repo / '.git/info/exclude').write_text('.trees\n')
        for tree in self.trees:
            self.git('worktree', 'add', '-q', '-b', tree.name, str(tree))
        self.git('commit', '-q', '--allow-empty', '-m', 'newer')
        self.settle(trees=['.trees/w1', '.trees/w2'], base='main')
        self.answers['architecture'] = [{**PLAN, 'pages': ['/list?tab=1', 'bad; rm']}]

    def settle(self, **settings):
        self.control.add_repo({'id': self.place, 'settings': settings})

    def clean(self, tree):
        return self.git('status', '--porcelain', at=tree) == '' and self.git('rev-list', '--count', 'main..HEAD', at=tree).strip() == '0'

    def begin(self, **more):
        task = self.control.add_task(self.project, self.place, 'Do "it"', **more)
        self.now += 121
        return task

    def test_registered_uses_portable_porcelain(self):
        with patch.object(places, 'git', wraps=places.git) as command:
            records = places.registered(self.repo)
        command.assert_called_once_with(self.repo, 'worktree', 'list', '--porcelain')
        for tree in self.trees:
            self.assertEqual(records[tree]['branch'], 'refs/heads/' + tree.name)

    def test_pool_through_symlink(self):
        link = self.root / 'linked pool'
        link.symlink_to(self.repo / '.trees', target_is_directory=True)
        self.settle(trees=[str(link / 'w1')])
        task = self.begin()
        self.turn(1)
        self.assertEqual(self.state(task)['data']['tree'], str(self.trees[0]))

    def test_legacy_held_symlink_is_busy(self):
        link = self.root / 'old'
        link.symlink_to(self.trees[0], target_is_directory=True)
        repo = self.control.store.one('repos', self.place)
        found = places.take(repo, self.control.runs.tree(1), 'branch', {None, str(link)}, [])
        self.assertEqual(found[0], self.trees[1])

    def test_cancel_after_setup_commit(self):
        self.settle(trees=['.trees/w3'], setup='true')
        task = self.begin()
        self.turn(1)
        tree = self.repo / '.trees/w3'
        self.git('commit', '--allow-empty', '-qm', 'setup', at=tree)
        head = self.git('rev-parse', 'HEAD', at=tree)
        self.control.act({'id': task, 'do': 'stop'})
        self.assertEqual(self.state(task)['state'], 'cancelled')
        self.assertEqual(self.git('rev-parse', 'HEAD', at=tree), head)

    def test_cancel_rollout_setup_running_and_after_failure(self):
        self.settle(ship='true')
        task = self.begin()
        self.turn()
        ref = f'deckaway/task-{task}'
        head = self.git('rev-parse', ref)
        self.settle(trees=['.trees/w3'], setup='touch generated; exit 1', ship='true')
        for ticks, state in ((1, 'running'), (3, 'asks')):
            self.control.act({'id': task, 'do': 'ship'})
            self.turn(ticks)
            self.assertEqual(self.state(task)['state'], state)
            self.assertTrue(self.control.payload(self.project)['tasks'][0]['for_ship'])
            self.assertFalse(takes(self.state(task)))
            self.control.act({'id': task, 'do': 'stop'})
            self.assertEqual(self.state(task)['state'], 'done')
            self.assertEqual(self.state(task)['stage'], 'commit')
            self.assertFalse((self.repo / '.trees/w3/generated').exists())
            self.assertEqual(self.git('rev-parse', ref), head)
        self.settle(setup='true')
        self.control.act({'id': task, 'do': 'ship'})
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])

    def test_reopened_temporary_tree_runs_setup_before_ship(self):
        self.settle(trees=[], each='yes', setup='touch .git-ready', ship='true')
        task = self.begin()
        self.turn()
        self.control.act({'id': task, 'do': 'ship'})
        self.turn()
        self.assertEqual(self.names()[-2:], ['setup', 'ship'])
        self.assertTrue(self.state(task)['data']['shipped'])

    def test_failed_fast_forward_tries_next_ready_tree(self):
        first, second = self.trees
        (self.repo / '.git/info/exclude').write_text('.trees\nlocal.conf\n')
        (first / 'local.conf').write_text('private')
        (self.repo / 'local.conf').write_text('default')
        self.git('add', '-f', 'local.conf')
        self.git('commit', '-qm', 'Track default configuration')

        task = self.begin()
        self.turn(1)
        self.assertEqual(self.state(task)['data']['tree'], str(second))
        self.assertEqual((second / 'local.conf').read_text(), 'default')
        self.assertEqual((first / 'local.conf').read_text(), 'private')

        repo = self.control.store.one('repos', self.place)
        wait = {}
        self.assertIsNone(places.take(repo, self.control.runs.tree(2), 'branch', {str(second)}, [], wait))
        self.assertFalse(wait['stuck'])
        self.assertEqual([item['name'] for item in wait['blocked']], ['w1'])

    def test_ready_then_unprepared_then_missing_and_no_overflow(self):
        own = self.control.runs.tree(1)
        flag = places.marker(own, self.trees[0])
        flag.parent.mkdir(parents=True)
        flag.touch()
        self.settle(trees=['.trees/w3', '.trees/w1', '.trees/w2'])
        repo = self.control.store.one('repos', self.place)
        self.assertEqual(places.take(repo, own, 'branch', set(), [])[0], self.trees[1])
        self.assertEqual(places.take(repo, own, 'branch', {str(self.trees[1])}, [])[0], self.trees[0])
        self.assertFalse((self.repo / '.trees/w3').exists())
        self.settle(trees=['.trees/w1', '.trees/w2'])
        repo = self.control.store.one('repos', self.place)
        wait = {}
        self.assertIsNone(places.take(repo, own, 'branch', set(map(str, self.trees)), [], wait))
        self.assertEqual(wait, {'blocked': [], 'stuck': False})
        self.assertFalse(own.exists())

    def test_missing_tree_is_prepared_checked_and_shipped(self):
        (self.repo / '.gitignore').write_text('deps\n')
        self.git('add', '.gitignore')
        self.git('commit', '-qm', 'ignore')
        self.settle(trees=['.trees/w1', '.trees/w2', '.trees/w3'], setup='touch deps extra; echo changed > a.txt',
                    checks='test -f deps && test ! -f extra && ! grep -q changed a.txt', auto='yes', ship='test -f deps')
        self.control.runs.terminals = lambda: list(map(str, self.trees))
        task = self.begin()
        self.turn()
        tree = self.repo / '.trees/w3'
        self.assertEqual(self.names()[:3], ['setup', 'trial', 'journey'])
        self.assertTrue(self.state(task)['data']['shipped'])
        self.assertTrue((tree / 'deps').exists())
        self.assertTrue(self.clean(tree))
        self.assertFalse(places.marker(self.control.runs.tree(task), tree).exists())

    def test_trial_retry_picks_up_main_fix_before_setup(self):
        self.settle(trees=['.trees/w3'], setup='touch local.conf', checks='test -f local.conf')
        task = self.begin()
        self.turn(4)
        self.assertIn('local.conf', self.state(task)['data']['question'])
        (self.repo / '.gitignore').write_text('local.conf\n')
        self.git('add', '.gitignore')
        self.git('commit', '-qm', 'Ignore local settings')
        self.control.act({'id': task, 'do': 'answer', 'text': 'retry'})
        self.turn(3)
        tree = self.repo / '.trees/w3'
        self.assertEqual(self.state(task)['data']['base'], self.git('rev-parse', 'main').strip())
        self.assertEqual(self.names()[-3:], ['setup', 'trial', 'journey'])
        self.assertTrue((tree / 'local.conf').exists())
        self.assertFalse(places.marker(self.control.runs.tree(task), tree).exists())

    def test_failed_trial_retry_and_cancel_do_not_stage_setup_output(self):
        self.settle(trees=['.trees/w3'], setup='echo private > local.conf', checks='test -f local.conf')
        task = self.begin()
        self.turn(4)
        tree = self.repo / '.trees/w3'
        self.assertIn('local.conf', self.state(task)['data']['question'])
        self.assertTrue(places.marker(self.control.runs.tree(task), tree).exists())
        self.control.act({'id': task, 'do': 'answer', 'text': 'retry'})
        self.turn(1)
        self.control.act({'id': task, 'do': 'stop'})
        self.assertTrue(self.clean(tree))
        secret = self.root / 'expected'
        secret.write_text('private\n')
        digest = self.git('hash-object', str(secret)).strip()
        self.assertNotIn(digest, self.git('cat-file', '--batch-all-objects', '--batch-check'))
        self.settle(checks='true')
        self.begin(now=True)
        self.turn(3)
        self.assertEqual(self.names()[-3:], ['setup', 'trial', 'journey'])

    def test_missing_checkouts_with_staged_or_unpushed_work_are_left_alone(self):
        for tree in self.trees:
            (tree / 'a.txt').write_text('mine')
            self.git('add', 'a.txt', at=tree)
        self.git('commit', '-qm', 'mine', at=self.trees[1])
        for tree in self.trees:
            shutil.rmtree(tree)
        self.begin()
        self.turn(1)
        wait = self.control.payload(self.project)['tasks'][0]['wait']
        self.assertEqual([row['reason'] for row in wait['blocked']], ['dirty', 'unpushed'])
        self.assertFalse(any(tree.exists() for tree in self.trees))

    def test_restart_and_addition_during_preparation(self):
        self.settle(trees=['.trees/w3'], setup='touch setup-file', checks='test ! -f setup-file && touch trial-file')
        task = self.begin()
        self.turn(1)
        self.control.add(self.state(task), 'also this')
        self.assertNotIn('fresh', self.state(task)['data'])
        for stage in ('setup', 'trial'):
            self.assertEqual(self.state(task)['stage'], stage)
            old = self.control
            self.control = Controller(self.root / 'config', self.tmux, lambda: self.usage, 'en', clock=lambda: self.now)
            self.control.runs.start = old.runs.start
            self.assertIn(str(self.repo / '.trees/w3'), self.control.held())
            self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'journey')
        self.assertTrue(self.clean(self.repo / '.trees/w3'))

    def test_missing_tree_keeps_its_abandoned_commit(self):
        tree = self.trees[0]
        self.git('commit', '--allow-empty', '-qm', 'mine', at=tree)
        self.git('reset', '--hard', 'HEAD^', at=tree)
        shutil.rmtree(tree)
        self.settle(trees=['.trees/w1'])
        self.begin()
        self.turn(1)
        wait = self.control.payload(self.project)['tasks'][0]['wait']
        self.assertEqual(wait['blocked'][0]['reason'], 'unpushed')
        self.assertFalse(tree.exists())

    def test_stale_registration_is_repaired_alone(self):
        self.git('checkout', '-qb', 'unrelated')
        self.git('commit', '--allow-empty', '-qm', 'abandoned')
        self.git('reset', '--hard', 'HEAD^')
        self.git('checkout', '-q', '-')
        for tree in self.trees:
            shutil.rmtree(tree)
        self.settle(trees=['.trees/w1'])
        task = self.begin()
        self.turn(1)
        self.assertEqual(self.state(task)['state'], 'running')
        self.assertTrue(self.trees[0].is_dir())
        self.assertIn(str(self.trees[1]), self.git('worktree', 'list', '--porcelain'))

    def test_blocked_pool_is_explained_once_then_retried(self):
        (self.trees[0] / 'mine').touch()
        self.git('worktree', 'lock', str(self.trees[1]))
        (self.repo / '.trees/w3').mkdir()
        self.settle(trees=['.trees/w1', '.trees/w2', '.trees/w3'])
        task = self.begin()
        self.turn(1)
        wait = self.control.payload(self.project)['tasks'][0]['wait']
        self.assertTrue(wait['stuck'])
        self.assertEqual([row['reason'] for row in wait['blocked']], ['dirty', 'locked', 'folder'])
        self.now += 61
        self.turn(1)
        self.assertEqual(len(self.control.store.rows("SELECT * FROM messages WHERE who='event' AND task=? AND text LIKE '%нет свободной%'", task)), 1)
        self.git('worktree', 'unlock', str(self.trees[1]))
        self.now += 61
        self.turn(1)
        self.assertEqual(self.state(task)['state'], 'running')

    def test_manual_rollout_waits_for_a_ready_tree(self):
        self.settle(ship='true')
        task = self.begin()
        self.turn()
        self.control.runs.terminals = lambda: list(map(str, self.trees))
        self.control.act({'id': task, 'do': 'ship'})
        self.assertTrue(self.control.payload(self.project)['tasks'][0]['ship_wait'])
        self.control.runs.terminals = lambda: []
        self.now += 61
        self.turn(3)
        self.assertTrue(self.state(task)['data']['shipped'])

    def waiting_rollout(self):
        self.settle(ship='true')
        task = self.begin()
        self.turn()
        self.control.runs.terminals = lambda: list(map(str, self.trees))
        self.control.act({'id': task, 'do': 'ship'})
        self.now += 61
        return task

    def test_waiting_rollout_prepares_missing_copy_without_another_task(self):
        task = self.waiting_rollout()
        self.settle(trees=['.trees/w3'], setup='touch extra', checks='test ! -f extra',
                    ship=f'test "$(git rev-parse HEAD)" = "$(git rev-parse deckaway/task-{task})"')
        self.turn()
        self.assertEqual(self.names()[-3:], ['setup', 'trial', 'ship'])
        self.assertTrue(self.state(task)['data']['shipped'])

    def test_cancel_only_the_pending_rollout(self):
        task = self.waiting_rollout()
        self.control.act({'id': task, 'do': 'cancel_ship'})
        self.control.runs.terminals = lambda: []
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertNotIn('pool_wait', self.state(task)['data'])
        self.assertNotIn('ship', self.names())
        self.control.act({'id': task, 'do': 'ship'})
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])

    def test_failed_waiting_rollout_reports_once_and_restores_button(self):
        task = self.waiting_rollout()
        with patch.object(places, 'reopen', side_effect=ValueError('git fetch failed')) as reopen:
            self.turn(1)
            self.now += 61
            self.turn(1)
            reopen.assert_called_once()
        shown = self.control.payload(self.project)['tasks'][0]
        self.assertNotIn('ship_wait', shown)
        self.assertTrue(shown['ships'])
        self.assertTrue(self.control.store.rows("SELECT * FROM messages WHERE task=? AND text LIKE '%git fetch failed%'", task))

    def test_removed_ship_command_without_remote_explains_why_wait_ends(self):
        task = self.waiting_rollout()
        self.settle(ship='')
        self.turn(1)
        self.assertTrue(self.control.store.rows("SELECT * FROM messages WHERE task=? AND text LIKE '%нет удалённого репозитория%'", task))
        self.settle(ship='true')
        self.control.runs.terminals = lambda: []
        self.now += 61
        self.turn(2)
        shown = self.control.payload(self.project)['tasks'][0]
        self.assertTrue(shown['ships'])
        self.assertNotIn('ship_wait', shown)
        self.assertNotIn('ship', self.names())

    def test_queue_and_rollout_remember_their_own_blockers(self):
        task = self.waiting_rollout()
        queued = self.begin()
        repo = self.control.store.one('repos', self.place)
        for _ in range(3):
            self.control.wait_tree(self.state(queued), repo, dict(stuck=True, blocked=[dict(name='w1', reason='dirty')]))
            self.turn(1)
            self.now += 61
        self.assertEqual(len(self.control.store.rows("SELECT * FROM messages WHERE task=? AND text LIKE '%нет свободной%'", task)), 1)

    def test_release_missing_private_tree_under_symlink(self):
        link = self.root / 'linked'
        link.symlink_to(self.repo.parent, target_is_directory=True)
        own = link / 'private'
        self.git('worktree', 'add', '-b', 'private', str(own))
        shutil.rmtree(own)
        places.release({'path': self.repo}, own, 'main', own, 'private', 7)
        self.assertNotIn('private', self.git('branch', '--list'))

    def test_temporary_setup_is_opt_in_and_skips_trial(self):
        self.settle(trees=[], setup='touch untracked', each='yes')
        task = self.begin()
        self.turn(2)
        self.assertEqual(self.names(), ['setup', 'journey'])
        self.assertFalse((self.control.runs.tree(task) / 'untracked').exists())

    def test_a_fixed_tree_is_brought_up_to_date_used_and_given_back(self):
        self.settle(show=self.SHOW, card="echo \"#77 $DECKAWAY_TITLE\"; echo 'the card says'", note='echo "$DECKAWAY_CARD $DECKAWAY_BRANCH" > noted')
        task = self.begin()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(self.names(), ['card', 'journey', 'architecture', 'arch_review', 'samples', 'before', 'mockup', 'build', 'code_review', 'show', 'design_review', 'journey_review', 'commit'])
        self.assertEqual(self.state(task)['data']['tree'], str(self.trees[0]))
        self.assertTrue(self.clean(self.trees[0]))
        self.assertEqual(self.git('log', '--format=%s', '-2', f'deckaway/task-{task}').split('\n')[1], 'newer')
        self.assertFalse(self.control.runs.tree(task).exists())
        self.assertIn(b'/list?tab=1 one', self.control.shot(task, 0))
        self.assertIn(b'/list?tab=1 round 1', self.control.shot(task, 2))
        design = self.control.store.rows("SELECT id FROM runs WHERE stage='design_review'")[0]['id']
        for word in ('the card says', 'sample data for the pictures', 'the screen before: ', 'the mockup, picture: ', 'the result: '):
            self.assertIn(word, self.control.log(design)['brief'])
        time.sleep(0.2)
        self.assertEqual((self.repo / 'noted').read_text(), f'77 deckaway/task-{task}\n')

    def test_busy_pool_does_not_block_urgent_work_in_another_repo(self):
        other = self.root / 'other'
        self.git('clone', str(self.repo), str(other))
        repo = self.control.add_repo({'project': self.project, 'path': str(other)})['id']
        self.control.runs.terminals = lambda: list(map(str, self.trees))
        first = self.control.add_task(self.project, self.place, 'one', now=True)
        second = self.control.add_task(self.project, repo, 'two', now=True)
        self.turn(1)
        self.assertEqual(self.state(first)['state'], 'queued')
        self.assertEqual(self.state(second)['state'], 'running')
        self.control.runs.terminals = lambda: []
        self.now += 15
        self.control.tick()
        self.assertEqual(self.state(first)['state'], 'running')

    def test_a_tree_someone_uses_is_not_taken_and_the_task_waits(self):
        (self.trees[0] / 'mine.txt').write_text('unsaved')
        self.control.runs.terminals = lambda: [str(self.trees[1] / 'deep')]
        task = self.begin()
        self.turn(3)
        self.assertEqual((self.state(task)['state'], self.control.payload(self.project)['tasks'][0]['wait']['reason']), ('queued', 'trees'))
        self.control.runs.terminals = lambda: []
        self.now += 15
        self.turn(1)
        self.assertEqual(self.state(task)['data']['tree'], str(self.trees[1]))
        self.assertEqual((self.trees[0] / 'mine.txt').read_text(), 'unsaved')

    def test_a_cancelled_task_leaves_the_tree_clean_and_its_work_reachable(self):
        task = self.begin()
        while 'code_review' not in self.names():
            self.control.tick()
        self.control.act({'id': task, 'do': 'stop'})
        self.assertTrue(self.clean(self.trees[0]))
        self.assertEqual(self.git('show', f'refs/deckaway/parked/{task}:a.txt'), 'round 1\n')

    def test_a_result_without_pictures_does_not_pass_silently(self):
        self.settle(show='echo no stand; exit 1')
        task = self.begin()
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names().count('show')), ('asks', 3))
        self.assertIn('no pictures', self.state(task)['data']['question'].replace('ни одного снимка', 'no pictures'))

    def test_a_refused_commit_message_goes_back_without_the_reviews_again(self):
        self.settle(commit="git add -A; read line; case \"$line\" in ok*) git commit -q -m \"$line\";; *) echo 'no QA block'; exit 1;; esac")
        same = {'summary': 'done', 'commit': 'wrong'}
        self.answers['build'] = [same, {**same, 'commit': 'ok now'}]
        with patch.object(places, 'change', side_effect=lambda tree, base: ('diff', '1 file', 'same')):
            task = self.begin()
            self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        builds = self.control.store.rows("SELECT outcome FROM runs WHERE stage='build' ORDER BY id")
        self.assertEqual([r['outcome']['grade'] for r in builds], ['accepted', 'void'])
        self.assertEqual(builds[0]['outcome']['events'][-1]['by'], 'commit')
        self.assertEqual((self.names().count('build'), self.names().count('code_review'), self.names().count('commit')), (2, 1, 2))

    def test_a_command_that_blames_the_computer_asks_the_owner_and_goes_on_from_there(self):
        self.settle(commit='test -e ../ready || { echo "no database here"; exit 78; }; git add -A && git commit -q -F -')
        task = self.begin()
        self.turn()
        self.assertTrue(self.state(task)['data']['question'].endswith(':\nno database here'))
        self.assertEqual(self.names().count('build'), 1)
        (self.trees[0].parent / 'ready').write_text('')
        self.control.act({'id': task, 'do': 'answer', 'text': 'ready'})
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('done', 1))

    def test_a_question_holds_its_tree_even_for_manual_rollout(self):
        self.settle(ship='true')
        done = self.begin()
        self.turn()
        self.control.save_project({'id': self.project, 'settings': {'together': 1}})
        active = self.control.add_task(self.project, self.place, 'waiting', now=True)
        self.control.tick()
        before = self.state(active)['data']['tree']
        self.control.ask(self.state(active), 'Continue?')
        other = self.control.add_task(self.project, self.place, 'next', now=True)
        self.control.tick()
        self.assertEqual(self.state(other)['state'], 'queued')
        self.assertEqual(self.state(active)['data']['tree'], before)
        with self.assertRaisesRegex(ValueError, 'Все места заняты'):
            self.control.act({'id': done, 'do': 'ship'})
        self.control.act({'id': active, 'do': 'stop'})
        self.control.act({'id': done, 'do': 'ship'})
        self.assertEqual(self.state(done)['state'], 'running')

    def test_a_rollout_happens_only_on_the_owner_s_word_and_from_the_task_s_branch(self):
        self.settle(ship='git log -1 --format=%s > ../shipped; test -e ../open')
        self.answers['build'] = [{'summary': 'done', 'commit': 'The work'}]
        task = self.begin()
        self.turn()
        self.assertEqual((self.state(task)['state'], 'ship' in self.names()), ('done', False))
        self.control.act({'id': task, 'do': 'ship'})
        self.turn(3)
        self.assertEqual(self.state(task)['state'], 'asks')
        self.assertEqual((self.trees[0].parent / 'shipped').read_text(), 'The work\n')
        (self.trees[0].parent / 'open').write_text('')
        self.control.act({'id': task, 'do': 'answer', 'text': 'again'})
        self.turn(3)
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['shipped'], self.clean(self.trees[0])), ('done', True, True))
        with self.assertRaises(ValueError):
            self.control.act({'id': task, 'do': 'ship'})

    def test_a_rollout_by_itself_follows_the_commit(self):
        self.settle(ship='git log -1 --format=%s > ../shipped', auto='yes')
        self.answers['build'] = [{'summary': 'done', 'commit': 'The work'}]
        task = self.begin()
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['shipped'], self.names()[-2:]), ('done', True, ['commit', 'ship']))
        self.assertEqual((self.trees[0].parent / 'shipped').read_text(), 'The work\n')
        self.assertTrue(self.clean(self.trees[0]))

    def test_work_that_no_longer_fits_the_branch_is_fitted_and_checked_again_before_the_rollout(self):
        self.settle(ship='git merge-base --is-ancestor main HEAD || exit 75; git show HEAD:a.txt > ../shipped', auto='yes', checks='! grep "<<<<" a.txt')
        self.answers['build'] = [{'summary': 'done', 'commit': 'The work'}]
        task = self.begin()
        for _ in range(40):
            self.control.tick()
            if self.names()[-1:] == ['commit'] and 'main two' not in (self.repo / 'a.txt').read_text():
                (self.repo / 'a.txt').write_text('main two\n')
                self.git('commit', '-q', '-am', 'Meanwhile')
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['refits']), ('done', 1))
        again = self.names()[self.names().index('ship') + 1:]
        self.assertEqual((again[:3], again[-2:]), (['build', 'checks', 'code_review'], ['commit', 'ship']))
        builds = [row['id'] for row in self.control.store.rows("SELECT id FROM runs WHERE stage='build' ORDER BY id")]
        self.assertIn('a.txt', self.control.runs.text(builds[-1], 'in').split('conflict marks')[-1])
        self.assertEqual((self.trees[0].parent / 'shipped').read_text(), 'round 1\n')
        self.assertTrue(self.git('rev-parse', f'refs/deckaway/parked/{task}').strip())

    def test_the_owner_s_wish_starts_beside_a_running_task_and_a_queued_one_waits(self):
        first = self.begin()
        self.control.tick()
        queued = self.control.add_task(self.project, self.place, 'later')
        wish = self.control.add_task(self.project, self.place, 'at once', now=True)
        self.control.tick()
        self.assertEqual([self.state(task)['state'] for task in (first, queued, wish)], ['running', 'queued', 'running'])
        self.assertNotEqual(self.state(first)['data']['tree'], self.state(wish)['data']['tree'])

    def test_the_number_the_owner_named_reaches_the_tracker_command(self):
        self.settle(card='echo "card $DECKAWAY_CARD"')
        task = self.begin(card='17')
        self.turn(2)
        self.assertEqual(self.state(task)['data']['card'], 'card 17')

    def interrupted_pictures(self, stage, author):
        self.settle(show=self.SHOW)
        task = self.begin()
        for _ in range(40):
            self.turn(1)
            if self.names()[-1:] == [stage]:
                break
        self.assertEqual(self.names()[-1], stage)
        run = self.state(task)['data']['run']
        (self.control.runs.folder(run) / 'exit').unlink()  # A picture exists, but the command never finished.
        self.turn(1)
        self.assertEqual(self.names()[-2:], [stage, stage])
        self.assertEqual(self.control.store.one('runs', run)['outcome']['reason'], 'failure')
        attempt, = self.control.store.rows('SELECT outcome FROM runs WHERE stage=?', author)
        self.assertEqual(attempt['outcome']['events'], [])
        self.assertFalse(attempt['outcome'].get('grade'))

    def test_interrupted_before_does_not_grade_samples(self):
        self.interrupted_pictures('before', 'samples')

    def test_interrupted_show_with_partial_pictures_does_not_grade_build(self):
        self.interrupted_pictures('show', 'build')

    def test_data_that_breaks_the_page_is_made_again_once_with_what_went_wrong(self):
        self.settle(show=self.SHOW + '; echo "price is undefined"; exit 1')
        self.begin()
        self.turn(14)
        self.assertEqual((self.names().count('samples'), self.names().count('before'), self.names().count('mockup')), (2, 2, 1))
        grades = self.control.store.rows("SELECT outcome FROM runs WHERE stage='samples' ORDER BY id")
        self.assertEqual([r['outcome']['grade'] for r in grades], ['returned', 'notes'])
        again = self.control.store.rows("SELECT id FROM runs WHERE stage='samples' ORDER BY id DESC")[0]['id']
        self.assertIn('price is undefined', self.control.log(again)['brief'])

    def test_sample_data_that_is_no_json_is_asked_from_another_agent(self):
        self.settle(show=self.SHOW)
        self.samples = '{"api": '
        self.begin()
        self.turn(12)
        tried = [agent for stage, agent in self.stages if stage == 'samples']
        self.assertEqual(tried, ['claude', 'codex', 'claude'])
        self.assertEqual(self.control.store.one('tasks', 1)['state'], 'asks')

    def test_an_agent_that_only_reads_is_never_given_a_writing_stage(self):
        for stage in agents.WRITES:
            self.assertIsNone(agents.pick(stage, {}, ('antigravity',)))

    def test_repository_settings_are_checked(self):
        for wrong in ({'trees': 'w1'}, {'trees': ['']}, {'base': '--upload-pack=x'}, {'show': 1}):
            with self.assertRaises(ValueError):
                places.checked(wrong)


class QueueTest(ControllerCase):
    def wait_for(self, identity):
        return next(t['wait'] for t in self.control.payload(self.project)['tasks'] if t['id'] == identity)

    def test_only_the_named_dependency_can_be_skipped(self):
        first = self.control.add_task(self.project, self.place, 'one', now=True)
        self.control.tick()
        second = self.control.add_task(self.project, self.place, 'two', now=True, more={'after': first})
        go = {'do': 'go', 'id': second}
        self.control.act(go)
        self.control.tick()
        wait = self.wait_for(second)
        self.assertEqual((wait['reason'], wait['urgent'], wait['accepted']), ('after', True, False))
        for bad in (True, '1', None, -1):
            with self.assertRaises(ValueError):
                self.control.act(dict(go, without=bad))
        for stale in (0, second):
            self.assertEqual(self.control.act(dict(go, without=stale)), {'ok': False, 'task': {'id': first, 'title': 'one'}})
        self.assertEqual(self.state(second)['data']['after'], first)
        self.control.act(dict(go, without=first))
        self.control.tick()
        self.assertEqual([self.state(i)['state'] for i in (first, second)], ['running', 'running'])

    def test_finished_dependency_and_busy_slots(self):
        first = self.task()
        second = self.control.add_task(self.project, self.place, 'two', more={'after': first})
        self.control.act({'do': 'stop', 'id': first})
        self.assertTrue(self.control.act({'do': 'go', 'id': second, 'without': first})['ok'])
        third, fourth = [self.control.add_task(self.project, self.place, title, now=True) for title in ('three', 'four')]
        self.turn(2)
        self.assertEqual(self.wait_for(fourth)['reason'], 'places')
        self.assertFalse(self.wait_for(fourth)['accepted'])
        self.control.act({'do': 'go', 'id': fourth, 'without': 0})
        self.assertTrue(self.wait_for(fourth)['accepted'])
        self.control.act({'do': 'stop', 'id': third})
        self.control.tick()
        self.assertEqual(self.state(fourth)['state'], 'running')

    def test_project_capacity_can_shrink_without_stopping_trees(self):
        other = self.control.save_project({'name': 'Other'})['id']
        self.control.save_project({'id': self.project, 'settings': {'together': 3}})
        tasks = [self.task(str(i)) for i in range(4)]
        self.now += 121
        self.turn(3)
        self.assertEqual(self.control.payload(other)['settings']['together'], 2)
        self.assertEqual(self.control.payload(self.project)['occupied'], 3)
        self.control.save_project({'id': self.project, 'settings': {'together': 1}})
        self.assertEqual(len(self.wait_for(tasks[-1])['holders']), 3)
        self.control.tick()
        self.assertEqual([self.state(i)['state'] for i in tasks], ['running'] * 3 + ['queued'])

    def test_retry_delay_and_busy_tree(self):
        task = self.task()
        go = {'do': 'go', 'id': task, 'without': 0}
        self.control.act(go)
        with patch.object(self.control, 'preparing', return_value={self.place}):
            self.control.tick()
            self.assertEqual(self.wait_for(task)['reason'], 'repo')
        with patch.object(places, 'take', return_value=None):
            self.control.tick()
            self.assertEqual(self.wait_for(task)['reason'], 'trees')
        self.now += 15
        with patch.object(places, 'take', side_effect=OSError):
            self.control.tick()
            wait = self.wait_for(task)
            self.assertEqual((wait['reason'], wait['at']), ('pause', self.state(task)['data']['until']))
            self.control.act(go)
            self.assertNotIn('until', self.state(task)['data'])
            self.assertEqual(self.state(task)['data']['stumbles'], 1)
            self.control.tick()
            self.assertGreater(self.wait_for(task)['at'], wait['at'])
        self.now = self.wait_for(task)['at']
        self.control.tick()
        self.assertEqual(self.state(task)['state'], 'running')


class StartTest(ControllerCase):
    def test_the_owner_hears_first_and_can_refuse_before_the_start(self):
        task = self.task()
        self.turn(2)
        self.assertEqual(self.state(task)['state'], 'queued')
        time.sleep(0.05)
        self.assertEqual(self.notices[0][1:], (task,))
        news = self.control.waiting()['news']
        self.assertEqual([(item['task_id'], item['can_stop'], item['text']) for item in news], [(task, True, self.notices[0][0])])
        self.control.act({'id': task, 'do': 'stop'})
        self.now += 500
        self.turn(2)
        self.assertEqual(self.stages, [])

    def test_parallel_in_working_hours_unless_the_owner_says_now(self):
        first, second = self.task('one'), self.task('two')
        self.now += 121
        self.turn(2)
        self.assertEqual([self.state(i)['state'] for i in (first, second)], ['running'] * 2)
        self.turn()
        second = self.task('later')
        self.now += 11.5 * 3600
        self.turn()
        self.assertEqual((self.control.payload(self.project)['waits'], self.state(second)['state']), ('hours', 'queued'))
        self.control.act({'id': second, 'do': 'go'})
        self.turn()
        self.assertEqual(self.state(second)['state'], 'done')

    def test_a_stop_in_the_middle_ends_the_run_and_nothing_follows(self):
        task = self.task()
        self.now += 121
        self.control.tick()
        run = self.state(task)['data']['run']
        self.control.act({'id': task, 'do': 'stop'})
        self.turn(3)
        self.assertIn(f'=ctl-{run}', self.killed)
        self.assertEqual((self.state(task)['state'], self.control.store.one('runs', run)['state']), ('cancelled', 'stopped'))
        self.assertEqual(self.names(), ['journey'])

    def test_a_telegram_button_counts_only_under_its_own_message(self):
        task = self.task()
        self.control.store.update('tasks', task, notices=[77, 79])
        with self.assertRaises(ValueError):
            self.control.refuse(task, 78)
        self.control.refuse(task, 77)
        self.assertEqual(self.state(task)['state'], 'cancelled')

    def test_settings_are_checked(self):
        for wrong in ({'together': 0}, {'together': 11}, {'together': True}, {'together': 1.5}, {'hours': [23, 10]}, {'per_hour': 0}, {'hold': True}, {'checks': "npm test 'x"}):
            with self.assertRaises(ValueError):
                checked(wrong)

    def test_the_conversation_makes_tasks_and_survives_an_unknown_repository(self):
        self.control.quick = lambda *asked: ({'reply': 'On it', 'tasks': [{'title': 'Fix it', 'body': 'b', 'repo': 'nowhere'}]}, {'agent': 'claude', 'model': 'haiku'})
        project = self.control.store.one('projects', self.project)
        self.control.store.say(self.project, 'owner', 'fix it')
        self.control.think(project)
        page = self.control.payload(self.project)
        self.assertEqual([task['title'] for task in page['tasks']], ['Fix it'])
        self.assertEqual([m['who'] for m in page['messages']][:2], ['owner', 'controller'])


class ThinkerTest(ControllerCase):
    """Which model the controller asks right now, and which one gave an answer."""

    def talk(self, **outputs):
        """The owner's message with `subprocess.run` scripted per agent; -> what the page showed at every attempt."""
        shown, chosen = [], []

        def run(argv, **options):
            thinker = self.control.payload(self.project)['thinker']
            shown.append((thinker['agent'], thinker['model']))
            chosen.append(argv[argv.index('--model' if '--model' in argv else '-m') + 1])
            output = outputs[thinker['agent']]
            if isinstance(output, Exception):
                raise output
            return subprocess.CompletedProcess(argv, 0, *output)
        with patch.object(threading.Thread, 'start'):
            self.control.say({'project': self.project, 'text': 'What is next?'})
        page = self.control.payload(self.project)
        self.assertEqual((page['thinking'], page['thinker']), (True, None))
        with patch('integrations.controller.subprocess.run', run), patch.object(agents, 'codex_model', return_value='gpt-6-luna'):
            self.control.think(self.control.store.one('projects', self.project))
        self.assertEqual([model for _, model in shown], chosen)  # The page names exactly what the command was given.
        page = self.control.payload(self.project)
        self.assertEqual((page['thinking'], page['thinker']), (False, None))
        return shown

    def signed(self, control=None):
        return [(m['who'], m['agent'], m['model']) for m in (control or self.control).payload(self.project)['messages']]

    def test_the_next_model_is_named_when_the_first_does_not_answer_and_signs_its_answer_for_good(self):
        shown = self.talk(claude=subprocess.TimeoutExpired('claude', 120), codex=(said('codex', {'reply': 'Two tasks', 'tasks': []}), ''))
        self.assertEqual(shown, [('claude', 'haiku'), ('codex', 'gpt-6-luna')])
        self.assertEqual(self.signed(), [('owner', '', ''), ('controller', 'codex', 'gpt-6-luna')])
        again = Controller(self.root / 'config', self.tmux, lambda: self.usage, 'en', clock=lambda: self.now)
        self.assertEqual(self.signed(again), self.signed())

    def test_notices_are_not_signed(self):
        self.talk(claude=(said('claude', {'reply': 'On it', 'tasks': [{'title': 'Fix', 'kind': 'code'}]}), ''))
        self.assertEqual(self.signed(), [('owner', '', ''), ('controller', 'claude', 'haiku'), ('event', '', '')])

    def refusal(self, **outputs):
        self.talk(**outputs)
        self.assertEqual(self.signed()[-1], ('controller', '', ''))
        return self.control.payload(self.project)['messages'][-1]['text']

    def test_used_up_limits_are_told_from_any_other_trouble(self):
        spent, other = 'Лимиты исчерпаны, ответить сейчас некому. Напишите, когда они обновятся.', 'Не получилось ответить. Напишите ещё раз.'
        limit = {'claude': (json.dumps({'type': 'result', 'is_error': True, 'result': "You've hit your limit"}), ''),
                 'codex': (json.dumps({'type': 'error', 'message': "You've hit your usage limit."}), ''), 'antigravity': ('', 'Quota exceeded')}
        self.assertEqual(self.refusal(**limit), spent)
        self.assertEqual(self.refusal(**{**limit, 'codex': ('', 'no network')}), other)
        self.assertEqual(self.refusal(**{**limit, 'codex': OSError()}), other)
        self.usage = {'claude': {'windows': [{'label': 'week', 'percent': 100, 'secs': WEEK, 'resets_at': NOON + WEEK / 2}]}}
        self.assertEqual(self.refusal(codex=limit['codex'], antigravity=limit['antigravity']), spent)
        with patch.object(agents, 'program', return_value=None):
            self.assertEqual(self.refusal(), other)

    def test_a_limit_claude_only_reports_on_is_not_a_used_up_one(self):
        event = {'type': 'rate_limit_event', 'rate_limit_info': {'status': 'allowed'}}
        started = {'type': 'system', 'subtype': 'init', 'slash_commands': ['rate-limit-options']}
        self.assertFalse(agents.spent('\n'.join((json.dumps(started), json.dumps(event), 'not json')), ''))
        event['rate_limit_info']['status'] = 'rejected'
        self.assertTrue(agents.spent(json.dumps(event), ''))


class FilesTest(ControllerCase):
    """What the owner attaches reaches the agents of the task, whenever it was attached."""

    def attach(self, title='Снимок экрана.png', project=None, content=b'picture'):
        folder = self.control.drafts(project or self.project)
        folder.mkdir(parents=True, exist_ok=True)
        stored = f'{len(list(folder.iterdir())):032x}--shot.png'
        (folder / stored).write_bytes(content)
        return {'attachment': stored, 'name': title}

    def talk(self, text, attachments, *reports):
        """One message of the owner and what the model of the conversation answers; -> its brief."""
        briefs, answers = [], list(reports)
        self.control.quick = lambda project, ask, states, readers: briefs.append(self.asked(ask)) or (answers.pop(0), {'agent': 'claude', 'model': 'haiku'})
        with patch.object(threading.Thread, 'start'):
            self.control.say({'project': self.project, 'text': text, 'attachments': attachments})
        self.control.think(self.control.store.one('projects', self.project))
        return briefs[0]

    def tasks(self):
        return self.control.store.rows('SELECT * FROM tasks ORDER BY id')

    def names_of(self, task):
        return [file['name'] for file in task['data'].get('files', [])]

    def test_a_file_without_words_waits_for_the_task_that_follows_a_question(self):
        brief = self.talk('', [self.attach('Список.xlsx')], {'reply': 'What is it for?', 'waits': True, 'tasks': []})
        self.assertIn('[new] owner: [file 1: Список.xlsx]', brief)
        self.assertIn('- [new] file 1: Список.xlsx = its text is below', brief)
        self.assertEqual(self.tasks(), [])
        self.talk('Show who has not paid', [], {'reply': 'On it', 'tasks': [{'title': 'Unpaid', 'repo': 'repo'}]})
        self.assertEqual(self.names_of(self.tasks()[0]), ['Список.xlsx'])
        self.talk('And a filter', [], {'reply': 'On it', 'tasks': [{'title': 'Filter', 'repo': 'repo'}]})
        self.assertEqual(self.names_of(self.tasks()[1]), [])  # It already has its task.

    def test_unrelated_request_does_not_inherit_an_earlier_attachment(self):
        self.talk('Look at this', [self.attach('private.png')], {'reply': 'Seen'})
        self.talk('Change the invoice footer', [], {'tasks': [{'title': 'Invoice'}]})
        self.assertEqual(self.names_of(self.tasks()[0]), [])

    def test_invalid_stored_name_and_linked_root_are_missing(self):
        self.talk('Look', [self.attach()], {'reply': 'Seen'})
        message = self.control.store.rows("SELECT * FROM messages WHERE who='owner'")[0]
        root = self.control.runs.directory / 'files'
        root.rename(root.with_name('saved'))
        root.symlink_to(root.with_name('saved'), target_is_directory=True)
        for stored in (message['files'][0]['file'], '../bad'):
            message['files'][0]['file'] = stored
            self.control.store.update('messages', message['id'], files=message['files'])
            self.assertFalse(self.control.payload(self.project)['messages'][0]['kept'][0]['there'])
            with self.assertRaises(ValueError):
                self.control.attachment(message, 0, True)
            if root.is_symlink():
                root.unlink()

    def test_message_files_are_indexed_and_links_are_not_served(self):
        self.talk('Look', [self.attach('fake.png', content=b'<html>')], {'reply': 'Seen'})
        message = self.control.store.rows("SELECT * FROM messages WHERE who='owner'")[0]
        self.assertEqual(self.control.attachment(message, 0, True), ('fake.png', b'<html>', None))
        for index in (-1, 1):
            with self.assertRaises(ValueError):
                self.control.attachment(message, index, True)
        path = self.control.runs.directory / 'files' / str(message['id']) / message['files'][0]['file']
        path.unlink()
        path.symlink_to(Path(__file__).resolve())
        self.assertFalse(self.control.payload(self.project)['messages'][0]['kept'][0]['there'])
        with self.assertRaises(ValueError):
            self.control.attachment(message, 0, True)

    def test_two_tasks_get_the_files_named_for_them_and_nothing_is_lost(self):
        self.talk('Two things', [self.attach('a.png'), self.attach('b.pdf'), self.attach('c.mov')],
                  {'reply': 'On it', 'tasks': [{'title': 'One', 'repo': 'repo', 'files': [1, 1, 9]}, {'title': 'Two', 'repo': 'repo', 'files': ['2']}]})
        self.assertEqual([self.names_of(task) for task in self.tasks()], [['a.png', 'c.mov'], ['b.pdf', 'c.mov']])

    def test_every_stage_with_an_agent_is_told_where_the_files_are_and_may_read_only_those(self):
        self.talk('Fix it', [self.attach('a.png')], {'reply': 'On it', 'tasks': [{'title': 'Fix', 'kind': 'code', 'repo': 'repo'}]})
        self.attach('not sent.png')
        self.answers['architecture'] = [PLAN]
        commands = []
        start = self.control.runs.start
        self.control.runs.start = lambda run, argv, *rest: commands.append((argv, rest[1])) or start(run, argv, *rest)
        self.turn()
        self.assertEqual(self.state(1)['state'], 'done')
        name, path = self.control.paths(self.state(1)['data'])[0]
        self.assertEqual((name, path.read_bytes()), ('a.png', b'picture'))
        briefs = [(argv, text) for argv, text in commands if argv[0] != 'sh']
        self.assertEqual(len(briefs), 8)
        for argv, text in briefs:
            self.assertIn(f'- a.png: {path}', text)
            self.assertEqual(str(path.parent) in argv, 'codex' not in argv[0])
        self.assertNotIn('not sent', ''.join(text for _, text in briefs))

    def test_a_sent_file_outlives_the_cleaning_of_uploads_and_a_repeated_send(self):
        item = self.attach()
        self.talk('One', [item], {'reply': 'On it', 'tasks': [{'title': 'One', 'repo': 'repo', 'queue': True}]})
        self.talk('One', [item], {'reply': 'Already', 'tasks': []})  # The answer to the first send was lost on the way.
        self.control.discard({'project': self.project, 'attachments': [item]})
        self.assertFalse((self.control.drafts(self.project) / item['attachment']).exists())
        self.assertEqual(self.control.paths(self.tasks()[0]['data'])[0][1].read_bytes(), b'picture')
        with self.assertRaisesRegex(ValueError, 'файл не найден'):
            self.control.say({'project': self.project, 'text': 'One', 'attachments': [item]})

    def test_an_answer_may_be_a_file_and_it_joins_that_very_task(self):
        self.answers['architecture'] = [{**PLAN, 'question': 'Which colour?'}, PLAN]
        task = self.task()
        self.now += 121
        self.turn(4)
        self.assertEqual(self.state(task)['state'], 'asks')
        self.control.act({'id': task, 'do': 'answer', 'text': ' ', 'attachments': [self.attach('sample.png')]})
        self.assertEqual(self.names_of(self.state(task)), ['sample.png'])
        self.turn()
        run = self.control.store.rows("SELECT id FROM runs WHERE stage='build'")[0]['id']
        self.assertIn('(attached: sample.png)', self.control.runs.text(run, 'in'))
        message = [m for m in self.control.payload(self.project)['messages'] if m['who'] == 'owner'][-1]
        self.assertEqual((message['text'], message['files'], message['task']), ('', ['sample.png'], task))

    def test_wrong_attachments_are_refused_before_anything_is_written(self):
        good, other = self.attach(), self.control.save_project({'name': 'Other'})['id']
        foreign = {'attachment': 'f' * 32 + '.png', 'name': 'x.png'}
        self.control.drafts(other).mkdir(parents=True)
        (self.control.drafts(other) / foreign['attachment']).write_bytes(b'x')
        link = {'attachment': 'e' * 32 + '.png', 'name': 'x.png'}
        (self.control.drafts(self.project) / link['attachment']).symlink_to(self.repo / 'a.txt')
        for wrong in ([foreign], [link], [good, good], [{**good, 'attachment': '../../secret'}], [{**good, 'name': '../a'}], [{**good, 'name': ''}], [good['attachment']], [good] * 11, 'x'):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.control.say({'project': self.project, 'text': 'x', 'attachments': wrong})
        with self.assertRaises(ValueError):
            self.control.say({'project': self.project, 'text': ''})
        for unknown in (99, 'x', '../1', None):
            with self.assertRaises(ValueError):
                self.control.drafts(unknown)
        self.assertEqual(self.control.payload(self.project)['messages'], [])
        self.assertFalse((self.root / 'config/controller/files').exists())

    def test_a_disk_without_links_gets_a_copy_and_a_full_one_says_so(self):
        item = self.attach('two\nlines.png')
        with patch('integrations.controller_files.os.link', side_effect=OSError):
            self.talk('One', [item], {'reply': 'On it', 'tasks': [{'title': 'One', 'repo': 'repo'}]})
            name, path = self.control.paths(self.tasks()[0]['data'])[0]
            self.assertEqual((name, path.read_bytes(), path.stat().st_mode & 0o777), ('two lines.png', b'picture', 0o600))
            said = len(self.control.payload(self.project)['messages'])
            with patch('integrations.controller_files.shutil.copyfile', side_effect=OSError), self.assertRaisesRegex(ValueError, 'Не удалось сохранить файлы'):
                self.control.say({'project': self.project, 'text': 'Two', 'attachments': [item]})
        self.assertEqual(len(self.control.payload(self.project)['messages']), said)
        self.assertEqual([p.name for p in (self.root / 'config/controller/files').iterdir()], [path.parent.name])

    def test_a_database_from_before_attachments_keeps_its_messages(self):
        path = self.root / 'old.sqlite3'
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.executescript('CREATE TABLE messages (id INTEGER PRIMARY KEY, project INTEGER NOT NULL, who TEXT NOT NULL, text TEXT NOT NULL, task INTEGER, at REAL NOT NULL);'
                             "INSERT INTO messages (project, who, text, at) VALUES (1, 'owner', 'before', 1);")
        for _ in range(2):  # Also when it is opened again.
            Store(path)
        with contextlib.closing(sqlite3.connect(path)) as db, db:  # An earlier panel, put back, writes as it did.
            db.execute("INSERT INTO messages (project, who, text, at) VALUES (1, 'owner', 'after', 2)")
        self.assertEqual([(row['text'], row['files'], row['agent'], row['model']) for row in Store(path).rows('SELECT * FROM messages ORDER BY id')],
                         [('before', [], '', ''), ('after', [], '', '')])

    def test_a_database_from_before_signed_answers_keeps_its_messages_and_files(self):
        path, files = self.root / 'signed.sqlite3', [{'name': 'a.png', 'file': '1.png'}]
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.executescript("CREATE TABLE messages (id INTEGER PRIMARY KEY, project INTEGER NOT NULL, who TEXT NOT NULL, text TEXT NOT NULL, task INTEGER, at REAL NOT NULL, files TEXT NOT NULL DEFAULT '[]');")
            db.execute("INSERT INTO messages (project, who, text, at, files) VALUES (1, 'controller', 'before', 1, ?)", (json.dumps(files),))
        row = Store(path).rows('SELECT * FROM messages')[0]
        self.assertEqual((row['text'], row['files'], row['agent'], row['model']), ('before', files, '', ''))


class ChoiceTest(unittest.TestCase):
    def window(self, label, percent, secs=WEEK, left=WEEK / 2):
        return {'label': label, 'percent': percent, 'secs': secs, 'resets_at': NOON + left}

    def test_a_spent_agent_is_not_chosen_and_five_hours_count(self):
        usage = {'claude': {'windows': [self.window('week', 10)], 'short': [self.window('5 ч', 99, 5 * 3600, 3600)]},
                 'codex': {'windows': [self.window('week', 95)]}}
        states = agents.standing(usage, NOON)
        self.assertEqual((states['claude'], states['codex']), ('blocked', 'over_pace'))
        self.assertEqual(agents.pick('code_review', states, ('claude', 'codex')), 'codex')
        self.assertIsNone(agents.pick('build', {'claude': 'blocked'}, ('claude',)))

    def test_antigravity_s_other_models_do_not_block_gemini(self):
        usage = {'antigravity': {'windows': [self.window('Gemini · неделя', 10), self.window('Claude и GPT · неделя', 100)]}}
        self.assertEqual(agents.standing(usage, NOON)['antigravity'], 'plenty')

    def test_only_the_builder_may_write(self):
        with patch.object(agents, 'program', return_value='/bin/x'):
            for agent, sign in (('claude', 'acceptEdits'), ('codex', 'workspace-write'), ('antigravity', 'accept-edits')):
                self.assertIn(sign, agents.command(agent, 'build', 'm', '/t'))
                self.assertNotIn(sign, agents.command(agent, 'code_review', 'm', '/t'))

    def test_the_report_is_the_last_object_of_an_answer(self):
        self.assertEqual(agents.report('see {x} {"a": 1} and\n```json\n{"b": {"c": 2}}\n```'), {'b': {'c': 2}})
        self.assertIsNone(agents.report('nothing'))


class FindTest(ControllerCase):
    def setUp(self):
        super().setUp()
        self.find = self.control.finds
        self.find.root = lambda: self.root
        self.git('remote', 'add', 'origin', 'git@github.com:Club/App.git')
        self.items = [dict(id=i, full_name='club/' + ('app' if i == 1 else 'bot' + str(i)), owner={'type': 'Organization'},
                           private=i == 2, description='secret' if i == 2 else 'tennis') for i in range(1, 103)]
        self.fail_page = False
        self.find.gh = self.gh

    def gh(self, api, route, *args):
        if route.startswith('user/orgs'):
            data = [{'login': 'club'}]
        elif route.startswith('user/repos'):
            data = self.items[:1]
        elif route.startswith('orgs/club/repos'):
            if self.fail_page and route.endswith('=2'):
                raise OSError()
            data = self.items[:100] if route.endswith('=1') else self.items[100:]
        elif route.startswith('repos/club/'):
            data = next(r for r in self.items if r['full_name'] == route[6:])
        else:
            raise AssertionError(route)
        return subprocess.CompletedProcess([], 0, json.dumps(data), '')

    def test_inventory_retry_and_one_notice(self):
        self.fail_page = True
        self.find.scan(self.project)
        self.assertEqual(len(self.find.view(self.project)['finds']), 99)
        self.fail_page = False
        self.find.scan(self.project)
        found = self.find.view(self.project)['finds']
        self.assertEqual(len(found), 101)
        self.find.act(dict(project=self.project, do='reject', id=found[0]['id']))
        self.items[1]['full_name'] = 'club/renamed'
        self.find.scan(self.project)
        self.assertEqual(len(self.find.view(self.project)['finds']), 100)
        self.assertEqual(len(self.control.store.rows('SELECT * FROM news')), 1)
        self.assertEqual(self.control.waiting(self.control.store.mark())['news'][0]['task_id'], 0)
        self.assertFalse(self.control.store.rows('SELECT * FROM tasks'))
        self.assertNotIn('secret', self.control.store.rows('SELECT model_text FROM messages')[0]['model_text'])

    def test_consent_and_batch_retry(self):
        self.find.act(dict(project=self.project, do='settings', judge='codex', private=False, daily=True))
        calls = []

        def answer(engine, project, judge, prompt):
            calls.append(prompt)
            self.assertNotIn('secret', prompt)
            if len(calls) == 2:
                raise RuntimeError()
            return 'Result:\n```json\n' + json.dumps({str(i): [True, 'ok'] for i in range(40)}) + '\n```'

        with patch('integrations.controller_watch_model.cloud', side_effect=answer):
            self.find.scan(self.project)
            self.find.scan(self.project)
        self.assertEqual(len(calls), 4)
        self.assertNotIn('bot3"', calls[-2])
        self.assertTrue(all('secret' not in prompt for prompt in calls))

    def test_search_request_without_code_task(self):
        with patch.object(self.find, 'launch') as launch:
            self.control.say(dict(project=self.project, text='Найди остальные репозитории этого проекта'))
            launch.assert_called_once_with(self.project)
        self.assertFalse(self.control.store.rows('SELECT * FROM tasks'))

    def test_find_without_checks_can_join(self):
        folder = self.root / 'bot'
        self.git('clone', '-q', str(self.repo), str(folder))
        self.git('remote', 'set-url', 'origin', 'https://github.com/club/bot2.git', at=folder)
        self.find.scan(self.project)
        row = next(r for r in self.find.view(self.project)['finds'] if r['path'])
        offer = self.find.offer(self.project, row['id'])
        self.assertFalse(offer['settings']['checks'])
        result = self.control.prepare(dict(project=self.project, find=row['id'], fingerprint=offer['fingerprint']), self.root)
        self.assertEqual(result['id'], self.project)
        self.assertEqual(self.control.store.rows('SELECT data FROM tasks')[0]['data']['found'], row['id'])

    def test_nested_repository_must_be_confirmed_again(self):
        folder = self.root / 'group' / 'nested'
        folder.parent.mkdir()
        self.git('clone', '-q', str(self.repo), str(folder))
        self.git('remote', 'set-url', 'origin', 'https://github.com/club/bot2.git', at=folder)
        self.find.scan(self.project)
        row = next(r for r in self.find.view(self.project)['finds'] if r['path'])
        offer = self.find.offer(self.project, row['id'])
        request = dict(project=self.project, find=row['id'], fingerprint=offer['fingerprint'], checks='true')
        (folder / '.deckaway').mkdir()
        (folder / '.deckaway/project.json').write_text('{"checks":"pytest"}')
        self.git('add', '.', at=folder)
        self.git('-c','user.name=Owner','-c','user.email=test@example.test','commit','-qm','new',at=folder)
        new = self.control.prepare(request, self.root)['changed']
        self.assertFalse(self.control.store.rows('SELECT * FROM tasks'))
        self.assertEqual(new['settings']['checks'], 'pytest')
        accepted = dict(request, fingerprint=new['fingerprint'])
        (folder / 'personal.txt').write_text('private')
        (folder / 'a.txt').write_text('unfinished')
        self.control.prepare(accepted, self.root)
        self.assertIn('task', self.control.prepare(accepted, self.root))
        self.assertEqual(len(self.control.store.rows('SELECT * FROM tasks')), 1)
        self.assertNotIn(row['id'], [r['id'] for r in self.find.view(self.project)['finds']])

    def test_retry_after_fix_uses_new_commit(self):
        self.retry_local(False)

    def test_retry_after_switching_to_divergent_branch(self):
        self.retry_local(True)

    def retry_local(self, diverged):
        folder = self.root / 'bot'
        self.git('clone', '-q', str(self.repo), str(folder))
        self.git('remote', 'remove', 'origin', at=folder)
        self.git('remote', 'add', 'origin', 'https://github.com/club/bot2.git', at=folder)
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD', at=folder)
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main', at=folder)
        self.git('-c', 'user.name=Owner', '-c', 'user.email=test@example.test', 'commit', '--allow-empty', '-qm', 'local', at=folder)
        (folder / 'personal.txt').write_text('private')
        self.find.scan(self.project)
        row = next(r for r in self.find.view(self.project)['finds'] if r['path'])
        offer = self.find.offer(self.project, row['id'])
        self.assertEqual(offer['settings']['base'], 'origin/main')
        self.control.prepare(dict(project=self.project, find=row['id'], fingerprint=offer['fingerprint'],
                                  checks='test -f fixed && test ! -f personal.txt'), self.root)
        task = self.control.store.rows('SELECT id FROM tasks')[0]['id']
        self.turn(6)
        self.assertEqual(self.state(task)['state'], 'asks')
        if diverged:
            self.git('checkout', '-qb', 'different', 'origin/main', at=folder)
        (folder / 'fixed').touch()
        self.git('add', 'fixed', at=folder)
        self.git('-c', 'user.name=Owner', '-c', 'user.email=test@example.test', 'commit', '-qm', 'fix', at=folder)
        self.control.act(dict(id=task, do='answer', text='retry'))
        self.turn(6)
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertTrue((folder / 'personal.txt').exists())

    def test_next_task_excludes_unpushed_local_commit(self):
        folder = self.root / 'bot'
        self.git('clone', '-q', str(self.repo), str(folder))
        self.git('remote', 'set-url', 'origin', 'https://github.com/club/bot2.git', at=folder)
        (folder / 'local-only').touch()
        self.git('add', 'local-only', at=folder)
        self.git('-c', 'user.name=Owner', '-c', 'user.email=test@example.test', 'commit', '-qm', 'local', at=folder)
        self.find.scan(self.project)
        row = next(r for r in self.find.view(self.project)['finds'] if r['path'])
        offer = self.find.offer(self.project, row['id'])
        self.control.prepare(dict(project=self.project, find=row['id'], fingerprint=offer['fingerprint'],
                                  checks='test -f local-only'), self.root)
        self.turn(6)
        task = self.control.store.rows('SELECT state, repo FROM tasks')[0]
        self.assertEqual(task['state'], 'done')
        repo = self.control.store.one('repos', task['repo'])
        self.assertEqual(repo['settings']['base'], 'origin/main')
        self.git('remote', 'set-url', 'origin', str(self.repo), at=folder)
        tree, base = places.take(repo, self.control.runs.tree(2), 'next-task', set(), [])
        self.assertEqual(base, self.git('rev-parse', 'main').strip())
        self.assertFalse((tree / 'local-only').exists())

    def test_partial_model_answer_keeps_results_and_uses_signals_for_omissions(self):
        self.items = self.items[:3]
        self.find.act(dict(project=self.project, do='settings', judge='codex', private=True, daily=True))
        with patch('integrations.controller_watch_model.cloud', return_value='{"0":[false,"uncertain"]}') as cloud:
            self.find.scan(self.project)
            self.find.scan(self.project)
        cloud.assert_called_once()
        found = self.find.view(self.project)['finds']
        self.assertCountEqual([r['sure'] for r in found], ['likely', 'maybe'])
        self.assertTrue(any('uncertain' in r['reason'] for r in found))

    def test_empty_find_does_not_start_search(self):
        store = self.control.store
        store.say(self.project, 'owner', 'How is the task going?')
        with patch.object(self.find, 'launch') as launch, patch.object(self.control, 'quick', return_value=({'find': '', 'reply': 'OK'}, {})):
            self.control.reply(store.one('projects', self.project), store.rows('SELECT * FROM messages'))
            launch.assert_not_called()

    def test_remote_connection_clears_pending(self):
        self.items = self.items[:2]
        self.find.scan(self.project)
        self.find.remote = lambda deck, path: 'club/bot2'
        self.control.add_repo(dict(project=self.project, deck='desk', path='/work/bot'))
        self.assertFalse(self.find.view(self.project)['finds'])
        self.assertFalse(self.control.overview()['projects'][0]['counts'].get('asks'))

    def test_unrelated_access_failure_does_not_keep_gone_offer(self):
        self.items = self.items[:2]
        self.find.scan(self.project)
        self.items.pop()
        self.find.act(dict(project=self.project, do='settings', judge='none', private=False, orgs=['other']))
        self.find.scan(self.project)
        self.assertFalse(self.find.view(self.project)['finds'])

    def test_find_and_task_in_one_message(self):
        store = self.control.store
        store.say(self.project, 'owner', 'Find repositories and fix the button')
        report = dict(find=True, reply='On it', tasks=[dict(title='Fix button')])
        with patch.object(self.find, 'launch') as launch, patch.object(self.control, 'quick', return_value=(report, {})):
            self.control.reply(store.one('projects', self.project), store.rows('SELECT * FROM messages'))
            launch.assert_called_once_with(self.project)
        self.assertEqual(store.rows('SELECT title FROM tasks'), [{'title': 'Fix button'}])
        self.assertTrue(store.rows("SELECT id FROM messages WHERE text='On it'"))

    def test_skipped_folder_and_files_do_not_block_other_folders(self):
        from integrations import controller_finds_sources as source
        root = self.root / 'projects'
        denied = root / 'data'
        denied.mkdir(parents=True)
        other = root / 'other'
        (other / '.git').mkdir(parents=True)
        for i in range(5):
            (root / str(i)).touch()
        original = Path.iterdir
        def listing(path):
            if path == denied:
                raise PermissionError()
            return original(path)
        sources, found = [], []
        with patch.object(Path, 'iterdir', listing):
            self.find.read(sources, 'folders', source.folders([root], limit=2), found.append)
        self.assertEqual(found, [other])
        self.assertEqual(sources[0]['state'], 'unavailable')
        with self.assertRaises(source.UnsafeRoot):
            list(source.folders([Path.home()]))
        self.assertEqual(list(source.folders([root, Path.home()])), [other])

    def test_manual_request_during_daily_scan(self):
        self.items = self.items[:1]
        self.find.running.add(self.project)
        self.find.act(dict(project=self.project))
        with patch.object(self.control, 'notice') as notice:
            self.find.scan(self.project)
            notice.assert_called_once()
        message = self.control.store.rows('SELECT text FROM news')[0]['text']
        self.assertNotIn('folders', message)
        self.assertNotIn('GitHub · orgs', message)

    def test_deleted_origin_does_not_keep_stale_github_offers(self):
        self.items = self.items[:3]
        self.find.scan(self.project)
        folder = self.root / 'offline-clone'
        self.git('clone', '-q', str(self.repo), str(folder))
        self.git('remote', 'set-url', 'origin', 'https://github.com/elsewhere/deleted.git', at=folder)
        self.items.pop()
        def missing(api, route, *args):
            if route == 'repos/elsewhere/deleted':
                return subprocess.CompletedProcess([], 1, '', '404')
            return self.gh(api, route, *args)
        self.find.gh = missing
        self.find.scan(self.project)
        view = self.find.view(self.project)
        self.assertEqual([r['name'] for r in view['finds']], ['club/bot2'])
        self.assertTrue(all(s['state'] == 'checked' for s in view['sources']))

    def test_missing_remote_folder_is_not_retried(self):
        self.control.add_repo(dict(project=self.project, deck='desk', path='/elsewhere'))
        self.find.remote = lambda deck, path: None
        self.find.computer = lambda deck: 'Office'
        self.find.scan(self.project)
        state = self.find.state(self.project)
        self.assertEqual(state['attempts'], 0)
        self.assertIn(('Office', 'unavailable'), [(s['name'], s['state']) for s in state['sources']])

    def test_news_migration_keeps_deleted_high_water_mark(self):
        store = self.control.store
        task = self.task()
        with store.connect() as db:
            db.execute('DROP TABLE news')
            db.execute("""CREATE TABLE news(id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER REFERENCES projects(id),
                       task INTEGER REFERENCES tasks(id), text TEXT, can_stop INTEGER, pictures TEXT, at REAL)""")
            for number in [41, 90]:
                db.execute("INSERT INTO news VALUES(?,?,?,'old',0,'[]',1)", (number, self.project, task))
            db.execute('DELETE FROM news WHERE id=90')
        migrated = Store(store.path)
        self.assertEqual(migrated.rows('SELECT id FROM news'), [{'id': 41}])
        self.assertEqual(migrated.report(self.project, 0, 'found', False, []), 91)

    def test_remote_clone_is_compared_only_by_attached_path(self):
        self.control.add_repo(dict(project=self.project, deck='desk', path='/work/not-the-name'))
        self.find.remote = lambda deck, path: 'club/bot2'
        self.find.scan(self.project)
        self.assertNotIn('club/bot2', [r['name'] for r in self.find.view(self.project)['finds']])


if __name__ == '__main__':
    unittest.main()
