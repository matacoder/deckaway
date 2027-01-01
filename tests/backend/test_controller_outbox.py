"""What a computer says of its projects to the one with the Telegram bot, and the answers it takes back."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from integrations import controller_shots as shots  # noqa: E402
from integrations.controller_store import Store  # noqa: E402
from test_controller import PLAN, ControllerCase  # noqa: E402


class OutboxCase(ControllerCase):
    def asking(self, *questions):
        """A task whose planner asks each of `questions` in turn."""
        self.answers['architecture'] = [*({**PLAN, 'question': question} for question in questions), PLAN]
        task = self.control.add_task(self.project, self.place, 'Payments', now=True)
        self.turn()
        return task

    def held(self, stage='build', **data):
        """A task put on a question by hand."""
        task = self.control.add_task(self.project, self.place, 'Payments')
        self.control.store.update('tasks', task, stage=stage, data={'question': 'What now?', 'asked': 1, **data})
        self.control.store.move(task, ('queued',), 'asks')
        return task

    def only(self):
        found = self.control.questions()
        self.assertEqual(len(found), 1)
        return found[0]

    def answer(self, question, do='text', text=''):
        return self.control.take_answer({'question': question['name'], 'do': do, 'text': text})


class QuestionTest(OutboxCase):
    def test_an_answer_goes_on_with_the_task_and_counts_once(self):
        task = self.asking('Which bank?')
        question = self.only()
        self.assertEqual((question['project'], question['task'], question['task_id'], question['text'], question['actions'], question['free']),
                         ('Demo', 'Payments', task, 'Which bank?', [], True))
        self.answer(question, text='The second one')
        self.assertEqual(self.control.questions(), [])
        with self.assertRaisesRegex(ValueError, 'уже закрыт'):
            self.answer(question, text='No, the first')
        self.assertEqual([one['answer'] for one in self.state(task)['data']['answers']], ['The second one'])
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')

    def test_an_answer_to_an_earlier_question_never_reaches_the_next_one(self):
        task = self.asking('Which bank?', 'Which currency?')
        first = self.only()
        self.control.act({'id': task, 'do': 'answer', 'text': 'Any'})
        self.turn()
        second = self.only()
        self.assertEqual(second['text'], 'Which currency?')
        self.assertNotEqual(first['name'], second['name'])
        with self.assertRaisesRegex(ValueError, 'уже закрыт'):
            self.answer(first, text='The second bank')
        self.assertEqual(self.state(task)['state'], 'asks')

    def test_a_choice_and_a_failed_command_take_their_buttons_only(self):
        for data, actions in (({'choice': 'local'}, ['again', 'cloud']), ({'stage': 'checks'}, ['again']), ({'prepare': True}, ['again'])):
            with self.subTest(data=data):
                task, question = self.held(**data), self.control.questions()[-1]
                self.assertEqual((question['task_id'], question['actions'], question['free']), (task, actions, False))
                with self.assertRaises(ValueError):
                    self.answer(question, text='yes')
                with patch.object(self.control, 'act') as act:
                    for action in actions:
                        self.answer(question, action)
                done = [{'id': task, 'do': 'answer', 'text': 'Попробовать ещё раз'}, {'id': task, 'do': 'cloud'}]
                self.assertEqual([call.args[0] for call in act.call_args_list], done[:len(actions)])
                self.control.act({'id': task, 'do': 'stop'})

    def test_a_button_is_refused_where_words_are_asked_for(self):
        self.held('architecture')
        for action in ('again', 'cloud', None, 'stop'):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.answer(self.only(), action)

    def test_a_question_is_not_among_the_news(self):
        self.asking('Which bank?')
        self.assertFalse(any('Which bank?' in item['text'] for item in self.control.waiting()['news']))


class ConversationTest(OutboxCase):
    def talk(self, **report):
        self.control.quick = lambda *asked: ({'tasks': [], **report}, {'agent': 'claude', 'model': 'haiku'})
        self.control.store.say(self.project, 'owner', 'fix it')
        self.control.think(self.control.store.one('projects', self.project))

    def test_only_a_reply_that_waits_for_the_owner_is_a_question(self):
        self.talk(reply='On it', waits=False)
        self.talk(reply='Done', waits='yes')
        self.assertEqual(self.control.questions(), [])
        self.talk(reply='Which repository?', waits=True)
        question = self.only()
        self.assertEqual((question['text'], question['task'], question['task_id'], question['free']), ('Which repository?', '', None, True))

    def test_the_answer_is_the_owner_s_next_message_and_closes_the_question(self):
        self.talk(reply='Which repository?', waits=True)
        question = self.only()
        with patch.object(threading.Thread, 'start'):
            self.answer(question, text='The first')
        last = self.control.payload(self.project)['messages'][-1]
        self.assertEqual((last['who'], last['text']), ('owner', 'The first'))
        with self.assertRaisesRegex(ValueError, 'уже закрыт'):
            self.answer(question, text='The first')

    def test_what_the_owner_wrote_while_the_question_was_being_made_closes_it_too(self):
        read = self.control.store.say(self.project, 'owner', 'fix it')
        self.control.store.say(self.project, 'owner', 'in the shop')
        self.control.store.say(self.project, 'controller', 'Which repository?', asks=str(read))
        self.assertEqual(self.control.questions(), [])


class NewsTest(OutboxCase):
    def test_one_who_comes_again_gets_only_what_is_new(self):
        self.task('One')
        first = self.control.waiting()
        self.assertEqual(len(first['news']), 1)
        last = first['news'][-1]['id']
        self.assertEqual(self.control.waiting(first['mark'], last)['news'], [])
        self.task('Two')
        self.assertEqual([item['id'] > last for item in self.control.waiting(first['mark'], last)['news']], [True])

    def test_one_who_comes_for_the_first_time_gets_the_last_hour_only(self):
        self.task('One')
        self.now += 3601
        self.task('Two')
        for mark in ('', 'of a database that is gone'):
            found = self.control.waiting(mark, 999)
            self.assertEqual(len(found['news']), 1)
            self.assertIn('Two', found['news'][0]['text'])
            self.assertEqual(found['after'], found['news'][0]['id'] - 1)

    def test_one_with_telegram_on_for_less_than_an_hour_gets_only_what_was_told_since(self):
        self.task('One')
        self.now += 600
        self.task('Two')
        self.now += 60
        counts = [len(self.control.waiting('', 0, back)['news']) for back in (0, 60, 61, 660, 661, 1e9, -1, float('nan'))]
        self.assertEqual(counts, [0, 0, 1, 1, 2, 2, 2, 2])

    def test_news_are_kept_for_a_week_and_their_numbers_are_not_used_again(self):
        self.task('One')
        mark, last = self.control.store.mark(), self.control.waiting()['news'][0]['id']
        self.now += 8 * 86400
        self.task('Two')
        self.assertEqual([item['id'] for item in self.control.waiting(mark, 0)['news']], [last + 1])

    def test_a_database_of_an_earlier_version_learns_the_new_columns(self):
        path = self.root / 'config/controllers.sqlite3'
        with sqlite3.connect(path) as db:
            db.executescript('DROP INDEX messages_source; ALTER TABLE messages DROP COLUMN source; ALTER TABLE messages DROP COLUMN asks; DROP TABLE news; DROP TABLE facts;')
        store = Store(path)
        store.say(self.project, 'controller', 'Which one?', asks='1')
        self.assertEqual(store.rows('SELECT asks FROM messages')[-1]['asks'], '1')
        self.assertEqual(Store(path).mark(), store.mark())
        store.say(self.project, 'owner', 'Hi', source='1:2:3')
        with self.assertRaises(sqlite3.IntegrityError):
            store.say(self.project, 'owner', 'Hi', source='1:2:3')


class PictureTest(OutboxCase):
    def setUp(self):
        super().setUp()
        self.answers['architecture'] = [PLAN]
        self.control.add_task(self.project, self.place, 'Payments', now=True)
        self.turn()
        self.news = next(item['id'] for item in self.control.waiting()['news'] if item['pictures'] and item['can_stop'])

    def kept(self):
        return self.control.store.one('news', self.news)['pictures'][0]

    def refused(self, number=0):
        with self.assertRaisesRegex(ValueError, 'Запись не найдена'):
            self.control.news_picture(self.news, number)

    def test_a_picture_is_given_by_number_and_its_place_is_never_named(self):
        self.assertEqual(self.control.news_picture(self.news, 0), shots.PNG + b'mockup')
        self.assertNotIn(str(self.root), json.dumps(self.control.waiting()))
        for number in (-1, 5):
            self.refused(number)
        with self.assertRaises(ValueError):
            self.control.news_picture(999, 0)

    def test_a_picture_drawn_anew_is_not_the_one_the_news_speak_of(self):
        Path(self.kept()['path']).write_bytes(shots.PNG + b'another')
        self.refused()

    def test_a_link_or_a_file_from_elsewhere_is_never_read(self):
        path, foreign = Path(self.kept()['path']), self.root / 'foreign.png'
        path.rename(foreign)
        path.symlink_to(foreign)
        self.refused()
        self.control.store.update('news', self.news, pictures=[{'path': str(foreign), 'sha256': hashlib.sha256(foreign.read_bytes()).hexdigest()}])
        self.refused()
        foreign.unlink()
        self.refused()
