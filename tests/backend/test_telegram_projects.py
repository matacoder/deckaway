"""Questions and news of projects in the owner's Telegram: once each, and an answer reaches its own question only."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from support import PNG
from test_telegram import TOKEN, FakeAPI
from integrations.controller_outbox import CLOSED, Outbox
from integrations.controller_store import Store as ProjectStore
from integrations.telegram import Telegram, TelegramError
from integrations.telegram_projects import EVERY, NEWS_CHARS, QUESTION_CHARS, ProjectRelay, shortened

MAC = 'a' * 24
OWNER = 100
GONE = 'Этот вопрос не найден или уже закрыт'


def busy():
    return TelegramError('Telegram: слишком много запросов', 30, uncertain=False)


def lost():
    return TelegramError('Telegram: нет ответа')


def unreadable():
    return TelegramError('Telegram: запрос не выполнен', uncertain=False, refused=True)


def asked(name, text='Which bank?', actions=(), free=True, task='Payments'):
    return {'name': name, 'project': 'Shop', 'task': task, 'text': text, 'actions': list(actions), 'free': free}


def told(number, text='Rolled out', can_stop=False, pictures=0):
    return {'id': number, 'project': 'Shop', 'task_id': 7, 'text': text, 'can_stop': can_stop, 'pictures': pictures}


class ScriptedAPI(FakeAPI):
    """`fails`: {method: errors for its next calls, None = this one goes}."""
    def __init__(self):
        super().__init__()
        self.fails, self.albums = {}, []

    def stumble(self, method):
        if self.fails.get(method) and (error := self.fails[method].pop(0)):
            raise error

    def call(self, token, method, **data):
        self.stumble(method)
        return super().call(token, method, **data)

    def photos(self, token, chat, pictures):
        self.stumble('photos')
        self.albums.append(pictures)


class RelayCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='agent-deck-test-', dir='/tmp')
        self.addCleanup(folder.cleanup)
        self.directory, self.api, self.now = Path(folder.name), ScriptedAPI(), 1000
        self.waiting = {'': self.computer(), MAC: self.computer()}
        self.outdated, self.known = {}, {'', MAC}
        self.answer, self.stop, self.picture = Mock(), Mock(), Mock(return_value=PNG)
        self.restart()
        self.telegram.save({'token': TOKEN, 'language': 'ru'})
        code = self.telegram.pair()['pair_url'].split('?start=', 1)[1]
        self.telegram.handle({'message': {'text': '/start ' + code, 'chat': {'id': OWNER, 'type': 'private'}, 'from': {'id': OWNER}}})
        self.api.calls.clear()

    def computer(self, questions=(), news=(), mark='first', after=0):
        return {'mark': mark, 'after': after, 'questions': list(questions), 'news': list(news)}

    def restart(self):
        self.telegram = Telegram(self.directory, list, Mock(), self.api)
        self.telegram.start = Mock()
        self.telegram.projects = self.relay = ProjectRelay(self.telegram, self.scan, self.answer, self.stop, self.picture,
                                                           lambda deck: 'Mac Studio' if deck else 'Server', lambda: self.now)

    def scan(self, cursors, back):
        """A computer gives the news after the cursor of its own database, as `Outbox.waiting` does."""
        found = {}
        for deck, data in self.waiting.items():
            mark, number = cursors.get(deck, ('', 0))
            after = number if mark == data['mark'] else data['after']
            found[deck] = {**data, 'after': after, 'news': [item for item in data['news'] if item['id'] > after]}
        return found, dict(self.outdated), set(self.known)

    def look(self):
        self.now += EVERY
        return self.relay.deliver()

    def sent(self, method='sendMessage'):
        return [data for name, data in self.api.calls if name == method]

    def texts(self):
        return [data['text'].split('\n')[0] for data in self.sent()]

    def tap(self, data, message, user=OWNER):
        """-> (what the owner sees over the chat, whether as an alert)"""
        before = len(self.sent('answerCallbackQuery'))
        self.telegram.handle({'callback_query': {'id': 'tap', 'from': {'id': user}, 'data': data,
                                                 'message': {'message_id': message, 'chat': {'id': user, 'type': 'private'}}}})
        shown = self.sent('answerCallbackQuery')[before:]
        return (shown[0]['text'], shown[0]['show_alert']) if shown else None

    def reply(self, text, message, **other):
        self.telegram.handle({'message': {'message_id': 900, **({'text': text} if text else {}), **other, 'reply_to_message': {'message_id': message},
                                          'chat': {'id': OWNER, 'type': 'private'}, 'from': {'id': OWNER}}})
        return self.sent()[-1]['text']

    def last(self):
        return self.api.message_id

    def button(self):
        return self.sent()[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data']


class ConversationTest(RelayCase):
    def setUp(self):
        super().setUp()
        self.relay.send_reply = self.forward = Mock()
        self.relay.scan = lambda cursors, back: (self.waiting, {}, self.known)

    def test_parts_and_news_are_reusable_after_restart(self):
        self.waiting[MAC].update(talk_after=0, talk=[dict(id=4, project='Shop', text='😀' * 4000)], news=[told(1)])
        self.look()
        sent = self.sent()
        self.assertEqual(len(sent), 4)
        self.assertTrue(all(len(item['text'].encode('utf-16-le')) <= 8192 for item in sent))
        self.assertEqual(sum(m['text'].count('😀') for m in sent), 4000)
        for item in sent:
            self.assertTrue(item['text'].endswith('Компьютер: Mac Studio\n\n'
                                                  'Чтобы ответить, отправьте текст ответом на это сообщение.'))
        news = self.last()
        self.restart()
        self.relay.send_reply = self.forward
        for index, mid in enumerate([news-3, news-2, news-1, news, news]):
            self.assertIn('Ответ передан в переписку', self.reply('go', mid, message_id=200+index))
        self.reply('go', news, message_id=204)
        self.assertEqual([call.args[1]['address'] for call in self.forward.call_args_list],
                         ['first.m4'] * 3 + ['first.t7'] * 2)
        self.assertTrue(all(call.args[0] == MAC for call in self.forward.call_args_list))
        self.assertIn('4000', self.reply('', news, voice={}))
        self.assertIn('4000', self.reply('x'*4001, news))

    def test_old_question_stays_and_pending_replies_survive_restart(self):
        self.waiting[MAC]['questions'] = [asked('first.m2', task='')]
        self.look()
        mid = self.last()
        self.waiting[MAC].update(questions=[], talk_after=0, talk=[dict(id=2, project='Shop', text='Which bank?')])
        self.look()
        self.assertEqual(self.last(), mid)
        self.assertFalse(self.sent('deleteMessage'))
        self.forward.side_effect = OSError()
        for i in range(2):
            self.assertIn('Повторять не нужно', self.reply(str(i), mid, message_id=300+i))
        self.restart()
        self.relay.send_reply = Mock()
        self.relay.scan = lambda cursors, back: (self.waiting, {}, self.known)
        self.look()
        self.assertEqual([call.args[1]['text'] for call in self.relay.send_reply.call_args_list], ['0', '1'])
        self.look()
        self.assertEqual(self.relay.send_reply.call_count, 2)

    def test_old_bot_database_and_crash_during_send(self):
        db = self.telegram.database()
        with db.connect() as conn:
            conn.executescript("""ALTER TABLE project_news DROP COLUMN project;
                DROP TABLE project_talk; DROP TABLE project_talk_cursors; DROP TABLE project_replies;
                INSERT INTO project_cursors VALUES('here','m',4);""")
        self.restart()
        db = self.telegram.database()
        self.assertEqual(db.scan_cursors()['here'], ('m', 4, -1))
        db.claim_project('project_talk', deck='', mark='m', number=1, part=0, project='Shop')
        self.restart()
        self.assertIn('uncertain', self.telegram.database().project_troubles())
        self.telegram.database().reset()
        self.assertFalse(self.telegram.database().project_troubles())

    def test_timeout_and_legacy_computer(self):
        self.waiting[MAC]['news'] = [told(1)]
        self.look()
        self.assertEqual(self.relay.talkless, {MAC: 'Mac Studio'})
        mid = self.last()
        self.forward.side_effect = OSError()
        self.reply('go', mid)
        with self.telegram.database().connect() as db:
            db.execute("UPDATE project_replies SET created=created-86401")
        self.look()
        self.assertIn('За сутки', self.sent()[-1]['text'])
        self.forward.assert_called_once()
        with self.telegram.database().connect() as db:
            self.assertEqual(db.execute('SELECT text FROM project_replies').fetchone()[0], '')

    def test_refused_part_retries_and_uncertain_part_never_repeats(self):
        self.waiting[MAC].update(talk_after=0, talk=[dict(id=4, project='Shop', text='Hello')], news=[told(1)])
        self.api.fails['sendMessage'] = [busy()]
        with self.assertRaises(TelegramError):
            self.look()
        self.assertEqual(self.texts(), ['Rolled out'])
        self.look()
        self.waiting[MAC]['talk'][0]['id'] = 5
        self.api.fails['sendMessage'] = [lost()]
        with self.assertRaises(TelegramError):
            self.look()
        self.look()
        self.assertIn('Неизвестно', self.relay.warning())
        self.assertEqual(self.texts(), ['Rolled out', 'Hello'])
        self.waiting[MAC]['talk'].append(dict(id=6, project='Shop', text='Next'))
        self.look()
        self.look()
        self.assertFalse(self.relay.warning())
        self.assertEqual(self.texts(), ['Rolled out', 'Hello', 'Next'])
        self.assertIn('Ответ передан', self.reply('go', self.last() - 1))
        self.assertEqual(self.forward.call_args.args[1]['address'], 'first.m4')


class QuestionTest(RelayCase):
    def test_watcher_questions_and_receipts(self):
        for name, action, result in [('proposal.1','reject','Предложение отклонено.'),
                                     ('proposal.3','approve','Предложение разрешено. Задача в очереди.'),
                                     ('watch.2','again','Повторная проверка запланирована.')]:
            self.waiting[''] = self.computer([asked(name, actions=[action], free=False)])
            self.look()
            self.assertIn('Наблюдатель: Payments', self.sent()[-1]['text'])
            self.tap(self.button(), self.last())
            self.assertEqual(self.texts()[-1], result)
            self.assertIn('Наблюдатель: Payments', self.sent()[-1]['text'])

    def test_questions_of_both_computers_come_once_and_say_where_they_are_from(self):
        self.waiting = {'': self.computer([asked('s.1.1')]), MAC: self.computer([asked('m.1.1', 'Which colour?')])}
        self.look()
        self.look()
        self.restart()
        self.look()
        self.assertEqual(self.texts(), ['Which bank?', 'Which colour?'])
        self.assertEqual(self.sent()[1]['text'], 'Which colour?\n\nПроект: Shop\nЗадача: Payments\nКомпьютер: Mac Studio\n\n'
                                                 'Чтобы ответить, отправьте текст ответом на это сообщение.')
        self.assertNotIn('reply_markup', self.sent()[1])

    def test_it_does_not_look_again_at_once(self):
        self.look()
        self.waiting[''] = self.computer([asked('s.1.1')])
        self.assertIs(self.relay.deliver(), False)
        self.assertEqual(self.sent(), [])

    def test_words_in_a_reply_go_to_the_very_question_and_it_leaves_the_chat(self):
        self.waiting[MAC] = self.computer([asked('m.1.1'), asked('m.2.1', 'Which colour?', task='Theme')])
        self.look()
        self.assertEqual(self.reply('  Blue\nplease', 3), 'Ответ передан задаче «Theme».\n\nПроект: Shop\nКомпьютер: Mac Studio')
        self.answer.assert_called_once_with(MAC, 'm.2.1', 'text', '  Blue\nplease')
        self.assertEqual([data['message_id'] for data in self.sent('deleteMessage')], [3])

    def test_a_question_of_the_conversation_is_answered_like_any_other(self):
        self.waiting[''] = self.computer([asked('s.m5', 'Which repository?', task='')])
        self.look()
        self.assertIn('Проект: Shop, переписка\nКомпьютер: Server', self.sent()[0]['text'])
        self.assertIn('Ответ передан в переписку проекта.', self.reply('The first', self.last()))
        self.answer.assert_called_once_with('', 's.m5', 'text', 'The first')

    def test_a_choice_has_two_buttons_that_work_after_a_restart_and_in_another_language(self):
        self.waiting[MAC] = self.computer([asked('m.1.1', actions=('again', 'cloud'), free=False)])
        self.look()
        keyboard, message = self.sent()[0]['reply_markup']['inline_keyboard'], self.last()
        self.assertEqual([row[0]['text'] for row in keyboard], ['Попробовать ещё раз', 'Передать облачному агенту'])
        self.telegram.save({'token': TOKEN, 'language': 'en'})
        self.restart()
        self.tap(keyboard[1][0]['callback_data'], message)
        self.answer.assert_called_once_with(MAC, 'm.1.1', 'cloud', '')

    def test_a_task_out_of_limits_is_told_to_wait_and_its_question_leaves_the_chat(self):
        self.waiting[MAC] = self.computer([asked('m.1.1', 'The limit is used up', actions=('now', 'wait'), free=False)])
        self.look()
        keyboard, message = self.sent()[0]['reply_markup']['inline_keyboard'], self.last()
        self.assertEqual([row[0]['text'] for row in keyboard], ['Сделать сейчас', 'Ждать лимитов'])
        self.tap(keyboard[1][0]['callback_data'], message)
        self.answer.assert_called_once_with(MAC, 'm.1.1', 'wait', '')
        self.assertEqual([data['message_id'] for data in self.sent('deleteMessage')], [message])

    def test_a_second_tap_changes_nothing(self):
        self.waiting[''] = self.computer([asked('s.1.1', actions=('again',), free=False)])
        self.look()
        data, message = self.button(), self.last()
        self.assertEqual(self.tap(data, message), ('Ответ передан', False))
        self.assertEqual(self.tap(data, message), (GONE, True))
        self.answer.assert_called_once()

    def test_only_the_owner_under_the_right_message_can_answer(self):
        self.waiting[''] = self.computer([asked('s.1.1', actions=('again',), free=False)])
        self.look()
        data, message = self.button(), self.last()
        self.tap(data, message, user=999)
        self.tap(data, message + 1)
        self.tap(data[:-1] + '3', message)
        self.answer.assert_not_called()

    def test_words_are_refused_where_only_buttons_count_and_a_picture_everywhere(self):
        self.waiting[''] = self.computer([asked('s.1.1', actions=('again',), free=False), asked('s.2.1')])
        self.look()
        self.assertIn('нажмите кнопку', self.reply('yes', 2))
        self.assertIn('только текст', self.reply('', 3, photo=[{}]))
        self.assertIn('4000', self.reply('x' * 4001, 3))
        self.answer.assert_not_called()
        self.reply('yes', 3)
        self.answer.assert_called_once_with('', 's.2.1', 'text', 'yes')

    def test_an_answer_an_unavailable_computer_did_not_take_can_be_given_again(self):
        self.waiting[MAC] = self.computer([asked('m.1.1')])
        self.look()
        message, self.answer.side_effect = self.last(), RuntimeError('did not confirm')
        said = self.reply('Blue', message)
        self.assertTrue(said.startswith('Ответ не передан: компьютер «Mac Studio» недоступен.'))
        self.assertIn('ответьте на него ещё раз', said)
        self.assertEqual(self.sent('deleteMessage'), [])
        self.answer.side_effect = None
        self.assertIn('Ответ передан', self.reply('Blue', message))

    def test_an_answer_to_a_closed_question_says_so_and_its_message_goes(self):
        self.waiting[MAC] = self.computer([asked('m.1.1')])
        self.look()
        message, self.answer.side_effect = self.last(), ValueError(CLOSED)
        self.assertEqual(self.reply('Blue', message), CLOSED)
        self.waiting[MAC] = self.computer([asked('m.1.2', 'And which branch?')])
        self.look()
        self.assertEqual([data['message_id'] for data in self.sent('deleteMessage')], [message])
        self.assertEqual(self.texts()[-1], 'And which branch?')

    def test_a_silent_computer_keeps_its_question_and_a_removed_one_does_not(self):
        self.waiting[MAC] = self.computer([asked('m.1.1')])
        self.look()
        del self.waiting[MAC]
        self.look()
        self.assertEqual(self.sent('deleteMessage'), [])
        self.known = {''}
        self.look()
        self.assertEqual(len(self.sent('deleteMessage')), 1)
        self.assertEqual(self.telegram.database().project_questions(), [])
        self.assertNotIn(MAC, self.telegram.database().project_cursors())

    def test_a_long_question_keeps_its_beginning_and_its_end(self):
        text = shortened('Checks failed\n' + 'x' * 9000 + '\nAssertionError: 1 != 2', QUESTION_CHARS)
        self.assertLess(len(text), QUESTION_CHARS + 10)
        self.assertTrue(text.startswith('Checks failed') and text.endswith('AssertionError: 1 != 2'))


class NewsTest(RelayCase):
    def test_news_come_in_their_order_and_never_again(self):
        self.waiting[''] = self.computer(news=[told(1, 'One'), told(2, 'Two')])
        self.look()
        self.waiting['']['news'].append(told(3, 'Three'))
        self.look()
        self.restart()
        self.look()
        self.assertEqual(self.texts(), ['One', 'Two', 'Three'])
        self.assertEqual(self.sent()[0]['text'], 'One\n\nПроект: Shop\nКомпьютер: Server')

    def test_a_database_made_anew_begins_its_numbers_again(self):
        self.waiting[''] = self.computer(news=[told(1, 'One')])
        self.look()
        self.waiting[''] = self.computer(news=[told(1, 'Another one')], mark='second')
        self.look()
        self.assertEqual(self.texts(), ['One', 'Another one'])

    def test_what_telegram_clearly_did_not_take_is_sent_later(self):
        for failure in (busy(), unreadable()):
            with self.subTest(refused=failure.refused):
                self.api.calls.clear()
                self.waiting[''] = self.computer(news=[told(1, 'One'), told(2, 'Two')], mark=str(failure.refused))
                self.api.fails['sendMessage'] = [failure]
                with self.assertRaises(TelegramError):
                    self.look()
                self.assertEqual(self.texts(), [])  # The second one does not overtake the first.
                self.look()
                self.assertEqual(self.texts(), ['One', 'Two'])

    def test_a_message_telegram_never_takes_holds_the_next_ones_for_three_tries_only(self):
        self.waiting[''] = self.computer([asked('s.1.1')], [told(1, 'One'), told(2, 'Two')])
        self.api.fails['sendMessage'] = [None, unreadable(), unreadable(), unreadable()]
        for _ in range(3):
            with self.assertRaises(TelegramError):
                self.look()
        self.assertIn('не принял', self.telegram.status()['error'])
        self.look()
        self.assertEqual(self.texts(), ['Which bank?', 'Two'])

    def test_a_refused_message_of_one_computer_does_not_hold_the_other(self):
        self.waiting = {'': self.computer(news=[told(1, 'One')]), MAC: self.computer([asked('m.1.1')])}
        self.api.fails['sendMessage'] = [unreadable()]
        with self.assertRaises(TelegramError):
            self.look()
        self.assertEqual(self.texts(), ['Which bank?'])

    def test_what_may_have_arrived_is_not_repeated_but_named_until_the_next_message(self):
        self.waiting[''] = self.computer(news=[told(1, 'One')])
        self.api.fails['sendMessage'] = [lost()]
        with self.assertRaises(TelegramError):
            self.look()
        self.look()
        self.assertEqual(self.texts(), [])
        self.assertIn('Неизвестно, дошло ли', self.telegram.status()['error'])
        self.waiting['']['news'].append(told(2, 'Two'))
        self.look()
        self.assertEqual((self.texts(), self.telegram.status()['error']), (['Two'], ''))

    def test_a_stop_of_the_panel_between_the_row_and_the_message_sends_nothing_twice(self):
        self.waiting[''] = self.computer([asked('s.1.1')], [told(1, 'One')])
        self.api.fails['sendMessage'] = [None, SystemExit()]
        with self.assertRaises(SystemExit):
            self.look()
        self.restart()
        self.look()
        self.assertEqual(self.texts(), ['Which bank?'])
        self.assertIn('Неизвестно, дошло ли', self.telegram.status()['error'])

    def test_pictures_go_first_as_bytes_and_a_bad_one_is_left_out(self):
        self.waiting[MAC] = self.computer(news=[told(1, 'It will look so', can_stop=True, pictures=3)])
        self.picture.side_effect = [PNG, b'<html>', OSError('gone')]
        self.look()
        self.assertEqual(self.api.albums, [[PNG]])
        self.assertEqual([call.args for call in self.picture.call_args_list], [(MAC, 1, 0), (MAC, 1, 1), (MAC, 1, 2)])
        self.assertEqual(self.sent()[0]['reply_markup']['inline_keyboard'][0][0]['text'], 'Подожди, не бери')

    def test_pictures_telegram_does_not_take_never_hold_the_words(self):
        for number, failure in enumerate((unreadable(), lost()), 1):
            self.waiting[''] = self.computer(news=[told(number, f'News {number}', pictures=1)])
            self.api.fails['photos'] = [failure]
            self.look()
        self.assertEqual(self.texts(), ['News 1', 'News 2'])

    def test_pictures_are_not_sent_again_when_only_the_words_failed(self):
        self.waiting[''] = self.computer(news=[told(1, pictures=1)])
        self.api.fails['sendMessage'] = [busy()]
        with self.assertRaises(TelegramError):
            self.look()
        self.look()
        self.assertEqual((len(self.api.albums), len(self.sent())), (1, 1))

    def test_long_news_are_cut(self):
        self.waiting[''] = self.computer(news=[told(1, 'x' * 9000), told(2, '😀' * 2800)])
        self.look()
        self.assertEqual(len(self.sent()), 2)
        for item in self.sent():
            self.assertLessEqual(len(item['text'].encode('utf-16-le')), 8192)
            self.assertIn('Продолжение на странице проекта.', item['text'])
        self.assertLessEqual(self.sent()[0]['text'].count('x'), NEWS_CHARS)


class StopTest(RelayCase):
    def setUp(self):
        super().setUp()
        self.waiting[MAC] = self.computer(news=[told(1, 'Taking on', can_stop=True)])
        self.look()
        self.data, self.message = self.button(), self.last()

    def test_do_not_take_it_reaches_the_computer_of_the_task(self):
        self.assertEqual(self.tap(self.data, self.message), ('Задача отменена', False))
        self.stop.assert_called_once_with(MAC, 7)
        self.assertEqual([data['message_id'] for data in self.sent('deleteMessage')], [self.message])

    def test_an_unavailable_computer_keeps_the_button(self):
        self.stop.side_effect = RuntimeError('did not confirm')
        said, alert = self.tap(self.data, self.message)
        self.assertTrue(alert and said.startswith('Задача не отменена: компьютер «Mac Studio» недоступен.'))
        self.assertEqual(self.sent('deleteMessage'), [])

    def test_a_button_of_a_database_that_is_gone_or_of_another_message_does_nothing(self):
        self.tap(self.data, self.message + 1)
        self.waiting[MAC] = self.computer(mark='second')
        self.look()
        self.assertEqual(self.tap(self.data, self.message), ('Эта кнопка недоступна', True))
        self.stop.assert_not_called()


class SwitchTest(RelayCase):
    """Switched in Settings, with the news given by the store and the rule of the projects' own computers."""
    def setUp(self):
        self.wall = 1_800_000_000
        clock = patch('time.time', lambda: self.wall)
        clock.start()
        self.addCleanup(clock.stop)
        super().setUp()
        self.boxes = {'': self.box('here', 0), MAC: self.box('mac', -7200)}  # The clock of the Mac is two hours behind.
        self.silent = set()
        self.wall += 5  # The bot was linked a moment ago, not in the very second of the first news.

    def box(self, name, ahead):
        box = Outbox()
        box.clock = lambda: self.wall + ahead
        box.store = ProjectStore(self.directory / f'{name}.sqlite3', box.clock)
        box.project = box.store.add('projects', name='Shop', settings={}, created=box.clock())
        repo = box.store.add('repos', project=box.project, name='shop', deck='', path='/shop', note='', settings={})
        box.task = box.store.add('tasks', project=box.project, repo=repo, title='Payments', body='', state='done', stage='ship',
                                 start_after=0, created=box.clock(), data={})
        return box

    def scan(self, cursors, back):
        return {deck: box.waiting(*cursors.get(deck, ('', 0)), back) for deck, box in self.boxes.items() if deck not in self.silent}, {}, set(self.boxes)

    def tell(self, text):
        for deck, box in self.boxes.items():
            box.store.report(box.project, box.task, f'{text} {"mac" if deck else "here"}', False, [])
        self.wall += 5

    def switch(self, on):
        self.telegram.save({'enabled': on})
        self.wall += 5

    def news(self):
        self.look()
        found = self.texts()
        self.api.calls.clear()
        return found

    def test_open_question_is_separate_from_paging_and_closed_questions_still_arrive(self):
        box = self.boxes[MAC]
        box.store.say(box.project, 'controller', 'old')
        old = box.store.say(box.project, 'controller', 'still open', asks='1')
        self.wall += 4000
        for i in range(22):
            box.store.say(box.project, 'controller', str(i))
        page = box.waiting(talk=-1)
        self.assertEqual([m['id'] for m in page['open_talk']], [old])
        self.assertEqual(page['questions'], [])
        self.assertEqual(len(page['talk']), 20)
        box.store.say(box.project, 'controller', 'closed', asks=str(old))
        box.store.say(box.project, 'owner', 'ok')
        page = box.waiting(page['mark'], talk=page['talk'][-1]['id'])
        self.assertEqual([m['text'] for m in page['talk']], ['20', '21', 'closed'])
        self.assertEqual(page['open_talk'], [])

    def test_news_told_while_telegram_was_off_never_come(self):
        self.tell('Before')
        self.assertEqual(self.news(), ['Before here', 'Before mac'])
        for away in (60, 1800, 7200):
            for noticed in (True, False):  # Off and on again may pass between two looks.
                with self.subTest(away=away, noticed=noticed):
                    self.switch(False)
                    self.tell('Meanwhile')
                    if noticed:
                        self.assertEqual(self.news(), [])
                    self.wall += away
                    self.switch(True)
                    self.assertEqual(self.news(), [])
                    self.tell('After')
                    self.assertEqual(self.news(), ['After here', 'After mac'])
                    self.assertEqual(self.news(), [])

    def test_a_restart_or_a_silent_computer_does_not_bring_them_back(self):
        self.switch(False)
        self.tell('Meanwhile')
        self.wall += 600
        self.switch(True)
        self.tell('After')
        self.restart()
        self.silent = {MAC}
        self.assertEqual(self.news(), ['After here'])
        self.wall += 900
        self.silent = set()
        self.assertEqual(self.news(), ['After mac'])

    def test_saving_the_settings_of_one_that_is_on_loses_nothing(self):
        self.news()
        self.tell('One')
        self.wall += 7200
        self.telegram.save({'finished': False})
        self.assertEqual(self.news(), ['One here', 'One mac'])

    def test_a_bot_switched_on_by_an_earlier_version_brings_the_last_hour(self):
        del self.telegram.config['enabled_at']
        self.tell('Old')
        self.wall += 3600
        self.tell('One')
        self.assertEqual(self.news(), ['One here', 'One mac'])


class VersionTest(RelayCase):
    def test_a_computer_of_an_earlier_version_is_named_also_while_it_is_silent(self):
        del self.waiting[MAC]
        self.outdated = {MAC: 'Mac Studio'}
        self.look()
        self.outdated = {}
        self.look()
        self.assertEqual(self.relay.outdated, {MAC: 'Mac Studio'})
        self.waiting[MAC] = self.computer()
        self.look()
        self.assertEqual(self.relay.outdated, {})


if __name__ == '__main__':
    unittest.main()
