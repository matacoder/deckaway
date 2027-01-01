"""Release discovery, including the default command against a real private bare remote."""
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_controller import ControllerCase, OK  # noqa: E402
from integrations import controller_agents as agents, controller_briefs as briefs  # noqa: E402
from integrations.controller_rollout import default_line, destination, valid_line  # noqa: E402
from integrations.controller_rules import takes  # noqa: E402


class RolloutCase(ControllerCase):
    def setUp(self):
        super().setUp()
        self.control.save_project({'id': self.project, 'settings': {'hold': 0}})

    def remote(self):
        remote = self.root / 'remote.git'
        self.git('init', '-q', '--bare', str(remote))
        self.git('remote', 'add', 'origin', str(remote))
        self.git('push', '-u', 'origin', 'main')
        repo = self.control.store.one('repos', self.place)
        self.control.store.update('repos', self.place, settings={**repo['settings'], 'base': 'origin/main'})
        self.answers['architecture'] = [{**OK, 'size': 'S', 'ui': False}]
        self.answers['rollout'] = [{'summary': 'Use the default', 'ship': '', 'question': ''}]
        return remote

    def setting(self, **changes):
        repo = self.control.store.one('repos', self.place)
        self.control.store.update('repos', self.place, settings={**repo['settings'], **changes})

    def test_discovers_saves_and_rolls_out_once(self):
        remote = self.remote()
        first = self.task()
        self.turn()
        self.assertTrue(self.state(first)['data']['shipped'])
        self.assertEqual(self.git('rev-parse', 'main', at=remote).strip(), self.git('rev-parse', f'deckaway/task-{first}').strip())
        repo = self.control.store.one('repos', self.place)
        self.assertTrue(repo['settings']['auto'])
        self.assertTrue(valid_line(repo['settings']['ship']))
        second = self.task('second')
        self.control.store.update('tasks', second, data={'round': 2})
        self.turn()
        self.assertTrue(self.state(second)['data']['shipped'])
        self.assertEqual([s for s, _ in self.stages].count('rollout'), 1)
        events = self.control.store.rows("SELECT text FROM messages WHERE who='event'")
        self.assertEqual(sum('Команду можно изменить' in row['text'] for row in events), 1)

    def test_remote_less_explains_and_finishes(self):
        task = self.task()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertNotIn('rollout', [s for s, _ in self.stages])
        self.assertTrue(any('нет удалённого' in row['text'] for row in self.control.store.rows('SELECT text FROM messages')))

    def test_configured_manual_command_stays_manual(self):
        self.remote()
        self.setting(ship='true', auto=False)
        task = self.task()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertNotIn('rollout', [s for s, _ in self.stages])
        self.assertNotIn('ship', [s for s, _ in self.stages])

    def test_owner_edit_wins_during_discovery(self):
        self.remote()
        task = self.task()
        for _ in range(40):
            self.turn(1)
            if self.state(task)['stage'] == 'rollout':
                break
        self.setting(ship='echo owner', auto=False)
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        settings = self.control.store.one('repos', self.place)['settings']
        self.assertEqual(settings['ship'], 'echo owner')
        self.assertFalse(settings['auto'])
        self.assertNotIn('ship', [s for s, _ in self.stages])

    def test_unusable_runs_try_three_vendors_and_ask(self):
        self.remote()
        self.answers['rollout'] = [{'summary': 'bad', 'ship': line, 'question': ''}
                                   for line in ('\n', 'git push --force', 'x' * 501)]
        task = self.task()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'asks')
        self.assertEqual(self.state(task)['stage'], 'rollout')
        self.assertEqual(len({agent for stage, agent in self.stages if stage == 'rollout'}), 3)

    def test_question_returns_to_discovery(self):
        self.remote()
        self.answers['rollout'] = [{'summary': 'Choose', 'ship': '', 'question': 'Which production?'},
                                   {'summary': 'default', 'ship': '', 'question': ''}]
        task = self.task()
        self.turn()
        self.assertEqual(self.state(task)['state'], 'asks')
        self.control.act({'id': task, 'do': 'answer', 'text': 'Main production'})
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])

    def test_old_branch_manual_rollout_and_button(self):
        self.remote()
        self.setting(ship='true', auto=False)
        task = self.task()
        self.turn()
        self.setting(ship='')
        shown = next(t for t in self.control.payload(self.project)['tasks'] if t['id'] == task)
        self.assertTrue(shown['ships'])
        self.control.act({'id': task, 'do': 'ship'})
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])
        self.assertIn('rollout', [s for s, _ in self.stages])

    def test_watcher_still_needs_release_decision(self):
        self.remote()
        task = self.task()
        self.control.store.update('tasks', task, origin='watch:test')
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertNotIn('rollout', [s for s, _ in self.stages])

    def test_same_repository_discovers_once(self):
        self.remote()
        first, second = self.task(), self.task('next')
        self.turn(80)
        self.assertTrue(self.state(first)['data']['shipped'])
        self.assertTrue(self.state(second)['data']['shipped'])
        self.assertEqual([s for s, _ in self.stages].count('rollout'), 1)

    def test_read_only_contract(self):
        self.assertNotIn('rollout', agents.WRITES)
        self.assertIn('read-only', agents.command('codex', 'rollout', '', str(self.repo)))
        self.assertIn('Read,Grep,Glob', agents.command('claude', 'rollout', '', str(self.repo)))
        self.assertFalse(takes({'state': 'running', 'stage': 'rollout', 'data': {}}))
        for word in ('AGENTS.md', 'CLAUDE.md', 'README', '.claude/skills', '.agents/skills', 'justfile', 'Makefile',
                     'package.json', 'CI workflows', '.deckaway', 'exit 75', 'no input', 'Never force', 'just push HEAD:main'):
            self.assertIn(word, briefs.ROLLOUT)

    def test_line_validation(self):
        for line in (None, 1, [], '', 'x'*501, 'echo a\necho b', 'echo a\r', 'echo "', 'git push --force-with-lease',
                     "sh -c 'git push -f origin main'", 'git push -f;', 'git push origin "+HEAD:main"', 'git push -f', 'git push -uf origin main', 'git push --no-verify', 'git push origin +HEAD:main'):
            with self.subTest(line=line):
                self.assertFalse(valid_line(line))
        for line in ('just push HEAD:main && just redeploy', default_line('origin', 'release/main')):
            self.assertTrue(valid_line(line))

    def execute(self, line):
        return subprocess.run(['sh', '-c', line], cwd=self.repo, input='', text=True, capture_output=True,
                              env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'}).returncode

    def test_default_clean(self):
        remote = self.remote()
        self.git('checkout', '-qb', 'task')
        (self.repo / 'new').write_text('task')
        self.git('add', 'new')
        self.git('commit', '-qm', 'task')
        self.assertEqual(self.execute(default_line('origin', 'main')), 0)
        self.assertEqual(self.git('rev-parse', 'main', at=remote), self.git('rev-parse', 'HEAD'))

    def test_default_conflict_aborts_cleanly(self):
        self.remote()
        self.git('checkout', '-qb', 'task')
        (self.repo / 'a.txt').write_text('task\n')
        self.git('commit', '-qam', 'task')
        task_head = self.git('rev-parse', 'HEAD')
        self.git('checkout', '-q', 'main')
        (self.repo / 'a.txt').write_text('other\n')
        self.git('commit', '-qam', 'other')
        self.git('push', 'origin', 'main')
        self.git('checkout', '-q', 'task')
        self.assertEqual(self.execute(default_line('origin', 'main')), 75)
        self.assertEqual(self.git('rev-parse', 'HEAD'), task_head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertFalse((self.repo / '.git/rebase-merge').exists())

    def test_default_race_plain_push_rejected(self):
        remote = self.remote()
        self.git('checkout', '-qb', 'task')
        (self.repo / 'task').write_text('task')
        self.git('add', 'task')
        self.git('commit', '-qm', 'task')
        self.git('checkout', '-q', 'main')
        (self.repo / 'race').write_text('race')
        self.git('add', 'race')
        self.git('commit', '-qm', 'race')
        newer = self.git('rev-parse', 'HEAD').strip()
        self.git('push', 'origin', 'main:refs/heads/race')
        self.git('checkout', '-q', 'task')
        hook = self.repo / '.git/hooks/pre-push'
        hook.write_text(f'#!/bin/sh\ngit --git-dir="{remote}" update-ref refs/heads/main {newer}\n')
        hook.chmod(0o700)
        self.assertEqual(self.execute(default_line('origin', 'main')), 75)
        self.assertEqual(self.git('rev-parse', 'main', at=remote).strip(), newer)

    def test_manual_setup_then_discovery_keeps_task_commit(self):
        remote = self.remote()
        self.setting(ship='true', auto=False)
        task = self.task()
        self.turn()
        head = self.git('rev-parse', f'deckaway/task-{task}')
        self.setting(ship='', each='yes', setup='test -f a.txt')
        self.control.act({'id': task, 'do': 'ship'})
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])
        self.assertEqual(self.git('rev-parse', 'main', at=remote), head)
        self.assertEqual([s for s, _ in self.stages][-3:], ['setup', 'rollout', 'ship'])

    def test_stop_manual_discovery_restores_finished_branch(self):
        self.remote()
        self.setting(ship='true', auto=False)
        task = self.task()
        self.turn()
        head = self.git('rev-parse', f'deckaway/task-{task}')
        self.setting(ship='')
        self.control.act({'id': task, 'do': 'ship'})
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'rollout')
        self.control.act({'id': task, 'do': 'stop'})
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(self.git('rev-parse', f'deckaway/task-{task}'), head)
        self.control.act({'id': task, 'do': 'ship'})
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])

    def test_discovery_question_holds_other_task(self):
        self.remote()
        self.answers['rollout'] = [{'summary': 'Choose', 'ship': '', 'question': 'Which environment?'},
                                   {'summary': 'default', 'ship': '', 'question': ''}]
        first, second = self.task(), self.task('next')
        self.turn(50)
        self.assertEqual(self.state(first)['state'], 'asks')
        self.assertEqual(self.state(second)['stage'], 'rollout')
        self.assertEqual([s for s, _ in self.stages].count('rollout'), 1)
        self.control.act({'id': first, 'do': 'answer', 'text': 'Main'})
        self.turn(50)
        self.assertTrue(self.state(first)['data']['shipped'])
        self.assertTrue(self.state(second)['data']['shipped'])
        self.assertEqual([s for s, _ in self.stages].count('rollout'), 2)

    def test_earlier_task_waits_for_discovery_already_running(self):
        self.remote()
        first, second = self.task(), self.task('later')
        for task, data in ((first, {}), (second, {'run': 999})):
            self.control.store.update('tasks', task, state='running', stage='rollout', data=data)
        project = self.control.store.one('projects', self.project)
        self.assertTrue(self.control.rollout_ready(project, self.state(first)))
        self.assertFalse(self.control.rollout_ready(project, self.state(second)))

    def test_discovery_recovers_when_limits_return(self):
        self.remote()
        self.setting(ship='true', auto=False)
        task = self.task()
        self.turn()
        self.setting(ship='')
        self.control.act({'id': task, 'do': 'ship'})
        self.usage = {agent: {'windows': [{'label': 'Gemini week', 'percent': 100, 'secs': 604800,
                                         'resets_at': self.now + 600}]} for agent in agents.PROGRAMS}
        self.turn()
        self.assertEqual(self.state(task)['stage'], 'rollout')
        self.assertEqual(self.state(task)['data']['choice'], 'limit')
        self.usage = {}
        self.turn()
        self.assertTrue(self.state(task)['data']['shipped'])
        self.assertNotIn('limit', self.state(task)['data'])

    def test_default_refit_uses_same_remote_tip_with_no_base_setting(self):
        self.remote()
        self.setting(base='', ship=default_line('origin', 'main'))
        self.git('checkout', '-qb', 'task')
        (self.repo / 'a.txt').write_text('task\n')
        self.git('commit', '-qam', 'task')
        self.git('checkout', '-q', 'main')
        (self.repo / 'a.txt').write_text('remote\n')
        self.git('commit', '-qam', 'remote')
        remote_tip = self.git('rev-parse', 'HEAD').strip()
        self.git('push', 'origin', 'main')
        self.git('reset', '--hard', 'HEAD~1')
        self.git('checkout', '-q', 'task')
        from integrations import controller_places as places
        repo = self.control.rollout_repo(self.control.store.one('repos', self.place))
        base, conflicts = places.refit(repo, self.repo, 123)
        self.assertEqual(base, remote_tip)
        self.assertEqual(conflicts, ['a.txt'])
        self.assertEqual(self.control.store.one('repos', self.place)['settings']['base'], '')

    def test_destination_base_and_quoting(self):
        self.remote()
        repo = self.control.store.one('repos', self.place)
        self.assertEqual(destination(repo), ('origin', 'main'))
        self.git('branch', '--unset-upstream', 'main')
        repo['settings']['base'] = 'main'
        self.assertEqual(destination(repo), ('origin', 'main'))
        self.assertTrue(valid_line(default_line('a remote', "branch'quote")))
