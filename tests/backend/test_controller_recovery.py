"""What a controller settles without its owner: whose turn it is to write, a moved main branch, returned work, trouble."""
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from integrations import controller_agents as agents, controller_briefs as briefs, controller_places as places  # noqa: E402
from integrations.controller_recovery import EMPTY, NOT_PASSED, ROUNDS_OVER  # noqa: E402
from test_controller import OK, PLAN, ControllerCase  # noqa: E402
from test_controller_routing import RoutingCase  # noqa: E402

SMALL = {**PLAN, 'size': 'S', 'ui': False}
BAD = {'verdict': 'changes', 'summary': 'bad', 'notes': ['fix it']}


class RolloutCase(ControllerCase):
    """A repository whose finished work goes to its main branch by itself."""
    SHIP = 'git merge-base --is-ancestor main HEAD || exit 75; git push -q . HEAD:main'

    def setUp(self):
        super().setUp()
        self.briefs = []
        self.git('checkout', '-q', '-b', 'elsewhere')
        self.answers['architecture'] = [SMALL]
        self.settle(base='main', ship=self.SHIP, auto='yes')

    def run_stage(self, run, argv, tree, text, folders, given=None):
        super().run_stage(run, argv, tree, text, folders, given)
        row = self.control.store.one('runs', run)
        self.briefs.append((row['stage'], text))
        if row['stage'] == 'build':  # Two tasks never write the same words.
            (Path(tree) / f"task-{row['task']}.txt").write_text(f"round {row['round']}\n")

    def settle(self, **settings):
        self.control.add_repo({'id': self.place, 'settings': settings})

    def wish(self, title='Do it'):
        return self.control.add_task(self.project, self.place, title, now=True)

    def commit(self, name, text):
        """Somebody else's work reaches the main branch."""
        self.git('checkout', '-q', 'main')
        (self.repo / name).write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', f'Other work in {name}')
        self.git('checkout', '-q', 'elsewhere')

    def until(self, stage, count=1):
        for _ in range(80):
            if self.names().count(stage) >= count:
                return
            self.control.tick()
        self.fail(f'{stage} never began')

    def question(self, task):
        return self.state(task)['data'].get('question')


class TurnTest(RolloutCase):
    def test_two_wishes_are_planned_together_and_written_one_after_another_without_a_conflict(self):
        first, second = self.wish('one'), self.wish('two')
        seen = set()
        for _ in range(80):
            self.control.tick()
            writing = [task for task in (first, second) if self.state(task)['state'] == 'running' and self.state(task)['data'].get('writing')]
            self.assertLessEqual(len(writing), 1)
            seen.update(task['behind']['title'] for task in self.control.payload(self.project)['tasks'] if task['behind'])
        self.assertEqual([self.state(task)['state'] for task in (first, second)], ['done', 'done'])
        self.assertEqual(seen, {'one'})
        self.assertEqual([self.state(task)['data'].get('refits') for task in (first, second)], [None, None])
        self.assertEqual(self.names().count('ship'), 2)
        self.assertLess(self.stages.index(('ship', 'code')), len(self.names()) - 1 - self.names()[::-1].index('build'))

    def test_a_task_that_asks_leaves_its_turn_to_the_next_one(self):
        self.answers['code_review'] = [BAD]
        first = self.wish('one')
        self.until('build')
        second = self.wish('two')
        for _ in range(60):
            self.control.tick()
            if self.state(first)['state'] == 'asks':
                self.answers['code_review'] = [OK]
        self.assertEqual([self.state(task)['state'] for task in (first, second)], ['asks', 'done'])

    def planned(self, task):
        for _ in range(60):
            if self.state(task)['data'].get('behind'):
                return
            self.control.tick()
        self.fail('It never waited for its turn')

    def test_the_oldest_waiting_task_writes_next(self):
        self.answers['architecture'] = [{**SMALL, 'question': 'Which colour?'}, SMALL]
        self.answers['code_review'] = [BAD, OK]
        first = self.wish('one')
        self.turn(10)
        second = self.wish('two')
        self.until('build')
        self.control.act({'id': first, 'do': 'answer', 'text': 'Red'})
        self.planned(first)
        third = self.wish('three')
        self.planned(third)
        self.turn(90)
        order = [row['task'] for row in self.control.store.rows("SELECT task FROM runs WHERE stage='build' ORDER BY id")]
        self.assertEqual([task for i, task in enumerate(order) if task not in order[:i]], [second, first, third])
        self.assertEqual([self.state(task)['state'] for task in (first, second, third)], ['done'] * 3)

    def test_a_paused_task_does_not_hold_those_behind_it(self):
        first, second = self.wish('one'), self.wish('two')
        self.until('build')
        data = self.state(first)['data']
        self.control.store.update('tasks', first, data={**data, 'writing': False, 'behind': 99, 'until': self.now + 1000})
        self.turn(60)
        self.assertEqual(self.state(second)['state'], 'done')

    def test_an_addition_to_a_waiting_task_shows_its_work_again(self):
        first, second = self.wish('one'), self.wish('two')
        for _ in range(40):
            self.control.tick()
            if self.state(second)['data'].get('behind'):
                break
        self.assertEqual(self.state(second)['data']['behind'], first)
        self.control.add(self.state(second), 'And a button')
        self.control.tick()
        self.assertFalse(self.state(second)['data'].get('behind'))

    def test_without_a_rollout_by_itself_tasks_write_beside_each_other(self):
        self.settle(auto='')
        self.wish('one')
        self.wish('two')
        self.until('build', 2)
        self.assertNotIn('ship', self.names())

    def test_a_task_that_builds_on_another_waits_for_it_even_when_wanted_at_once(self):
        first = self.wish('one')
        second = self.control.add_task(self.project, self.place, 'two', now=True, more={'after': first})
        self.until('build')
        self.assertEqual(self.state(second)['state'], 'queued')
        self.turn(60)
        self.assertEqual([self.state(task)['state'] for task in (first, second)], ['done', 'done'])

    def test_only_a_task_that_is_there_can_be_waited_for(self):
        project, repos = self.control.store.one('projects', self.project), self.control.repos_of(self.project)
        first = self.wish('one')
        for after in (first, first + 1, first + 9, 'x'):
            self.control.take_wish(project, repos, {'title': 'next', 'body': 'b', 'after': after}, [], [])
        rows = self.control.store.rows('SELECT data FROM tasks ORDER BY id')
        self.assertEqual([row['data'].get('after') for row in rows], [None, first, first + 1, None, None])

    def test_a_wish_that_has_to_wait_is_not_said_to_be_taken(self):
        for title in ('one', 'two', 'three'):
            self.wish(title)
        said = [row['text'] for row in self.control.store.rows("SELECT text FROM messages WHERE who='event' ORDER BY id")]
        self.assertEqual(said, ['Беру в работу: repo · one', 'Беру в работу: repo · two', 'В очереди: repo · three'])


class QualityTest(RolloutCase):
    def builds(self):
        return [r['outcome'] for r in self.control.store.rows("SELECT outcome FROM runs WHERE stage='build' ORDER BY id")]

    def test_conflict_and_its_resolution_are_unrated_then_normal_grading_resumes(self):
        self.settle(base='main', ship='true', auto='yes')
        self.answers['code_review'] = [BAD, OK]
        self.wish()
        self.until('build')
        self.commit('a.txt', 'other work\n')
        self.turn()
        self.assertEqual([o['grade'] for o in self.builds()], ['void', 'void', 'accepted'])
        self.assertEqual(self.builds()[0]['events'][-1]['kind'], 'refit')

    def test_unexpected_build_commit_is_still_in_the_review_diff_on_retry(self):
        task = self.wish()
        self.until('build')
        data = self.state(task)['data']
        self.git('commit', '-qm', 'Unexpected commit', '--', 'a.txt', at=data['tree'])
        with patch.object(self.control, 'built', side_effect=OSError('interrupted')):
            self.control.tick()
        self.now += 61
        self.until('code_review')
        review = self.state(task)['data']
        self.assertEqual(review['base'], data['base'])
        self.assertIn('+round 1', self.control.runs.text(review['run'], 'in').split('diff --git a/a.txt b/a.txt')[1])

    def test_retry_after_conflict_rechecks_a_build_that_answered_changes(self):
        self.settle(base='main', ship='true', auto='yes')
        self.answers['build'] = [BAD, OK]
        task = self.wish()
        self.until('build')
        self.commit('a.txt', 'other work\n')
        with patch.object(self.control, 'conflicted', side_effect=OSError('interrupted')):
            self.control.tick()
        self.now += 61
        self.turn()
        self.assertEqual(self.names().count('build'), 2)
        self.assertEqual(self.builds()[0]['events'][-1]['kind'], 'refit')
        self.assertEqual(self.git('show', f'deckaway/task-{task}:a.txt'), 'round 1\n')

    def test_retry_after_git_preserves_the_fitted_work_and_counts_one_return(self):
        self.settle(base='main', ship='git merge-base --is-ancestor main HEAD || exit 75', auto='yes')
        task = self.wish()
        self.until('commit')
        self.commit('b.txt', 'new\n')
        self.until('ship')
        with patch.object(self.control, 'record', side_effect=OSError('interrupted')):
            self.control.tick()
        self.now += 61
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual([e['kind'] for e in self.builds()[0]['events']], ['accepted', 'refit'])
        self.assertEqual(self.git('show', f'deckaway/task-{task}:a.txt'), 'round 1\n')

    def test_rollout_return_preserves_the_grade(self):
        self.settle(base='main', ship='grep -q "round 2" a.txt || exit 65', auto='yes')
        self.wish()
        self.turn()
        first, second = self.builds()
        self.assertEqual([first['grade'], second['grade']], ['accepted', 'accepted'])
        self.assertEqual(first['events'][-1]['by'], 'ship')

    def test_decision_rolls_back_with_transition_and_retry_records_it_once(self):
        self.settle(base='main', ship='true', auto='yes')
        self.answers['code_review'] = [BAD, OK]
        task = self.wish()
        self.until('code_review')
        record = self.control.record

        def interrupted(*args):
            record(*args)
            raise OSError('write interrupted')

        with patch.object(self.control, 'record', side_effect=interrupted):
            self.control.tick()
        self.assertEqual(self.state(task)['stage'], 'code_review')
        self.assertEqual(self.builds(), [{'events': []}])
        self.now += 61
        self.turn()
        self.assertEqual([o['grade'] for o in self.builds()], ['returned', 'accepted'])
        self.assertEqual(len(self.builds()[0]['events']), 1)


class MovedTest(RolloutCase):
    def test_a_task_begins_to_write_from_the_newest_main_branch(self):
        self.until_planned()
        self.commit('b.txt', 'new\n')
        self.turn()
        self.assertEqual(self.state(self.one)['state'], 'done')
        self.assertEqual(self.git('show', 'main:b.txt'), 'new\n')
        self.assertIn(briefs.NEWER, self.brief('build'))
        self.assertEqual(self.names().count('ship'), 1)

    def until_planned(self):
        self.one = self.wish()
        self.until('architecture')

    def brief(self, stage):
        row = self.control.store.rows('SELECT id FROM runs WHERE stage=? ORDER BY id DESC LIMIT 1', stage)[0]
        return self.control.runs.text(row['id'], 'in')

    def test_a_conflict_is_settled_before_the_checks_and_not_at_the_rollout(self):
        self.one = self.wish()
        self.until('build')
        self.commit('a.txt', 'main two\n')
        self.turn()
        self.assertEqual(self.state(self.one)['state'], 'done')
        self.assertEqual((self.names().count('build'), self.names().count('code_review'), self.names().count('ship')), (2, 1, 1))
        self.assertIn('conflict marks', self.brief('build'))

    def test_a_moved_copy_is_remembered_when_the_step_does_not_start(self):
        self.until_planned()
        self.commit('b.txt', 'new\n')
        with patch.object(self.control.runs, 'start', side_effect=OSError('no terminal')):
            self.turn(3)
        self.assertEqual(self.state(self.one)['data']['base'], self.git('rev-parse', 'main').strip())
        self.now += 61
        self.turn()
        self.assertEqual((self.state(self.one)['state'], self.state(self.one)['data'].get('asked')), ('done', None))

    def test_other_work_in_other_files_costs_nothing(self):
        self.one = self.wish()
        self.until('build')
        self.commit('b.txt', 'new\n')
        self.turn()
        self.assertEqual((self.state(self.one)['state'], self.names().count('build')), ('done', 1))
        self.assertEqual((self.git('show', 'main:a.txt'), self.git('show', 'main:b.txt')), ('round 1\n', 'new\n'))

    def test_after_a_conflict_at_the_rollout_only_the_fitting_is_looked_at(self):
        self.answers['architecture'] = [{**PLAN, 'size': 'M'}]
        self.one = self.wish()
        self.until('commit')
        self.commit('a.txt', 'main two\n')
        self.turn()
        self.assertEqual(self.state(self.one)['state'], 'done')
        again = self.names()[self.names().index('ship') + 1:]
        self.assertEqual(again, ['build', 'code_review', 'commit', 'ship'])
        self.assertTrue(self.state(self.one)['data']['shots']['after'])

    def test_work_the_rollout_finds_broken_goes_back_to_the_builder(self):
        self.settle(ship='grep -q "round 2" a.txt || { echo "test x is red"; exit 65; }; ' + self.SHIP)
        self.one = self.wish()
        self.turn()
        self.assertEqual((self.state(self.one)['state'], self.names().count('build')), ('done', 2))
        self.assertIn('test x is red', self.brief('build'))
        self.assertEqual(self.git('rev-list', '--count', 'elsewhere..main').strip(), '1')

    def test_a_remote_that_does_not_answer_holds_nothing_but_the_beginning(self):
        self.one = self.wish()
        self.until('architecture')
        with patch.object(places, 'fetch', side_effect=ValueError('git fetch: no network')):
            self.until('commit')
        self.assertEqual(self.state(self.one)['state'], 'running')


    def test_the_rollout_is_told_the_content_that_passed_the_checks(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': 'true'}})
        self.settle(ship='test "$DECKAWAY_CHECKED" = "$(git rev-parse "HEAD^{tree}")" || exit 78; ' + self.SHIP)
        self.one = self.wish()
        self.turn()
        self.assertEqual(self.state(self.one)['state'], 'done')

    def test_git_that_cannot_lay_the_work_over_leaves_it_as_it_was(self):
        self.one = self.wish()
        self.until('build')
        tree, base = Path(self.state(self.one)['data']['tree']), self.state(self.one)['data']['base']
        for path in tree.glob('.deckaway-shots/*'):
            path.unlink()
        self.commit('b.txt', 'new\n')
        real = places.git
        with patch.object(places, 'git', side_effect=lambda folder, *arguments, **more: real(folder, 'merge', '--nonsense') if 'merge' in arguments else real(folder, *arguments, **more)):
            with self.assertRaises(ValueError):
                places.follow(self.control.store.one('repos', self.place), tree, base, self.one)
        self.assertEqual((self.git('rev-parse', 'HEAD', at=tree).strip(), (tree / 'a.txt').read_text()), (base, 'round 1\n'))
        self.assertTrue((tree / f'task-{self.one}.txt').exists())

    def test_work_changed_after_a_clean_fitting_is_reviewed_again(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': 'test ! -e b.txt || grep -q "round 2" a.txt'}})
        self.settle(ship='git merge-base --is-ancestor main HEAD || exit 75; git push -q . HEAD:main')
        self.one = self.wish()
        self.until('commit')
        self.commit('b.txt', 'new\n')
        self.turn()
        self.assertEqual(self.state(self.one)['state'], 'done')
        self.assertEqual(self.names()[self.names().index('ship') + 1:], ['checks', 'build', 'checks', 'code_review', 'commit', 'ship'])


class ReturnedTest(RolloutCase):
    def test_red_checks_take_nothing_from_the_reviews(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': "grep -qE 'round [3-9]' a.txt"}})
        self.answers['code_review'] = [BAD, BAD, OK]
        task = self.wish()
        self.turn(60)
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('done', 5))

    FAULT = {**BAD, 'notes': ['a.py loses the order'], 'later': ['rename x'], 'owner': 'The order disappears'}

    def stopped_by_the_review(self):
        self.answers['code_review'] = [self.FAULT]
        task = self.wish()
        self.turn(90)
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['choice']), ('asks', 'stuck'))
        return task

    def test_a_repeated_review_is_told_what_was_sent_back_and_the_builder_gets_the_small_things_too(self):
        self.answers['code_review'] = [self.FAULT, {**OK, 'later': ['a shorter name']}]
        task = self.wish()
        self.turn(60)
        asked = [text for stage, text in self.briefs if stage == 'code_review']
        self.assertEqual(['a.py loses the order' in text for text in asked], [False, True])
        self.assertIn('sent this work back 1 times', asked[1])
        self.assertIn('- rename x', [text for stage, text in self.briefs if stage == 'build'][1])
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['left']), ('done', ['a shorter name']))

    def test_a_serious_fault_is_asked_about_in_plain_words(self):
        task = self.stopped_by_the_review()
        self.assertIn('The order disappears', self.question(task))
        self.assertNotIn('a.py', self.question(task))
        question = self.control.questions()[0]
        self.assertEqual((question['actions'], question['free']), (['again', 'accept'], True))

    def test_the_owner_may_take_the_work_as_it_is(self):
        task = self.stopped_by_the_review()
        with self.assertRaises(ValueError):
            self.control.take_answer({'question': self.control.questions()[0]['name'], 'do': 'cloud'})
        builds = self.names().count('build')
        self.control.take_answer({'question': self.control.questions()[0]['name'], 'do': 'accept'})
        self.turn(30)
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('done', builds))
        self.assertIn('a.py loses the order', self.state(task)['data']['left'])

    def test_one_more_try_begins_the_count_anew(self):
        task = self.stopped_by_the_review()
        self.answers['code_review'] = [self.FAULT, OK]
        self.control.take_answer({'question': self.control.questions()[0]['name'], 'do': 'again'})
        self.turn(60)
        self.assertEqual(self.state(task)['state'], 'done')

    def test_checks_that_never_pass_stop_with_their_last_words(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': 'echo "test x is red"; exit 1'}})
        task = self.wish()
        self.turn(60)
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('asks', 5))
        self.assertIn('test x is red', self.question(task))

    def test_the_builder_is_told_the_checks_and_may_run_exactly_them(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': 'true'}})
        given = []
        real = agents.command
        with patch.object(agents, 'command', side_effect=lambda *arguments: given.append(arguments) or real(*arguments)):
            self.wish()
            self.until('code_review')
        checks = {arguments[1]: arguments[5] for arguments in given}
        self.assertEqual((checks['build'], checks['architecture']), ('true', ''))
        self.assertIn('"Bash(bash check.sh)"', ' '.join(real('claude', 'build', 'opus', '/x', (), 'bash check.sh')))
        row = self.control.store.rows("SELECT id FROM runs WHERE stage='build'")[0]
        self.assertIn(briefs.CHECKS + 'true', self.control.runs.text(row['id'], 'in'))


class EmptyTest(RoutingCase):
    """Buenos Padel, 30 December: the work belonged to the other repository, and "try again?" was asked seven times."""
    def setUp(self):
        super().setUp()
        self.write = self.control.runs.start

    def test_a_builder_in_the_wrong_repository_moves_the_task(self):
        task = self.begun([{'summary': 'not here', 'elsewhere': str(self.beta), 'elsewhere_why': 'the app is there'}, OK])
        self.assertEqual((self.state(task)['state'], self.state(task)['repo']), ('done', self.beta))

    def test_nothing_written_goes_to_the_architect_with_the_reason_before_the_owner(self):
        task = self.begun([{'summary': 'The screen is not in this project'}])
        self.assertEqual((self.state(task)['state'], self.names().count('build')), ('asks', 2))
        attempts = self.control.store.rows("SELECT outcome FROM runs WHERE stage='build'")
        self.assertEqual([r['outcome']['reason'] for r in attempts], ['empty', 'empty'])
        self.assertIn('The screen is not in this project', self.state(task)['data']['question'])
        row = self.control.store.rows("SELECT id FROM runs WHERE stage='architecture' ORDER BY id DESC LIMIT 1")[0]
        self.assertIn('The screen is not in this project', self.control.runs.text(row['id'], 'in'))
        self.stages.clear()
        self.control.act({'id': task, 'do': 'answer', 'text': 'Move it there'})
        self.turn(1)
        self.assertEqual(self.names()[:1], ['architecture'])


    def begun(self, reports):
        def start(run, argv, tree, text, folders, given=None):
            self.write(run, argv, tree, text, folders, given)
            row = self.control.store.one('runs', run)
            if row['stage'] == 'build' and self.control.store.one('tasks', row['task'])['repo'] == self.place:
                places.git(tree, 'checkout', '-q', '--', '.')
                for path in Path(tree).glob('.deckaway-shots/*'):
                    path.unlink()
        self.answers.update(architecture=[SMALL], build=reports)
        self.control.runs.start = start
        task = self.control.add_task(self.project, self.place, 'Do it', now=True)
        self.turn(60)
        return task


class TroubleTest(RolloutCase):
    def test_trouble_is_tried_again_after_a_pause_and_only_then_told(self):
        task = self.wish()
        with patch.object(places, 'take', side_effect=ValueError('git fetch: no network')):
            self.turn(5)
            self.assertEqual((self.state(task)['state'], self.state(task)['data']['stumbles']), ('queued', 1))
            self.now += 61
            self.turn(5)
            self.assertEqual(self.state(task)['data']['stumbles'], 2)
            self.now += 301
            self.turn(5)
        self.assertEqual(self.state(task)['state'], 'asks')
        self.assertIn('no network', self.question(task))
        self.control.act({'id': task, 'do': 'answer', 'text': 'again'})
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')

    def test_trouble_that_passes_is_never_heard_of(self):
        task = self.wish()
        with patch.object(places, 'take', side_effect=KeyError('anything')):
            self.turn(2)
        self.now += 61
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['data'].get('asked')), ('done', None))

    def test_trouble_after_every_answer_of_an_agent_ends_with_a_question_too(self):
        task = self.wish()
        self.until('build')
        with patch.object(places, 'change', side_effect=ValueError('git diff: broken')):
            for _ in range(8):
                self.turn(3)
                self.now += 301
                for path in Path(self.state(task)['data']['tree']).glob('.deckaway-shots'):
                    shutil.rmtree(path)
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_one_broken_task_does_not_hold_the_others(self):
        first, second = self.wish('one'), self.wish('two')
        real = self.control.follow
        with patch.object(self.control, 'follow', side_effect=lambda project, task: {}['x'] if task['id'] == first else real(project, task)):
            self.turn(60)
        self.assertEqual(self.state(second)['state'], 'done')


class DisputeTest(RoutingCase):
    def stopped_review(self, stage='code_review', summary='Wrong repository, use beta', question=None):
        self.answers.update(place=[{'summary': 'here', 'repo': self.place}], architecture=[{**PLAN, 'ui': False}])
        task = self.wish()
        self.until(stage, task)
        row = self.state(task)
        self.control.store.update('runs', row['data']['run'], state='changes', report={**BAD, 'summary': summary})
        row['stage'] = 'architecture' if stage == 'arch_review' else 'build'
        row['data']['answers'] = [{'question': 'Which?', 'answer': 'red'}]
        self.control.ask(row, question or ROUNDS_OVER.replace('{0}', '3'))
        self.control.looked_back = False
        return task

    def stopped_after_plans(self, first, last, question):
        self.answers['build'] = [None]  # The stopped builder left the tree untouched.
        self.control.store.update('repos', self.place, name='buenos')
        self.control.store.update('repos', self.beta, name='padel-director')
        self.answers.update(place=[{'summary': 'here', 'repo': self.place}], architecture=[{**PLAN, 'ui': False}],
                            arch_review=[{**BAD, 'notes': [first]}, {**BAD, 'summary': last}])
        task = self.wish()
        self.until('build', task)
        self.assertEqual(len(self.briefs('arch_review', task)), 2)
        row = self.state(task)
        self.control.store.update('runs', row['data']['run'], state='ok', report={'summary': 'Нет изменений'})
        self.control.ask(row, question)
        self.control.looked_back = False
        return task

    def test_plan_returns_can_block_the_builder(self):
        task = self.stopped_after_plans('Доработайте план для padel-director.',
                                       'Неверный репозиторий, переделайте план для padel-director.',
                                       ROUNDS_OVER.replace('{0}', '3'))
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')
        self.assertTrue(self.state(task)['data'].get('run'))

        self.turn(1)
        row = self.state(task)
        self.assertEqual((row['repo'], row['stage']), (self.place, 'architecture'))
        self.assertEqual(row['data']['notes'], BAD['notes'])

    def test_review_locating_existing_work_in_another_repository(self):
        task = self.stopped_after_plans('Уточните план.',
                                       'В buenos находятся сайт и приём заявок. В padel-director уже есть расчёт предложений…',
                                       ROUNDS_OVER.replace('{0}', '3'))
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')
        self.turn(1)
        row = self.state(task)
        self.assertEqual((row['repo'], row['stage']), (self.place, 'architecture'))

    def test_reverse_word_order(self):
        task = self.stopped_after_plans('Уточните план.', 'В buenos сайт. Расчёт уже есть в padel-director.',
                                       ROUNDS_OVER.replace('{0}', '3'))
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')

    def test_missing_tree_restarts_here_without_reporting_a_move(self):
        task = self.stopped_review(summary='Это не здесь, а в beta.')
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')
        shutil.rmtree(self.state(task)['data']['tree'])
        self.turn(1)
        row = self.state(task)
        self.assertEqual((row['repo'], row['stage']), (self.place, 'journey'))
        self.assertNotIn('Перенёс в', self.events())
        self.assertFalse(row['data'].get('moved'))

    def test_explicit_destination(self):
        task = self.stopped_review(summary='Это должно делаться в beta.')
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')

    def test_compatibility_is_not_a_dispute(self):
        task = self.stopped_after_plans('Уточните план.', 'Проверьте, что buenos работает с padel-director.',
                                       ROUNDS_OVER.replace('{0}', '3'))
        self.turn(1)
        self.assertNotIn('rechecked', self.state(task)['data'])

    def test_empty_build_ignores_superseded_plan_return(self):
        task = self.stopped_after_plans('Доработайте план для padel-director.', 'Уточните план.',
                                       'Агент не смог ничего изменить. Что делать дальше?\nНет изменений')
        self.turn(2)
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_empty_build_with_only_builder_explanation(self):
        task = self.stopped_after_plans('Уточните план.', 'Нет расчёта.',
                                       'Агент не смог ничего изменить. Что делать дальше?\nРасчёт нужно реализовать в padel-director.')
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')

    def test_empty_build_without_other_repository_waits(self):
        task = self.stopped_after_plans('Уточните план.', 'Нет расчёта.',
                                       'Агент не смог ничего изменить. Что делать дальше?\nНет доступа к buenos.')
        self.turn(1)
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_incidental_reference_does_not_remove_a_stuck_question(self):
        task = self.stopped_review(summary='Пример уже есть в beta, проверьте совместимость', question='What should change?')
        data = self.state(task)['data']
        self.control.store.update('tasks', task, data={**data, 'stuck': True})
        self.turn(1)
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_stuck_buttons_clear_only_for_a_repository_dispute(self):
        task = self.stopped_review()
        row = self.state(task)
        row['data'].update(stuck=True, sent={'code_review': 4})
        self.control.unsettled(row, BAD)
        self.assertEqual(self.state(task)['data']['choice'], 'stuck')
        self.turn(1)
        row = self.state(task)
        self.assertEqual((row['stage'], row['state']), ('place', 'running'))
        self.assertTrue(row['data']['rechecked'])
        self.assertFalse(row['data'].get('choice'))
        self.assertFalse(row['data'].get('stuck'))

    def test_unrelated_fault_keeps_both_buttons(self):
        task = self.stopped_review(summary='Check compatibility with beta')
        row = self.state(task)
        row['data'].update(stuck=True, sent={'code_review': 4})
        self.control.unsettled(row, BAD)
        before = self.state(task)
        self.control.answered_by_itself()
        self.assertEqual(self.state(task), before)

    def test_only_the_latest_return_counts(self):
        task = self.stopped_review()
        for stage in ('checks', 'show', 'commit', 'ship', 'code_review'):
            with self.subTest(stage=stage):
                run = self.control.store.add('runs', task=task, stage=stage, round=2, agent='', model='', started=1,
                                             state='failed' if stage == 'ship' else 'changes', report=BAD)
                self.control.answered_by_itself()
                row = self.state(task)
                self.assertEqual(row['stage'], 'build')
                self.assertNotIn('rechecked', row['data'])
                self.control.store.update('runs', run, state='ok')
                self.control.ask(row, ROUNDS_OVER.replace('{0}', '3'))

    def test_same_choice_reruns_checks_with_the_code_and_answers(self):
        task = self.stopped_review()
        old = self.state(task)['data']
        self.turn(2)
        row = self.state(task)
        self.assertEqual((row['stage'], row['data']['tree'], row['data']['answers']), ('checks', old['tree'], old['answers']))
        self.assertEqual((Path(old['tree']) / 'a.txt').read_text(), 'round 1\n')
        self.assertIn('Wrong repository, use beta', self.briefs('place', task)[-1])
        self.assertIn(BAD['notes'][0], self.briefs('place', task)[-1])
        self.assertIn('Продолжаю сам: Fix it', self.events())
        self.control.ask({**row, 'stage': 'build'}, ROUNDS_OVER.replace('{0}', '3'))
        self.control.looked_back = False
        self.turn(2)
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_changed_choice_parks_the_code_even_across_a_stop(self):
        task = self.stopped_review('journey_review')
        self.answers['place'] = [{'summary': 'there', 'repo': self.beta}]
        self.turn(1)
        with patch.object(self.control, 'reroute', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.control.tick()
        self.assertEqual(self.state(task)['data']['leaving'], self.beta)
        self.turn()
        self.assertEqual((self.state(task)['repo'], self.state(task)['state']), (self.beta, 'done'))
        self.assertEqual(self.git('show', f'refs/deckaway/parked/{task}:a.txt'), 'round 1\n')

    def test_fixed_choice_limits_and_closed_tasks_are_left_alone(self):
        task = self.stopped_review()
        old = self.state(task)['data']
        for state, extra in [('done', {}), ('cancelled', {}), ('asks', {'fixed': True}), ('asks', {'choice': 'limit'}), ('asks', {'choice': 'place'}),
                             ('asks', {'choice': 'local'}), ('asks', {'choice': 'merge'})]:
            self.control.store.update('tasks', task, state=state, data={**old, **extra})
            before = self.state(task)
            self.control.answered_by_itself()
            self.assertEqual(self.state(task), before)

    def test_owner_answer_before_start_wins(self):
        task = self.stopped_review()
        self.control.resolve(self.state(task), 'Use the current repository', [])
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'build')
        self.assertNotIn('rechecked', self.state(task)['data'])

    def test_addition_during_search_requires_a_new_plan(self):
        task = self.stopped_review()
        self.turn(1)
        self.control.add(self.state(task), 'Also add a title')
        self.turn(5)
        self.assertIn('Also add a title', self.briefs('architecture', task)[-1])
        self.assertTrue(self.state(task)['data'].get('aside'))

    def test_pool_move_survives_a_stop(self):
        tree = self.repo / '.trees/w1'
        (self.repo / '.git/info/exclude').write_text('.trees\n')
        self.git('worktree', 'add', '-q', '-b', 'w1', str(tree))
        self.control.add_repo({'id': self.place, 'settings': {'trees': ['.trees/w1'], 'base': 'main'}})
        self.test_changed_choice_parks_the_code_even_across_a_stop()
        self.assertEqual(self.git('status', '--porcelain', at=tree), '')

    def test_plan_and_question_agree(self):
        task = self.stopped_review('arch_review', 'Доработайте план для beta.', 'Перенести задачу в beta?')
        self.turn(1)
        self.assertEqual(self.state(task)['stage'], 'place')

    def test_dependency_is_not_a_dispute(self):
        task = self.stopped_review('arch_review', 'Check compatibility with beta', 'Which repository owns beta?')
        self.turn(2)
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_product_question_stays_open(self):
        task = self.stopped_review('arch_review', question='What color in beta?')
        self.turn(2)
        self.assertEqual(self.state(task)['state'], 'asks')


class EarlierQuestionsTest(RolloutCase):
    def asked(self, question):
        task = self.wish()
        self.until('code_review')
        self.control.ask({**self.state(task), 'stage': 'build'}, question)
        self.stages.clear()
        self.control.looked_back = False
        return task

    def test_a_question_about_three_rounds_answers_itself(self):
        task = self.asked(ROUNDS_OVER.replace('{0}', '3'))
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names()[0]), ('done', 'build'))

    def test_a_question_with_the_notes_of_a_fifth_review_answers_itself(self):
        words = NOT_PASSED.replace('{0}', '4') + '\nRename x'
        self.assertTrue(self.control.over_notes({'question': words, 'sent': {'code_review': 5}}))
        self.assertFalse(self.control.over_notes({'question': words, 'sent': {'checks': 5}}))
        self.assertFalse(self.control.over_notes({'question': 'Which colour?', 'sent': {'code_review': 5}}))

    def test_a_question_about_nothing_changed_goes_to_the_architect(self):
        task = self.asked(EMPTY)
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names()[0]), ('done', 'architecture'))

    def test_any_other_question_waits(self):
        task = self.asked('Which club?')
        self.turn(5)
        self.assertEqual((self.state(task)['state'], self.names()), ('asks', []))


if __name__ == '__main__':
    unittest.main()
