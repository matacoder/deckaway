"""Which repository a task goes to, a move to another one, and the owner's buttons beside an addition."""
from pathlib import Path
import sys
import subprocess
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from integrations.controller_routing import number  # noqa: E402
from test_controller import OK, PLAN, ControllerCase  # noqa: E402

SMALL = {**PLAN, 'size': 'S', 'ui': False}


def found(repo, **more):
    return {'summary': 'found it', 'repo': repo, 'fits': [], 'question': '', **more}


class TalkCase(ControllerCase):
    def setUp(self):
        super().setUp()
        self.answers['architecture'] = [SMALL]

    def attach(self, title):
        folder = self.control.drafts(self.project)
        folder.mkdir(parents=True, exist_ok=True)
        stored = f'{len(list(folder.iterdir())):032x}--shot.png'
        (folder / stored).write_bytes(b'picture')
        return {'attachment': stored, 'name': title}

    def talk(self, text, report, attachments=()):
        """One message of the owner and what the model of the conversation answers; -> its brief."""
        briefs = []
        self.control.quick = lambda project, ask, states, readers: briefs.append(self.asked(ask)) or ({'reply': 'On it', **report}, {'agent': 'claude', 'model': 'haiku'})
        with patch.object(threading.Thread, 'start'):
            self.control.say({'project': self.project, 'text': text, 'attachments': list(attachments)})
        self.control.think(self.control.store.one('projects', self.project))
        return briefs[0]

    def wish(self, title='Fix it', **more):
        self.talk('please fix it', {'tasks': [{'title': title, 'body': 'b', 'kind': 'code', **more}]})
        return self.tasks()[-1]['id']

    def tasks(self):
        return self.control.store.rows('SELECT * FROM tasks ORDER BY id')

    def shown(self, task):
        return next((one for one in self.control.payload(self.project)['tasks'] if one['id'] == task), None)

    def events(self):
        return [m['text'] for m in self.control.payload(self.project)['messages'] if m['who'] == 'event']

    def briefs(self, stage, task):
        rows = self.control.store.rows('SELECT id FROM runs WHERE stage=? AND task=? ORDER BY id', stage, task)
        return [self.control.runs.text(row['id'], 'in') for row in rows]

    def until(self, stage, task):
        for _ in range(40):
            if self.briefs(stage, task):
                return
            self.control.tick()
        self.fail(f'{stage} never began')

    def press(self, task, what, **more):
        return self.control.act({'id': task, 'do': what, **more})


class OneRepositoryTest(TalkCase):
    def test_a_project_with_one_repository_has_no_extra_step(self):
        brief = self.talk('fix it', {'tasks': [{'title': 'Fix it', 'body': 'b', 'repo': 'nowhere', 'kind': 'code'}]})
        self.assertNotIn('"repo"', brief)
        self.assertEqual(self.events(), ['Беру в работу: repo · Fix it'])
        self.turn()
        self.assertEqual((self.state(1)['state'], self.names()[0]), ('done', 'journey'))
        self.assertNotIn('elsewhere', self.briefs('journey', 1)[0])

    def test_wishes_between_ticks_use_the_last_known_limits(self):
        self.wish('one')
        self.usage = {name: {'windows': [{'label': 'Gemini · week', 'percent': 100, 'secs': 604800,
                                          'resets_at': self.now + 3600}]}
                      for name in self.control.able('journey')}
        self.control.tick()
        self.assertIsNone(self.control.usage_read)
        self.wish('two')
        self.assertEqual(self.events(), ['Беру в работу: repo · one', 'В очереди: repo · two'])

    def test_a_number_is_read_as_models_write_it(self):
        self.assertEqual([number(value) for value in (3, '3', '#3', ' 3 ', 0, None, True, 'repo', '-1', [3])], [3, 3, 3, 3, 0, 0, 0, 0, 0, 0])

    def test_what_a_repository_holds_is_edited_apart_from_its_commands(self):
        self.control.add_repo({'id': self.place, 'about': ' The shop ' + 'x' * 400, 'settings': {'checks': 'true'}})
        self.control.add_repo({'id': self.place, 'settings': {'base': 'main'}})
        repo = self.control.store.one('repos', self.place)
        self.assertEqual((repo['note'][:9], len(repo['note']), repo['settings']['checks'], repo['settings']['base']), ('The shop ', 300, 'true', 'main'))


class RoutingCase(TalkCase):
    def setUp(self):
        super().setUp()
        self.other = self.root / 'beta'
        self.git('clone', '-q', str(self.repo), str(self.other), at=self.root)
        self.git('config', 'user.name', 'Owner', at=self.other)
        self.git('config', 'user.email', 'owner@example.test', at=self.other)
        # Routing tests keep release manual; discovery is covered separately.
        self.beta = self.control.add_repo({'project': self.project, 'path': str(self.other), 'settings': {'ship': 'true'}})['id']

    def has_branch(self, repo, task):
        return bool(self.git('branch', '--list', f'deckaway/task-{task}', at=repo).strip())


class PlaceTest(RoutingCase):
    def test_the_repository_is_found_by_looking_into_them(self):
        self.answers['place'] = [found(self.beta)]
        task = self.wish()
        self.assertEqual((self.state(task)['stage'], self.events()), ('place', []))
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo'], self.names()[:2]), ('done', self.beta, ['place', 'journey']))
        self.assertEqual((self.has_branch(self.repo, task), self.has_branch(self.other, task)), (False, True))
        self.assertEqual(self.events()[0], 'Беру в работу: beta · Fix it')
        brief = self.briefs('place', task)[0]
        for words in (str(self.repo), str(self.other), 'please fix it'):
            self.assertIn(words, brief)

    def test_an_unclear_place_is_asked_and_never_guessed(self):
        self.answers['place'] = [found(0, fits=[self.beta, 99, 'x', self.beta], question='Both have it. Where?')]
        task = self.wish()
        self.turn()
        shown = self.shown(task)
        self.assertEqual((shown['state'], shown['choice'], shown['question'], shown['candidates'], shown['ships']), ('asks', 'place', 'Both have it. Where?', [self.beta], False))
        self.assertEqual((self.names(), [text for text in self.events() if text.startswith('Беру')]), (['place'], []))
        foreign = self.control.store.add('repos', project=self.control.save_project({'name': 'Foreign'})['id'], name='x', deck='', path='/x', note='', settings={})
        for wrong in (foreign, 99, None, str(self.beta)):
            with self.assertRaises(ValueError):
                self.press(task, 'place', repo=wrong)
        self.press(task, 'place', repo=self.place)  # Also the one that stood in for it until now.
        with self.assertRaises(ValueError):
            self.press(task, 'place', repo=self.beta)
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo']), ('done', self.place))
        self.assertNotIn('Is it the right repository?', self.briefs('journey', task)[0])

    def test_a_search_that_fails_asks_with_the_same_buttons(self):
        self.answers['place'] = [None]
        task = self.wish()
        self.turn()
        self.assertEqual((self.shown(task)['state'], self.shown(task)['choice'], self.names().count('place')), ('asks', 'place', 3))

    def test_a_repository_of_another_computer_is_named(self):
        far = self.control.store.add('repos', project=self.project, name='far', deck='d1', path='/far', note='', settings={})
        self.answers['place'] = [found(far)]
        task = self.wish()
        self.turn()
        self.assertIn('Это в far,', self.shown(task)['question'])
        self.assertEqual(self.shown(task)['candidates'], [])
        with self.assertRaises(ValueError):
            self.press(task, 'place', repo=far)

    def test_files_from_request_addition_and_card_survive_placement(self):
        self.answers['place'] = [found(0, question='Where?'), found(self.beta)]
        self.talk('fix', {'tasks': [{'title': 'Fix'}]}, [self.attach('first.png')])
        self.talk('and this', {'additions': [{'task': 1, 'text': 'also'}]}, [self.attach('second.png')])
        self.turn(3)
        self.press(1, 'answer', text='shop', attachments=[self.attach('third.png')])
        self.turn()
        self.assertEqual(self.state(1)['repo'], self.beta)
        paths = self.control.paths(self.state(1)['data'])
        self.assertEqual({name for name, _ in paths}, {'first.png', 'second.png', 'third.png'})
        for _, path in paths:
            self.assertTrue(path.is_file())
            for stage in ('place', 'journey'):
                self.assertIn(str(path), self.briefs(stage, 1)[-1])

    def test_words_instead_of_a_button_are_looked_at_and_then_final(self):
        self.answers['place'] = [found(0, question='Where?'), found(self.beta)]
        task = self.wish()
        self.turn(3)
        self.press(task, 'answer', text='the one with the shop')
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo'], self.state(task)['data']['fixed']), ('done', self.beta, True))
        self.assertIn('the one with the shop', self.briefs('place', task)[1])
        self.assertNotIn('Is it the right repository?', self.briefs('journey', task)[0])

    def test_the_words_may_come_in_the_conversation_too(self):
        self.answers['place'] = [found(0, question='Where?'), found(self.beta)]
        task = self.wish()
        self.turn(3)
        brief = self.talk('the one with the shop', {'answers': [{'task': task, 'text': 'the one with the shop'}]})
        self.assertIn('repository not chosen yet, takes additions]', brief)
        self.assertIn("waits for the owner's answer to: Where?", brief)
        self.assertIn('Ответ передан задаче „Fix it“: the one with the shop', self.events())
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo'], self.state(task)['data']['fixed']), ('done', self.beta, True))

    def test_the_search_waits_for_a_pause_and_does_not_count_for_the_pace(self):
        self.answers['place'] = [found(self.beta)]
        self.control.save_project({'id': self.project, 'settings': {'paused': True}})
        task = self.wish(queue=True)
        self.now += 121
        self.turn(3)
        self.assertEqual(self.names(), [])
        self.control.save_project({'id': self.project, 'settings': {'paused': False}})
        self.turn(2)
        self.assertEqual((self.state(task)['state'], self.state(task)['stage'], self.state(task)['started']), ('running', 'journey', self.now))
        self.assertEqual(self.control.payload(self.project)['waits'], '')
        self.turn(1)
        self.assertEqual((self.state(task)['state'], self.state(task)['started']), ('running', self.now))


class MoveTest(RoutingCase):
    def away(self, repo):
        return {**OK, 'elsewhere': str(repo), 'elsewhere_why': 'The screen is there'}

    def test_reviews_see_the_selected_repository_and_respect_the_owner(self):
        self.answers.update(place=[found(self.place)], architecture=[{**PLAN, 'ui': False}])
        task = self.wish()
        self.until('arch_review', task)
        for stage in ('arch_review', 'code_review', 'journey_review'):
            row = self.state(task)
            for fixed in (False, True):
                row['data']['fixed'] = fixed
                words = self.control.brief(stage, row, self.control.store.one('repos', self.place), {'memory': ''})
                self.assertIn('repo, in the current folder', words)
                self.assertEqual('beta' in words, not fixed)
                self.assertEqual('"elsewhere"' in words, not fixed)
                self.assertEqual('choice is final' in words, fixed)

    def test_code_review_waits_for_a_button_and_retries_in_place(self):
        self.review_choice('code_review')

    def test_journey_review_waits_for_a_button_and_retries_in_place(self):
        self.review_choice('journey_review')

    def test_written_choice_returns_to_planning_with_new_requirements(self):
        self.answers['place'] = [found(self.place), found(self.place)]
        self.answers['code_review'] = [self.away(self.beta)]
        task = self.wish()
        self.turn()
        self.press(task, 'answer', text='Stay here and add a filter')
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(len(self.briefs('architecture', task)), 2)
        self.assertIn('add a filter', self.briefs('architecture', task)[-1])

    def review_choice(self, stage):
        self.answers['place'] = [found(self.place)]
        self.answers[stage] = [{**self.away(self.beta), 'verdict': 'changes'}, self.away(self.beta)]
        task = self.wish()
        self.turn()
        self.assertEqual(self.shown(task)['choice'], 'place')
        tree = self.state(task)['data']['tree']
        self.press(task, 'place', repo=self.place)
        self.assertEqual(self.state(task)['data']['tree'], tree)
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names().count(stage), self.names().count('build')), ('done', 2, 1))

    def test_a_wrong_repository_is_left_once_by_itself_and_then_the_owner_decides(self):
        self.answers.update(place=[found(self.place)], journey=[self.away(self.beta), self.away(self.place)])
        self.talk('fix it', {'tasks': [{'title': 'Fix it'}]}, [self.attach('a.png')])
        self.turn()
        self.assertIn('Перенёс в beta: The screen is there', self.events())
        self.assertEqual((self.has_branch(self.repo, 1), self.state(1)['repo'], self.names()), (False, self.beta, ['place', 'journey', 'journey']))
        self.assertEqual((self.shown(1)['state'], self.shown(1)['choice'], self.shown(1)['candidates']), ('asks', 'place', [self.place]))
        self.assertEqual([file['name'] for file in self.state(1)['data']['files']], ['a.png'])
        self.press(1, 'place', repo=self.beta)  # The same one: it goes on in its tree and is not asked again.
        self.turn()
        self.assertEqual((self.state(1)['state'], self.state(1)['repo'], self.names().count('journey')), ('done', self.beta, 3))
        self.assertNotIn('Is it the right repository?', self.briefs('journey', 1)[-1])

    def test_a_task_that_fits_nowhere_is_asked_and_may_return_to_a_repository_it_left(self):
        self.answers.update(place=[found(self.place)], journey=[self.away(self.beta), self.away('none'), OK])
        task = self.wish()
        self.turn()
        self.assertEqual((self.shown(task)['choice'], self.shown(task)['candidates']), ('place', []))
        self.press(task, 'place', repo=self.place)
        self.turn()
        self.assertEqual((self.state(task)['state'], self.has_branch(self.repo, task), self.has_branch(self.other, task)), ('done', True, False))
        self.assertIn('repo', [answer['answer'] for answer in self.state(task)['data']['answers']])

    def test_an_answer_without_a_real_repository_moves_nothing(self):
        self.answers.update(place=[found(self.place)], journey=[self.away(99)], architecture=[{**SMALL, 'elsewhere': str(self.place)}])
        task = self.wish()
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo'], self.names().count('journey')), ('done', self.place, 1))

    def test_a_fixed_tree_is_left_clean_and_what_was_written_stays_reachable(self):
        tree = self.repo / '.trees/w1'
        (self.repo / '.git/info/exclude').write_text('.trees\n')
        self.git('worktree', 'add', '-q', '-b', 'w1', str(tree))
        self.control.add_repo({'id': self.place, 'settings': {'trees': ['.trees/w1'], 'base': 'main'}})
        self.answers.update(place=[found(self.place)], journey=[self.away(self.beta), OK])
        task = self.wish()
        self.until('journey', task)
        self.assertEqual(self.state(task)['data']['tree'], str(tree))
        (tree / 'junk.txt').write_text('left here')
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo']), ('done', self.beta))
        self.assertEqual((self.git('status', '--porcelain', at=tree), tree.exists()), ('', True))
        self.assertEqual(self.git('show', f'refs/deckaway/parked/{task}:junk.txt'), 'left here')


class AddTest(RoutingCase):
    """Additions themselves are in test_controller_additions.py; here is what they mean for the repository."""

    def add(self, task, *attachments):
        self.talk('also a red one', {'additions': [{'task': f'#{task}', 'text': 'also a red one'}]}, attachments)

    def test_clarification_carries_an_unassigned_picture_into_an_addition(self):
        task = self.wish()
        self.talk('Another one', {'reply': 'Which colour?', 'waits': True}, [self.attach('example.png')])
        self.add(task)
        files = self.state(task)['data']['added'][0]['files']
        self.assertEqual([file['name'] for file in files], ['example.png'])

    def test_words_during_the_search_begin_it_again_and_reach_it(self):
        self.answers['place'] = [found(self.beta)]
        task = self.wish()
        self.until('place', task)
        self.add(task, self.attach('red.png'))
        self.turn()
        searches = self.briefs('place', task)
        self.assertEqual((len(self.tasks()), len(searches), self.state(task)['state'], self.state(task)['repo']), (1, 2, 'done', self.beta))
        self.assertNotIn('also a red one', searches[0])
        self.assertIn('1. also a red one (attached: red.png)', searches[1])
        self.assertIn('1. also a red one', self.briefs('build', task)[0])

    def test_what_comes_too_late_is_a_new_task_whose_place_is_looked_for(self):
        task = self.control.add_task(self.project, self.place, 'Make it blue', now=True)
        self.until('commit', task)
        self.add(task)
        self.assertEqual((len(self.tasks()), self.tasks()[-1]['stage'], self.state(task)['data'].get('added')), (2, 'place', None))

    def test_code_put_aside_never_moves_by_itself_and_is_kept_when_the_owner_moves_the_task(self):
        self.answers['architecture'] = [SMALL, {**SMALL, 'elsewhere': str(self.beta), 'elsewhere_why': 'The red one is there'}]
        task = self.control.add_task(self.project, self.place, 'Make it blue', now=True)
        self.until('code_review', task)
        self.add(task)
        self.turn(6)
        self.assertEqual((self.shown(task)['state'], self.shown(task)['choice'], self.shown(task)['candidates']), ('asks', 'place', [self.beta]))
        self.press(task, 'place', repo=self.beta)
        self.assertEqual(self.git('show', f'refs/deckaway/parked/{task}:a.txt'), 'round 1\n')
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['repo'], self.has_branch(self.repo, task)), ('done', self.beta, False))
        self.assertNotIn('is back in the working tree', self.briefs('build', task)[-1])
        self.assertIn('1. also a red one', self.briefs('build', task)[-1])


class MergeTest(RoutingCase):
    def doubt(self):
        self.answers['place'] = [found(self.beta)]
        task = self.control.add_task(self.project, self.place, 'Make it blue', now=True)
        self.until('journey', task)
        self.talk('red', {'unsure': [{'task': task, 'title': 'Red', 'body': 'red'}]})
        return task, self.tasks()[-1]['id']

    def test_a_doubt_is_asked_and_joins_the_earlier_task_on_a_tap(self):
        task, card = self.doubt()
        shown = self.shown(card)
        self.assertEqual((shown['state'], shown['choice'], shown['like']), ('asks', 'merge', {'id': task, 'title': 'Make it blue', 'open': True}))
        self.press(card, 'merge')
        self.assertIsNone(self.shown(card))
        self.assertEqual([item['text'] for item in self.shown(task)['added']], ['red'])
        for again in ('merge', 'new'):
            with self.assertRaises(ValueError):
                self.press(card, again)

    def tapped_in_telegram(self, what):
        task, card = self.doubt()
        question = next(one for one in self.control.questions() if one['task_id'] == card)
        self.assertEqual((question['actions'], question['free']), (['merge', 'new'], False))
        with self.assertRaises(ValueError):
            self.control.take_answer({'question': question['name'], 'do': 'text', 'text': 'yes'})
        self.control.take_answer({'question': question['name'], 'do': what})
        return self.state(card)['state'], len(self.state(task)['data'].get('added', []))

    def test_a_doubt_joins_the_earlier_task_from_telegram(self):
        self.assertEqual(self.tapped_in_telegram('merge'), ('cancelled', 1))

    def test_a_doubt_becomes_a_task_of_its_own_from_telegram(self):
        self.assertEqual(self.tapped_in_telegram('new'), ('queued', 0))

    def test_a_question_about_the_place_is_answered_in_words_from_telegram(self):
        self.answers['place'] = [found(0, question='Where?'), found(self.beta)]
        task = self.wish()
        self.turn()
        question = next(one for one in self.control.questions() if one['task_id'] == task)
        self.assertEqual((question['text'], question['actions'], question['free']), ('Where?', [], True))
        self.control.take_answer({'question': question['name'], 'do': 'text', 'text': 'in beta'})
        self.turn(60)
        self.assertEqual((self.state(task)['state'], self.state(task)['repo']), ('done', self.beta))

    def test_a_doubt_becomes_a_task_of_its_own(self):
        task, card = self.doubt()
        self.press(card, 'new')
        self.turn(60)
        self.assertEqual((self.state(card)['state'], self.state(card)['repo'], self.state(task)['data'].get('added')), ('done', self.beta, None))

    def test_a_card_that_asks_takes_no_words_itself_and_a_doubt_about_no_task_is_a_wish(self):
        _, card = self.doubt()
        self.talk('also green', {'answers': [{'task': card, 'text': 'the first'}], 'unsure': [{'task': 99, 'title': 'Green'}]})
        self.assertEqual((self.shown(card)['choice'], self.shown(card)['added']), ('merge', []))
        self.assertIn('Ответ не передан', '\n'.join(m['text'] for m in self.control.payload(self.project)['messages']))
        self.assertEqual((self.tasks()[-1]['title'], self.tasks()[-1]['state'], self.tasks()[-1]['stage']), ('Green', 'queued', 'place'))

    def test_a_task_finished_meanwhile_cannot_be_added_to(self):
        task, card = self.doubt()
        self.turn()
        self.assertEqual((self.state(task)['state'], self.shown(card)['like']['open']), ('done', False))
        with self.assertRaisesRegex(ValueError, 'уже закончена'):
            self.press(card, 'merge')
        self.assertEqual(self.state(card)['state'], 'asks')


class SplitTest(RoutingCase):
    def added(self, stage):
        self.answers['place'] = [found(self.beta)]
        task = self.control.add_task(self.project, self.place, 'Make it blue', now=True)
        self.until('journey', task)
        self.talk('red', {'additions': [{'task': task, 'text': 'a red one'}]})
        self.until(stage, task)
        return task

    def test_a_part_leaves_an_open_task_and_its_code(self):
        task = self.added('build')
        self.press(task, 'split', added=1)
        with self.assertRaises(ValueError):
            self.press(task, 'split', added=1)
        self.assertEqual((len(self.tasks()), self.tasks()[-1]['stage'], self.shown(task)['added']), (2, 'place', []))
        self.turn(60)
        builds = self.briefs('build', task)
        self.assertEqual((self.state(task)['state'], len(builds)), ('done', 2))
        self.assertIn('take it out:\n- a red one', builds[1])

    def test_a_finished_task_stays_as_it_is(self):
        task = self.added('commit')
        self.turn(3)
        before, code = self.state(task), self.git('rev-parse', f'deckaway/task-{task}')
        self.press(task, 'split', added=1)
        after = self.state(task)
        self.assertEqual(before['state'], 'done')
        for row in (before, after):
            row['data'].pop('added')
        self.assertEqual((after, self.git('rev-parse', f'deckaway/task-{task}')), (before, code))
        self.assertEqual((len(self.tasks()), self.tasks()[-1]['title'], self.shown(task)['added'][0]['split']), (2, 'a red one', True))
        with self.assertRaises(ValueError):
            self.press(task, 'split', added=1)
        self.turn(3)
        self.assertEqual(len(self.briefs('build', task)), 1)


class FolderTest(TalkCase):
    def setUp(self):
        super().setUp()
        self.project = self.control.save_project({'name': 'Мои заметки'})['id']
        self.control.projects = lambda: str(self.root)

    def test_computer_and_conversation_do_not_create_a_folder(self):
        self.talk('Docker', {'reply': '', 'tasks': [{'title': 'Docker', 'kind': 'computer'}]}, [self.attach('image.png')])
        self.assertFalse(self.tasks())
        self.assertFalse(self.control.repos_of(self.project))
        page = self.control.payload(self.project)
        self.assertTrue(page['folders'])
        self.assertTrue(page['messages'][0]['files'])
        self.assertIn('не удалялось', page['messages'][-1]['text'])

    def test_machine_requests_get_one_program_reply(self):
        self.talk('Docker, disk', {'tasks': [{'title': title, 'kind': 'computer'} for title in ('Docker', 'Disk')]})
        replies = [m['text'] for m in self.control.payload(self.project)['messages'] if m['who'] == 'controller']
        self.assertEqual(len(replies), 1)
        self.assertIn('не удалялось', replies[0])

    def test_metadata_and_existing_excludes_survive_save(self):
        from integrations import controller_folder, controller_prepare, controller_briefs
        task = self.wish('Notes', kind='files')
        self.until('build', task)
        repo = self.control.folder(self.project)
        path = Path(repo['path'])
        exclude = path / '.git/info/exclude'
        exclude.write_text('custom')
        for name in ('.DS_Store', '._notes', 'Thumbs.db', 'desktop.ini'):
            (path / name).touch()
        for _ in range(2):
            controller_folder.prepare(self.control.store, repo, self.root)
        self.assertEqual(exclude.read_text().splitlines(), ['custom', '.DS_Store', '._*', 'Thumbs.db', 'desktop.ini'])
        self.assertNotIn(str(path), [r['path'] for r in controller_prepare.found(self.root)])
        self.assertIn('personal project folder', controller_briefs.places([repo]))
        with self.assertRaises(ValueError):
            self.control.add_repo({'project': self.project, 'path': str(path)})
        self.turn(18)
        self.assertTrue(self.state(task)['data']['shipped'])
        self.assertTrue((path / '.DS_Store').exists())

    def test_recreate_moved_folder_without_exclusive_rename(self):
        import errno
        from integrations import controller_folder
        repo = self.control.folder(self.project)
        controller_folder.prepare(self.control.store, repo, self.root)
        path = Path(repo['path'])
        moved = path.rename(self.root / 'moved')
        (moved / 'mine').write_text('mine')
        with patch.object(controller_folder, 'rename_exclusive', side_effect=OSError(errno.ENOTSUP, 'unsupported')):
            controller_folder.prepare(self.control.store, repo, self.root)
            with self.assertRaises(FileExistsError):
                controller_folder.publish(path, moved)
        self.assertTrue(controller_folder.owned(path, repo['own']))
        self.assertEqual((moved / 'mine').read_text(), 'mine')

    def test_unknown_stops_at_place(self):
        task = self.control.new_task(self.project, 'Docker', now=True)
        self.answers['place'] = [found(0, kind='computer')]
        self.turn(4)
        self.assertEqual(self.names(), ['place'])
        self.assertEqual(self.state(task)['state'], 'cancelled')
        self.assertFalse((self.root / 'Мои заметки').exists())

    def test_code_waits_for_a_real_repository(self):
        task = self.wish('Dockerfile')
        self.assertEqual(self.shown(task)['choice'], 'place')
        repo = self.control.add_repo({'project': self.project, 'path': str(self.repo)})['id']
        self.press(task, 'place', repo=repo)
        self.assertEqual(self.state(self.wish('Dockerfile'))['repo'], repo)

    def test_files_are_saved_once_beside_an_existing_directory(self):
        other = self.root / 'Мои заметки'
        other.mkdir()
        task = self.wish('Write notes', kind='files')
        self.turn(22)
        self.assertTrue(self.state(task)['data'].get('shipped'), self.state(task))
        folder, = self.control.payload(self.project)['repos']
        path = Path(folder['path'])
        self.assertTrue(folder['ready'])
        self.assertEqual(path.name, 'Мои заметки (2)')
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual((path / 'a.txt').read_text(), 'round 1\n')
        self.assertEqual(self.git('status', '--porcelain', at=path), '')
        self.assertEqual(self.git('rev-parse', 'main', at=path), self.git('rev-parse', f'deckaway/task-{task}', at=path))
        self.assertEqual(self.state(self.wish('More', kind='files'))['repo'], folder['id'])
        self.assertNotIn('rollout', self.names())

    def test_retry_creation_without_losing_task(self):
        with patch('integrations.controller_folder.publish', side_effect=PermissionError('denied')):
            task = self.wish('Notes', kind='files')
            self.turn(2)
        self.assertEqual(self.shown(task)['choice'], 'again')
        self.press(task, 'answer', text='retry')
        self.turn(2)
        self.assertIn('journey', self.names())

    def test_saving_refuses_dirty_index_busy_git_wrong_branch_and_foreign_marker(self):
        task = self.wish('Notes', kind='files')
        self.until('build', task)
        repo = self.control.repos_of(self.project)[0]
        path = Path(repo['path'])
        before = self.git('rev-parse', 'main', at=path)
        draft = path / 'draft'
        draft.write_text('mine')
        self.git('add', 'draft', at=path)
        self.turn(12)
        self.assertEqual(self.shown(task)['choice'], 'again')
        self.assertIn('draft', self.shown(task)['question'])
        self.assertIn('Перенесите', self.shown(task)['question'])
        self.assertEqual(self.git('show', ':draft', at=path), 'mine')
        self.assertEqual(self.git('rev-parse', 'main', at=path), before)
        self.git('restore', '--staged', 'draft', at=path)
        self.retry_save(repo, task, 78)
        draft.unlink()
        lock = path / '.git/index.lock'
        lock.touch()
        self.retry_save(repo, task, 78)
        lock.unlink()
        self.git('switch', '-c', 'other', at=path)
        self.retry_save(repo, task, 78)
        self.git('switch', 'main', at=path)
        self.git('config', 'deckaway.owner', 'foreign', at=path)
        self.retry_save(repo, task, 78)
        self.git('config', 'deckaway.owner', repo['own'], at=path)
        self.assertEqual(self.git('rev-parse', 'main', at=path), before)
        self.retry_save(repo, task, 0)
        self.press(task, 'answer', text='retry')
        self.turn(4)
        self.assertTrue(self.state(task)['data']['shipped'])

    def retry_save(self, repo, task, code):
        result = subprocess.run(['sh', '-c', repo['settings']['ship']], cwd=self.state(task)['data']['tree'], capture_output=True)
        self.assertEqual(result.returncode, code, result)

    def test_diverged_main_requests_refit(self):
        task = self.wish('Notes', kind='files')
        self.until('commit', task)
        repo = self.control.repos_of(self.project)[0]
        path = Path(repo['path'])
        self.git('commit', '--allow-empty', '-m', 'Owner update', at=path)
        self.retry_save(repo, task, 75)

    def test_watcher_stops_before_build_and_creates_no_directory(self):
        from integrations.controller_watch_store import decide
        proposal = self.control.store.add('proposals', project=self.project, name='watch', title='Docker', body='', mark='v1')
        decide(self.control, dict(project=self.project, id=proposal, mark='v1', do='approve'))
        self.answers['place'] = [found(0, kind='computer')]
        self.now += 300
        self.turn(4)
        self.assertEqual(self.names(), ['place'])
        self.assertEqual(self.tasks()[0]['state'], 'cancelled')
        self.assertFalse((self.root / 'Мои заметки').exists())

    def test_unrelated_repository_does_not_take_standalone_files(self):
        self.control.add_repo({'project': self.project, 'path': str(self.repo)})
        self.answers['place'] = [found(0, kind='files')]
        task = self.wish('Notes', kind='files')
        self.turn(4)
        self.assertTrue(self.control.store.one('repos', self.state(task)['repo'])['own'])
        self.assertTrue((self.root / 'Мои заметки').is_dir())

    def test_race_for_name_and_restart_after_publication(self):
        from integrations import controller_folder
        repo = self.control.folder(self.project)
        publish = controller_folder.publish

        def compete(source, path):
            path.mkdir()
            publish(source, path)

        with patch.object(controller_folder, 'publish', compete), self.assertRaises(FileExistsError):
            controller_folder.prepare(self.control.store, repo, self.root)
        self.assertEqual(list((self.root / 'Мои заметки').iterdir()), [])
        with patch.object(controller_folder, 'refresh', side_effect=InterruptedError), self.assertRaises(InterruptedError):
            controller_folder.prepare(self.control.store, self.control.folder(self.project), self.root)
        recovered = self.control.folder(self.project)
        controller_folder.prepare(self.control.store, recovered, self.root)
        self.assertEqual(Path(recovered['path']).name, 'Мои заметки (2)')
        self.assertEqual(len(self.control.repos_of(self.project)), 1)


    def test_computer_never_joins_an_open_task_and_split_rechecks_kind(self):
        task = self.wish('Notes', kind='files')
        self.talk('Docker', {'unsure': [{'task': task, 'kind': 'computer', 'title': 'Docker'}]})
        self.assertEqual(len(self.tasks()), 1)
        self.talk('Extra', {'additions': [{'task': task, 'text': 'Extra'}]})
        self.press(task, 'split', added=1)
        self.assertEqual(self.tasks()[-1]['stage'], 'place')
        self.talk('More', {'unsure': [{'task': task, 'kind': 'files', 'title': 'More'}]})
        self.press(self.tasks()[-1]['id'], 'new')
        self.assertEqual(self.tasks()[-1]['stage'], 'journey')
        self.assertEqual(len(self.control.repos_of(self.project)), 1)

    def test_manual_save_for_watcher_and_commands_cannot_be_overridden(self):
        from integrations.controller_watch_store import decide
        proposal = self.control.store.add('proposals', project=self.project, name='watch', title='Notes', body='', mark='v1')
        decide(self.control, dict(project=self.project, id=proposal, mark='v1', do='approve'))
        self.answers['place'] = [found(0, kind='files')]
        self.now += 300
        self.turn(25)
        task, = self.tasks()
        repo, = self.control.repos_of(self.project)
        path = Path(repo['path'])
        self.assertEqual(task['state'], 'done')
        self.assertFalse((path / 'a.txt').exists())
        self.control.add_repo({'id': repo['id'], 'about': 'Notes', 'settings': {'ship': 'false', 'checks': 'false'}})
        updated, = self.control.repos_of(self.project)
        self.assertEqual(updated['settings'], repo['settings'])
        self.assertEqual(updated['note'], 'Notes')
        self.press(task['id'], 'ship')
        self.turn(5)
        self.assertTrue((path / 'a.txt').exists())


if __name__ == '__main__':
    unittest.main()
