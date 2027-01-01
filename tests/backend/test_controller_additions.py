"""Messages that belong to a task already made: added to it at every stage, answered, taken out again, never lost or doubled."""
import contextlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from integrations import controller_briefs as briefs, controller_places as places  # noqa: E402
from integrations.controller_rules import takes  # noqa: E402
from integrations.controller_store import Store  # noqa: E402
from test_controller import OK, PLAN, ControllerCase  # noqa: E402


class AdditionCase(ControllerCase):
    def setUp(self):
        super().setUp()
        (self.repo / 'old.txt').write_text('old\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'second')
        self.answers['architecture'] = [PLAN]
        self.begun = []  # What the tree held whenever the building began.

    def run_stage(self, run, argv, tree, text, folders, given=None):
        building = self.control.store.one('runs', run)['stage'] == 'build'
        if building:
            self.begun.append(self.held(tree))
        super().run_stage(run, argv, tree, text, folders, given)
        if building:
            (Path(tree) / 'new.txt').write_text('new\n')
            (Path(tree) / 'old.txt').unlink(missing_ok=True)

    def held(self, tree):
        return {path.name: path.read_text() for path in Path(tree).iterdir() if path.is_file() and path.name != '.git'}

    def tree(self, task):
        return self.held(self.state(task)['data']['tree'])

    def talk(self, text, report, attachments=()):
        """One message of the owner and what the model of the conversation makes of it; -> its brief."""
        asked = []
        self.control.quick = lambda project, ask, states, readers: asked.append(self.asked(ask)) or (report, {'agent': 'claude', 'model': 'haiku'})
        with patch.object(threading.Thread, 'start'):
            self.control.say({'project': self.project, 'text': text, 'attachments': list(attachments)})
        self.control.think(self.control.store.one('projects', self.project))
        return asked[0]

    def add(self, task, text, **more):
        return self.talk(text, {'reply': '', 'additions': [{'task': task, 'text': text, **more}]})

    def attach(self, name='shot.png'):
        folder = self.control.drafts(self.project)
        folder.mkdir(parents=True, exist_ok=True)
        stored = f'{len(list(folder.iterdir())):032x}--shot.png'
        (folder / stored).write_bytes(b'picture')
        return {'attachment': stored, 'name': name}

    def wish(self, title='Reason of a refusal'):
        return self.control.add_task(self.project, self.place, title, 'Show why', now=True)

    def until(self, stage, times=1):
        """Goes on until this stage has begun for the `times`th time; it is not looked at yet."""
        for _ in range(80):
            if self.names().count(stage) >= times:
                return
            self.control.tick()
        self.fail(f'{stage} did not begin: {self.names()}')

    def brief_of(self, stage):
        return self.control.runs.text(self.control.store.rows('SELECT id FROM runs WHERE stage=? ORDER BY id DESC', stage)[0]['id'], 'in')

    def tasks(self):
        return self.control.store.rows('SELECT * FROM tasks ORDER BY id')

    def texts(self, task):
        return [(one['n'], one['text']) for one in self.state(task)['data'].get('added', [])]

    def said(self):
        return [message['text'] for message in self.control.payload(self.project)['messages']]


class SortingTest(AdditionCase):
    def test_related_messages_make_one_task_and_another_subject_its_own(self):
        self.talk('Show why', {'reply': 'On it', 'tasks': [{'title': 'Reason', 'body': 'Show why', 'repo': 'repo', 'queue': True}]})
        self.add(1, 'A button to pay again')
        brief = self.add(1, 'And a picture')
        self.assertIn('  asked for: Show why\n  addition 1: A button to pay again', brief)
        self.assertIn('[new] owner: And a picture', brief)
        self.assertIn('\nowner: A button to pay again', brief)
        self.talk('A list of the unpaid', {'reply': '', 'tasks': [{'title': 'Unpaid', 'body': 'A list', 'repo': 'repo', 'queue': True}]})
        self.assertEqual([task['title'] for task in self.tasks()], ['Reason', 'Unpaid'])
        self.assertEqual(self.texts(1), [(1, 'A button to pay again'), (2, 'And a picture')])
        self.assertIn('Добавлено к задаче „Reason“: And a picture', self.said())

    def test_one_message_may_add_to_a_task_and_begin_another_and_a_question_changes_nothing(self):
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.talk('Both', {'reply': '', 'additions': [{'task': f'#{task}', 'text': 'A button'}], 'tasks': [{'title': 'Unpaid', 'repo': 'repo', 'queue': True}]})
        before = self.tasks()
        self.assertEqual((len(before), self.texts(task)), (2, [(1, 'A button')]))
        self.talk('Make it blue', {'reply': 'Which of the two?', 'additions': [], 'tasks': []})
        self.assertEqual(self.tasks(), before)

    def test_the_same_words_again_change_nothing_and_a_new_title_is_told(self):
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.add(task, 'A button', retitle='Reason and a second try')
        self.add(task, 'A button')
        self.assertEqual((self.texts(task), self.state(task)['title']), ([(1, 'A button')], 'Reason and a second try'))
        self.assertIn('Теперь она называется „Reason and a second try“', '\n'.join(self.said()))
        self.assertIn('Это уже есть в задаче „Reason and a second try“', self.said())

    def test_a_mistaken_step_does_not_stop_the_others(self):
        self.talk('All', {'reply': '', 'separate': [{'task': 9, 'addition': 1}, 'x'], 'additions': [{'task': 99, 'text': 'No such task\nat all'}, {'task': 1}], 'answers': 'x',
                          'tasks': [{'title': 'Good', 'repo': 'repo', 'queue': True}]})
        self.assertEqual([task['title'] for task in self.tasks()], ['Good', 'No such task'])

    def test_an_open_task_is_never_pushed_out_by_newer_ones(self):
        self.control.add_task(self.project, self.place, 'The first', 'Its meaning')
        for number in range(35):
            self.control.store.add('tasks', project=self.project, repo=self.place, title=f'Old {number}', body='secret of the past', state='done', stage='commit',
                                   start_after=0, created=0, data={'shipped': number == 34})
        brief = self.talk('Hello', {'reply': 'Hello'})
        self.assertIn('takes additions] The first\n  asked for: Its meaning', brief)
        self.assertEqual((brief.count('] Old '), 'secret of the past' in brief), (30, False))
        self.assertIn('[done, released] Old 34', brief)
        self.assertIn('[done, not released: its work waits in the branch deckaway/task-35] Old 33', brief)

    def test_a_long_text_is_cut_for_the_conversation_only_and_says_so(self):
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.add(task, 'x' * 3000)
        self.assertIn('[cut here, 1000 more characters]', self.talk('Hello', {'reply': 'Hello'}))
        self.assertIn('x' * 3000, briefs.brief('journey', self.state(task), self.control.store.one('repos', self.place), '', 'en', {}))


class HeardTest(AdditionCase):
    def test_a_message_sent_meanwhile_is_new_once_and_the_earlier_one_no_more(self):
        asked = []

        def quick(project, ask, states, readers):
            asked.append(self.asked(ask))
            if len(asked) == 1:
                self.control.store.say(self.project, 'owner', 'second')
            return {'reply': 'ok'}, {'agent': 'claude', 'model': 'haiku'}
        self.control.quick = quick
        self.control.store.say(self.project, 'owner', 'first')
        self.control.think(self.control.store.one('projects', self.project))
        self.assertEqual(len(asked), 2)
        self.assertIn('[new] owner: first', asked[0])
        self.assertIn('[new] owner: second', asked[1])
        self.assertNotIn('[new] owner: first', asked[1])
        self.assertNotIn('[new] owner', self.talk_again())

    def talk_again(self):
        project = self.control.store.one('projects', self.project)
        messages = self.control.store.rows('SELECT * FROM messages ORDER BY id')
        return briefs.talk(project, [], [], messages, '', 'en', {}).split('## Conversation')[1]

    def test_without_an_answer_nothing_counts_as_heard_however_much_was_said(self):
        def nobody(*asked):
            raise RuntimeError
        self.control.quick = nobody
        for number in range(25):
            self.control.store.say(self.project, 'owner', f'wish {number}.')
        self.control.think(self.control.store.one('projects', self.project))
        self.assertEqual(self.control.store.one('projects', self.project)['heard'], 0)
        brief = self.talk('Again', {'reply': 'ok'})
        self.assertIn('[new] owner: wish 0.', brief)
        self.assertIn('[new] owner: Again', brief)

    def test_an_answer_from_a_card_is_marked_as_given(self):
        self.control.store.say(self.project, 'owner', 'The first one', 7)
        self.assertIn('owner (in the card of task #7, which already has it): The first one', self.talk('Hello', {'reply': 'Hello'}))

    def test_a_database_from_before_begins_after_the_controller_s_last_word(self):
        path = self.root / 'old.sqlite3'
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.executescript('CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, settings TEXT NOT NULL, created REAL NOT NULL);'
                             'CREATE TABLE messages (id INTEGER PRIMARY KEY, project INTEGER NOT NULL, who TEXT NOT NULL, text TEXT NOT NULL, task INTEGER, at REAL NOT NULL);'
                             "INSERT INTO projects VALUES (1, 'One', '{}', 1), (2, 'Silent', '{}', 1);"
                             "INSERT INTO messages (project, who, text, at) VALUES (1, 'owner', 'wish', 1), (1, 'event', 'On it', 2), (1, 'owner', 'not answered', 3);")
        for _ in range(2):  # Also when it is opened again.
            rows = Store(path).rows('SELECT id, name, heard FROM projects ORDER BY id')
        self.assertEqual([(row['name'], row['heard']) for row in rows], [('One', 2), ('Silent', 0)])
        self.assertEqual(len(Store(path).rows('SELECT * FROM messages')), 3)
        self.assertTrue(Store(path).mark())
        self.assertEqual(Store(path).mark(), Store(path).mark())


class StageTest(AdditionCase):
    CODE = {'a.txt': 'round 1\n', 'new.txt': 'new\n'}
    CLEAN = {'a.txt': 'one\n', 'old.txt': 'old\n'}

    def test_a_queued_task_begins_with_its_addition_and_at_once_when_asked(self):
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.control.tick()
        self.assertEqual(self.state(task)['state'], 'queued')
        self.add(task, 'A button, urgently', now=True)
        self.until('journey')
        self.assertIn('1. A button, urgently', self.brief_of('journey'))

    def test_the_first_look_begins_again_where_it_is(self):
        task = self.wish()
        self.until('journey')
        self.add(task, 'A button')
        self.until('journey', 2)
        self.assertEqual(self.names(), ['journey', 'journey'])
        self.assertIn('1. A button', self.brief_of('journey'))

    def test_a_card_being_opened_is_not_interrupted(self):
        self.control.add_repo({'id': self.place, 'settings': {'card': 'echo the card'}})
        task = self.wish()
        self.until('card')
        self.add(task, 'A button')
        self.until('journey')
        self.assertEqual((self.names(), self.killed), (['card', 'journey'], ['=ctl-1']))
        self.assertIn('1. A button', self.brief_of('journey'))

    def test_code_already_written_waits_for_the_new_plan_and_comes_back_whole(self):
        task = self.wish()
        self.until('code_review')
        self.add(task, 'A button')
        self.control.tick()
        outcome = self.control.store.rows("SELECT outcome FROM runs WHERE stage='build'")[0]['outcome']
        self.assertEqual((outcome['grade'], outcome['reason']), ('void', 'addition'))
        stopped = self.control.store.rows("SELECT * FROM runs WHERE stage='code_review'")[0]
        self.assertEqual((stopped['state'], stopped['report']['summary']), ('stopped', 'Пришло дополнение'))
        self.assertEqual((self.state(task)['stage'], self.tree(task)), ('architecture', self.CLEAN))
        self.assertEqual(self.state(task)['data']['shots'], {})
        self.until('architecture', 2)
        plan = self.brief_of('architecture')
        for word in ('1. A button', '## The plan before', '- plan: [\'a\']', '+round 1', '### journey'):
            self.assertIn(word, plan)
        for word in ('### arch_review', '### build', '### mockup'):  # They speak of the plan that is no more.
            self.assertNotIn(word, plan)
        self.until('build', 2)
        self.assertEqual(self.begun, [self.CLEAN, self.CODE])
        self.assertIn('is back in the working tree', self.brief_of('build'))
        self.turn()
        self.assertEqual((self.state(task)['state'], {run['round'] for run in self.control.store.rows('SELECT round FROM runs')}), ('done', {1}))
        self.assertEqual((self.names().count('mockup'), self.names().count('code_review'), self.names().count('journey_review')), (2, 2, 1))
        self.assertEqual(self.git('ls-tree', '-r', '--name-only', f'deckaway/task-{task}').split(), ['a.txt', 'new.txt'])

    def test_a_second_addition_loses_neither_the_code_nor_the_notes(self):
        self.answers['design_review'] = [{'verdict': 'changes', 'summary': 'gaps', 'notes': ['Card gap 7px']}, OK]
        task = self.wish()
        self.until('build', 2)
        self.add(task, 'One')
        self.until('mockup', 2)  # The designer has touched the project's own file meanwhile.
        kept = self.state(task)['data']['aside']
        self.add(task, 'Two')
        self.control.tick()
        self.assertEqual((self.state(task)['data']['aside'], self.tree(task)), (kept, self.CLEAN))
        self.until('architecture', 3)
        self.assertIn('+round 2', self.brief_of('architecture'))
        self.until('build', 3)
        self.assertEqual(self.begun[-1], {**self.CODE, 'a.txt': 'round 2\n'})
        built = self.brief_of('build')
        for word in ('Card gap 7px', '1. One\n2. Two'):
            self.assertIn(word, built)
        self.turn()
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['round']), ('done', 2))
        self.assertNotIn('aside', self.state(task)['data'])

    def test_a_new_plan_without_a_screen_leaves_no_pictures(self):
        self.answers['architecture'] = [PLAN, {**PLAN, 'ui': False}]
        task = self.wish()
        self.until('build')
        self.add(task, 'No page is needed')
        self.until('build', 2)
        self.assertEqual(self.state(task)['data']['shots'], {})

    def test_clarification_passes_the_original_file_to_the_waiting_task(self):
        self.answers['architecture'] = [{**PLAN, 'question': 'Which bank?'}]
        task = self.wish()
        for _ in range(6):
            self.control.tick()
        self.assertEqual(self.state(task)['state'], 'asks')
        self.talk('Here', {'reply': 'Which task?', 'waits': True}, [self.attach()])
        self.talk('The bank', {'answers': [{'task': task, 'text': 'Any'}]})
        self.assertEqual([path.read_bytes() for _, path in self.control.paths(self.state(task)['data'])], [b'picture'])

    def test_a_task_that_waits_keeps_its_question_and_is_planned_again_after_the_answer(self):
        self.answers['architecture'] = [{**PLAN, 'question': 'Which bank?'}, PLAN]
        task = self.wish()
        for _ in range(6):
            self.control.tick()
        self.add(task, 'A button')
        self.control.tick()
        self.assertEqual((self.state(task)['state'], self.state(task)['data']['question']), ('asks', 'Which bank?'))
        self.assertIn('Она всё ещё ждёт вашего ответа.', self.said()[-1])
        self.talk('Any', {'reply': '', 'answers': [{'task': task, 'text': 'Any'}]}, [self.attach()])
        self.turn()
        self.assertEqual((self.state(task)['state'], self.names().count('architecture')), ('done', 2))
        plan = self.brief_of('architecture')
        self.assertIn('1. A button', plan)
        self.assertIn('- Which bank?\n  Any (attached: shot.png)', plan)
        self.assertEqual([path.read_bytes() for _, path in self.control.paths(self.state(task)['data'])], [b'picture'])

    def test_a_cancelled_task_keeps_the_code_that_was_put_aside(self):
        tree = self.repo / '.trees/w1'
        (self.repo / '.git/info/exclude').write_text('.trees\n')
        self.git('worktree', 'add', '-q', '-b', 'w1', str(tree))
        self.control.add_repo({'id': self.place, 'settings': {'trees': ['.trees/w1'], 'base': 'main'}})
        task = self.wish()
        self.until('code_review')
        self.add(task, 'A button')
        self.until('mockup', 2)
        self.control.act({'id': task, 'do': 'stop'})
        self.assertEqual((self.held(tree), self.git('status', '--porcelain', at=tree)), (self.CLEAN, ''))
        self.assertEqual(self.git('ls-tree', '-r', '--name-only', f'refs/deckaway/parked/{task}').split(), ['a.txt', 'new.txt'])
        self.assertEqual(self.git('show', f'refs/deckaway/parked/{task}:a.txt'), 'round 1\n')

    def test_git_that_fails_asks_the_owner_and_loses_nothing(self):
        task = self.wish()
        self.until('code_review')
        self.add(task, 'A button')
        with patch.object(places, 'undo', side_effect=ValueError('git reset: busy')):
            for seconds in (0, 61, 301):  # Twice it is tried again by itself.
                self.now += seconds
                self.control.tick()
        self.assertEqual(self.state(task)['state'], 'asks')
        self.control.act({'id': task, 'do': 'answer', 'text': 'again'})
        self.until('build', 2)
        self.assertEqual(self.begun[-1], self.CODE)

    def test_a_run_is_over_before_its_files_are_put_aside(self):
        process = subprocess.Popen(['sh', '-c', 'sleep 30'], stdin=subprocess.DEVNULL, start_new_session=True)
        self.control.runs.tmux = lambda *arguments, check=True: f'cc-other 1\nctl-5 {process.pid}\n' if arguments[0] == 'list-panes' else ''
        self.control.runs.end(5, patience=0.4)
        self.assertEqual(process.wait(timeout=5), -9)


class LateTest(AdditionCase):
    def test_what_can_still_be_changed(self):
        task = {'state': 'running', 'stage': 'build', 'data': {}}
        self.assertTrue(takes(task))
        for closed in ({'stage': 'commit'}, {'stage': 'ship'}, {'state': 'done'}, {'state': 'cancelled'}, {'data': {'prepare': True}}, {'state': 'asks', 'stage': 'ship'}):
            self.assertFalse(takes({**task, **closed}), closed)

    def test_a_task_being_saved_is_left_alone_and_the_words_become_another(self):
        task = self.wish()
        self.until('commit')
        run = self.state(task)['data']['run']
        self.talk('And a button\nbelow', {'reply': '', 'additions': [{'task': task, 'text': 'And a button\nbelow'}]}, [self.attach()])
        self.assertNotIn(f'=ctl-{run}', self.killed)
        self.assertEqual(self.texts(task), [])
        other = self.tasks()[1]
        self.assertEqual((other['title'], [file['name'] for file in other['data']['files']]), ('And a button', ['shot.png']))
        self.assertIn(f'её работа в ветке deckaway/task-{task}', other['body'])
        told = next(text for text in self.said() if 'добавить уже нельзя' in text)
        self.assertIn('новая задача начнётся без неё', told)
        self.control.tick()
        self.assertEqual(self.state(task)['state'], 'done')

    def test_a_released_task_is_continued_without_the_warning(self):
        task = self.wish()
        self.turn()
        self.control.store.update('tasks', task, data={**self.state(task)['data'], 'shipped': True})
        self.add(task, 'A button', title='A second try')
        self.assertEqual(self.tasks()[1]['title'], 'A second try')
        self.assertNotIn('начнётся без неё', '\n'.join(self.said()))

    def test_an_answer_nobody_waits_for_is_added_or_said_to_be_lost(self):
        task = self.wish()
        self.until('journey')
        self.talk('Any', {'reply': '', 'answers': [{'task': task, 'text': 'Any bank'}]})
        self.assertEqual(self.texts(task), [(1, 'Any bank')])
        self.control.act({'id': task, 'do': 'stop'})
        self.talk('Any', {'reply': '', 'answers': [{'task': task, 'text': 'Any'}]})
        self.assertIn('Ответ не передан', self.said()[-1])
        self.assertEqual(len(self.tasks()), 1)


class SeparateTest(AdditionCase):
    def test_an_addition_leaves_for_a_task_of_its_own_with_its_files(self):
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.talk('A list', {'reply': '', 'additions': [{'task': task, 'text': 'A list'}]}, [self.attach('list.png')])
        self.add(task, 'A button')
        out = {'reply': '', 'separate': [{'task': task, 'addition': 1, 'title': 'The list'}]}
        self.talk('The list is another task', out)
        self.assertEqual((self.texts(task), self.control.paths(self.state(task)['data'])), ([(2, 'A button')], []))
        other = self.tasks()[1]
        self.assertEqual((other['title'], other['body'], other['state'], other['data'].get('force')), ('The list', 'A list', 'queued', None))
        self.assertEqual([(name, path.read_bytes()) for name, path in self.control.paths(other['data'])], [('list.png', b'picture')])
        self.talk('The list is another task', out)  # Said twice.
        self.assertEqual((len(self.tasks()), self.said()[-1]), (2, 'Не нашёл такого дополнения. Напишите, из какой задачи его убрать.'))
        self.add(task, 'A third')
        self.assertEqual(self.texts(task), [(2, 'A button'), (3, 'A third')])  # A number is never given twice.

    def test_what_was_begun_is_told_to_take_it_out(self):
        task = self.wish()
        self.until('journey')
        self.add(task, 'A button')
        self.until('code_review')
        self.talk('No button', {'reply': '', 'separate': [{'task': task, 'addition': 1, 'title': ''}]})
        self.until('build', 2)
        self.assertEqual((len(self.tasks()), self.begun[-1]), (1, StageTest.CODE))
        self.assertIn('take it out:\n- A button', self.brief_of('build'))
        self.assertNotIn('1. A button', self.brief_of('build'))

    def test_a_question_stays_while_an_addition_is_taken_out(self):
        self.answers['architecture'] = [{**PLAN, 'question': 'Which bank?'}, PLAN]
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.add(task, 'A button', now=True)
        for _ in range(6):
            self.control.tick()
        self.talk('No button', {'reply': '', 'separate': [{'task': task, 'addition': 1}]})
        self.control.tick()
        self.assertEqual((self.state(task)['state'], self.state(task)['stage'], self.state(task)['data']['question']), ('asks', 'architecture', 'Which bank?'))

    def test_too_late_is_said_and_makes_no_second_task(self):
        task = self.wish()
        self.until('journey')
        self.add(task, 'A button')
        self.turn()
        self.talk('The button is another task', {'reply': '', 'separate': [{'task': task, 'addition': 1, 'title': 'The button'}]})
        self.assertEqual((len(self.tasks()), self.texts(task)), (1, [(1, 'A button')]))
        self.assertIn('уже нельзя', self.said()[-1])


class NoticeTest(AdditionCase):
    def test_a_notice_of_an_addition_has_no_button_that_cancels_the_task(self):
        task = self.control.add_task(self.project, self.place, 'Reason')
        self.add(task, 'A button')
        news = next(item for item in self.control.waiting()['news'] if 'Добавлено' in item['text'])
        self.assertEqual((news['task_id'], news['can_stop']), (task, False))

    def test_the_page_gets_the_names_of_files_and_never_their_place(self):
        task = self.control.add_task(self.project, self.place, 'Reason', 'Show why')
        self.talk('Here', {'reply': '', 'additions': [{'task': task, 'text': 'Here', 'files': [1]}]}, [self.attach('refusal.png')])
        shown = self.control.payload(self.project)['tasks'][0]
        self.assertEqual((shown['body'], shown['added']), ('Show why', [{'n': 1, 'text': 'Here', 'at': self.now, 'files': ['refusal.png']}]))
        self.assertNotIn('--shot.png', json.dumps(shown))
