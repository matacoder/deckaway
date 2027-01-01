import json
import sys
import unittest
from unittest.mock import Mock

from support import ROOT
sys.path.insert(0, str(ROOT))
from integrations import gateway as G

ITEM = {'id': 'fp', 'session': 'api', 'agent': 'claude', 'title': 'Proceed?', 'selected': 0,
        'options': [{'label': 'Yes'}, {'label': 'No'}]}


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.decks = Mock()
        self.decks.status.return_value = {'decks': [{'id': 'a' * 24, 'name': 'Mac'}, {'id': 'b' * 24, 'name': 'Server'}]}
        self.now = [100.0]
        self.gateway = G.Gateway(lambda: self.decks, clock=lambda: self.now[0])

    def test_only_json_objects_count_as_answers(self):
        for raw in (b'[1]', b'<html>', b'null'):
            self.decks.request.return_value = (200, {}, raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                G.get_json(self.decks, 'a' * 24, '/api/sessions')
        self.decks.request.return_value = (200, {}, b'{"ok":true}')
        self.assertEqual(G.get_json(self.decks, 'a' * 24, '/api/x'), (200, {'ok': True}))

    def test_one_failing_computer_does_not_hide_the_others(self):
        def request(deck, method, path, *args, **kwargs):
            if deck == 'b' * 24:
                raise OSError('timed out')
            return 200, {}, json.dumps({'questions': [ITEM]}).encode()
        self.decks.request.side_effect = request
        [question] = self.gateway.questions()
        self.assertEqual((question.deck, question.origin), ('a' * 24, 'Mac'))
        self.assertIn('b' * 24, self.gateway.backoff)

    def test_a_removed_computer_forgets_its_questions_at_once(self):
        self.decks.request.return_value = (200, {}, json.dumps({'questions': [ITEM]}).encode())
        self.assertEqual(len(self.gateway.questions()), 2)
        self.decks.status.return_value = {'decks': [{'id': 'a' * 24, 'name': 'Mac'}]}
        self.assertEqual([q.deck for q in self.gateway.questions()], ['a' * 24])
        self.assertEqual(set(self.gateway.snapshot), {'a' * 24})

    def test_session_lists_are_refreshed_every_ten_seconds(self):
        self.decks.request.return_value = (200, {}, b'{"sessions":[{"name":"api"}]}')
        self.assertEqual(len(self.gateway.sessions()), 2)
        self.gateway.sessions()
        self.assertEqual(self.decks.request.call_count, 2)
        self.now[0] += 11
        self.gateway.sessions()
        self.assertEqual(self.decks.request.call_count, 4)

    def test_a_message_for_a_connected_computer_is_confirmed_or_reported_never_repeated(self):
        self.decks.request.return_value = (200, {}, b'{"ok": true}')
        self.gateway.send('a' * 24, 'api', 'continue')
        identity, method, path, body = self.decks.request.call_args.args
        self.assertEqual((identity, method, path, json.loads(body)), ('a' * 24, 'POST', '/api/send', {'name': 'api', 'text': 'continue'}))
        self.decks.request.return_value = (400, {}, json.dumps({'error': 'нет такой сессии'}).encode())
        with self.assertRaisesRegex(ValueError, 'нет такой сессии'):
            self.gateway.send('a' * 24, 'api', 'continue')
        self.decks.request.side_effect = OSError('reset')
        with self.assertRaisesRegex(RuntimeError, 'did not confirm the message'):
            self.gateway.send('a' * 24, 'api', 'continue')
        self.assertEqual(self.decks.request.call_count, 3)

    def test_a_connected_computers_summary_is_asked_in_the_readers_language(self):
        self.decks.request.return_value = (200, {}, b'{"summary":{"line":"Payments"}}')
        self.assertEqual(self.gateway.session_info('a' * 24, 'api', 'ru', fresh=True)['summary']['line'], 'Payments')
        self.assertEqual(self.decks.request.call_args.args[:3], ('a' * 24, 'GET', '/api/session_info?name=api&language=ru&fresh=1'))
        self.decks.request.return_value = (404, {}, b'{"error":"gone"}')
        self.assertEqual(self.gateway.session_info('a' * 24, 'api', 'ru'), {})

    def test_an_earlier_version_is_told_from_a_computer_that_did_not_answer(self):
        waiting = {'mark': 'm', 'after': 4, 'news': [{'id': 5, 'project': 'Shop', 'task_id': 7, 'text': 'Rolled out', 'can_stop': False, 'pictures': 1}],
                   'questions': [{'name': 'm.7.1', 'project': 'Shop', 'project_id': 1, 'task': 'Payments', 'task_id': 7, 'text': 'Which?',
                                  'actions': ['again', 'now', 'wait', 'approve', 'fix', 'stop', 'made up'], 'free': False}]}
        for second, outdated in ((404, {'b' * 24: 'Server'}), (500, {}), (OSError('off'), {})):
            def request(deck, *args, **kwargs):
                if deck == 'a' * 24:
                    return 200, {}, json.dumps(waiting).encode()
                if isinstance(second, Exception):
                    raise second
                return second, {}, b'{"error":"x"}'
            self.decks.request.side_effect = request
            with self.subTest(second=second):
                found, named = self.gateway.projects({'a' * 24: ('m', 4)}, 60.5)
                self.assertEqual((set(found), named), ({'a' * 24}, outdated))
                self.assertEqual(found['a' * 24]['questions'][0]['actions'], ['again', 'now', 'wait', 'approve', 'fix', 'stop'])
        self.assertIn('/api/controller_waiting?mark=m&after=4&back=60.5&watch_actions=1', [call.args[2] for call in self.decks.request.call_args_list])

    def test_talk_cursor_and_legacy_reply_endpoint(self):
        item = dict(id=9, project='Shop', text='Done')
        data = dict(mark='m', after=4, news=[], questions=[], talk_after=8, talk=[item])
        self.decks.request.return_value = (200, {}, json.dumps(data).encode())
        found, _ = self.gateway.projects({'a' * 24: ('m', 4, 8)}, 10)
        self.assertEqual(found['a' * 24]['talk'], [item])
        self.assertTrue(any('talk=8' in call.args[2] for call in self.decks.request.call_args_list))
        self.decks.request.return_value = (404, {}, b'')
        with self.assertRaisesRegex(ValueError, 'DeckAway'):
            self.gateway.confirmed('a' * 24, '/api/controller_reply', {}, 'answer')

        for status in (401, 429):
            self.decks.request.return_value = (status, {}, b'{"error":"retry"}')
            with self.assertRaises(RuntimeError):
                self.gateway.confirmed('a' * 24, '/api/controller_reply', {}, 'answer')

    def test_a_malformed_answer_of_one_computer_does_not_stop_the_others(self):
        good = b'{"mark":"m","after":0,"questions":[],"news":[]}'
        self.decks.request.side_effect = lambda deck, *args, **kwargs: (200, {}, good if deck == 'a' * 24 else b'{"mark":"m","after":0,"questions":[{}],"news":[]}')
        self.assertEqual(set(self.gateway.projects({}, 60)[0]), {'a' * 24})

    def test_an_answer_to_a_project_is_refused_or_unknown_and_never_repeated(self):
        self.decks.request.return_value = (200, {}, b'{"ok":true}')
        self.gateway.answer_project('a' * 24, 'm.7.1', 'text', 'Blue', 'ru')
        call = self.decks.request.call_args
        self.assertEqual((call.args[2], json.loads(call.args[3]), call.kwargs['language']),
                         ('/api/controller_answer', {'question': 'm.7.1', 'do': 'text', 'text': 'Blue'}, 'ru'))
        self.decks.request.return_value = (400, {}, json.dumps({'error': 'Этот вопрос уже закрыт'}).encode())
        with self.assertRaisesRegex(ValueError, 'уже закрыт'):
            self.gateway.answer_project('a' * 24, 'm.7.1', 'text', 'Blue', 'ru')
        self.decks.request.side_effect = OSError('reset')
        with self.assertRaises(RuntimeError):
            self.gateway.stop_task('a' * 24, 7, 'ru')
        self.assertEqual(self.decks.request.call_count, 3)

    def test_telegram_states_skip_computers_that_did_not_answer(self):
        def request(deck, method, path, *args, **kwargs):
            if deck == 'b' * 24:
                return 200, {}, b'not json'
            return 200, {}, b'{"telegram":{"bot":"deck_bot","enabled":true}}'
        self.decks.request.side_effect = request
        self.assertEqual(self.gateway.telegram_states(), [('a' * 24, 'Mac', {'bot': 'deck_bot', 'enabled': True})])
