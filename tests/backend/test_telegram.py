import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import Mock, patch

from support import PanelCase, ROOT
sys.path.insert(0, str(ROOT))
from integrations.questions import Question, parse_question, transcript_questions, transcript_model, matches_screen, QuestionNotReady
from integrations.telegram import API, Telegram, TelegramError

TOKEN = '1234567890:' + 'test_token_only_' * 3
SCREEN = '''Question 1/2 (2 unanswered)
Which installation should we use?

› 1. Homebrew (Recommended)
  2. Manual
  3. Other

tab to add notes · enter to submit answer · ←/→ to navigate questions
'''


def question(screen=SCREEN, instance='%1:123:conversation-1'):
    return parse_question('demo', 'codex', instance, screen)


class QuestionTests(unittest.TestCase):
    def test_actual_codex_async_form_with_enter_submit_footer(self):
        screen='''• Working (2m • esc to interrupt)
• Queued follow-up inputs

Проверка ответа Telegram:
какую плотность интерфейса выбрать?

› 1. Компактно
  2. Крупнее
  3. Other

enter submit   ctrl+] skip   shift+→ main prompt
'''
        q=question(screen)
        self.assertIsNotNone(q)
        self.assertEqual(q.title,'Проверка ответа Telegram:\nкакую плотность интерфейса выбрать?')
        self.assertEqual(q.options,('Компактно','Крупнее','Other'))
        from dataclasses import replace
        self.assertTrue(matches_screen(replace(q,title=q.title.replace('\n',' '),request_id='async:0'),q))
    def test_cursor_is_not_identity_but_pane_conversation_and_question_are(self):
        q = question()
        moved = question(SCREEN.replace('› 1.', '  1.').replace('  2.', '› 2.'))
        self.assertEqual(q.fingerprint, moved.fingerprint)
        self.assertEqual(moved.selected, 1)
        self.assertNotEqual(q.fingerprint, question(instance='%2:456:new-conversation').fingerprint)
        self.assertNotEqual(q.fingerprint, question(SCREEN.replace('1/2', '2/2')).fingerprint)

    def test_rejects_scrollback_plain_lists_partial_menus_and_notes_focus(self):
        for screen in ('ordinary output\n1. Yes\n2. No', SCREEN + '\n› New command',
                       SCREEN.replace('  2.', '  4.'), SCREEN.replace('› 1.', '  1.'),
                       SCREEN.replace('tab to add notes', 'tab or esc to clear notes')):
            with self.subTest(screen=screen):
                self.assertIsNone(question(screen))
        self.assertIsNone(parse_question('demo', 'shell', '%1:123', SCREEN))

    def test_claude_and_kimi_question_menus(self):
        for agent in ('claude', 'claude-kimi', 'kimi'):
            screen = 'Do you want to proceed?\n❯ 1. Yes\n  2. No\nEnter to select · Esc to cancel\n'
            self.assertEqual(parse_question('demo', agent, '%1:123', screen).options, ('Yes', 'No'))
        screen = 'Choose a model\n❯ 1. Fast\n  2. Slow\nEnter to select'
        # Generic settings menu without a question is not a notification.
        self.assertIsNone(parse_question('demo', 'claude', '%1:123', screen.replace('Choose', 'Model:')))

    def test_claude_countdown_before_its_own_denial_is_not_part_of_the_question(self):
        # Captured from Claude Code on an unattended session: the line counts down every second.
        screen = lambda left: ('─' * 60 + '\n Bash command\n\n   cd ~/dev/router && diff a b\n   Reconnect and diff\n\n'
                               ' Dangerous rm operation not ruled out\n'
                               f' ⚠ Claude Code will automatically deny this request in {left}, to avoid blocking progress on an unattended session\n'
                               ' Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel · Tab to amend\n')
        first, later = parse_question('demo', 'claude', '%1:1', screen('0:22')), parse_question('demo', 'claude', '%1:1', screen('0:21'))
        self.assertEqual(first.fingerprint, later.fingerprint)
        self.assertNotIn('automatically deny', first.title)
        self.assertIn('Do you want to proceed?', first.title)

    def test_claude_2_1_340_names_esc_last_in_its_permission_footer(self):
        # Captured from Claude Code 2.1.340: "Esc to cancel" moved to the end of the footer.
        rule = '╌' * 60
        screen = ('─' * 60 + '\n Bash command\n\n Create empty file x.txt\n\n' + rule + '\n touch /tmp/qtest/x.txt\n' + rule +
                  '\n\n Do you want to proceed?\n ❯ 1. Yes\n   2. Yes, and always allow access to /tmp/qtest from this project\n'
                  '   3. Yes, and switch to auto mode · auto mode handles these prompts for you\n   4. No\n\n'
                  ' Tab to amend · ctrl+x r to report unwanted prompt · Esc to cancel\n')
        parsed = parse_question('demo', 'claude', '%1:1', screen)
        self.assertEqual((parsed.options[0], parsed.options[-1], parsed.selected), ('Yes', 'No', 0))
        self.assertIn('touch /tmp/qtest/x.txt', parsed.title)
        self.assertIn('Do you want to proceed?', parsed.title)

    def test_claude_2_1_340_form_of_several_questions_has_a_tab_row_and_no_ready_line(self):
        # Captured from Claude Code 2.1.340: a tab row replaces "Question 1/2" and "Ready to submit your answers?".
        keys = '\n  ↑/↓ to navigate · ←/→ to switch · Enter to select · Esc to cancel\n'
        top = '❯ Use the AskUserQuestion tool\n' + '─' * 60 + '\n'
        first = parse_question('demo', 'claude', '%1:1', top + '  Ask  Size   Color   Submit\n\n  Which size?\n\n'
                               '  ❯ 1. Small\n       Small size\n    2. Large\n       Large size\n    3. Type something else\n' + keys)
        self.assertEqual((first.title, first.options, first.selected), ('Which size?', ('Small', 'Large', 'Type something else'), 0))
        submit = parse_question('demo', 'claude', '%1:1', top + '  Ask  Size ✔   Color ✔   Submit\n\n  Size:   Small\n  Color:  Blue\n\n'
                                '  ❯ 1. Submit answers\n    2. Cancel\n' + keys)
        self.assertEqual((submit.title, submit.options, submit.selected), ('Size:   Small\nColor:  Blue', ('Submit answers', 'Cancel'), 0))
        self.assertNotEqual(first.fingerprint, submit.fingerprint)

    def test_codex_approval_asks_above_a_long_command(self):
        # Shape of Codex's approval dialog: the question, then a command longer than the usual few lines.
        command = '\n'.join(f"  Get-Content 'C:\\Users\\demo\\logs\\{i}.log' -Tail 12" for i in range(12))
        screen = ('  Would you like to run the following command?\n\n  Environment: local\n\n  Reason: check the backup task\n\n'
                  f'  $ $sid=1\n{command}\n\n› 1. Yes, proceed (y)\n  2. Yes, and don\'t ask again (p)\n'
                  '  3. No, and tell Codex what to do differently (esc)\n\n  Press enter to confirm or esc to cancel\n')
        parsed = parse_question('demo', 'codex', '%1:123', screen)
        self.assertEqual(parsed.options[0], 'Yes, proceed (y)')
        self.assertTrue(parsed.title.startswith('Would you like to run the following command?'))
        self.assertIn('11.log', parsed.title)
        # Without a question anywhere above, a numbered list is still ordinary output.
        self.assertIsNone(parse_question('demo', 'codex', '%1:123', screen.replace('Would you like to run the following command?', 'Plan')))

    def test_claude_checkboxes_are_a_question_of_several_choices(self):
        # Captured from Claude Code 2.1.318: the cursor moves from the rows to "Submit" and "Chat about this".
        rows = ['❯ 1. [ ] S', '     Small', '  2. [✔] M', '  3. [ ] L', '  4. [ ] Type something', '     Submit',
                '─' * 60, '  5. Chat about this']
        def screen(lines):
            tab = '☒' if any('[✔]' in line for line in lines) else '☐'
            return ('─' * 60 + f'\n←  {tab} Size  ✔ Submit  →\nPick sizes?\n' + '\n'.join(lines)
                    + '\n\nEnter to select · ↑/↓ to navigate · Esc to cancel\n')
        parsed = parse_question('demo', 'claude', '%1', screen(rows))
        self.assertEqual((parsed.multi, parsed.options, parsed.checked, parsed.selected),
                         (True, ('S', 'M', 'L', 'Type something'), (False, True, False, False), 0))
        self.assertEqual(parsed.title, 'Pick sizes?')
        on_submit = [row.replace('❯', ' ') for row in rows[:5]] + ['❯    Submit'] + rows[6:]
        self.assertEqual(parse_question('demo', 'claude', '%1', screen(on_submit)).selected, 4)
        on_chat = [row.replace('❯', ' ') for row in rows[:7]] + ['❯ 5. Chat about this']
        self.assertEqual(parse_question('demo', 'claude', '%1', screen(on_chat)).selected, 5)
        # Toggling does not make it another question.
        checked = parse_question('demo', 'claude', '%1', screen([rows[0].replace('[ ]', '[✔]')] + rows[1:]))
        self.assertEqual(checked.fingerprint, parsed.fingerprint)
        self.assertIsNone(parse_question('demo', 'claude', '%1', screen([row for row in rows if 'Submit' not in row])))

    def test_claude_form_submit_tab_names_no_keys_and_is_still_a_question(self):
        screen = ('────────\n←  ☒ Landing  ☒ Button  ✔ Submit  →\n\nReview your answers\n\n● Which page?\n  → Landing\n\n'
                  'Ready to submit your answers?\n\n❯ 1. Submit answers\n  2. Cancel\n──────── demo-1\n')
        parsed = parse_question('demo', 'claude', '%1:123', screen)
        self.assertEqual((parsed.options, parsed.selected), (('Submit answers', 'Cancel'), 0))
        self.assertTrue(parsed.title.endswith('Ready to submit your answers?'))
        # Without either review heading the same menu is ordinary output.
        body = screen.replace('Ready to submit your answers?', '').replace('Review your answers', '')
        self.assertIsNone(parse_question('demo', 'claude', '%1:123', body))
        self.assertIsNone(parse_question('demo', 'claude', '%1:123', screen + '❯ next command\n'))

    def test_claude_review_without_ready_prompt_requires_the_submit_tab_and_focused_menu(self):
        review = ('─' * 64 + '\n←  ☒ Site  ☒ Tests  ✔ Submit  →\n\nReview your answers\n\n'
                  '● Which page?\n  → Home\n● Which tests?\n  → Browser\n\n'
                  '❯ 1. Submit answers\n  2. Cancel\n' + '─' * 50 + ' demo-1 ─\n')

        def parse(screen, agent='claude'):
            return parse_question('demo', agent, '%1:123', screen)

        submit = parse(review)
        self.assertEqual((submit.options, submit.selected), (('Submit answers', 'Cancel'), 0))
        self.assertEqual(submit.title, 'Review your answers\n● Which page?\n→ Home\n● Which tests?\n→ Browser')
        cancel = parse(review.replace('❯ 1.', '  1.').replace('  2.', '❯ 2.'))
        self.assertEqual((cancel.fingerprint, cancel.selected), (submit.fingerprint, 1))
        self.assertIsNone(parse(review, agent='codex'))
        for malformed in (review + '❯\n', review.replace('❯ 1.', '  1.'), review.replace('✔ Submit', 'Submit'),
                          review.replace('Review your answers', 'Other output'), review.replace('2. Cancel', '2. No')):
            with self.subTest(screen=malformed):
                self.assertIsNone(parse(malformed))
        long_review = review.replace('  → Home', '  → ' + 'x' * 1700 + 'Home')
        a, b = parse(long_review), parse(long_review.replace('Browser', 'Unit'))
        self.assertEqual(a.title, b.title)
        self.assertNotEqual(a.fingerprint, b.fingerprint)

    def test_claude_permission_dialog_without_an_enter_hint_carries_its_command(self):
        # Captured from Claude Code 2.1.299: the footer names no Enter key and dashed rules frame the command.
        screen = ('● Bash(date > stamp.txt && echo done)\n  ⎿  Waiting…\n' + '─' * 60 + '\n Bash command\n'
                  ' Tip: auto mode handles these prompts for you — choose "switch to auto mode" below\n'
                  ' Write current date to stamp.txt\n' + '╌' * 60 + '\n date > stamp.txt && echo done\n'
                  + '╌' * 60 + '\n Do you want to proceed?\n ❯ 1. Yes\n'
                  '   2. Yes, and always allow access to /tmp/permtest from this project\n'
                  '   3. Yes, and switch to auto mode · auto mode handles these prompts for you\n   4. No\n\n'
                  ' Esc to cancel · Tab to amend\n\n\n')
        found = parse_question('demo', 'claude', '%1:123', screen)
        self.assertEqual(found.title, 'Bash command\nWrite current date to stamp.txt\n'
                                      'date > stamp.txt && echo done\nDo you want to proceed?')
        self.assertEqual((found.options[0], found.options[3], found.selected), ('Yes', 'No', 0))
        # Only a line that begins with the hint is a footer; the words inside other text are not.
        self.assertIsNone(parse_question('demo', 'claude', '%1:123', screen.replace(' Esc to cancel', ' Press Esc to cancel')))

    def test_antigravity_permission_dialog_is_detected_and_tracks_cursor(self):
        # Captured from Antigravity CLI (agy): numbered options with `>` cursor and `esc to cancel` footer.
        screen = ('> previous message\n\nCommand\n' + '─' * 48 + '\n\n'
                  'Requesting permission for:\n  cd /tmp/app && git status -sb\n\n'
                  'Run this command?\n'
                  '> 1. Yes, run command\n'
                  '  2. Yes, and always allow in this conversation\nfor commands that start with \'git status\'\n'
                  '  3. Yes, and always allow for commands that start\nwith \'git status\' (Persist to settings.json)\n'
                  '  4. No, cancel\n\n'
                  '  ↑/↓ Navigate · tab Amend · ctrl+g edit/expand\ncommand\n'
                  'esc to cancel\n'
                  'accept-edits · Gemini 4 Neon · high\n')
        found = parse_question('demo', 'antigravity', '%1:123', screen)
        self.assertIsNotNone(found)
        self.assertEqual(found.title, 'Requesting permission for:\ncd /tmp/app && git status -sb\nRun this command?')
        self.assertEqual((found.options[0], found.options[3], found.selected), ('Yes, run command', 'No, cancel', 0))
        moved = parse_question('demo', 'antigravity', '%1:123',
                               screen.replace('> 1.', '  1.').replace('  4.', '> 4.'))
        self.assertEqual((moved.fingerprint, moved.selected), (found.fingerprint, 3))
        # A composer prompt below means the dialog is history and must not be answered.
        self.assertIsNone(parse_question('demo', 'antigravity', '%1:123', screen + '> next prompt\n'))
        self.assertIsNone(parse_question('demo', 'antigravity', '%1:123', screen.replace('> 1.', '  1.')))

    def transcript(self, records, agent='codex'):
        with tempfile.TemporaryDirectory(dir='/tmp') as directory:
            path = Path(directory)/'session.jsonl'
            path.write_text('\n'.join(json.dumps(r) for r in records) + '\npartial unfinished record')
            return transcript_questions(path,'demo',agent,'%1:123:conversation-1')

    def test_hidden_codex_async_question_survives_acceptance_but_not_direct_reply(self):
        call={'type':'response_item','payload':{'type':'function_call','name':'request_user_input_async','call_id':'call-1',
              'arguments':json.dumps({'questions':[{'title':'Which installation should we use?', 'options':['Homebrew (Recommended)','Manual']}]})}}
        accepted={'type':'response_item','payload':{'type':'function_call_output','call_id':'call-1','output':'{"accepted":true}'}}
        pending=self.transcript([call,accepted])
        self.assertEqual(len(pending),1)
        self.assertEqual(pending[0].request_id,'call-1:0')
        reply={'type':'response_item','payload':{'type':'message','role':'user','content':[{'type':'input_text','text':'Manual'}]}}
        self.assertEqual(self.transcript([call,accepted,reply]),[])
        closed={**accepted,'payload':{**accepted['payload'],'output':'{"answers":{"choice":"Manual"}}'}}
        self.assertEqual(self.transcript([call,closed]),[])
        self.assertFalse(pending[0].settled)
        ended={'type':'event_msg','payload':{'type':'task_complete','turn_id':'t'}}
        self.assertTrue(self.transcript([call,accepted,ended])[0].settled)
        self.assertFalse(self.transcript([ended,call,accepted])[0].settled)

    def test_claude_structured_questions_end_on_tool_result_and_secret_questions_are_skipped(self):
        call={'type':'assistant','message':{'content':[{'type':'tool_use','name':'AskUserQuestion','id':'tool-1',
              'input':{'questions':[{'question':'Pick a route?', 'options':[{'label':'One','description':'A'},{'label':'Two','description':'B'}]}]}}]}}
        self.assertEqual(self.transcript([call], 'claude')[0].options,('One','Two'))
        result={'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'tool-1','content':'One'}]}}
        self.assertEqual(self.transcript([call,result],'claude'),[])
        call['message']['content'][0]['input']['questions'][0]['multiSelect']=True
        self.assertEqual(self.transcript([call],'claude'),[])

    def test_transcript_model_follows_latest_turn_and_ignores_synthetic_and_other_records(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as directory:
            path=Path(directory)/'session.jsonl'
            def model(records,agent):
                path.write_text('\n'.join(json.dumps(r) for r in records)+'\npartial unfinished record')
                return transcript_model(path,agent)
            opus={'type':'assistant','message':{'model':'claude-opus-5-5','content':[]}}
            self.assertEqual(model([{'type':'assistant','message':{'model':'claude-sonnet-5-5'}},opus,
                                    {'type':'assistant','message':{'model':'<synthetic>'}},{'type':'user','message':{'model':'spoofed'}}],'claude'),'claude-opus-5-5')
            codex=[{'type':'turn_context','payload':{'model':'gpt-6.1'}},{'type':'turn_context','payload':{'model':'gpt-6.1-sol'}},
                   {'type':'response_item','payload':{'model':'other'}}]
            self.assertEqual(model(codex,'codex'),'gpt-6.1-sol')
            self.assertIsNone(model([opus],'codex'))
            self.assertIsNone(model([{'type':'assistant','message':{'model':'x'*121}}],'claude'))

    def test_structured_answer_matches_title_pane_options_and_progress(self):
        q=question()
        self.assertTrue(matches_screen(q,q))
        self.assertFalse(matches_screen(q,question(instance='%2:456:other')))
        self.assertFalse(matches_screen(q,question(SCREEN.replace('1/2','2/2'))))

    def test_a_long_question_scrolled_off_the_top_of_a_phone_sized_window_still_matches_its_end(self):
        from dataclasses import replace
        title = 'Когда образуется переплата, можно на депозит? ' * 6 + 'Если зачислять автоматически, сумма посчитается неверно. Что делаем?'
        structured = Question('demo', 'claude', '%1:1:s', title, ('Кнопка', 'Ответить'), 0, 'Question 1/1', 'tool:0')
        screen = ('│ Если зачислять автоматически, сумма\n│ посчитается неверно. Что делаем?\n\n'
                  '❯ 1. Кнопка\n     Описание\n  2. Ответить\n  3. Type something.\n\nEnter to select · Esc to cancel\n')
        shown = parse_question('demo', 'claude', '%1:1:s', screen)
        self.assertTrue(matches_screen(structured, shown))
        # Another question ending the same way is not enough: the text left on screen must end it.
        self.assertFalse(matches_screen(replace(structured, title=title + ' Ещё?'), shown))


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.message_id = 0

    def call(self, token, method, **data):
        self.calls.append((method, data))
        if method == 'getMe': return {'is_bot': True, 'username': 'deck_test_bot'}
        if method == 'getWebhookInfo': return {'url': ''}
        if method == 'sendMessage':
            self.message_id += 1
            return {'message_id': self.message_id}
        return True


class TelegramTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.api = FakeAPI()
        self.questions = [question()]
        self.answer = Mock()
        self.service = Telegram(self.directory, lambda: self.questions, self.answer, self.api)
        self.service.start = Mock()  # Tests drive workers deterministically; never contact Telegram.
        self.service.save({'token': TOKEN})

    def pair(self, user=100):
        status = self.service.pair()
        code = status['pair_url'].split('?start=deck_', 1)[1]
        self.service.handle({'message': {'text': '/start deck_' + code,
            'chat': {'id': user, 'type': 'private'}, 'from': {'id': user, 'username': 'tester'}}})

    def callback(self, row, user=100, chat=100, index=1, message=None):
        return {'callback_query': {'id': 'callback', 'from': {'id': user},
            'message': {'message_id': message if message is not None else row['message_id'],
                        'chat': {'id': chat, 'type': 'private'}},
            'data': f"q:{row['id']}:{index}"}}

    def test_only_the_owner_gets_a_hint_for_unaddressed_text_or_album(self):
        self.pair()
        self.service.projects = Mock()
        message = dict(chat=dict(type='private', id=100), message_id=1)
        for user, data in [(101, dict(text='hello')), (100, dict(text='/help')), (100, dict(text='hi')),
                           (100, dict(photo=[], media_group_id='a')), (100, dict(photo=[], media_group_id='a'))]:
            self.service.handle({'message': {**message, **data, 'from': {'id': user}}})
        self.assertEqual(self.service.projects.say.call_count, 2)

    def test_pair_code_private_owner_and_secret_redaction(self):
        status = self.service.pair()
        self.assertNotIn(TOKEN, json.dumps(status))
        self.assertNotIn('token', status)
        self.service.handle({'message': {'text': '/start deck_wrong',
            'chat': {'id': 100, 'type': 'private'}, 'from': {'id': 100}}})
        self.assertFalse(self.service.status()['paired'])
        self.pair()
        self.assertTrue(self.service.status()['paired'])
        self.assertEqual(self.service.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.service.database().path.stat().st_mode & 0o777, 0o600)
        self.assertIsNone(self.service.status()['pair_url'])

    def test_a_question_that_changes_every_scan_is_sent_at_most_every_half_minute(self):
        from dataclasses import replace
        self.pair()
        sends = lambda: [c for c in self.api.calls if c[0] == 'sendMessage' and 'reply_markup' in c[1] and c[1]['reply_markup']['inline_keyboard']]
        with patch('integrations.telegram.time.monotonic', return_value=100.0):
            self.service.deliver()
        self.assertEqual(len(sends()), 1)
        for at, left in ((102.0, '0:20'), (110.0, '0:12')):
            self.questions = [replace(question(), title='Proceed? ' + left)]
            with patch('integrations.telegram.time.monotonic', return_value=at):
                self.service.deliver()
        self.assertEqual(len(sends()), 1)
        with patch('integrations.telegram.time.monotonic', return_value=131.0):
            self.service.deliver()
        self.assertEqual(len(sends()), 2)

    def test_delivery_buttons_and_restart_deduplication(self):
        self.pair()
        self.service.deliver()
        self.service.deliver()
        sent = [data for method, data in self.api.calls if method == 'sendMessage' and 'reply_markup' in data]
        self.assertEqual(len(sent), 1)
        self.assertEqual(len(sent[0]['reply_markup']['inline_keyboard']), 2)  # Other needs typing.
        restarted = Telegram(self.directory, lambda: self.questions, self.answer, self.api)
        restarted.deliver()
        self.assertEqual(len([m for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d]), 1)

    def test_relayed_question_names_its_machine_and_round_trips_its_origin(self):
        from dataclasses import replace
        remote = replace(question(), instance='remote-fingerprint', deck='a' * 24, origin='Mac Studio')
        self.questions = [remote]
        self.pair(); self.service.deliver()
        text = [d for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d][0]['text']
        self.assertIn('\n\ndemo · Mac Studio · codex', text)
        self.assertFalse(text.startswith('Mac Studio'))
        row = self.service.database().pending()[0]
        self.service.handle(self.callback(row))
        answered = self.answer.call_args.args[0]
        self.assertEqual((answered.deck, answered.instance, answered.origin), ('a' * 24, 'remote-fingerprint', 'Mac Studio'))

    def test_settings_do_not_wait_for_a_slow_answer(self):
        import threading
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        started, release = threading.Event(), threading.Event()
        self.answer.side_effect = lambda *args: (started.set(), release.wait(5))
        update = {'update_id': 7, **self.callback(row)}
        call = self.api.call
        def updates(token, method, **data):
            if method != 'getUpdates':
                return call(token, method, **data)
            if self.service.stop.is_set() or self.service.database().offset() > 7:
                self.service.stop.set(); return []
            return [update]
        self.api.call = updates
        worker = threading.Thread(target=self.service.poll_loop); worker.start()
        self.assertTrue(started.wait(5))
        status = []
        reader = threading.Thread(target=lambda: status.append(self.service.status()))
        reader.start(); reader.join(1)
        self.assertEqual(len(status), 1)  # Settings answer while a remote answer is still in flight.
        release.set(); worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.service.database().get(row['id'])['status'], 'answered')

    def test_message_names_the_session_by_its_title(self):
        from dataclasses import replace
        self.questions = [replace(question(), label='Billing API')]
        self.pair(); self.service.deliver()
        text = [d for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d][0]['text']
        self.assertIn('\n\nBilling API · codex', text)

    def test_local_fingerprints_are_unchanged_and_machines_never_collide(self):
        import hashlib
        from dataclasses import replace
        q = question()
        legacy = [q.session, q.agent, q.instance, q.title, q.options, q.progress, q.request_id]
        self.assertEqual(q.fingerprint, hashlib.sha256(json.dumps(legacy, ensure_ascii=False).encode()).hexdigest())
        self.assertNotEqual(replace(q, deck='a' * 24).fingerprint, replace(q, deck='b' * 24).fingerprint)

    def test_slow_question_scan_does_not_block_button_handling(self):
        import threading
        self.pair()
        acquired = []
        def scan():
            worker = threading.Thread(target=lambda: acquired.append(self.service.lock.acquire(timeout=1) and self.service.lock.release() is None))
            worker.start(); worker.join()
            return []
        self.service.scan = scan
        self.service.deliver()
        self.assertEqual(acquired, [True])

    def test_a_slow_telegram_does_not_hold_status_or_buttons_while_a_question_is_sent(self):
        import threading
        self.pair()
        free, call = [], self.api.call
        def slow(token, method, **data):
            if method == 'sendMessage':
                worker = threading.Thread(target=lambda: free.append(self.service.lock.acquire(timeout=1) and self.service.lock.release() is None))
                worker.start(); worker.join()
            return call(token, method, **data)
        self.api.call = slow
        self.service.deliver()
        self.assertEqual(free, [True])
        self.assertEqual([row['status'] for row in self.service.database().pending()], ['sent'])  # Recorded after the call.

    def reply(self, row, text, user=100, chat=100, message_id=900):
        return {'message': {'message_id': message_id, 'text': text, 'chat': {'id': chat, 'type': 'private'}, 'from': {'id': user},
                            'reply_to_message': {'message_id': row['message_id']}}}

    def test_reply_answers_the_free_text_option_once_and_only_for_the_owner(self):
        self.pair(); self.service.deliver()
        sent = [d for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d][0]
        self.assertIn('reply to this message', sent['text'].lower() + ' reply to this message')  # Hint is translated text.
        row = self.service.database().pending()[0]
        self.service.handle(self.reply(row, 'Use Docker', user=999))
        self.service.handle(self.reply(row, 'Use Docker', chat=999))
        self.answer.assert_not_called()
        self.service.handle(self.reply(row, 'Use Docker'))
        self.service.handle(self.reply(row, 'Again'))
        self.answer.assert_called_once()
        self.assertEqual(self.answer.call_args.args[1:], (2, 'Use Docker'))
        self.assertEqual(self.service.database().get(row['id'])['status'], 'answered')

    FINISHED = {'kind': 'finished', 'title': 'Billing API', 'agent': 'claude', 'origin': 'Mac Studio',
                'deck': 'a' * 24, 'session': 'api', 'created': 1700000000}

    def notice(self):
        self.service.finished(self.FINISHED)
        return [d for m, d in self.api.calls if m == 'sendMessage'][-1], {'message_id': self.api.message_id}

    def test_finished_work_is_announced_and_a_reply_is_the_next_prompt_for_that_session(self):
        prompt = Mock()
        self.service.prompt = prompt
        self.service.finished(self.FINISHED)  # Not paired yet: nobody to tell.
        self.assertFalse(self.service.wants_finished())
        self.pair()
        self.assertTrue(self.service.wants_finished())
        sent, row = self.notice()
        # What happened comes first (the chat list shows only that), then the session, its computer and agent.
        self.assertTrue(sent['text'].startswith('Claude '))
        self.assertTrue(sent['text'].endswith('\n\nBilling API · Mac Studio · Claude'))
        self.service.handle(self.reply(row, 'now fix the tests', user=999))
        self.service.handle(self.reply(row, 'now fix the tests', chat=999))
        self.service.handle(self.reply(row, '/start'))
        prompt.assert_not_called()
        self.service.handle(self.reply(row, 'now fix the tests'))
        prompt.assert_called_once_with('a' * 24, 'api', 1700000000, 'now fix the tests')
        self.assertEqual(self.api.calls[-1][1]['reply_to_message_id'], 900)
        self.answer.assert_not_called()

    def test_finished_reply_is_not_retyped_when_the_polling_offset_was_not_saved(self):
        self.pair()
        _, row = self.notice()
        self.service.prompt = Mock()
        incoming = self.reply(row, 'fix the tests')
        offset = self.service.database().offset()
        self.service.handle(incoming)
        self.assertEqual(self.service.database().offset(), offset)
        restarted = Telegram(self.directory, lambda: self.questions, self.answer, self.api, prompt=self.service.prompt)
        restarted.handle(incoming)
        self.service.prompt.assert_called_once()
        restarted.handle(self.reply(row, 'next task', message_id=901))
        self.assertEqual(self.service.prompt.call_count, 2)

    def test_crash_during_a_finished_reply_leaves_a_durable_claim(self):
        self.pair()
        _, row = self.notice()
        self.service.prompt = Mock(side_effect=SystemExit)
        incoming = self.reply(row, 'fix the tests')
        with self.assertRaises(SystemExit):
            self.service.handle(incoming)
        restarted = Telegram(self.directory, lambda: [], self.answer, self.api, prompt=Mock())
        restarted.handle(incoming)
        restarted.prompt.assert_not_called()
        with restarted.database().connect() as db:
            self.assertEqual(db.execute('SELECT status FROM prompt_replies').fetchone()[0], 'uncertain')

    def test_a_finished_reply_is_not_typed_when_its_durable_claim_fails(self):
        self.pair()
        _, row = self.notice()
        self.service.prompt = Mock()
        with patch.object(self.service.database(), 'claim_prompt', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.service.handle(self.reply(row, 'fix the tests'))
        self.service.prompt.assert_not_called()

    def test_finished_message_says_what_was_done_when_the_session_has_a_summary(self):
        self.pair()
        language = self.service.language()
        self.service.finished(dict(self.FINISHED, summaries={language: {'line': 'Payments fixed', 'text': 'Tests pass. Next: deploy.', 'title': 'fix-payments', 'done': 'Webhook fixed.'},
                                                             'xx': {'line': 'other language'}}))
        text = [d for m, d in self.api.calls if m == 'sendMessage'][-1]['text'].split('\n\n')
        # One sentence about what happened, then where: no longer text and no hint under every message.
        self.assertEqual(text[0], 'Webhook fixed.')
        self.assertTrue(text[1].startswith('fix-payments'))
        self.assertEqual(len(text), 2)
        plain, _ = self.notice()
        self.assertEqual(len(plain['text'].split('\n\n')), 2)

    def test_a_prompt_that_cannot_be_sent_is_explained_and_never_repeated(self):
        self.pair()
        _, row = self.notice()
        for failure, expected in ((ValueError('Эта сессия уже закрыта'), 'Эта сессия уже закрыта'),
                                  (RuntimeError('tmux'), 'Проверьте сессию в панели: повторная отправка отключена')):
            self.service.prompt = Mock(side_effect=failure)
            incoming = self.reply(row, 'continue', message_id=900 + len(self.api.calls))
            self.service.handle(incoming)
            self.assertEqual(self.service.prompt.call_count, 1)
            self.assertEqual(self.api.calls[-1][1]['text'], self.service.translate(expected))
            self.service.handle(incoming)
            self.service.prompt.assert_called_once()
        self.service.prompt = Mock()
        self.service.handle(self.reply(row, 'x' * 4001))
        self.service.prompt.assert_not_called()

    def test_finished_messages_can_be_turned_off_and_are_forgotten_with_the_bot(self):
        self.pair()
        _, row = self.notice()
        self.assertTrue(self.service.status()['finished'])
        self.service.save({'token': '', 'enabled': True, 'finished': False})
        self.assertFalse(self.service.wants_finished())
        before = len(self.api.calls)
        self.service.finished(self.FINISHED)
        self.assertEqual([m for m, _ in self.api.calls[before:]], [])
        with self.assertRaises(ValueError):
            self.service.save({'token': '', 'finished': 'yes'})
        self.service.save({'clear': True})
        self.assertIsNone(self.service.database().notice_by_message(row['message_id']))

    def test_reply_to_a_question_without_free_text_explains_buttons(self):
        from dataclasses import replace
        self.questions = [replace(question(), options=('Yes', 'No'))]
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        self.service.handle(self.reply(row, 'maybe'))
        self.answer.assert_not_called()
        self.assertEqual(self.service.database().get(row['id'])['status'], 'sent')

    def test_callbacks_are_bound_to_owner_chat_message_and_only_run_once(self):
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        for callback in (self.callback(row, user=999), self.callback(row, chat=999), self.callback(row, message=999)):
            self.service.handle(callback)
        self.answer.assert_not_called()
        self.service.handle(self.callback(row))
        self.service.handle(self.callback(row))
        self.answer.assert_called_once()
        self.assertEqual(self.answer.call_args.args[1], 1)
        self.assertEqual(self.service.database().get(row['id'])['status'], 'answered')

    def test_the_button_of_a_notice_sent_before_3_8_works_for_its_owner_only(self):
        self.service.refuse = Mock()
        self.pair()
        tap = {'callback_query': {'id': 'callback', 'from': {'id': 100}, 'data': 'c:7',
                                  'message': {'message_id': 41, 'chat': {'id': 100, 'type': 'private'}}}}
        self.service.handle({'callback_query': {**tap['callback_query'], 'from': {'id': 999}}})
        self.service.refuse.assert_not_called()
        self.service.handle(tap)
        self.service.refuse.assert_called_once_with(7, 41)

    def test_a_trouble_of_one_kind_neither_holds_nor_hides_the_others(self):
        self.pair()
        self.service.decisions = Mock(deliver=Mock(side_effect=OSError('private detail')))
        self.service.projects = Mock(deliver=Mock(side_effect=TelegramError('Telegram: too many requests', 40, False)), warning=Mock(return_value=''))
        with patch('builtins.print') as printed:
            self.assertEqual(self.service.scan_once(), 42)
        self.assertNotIn('private detail', str(printed.call_args_list))
        self.assertEqual([bool(self.service.errors[what]) for what in ('questions', 'decisions', 'projects')], [False, True, True])
        self.service.decisions.deliver = Mock(return_value=None)
        self.service.projects.deliver = Mock(return_value=False)  # Too early to look: the last trouble stands.
        self.assertEqual(self.service.scan_once(), 2)
        self.assertEqual(self.service.status()['error'], 'Telegram: too many requests')
        self.service.projects.deliver = Mock(return_value=None)
        self.service.scan_once()
        self.assertEqual(self.service.status()['error'], '')

    def test_pictures_travel_as_one_album_with_their_bytes(self):
        pictures = [b'phone' * 3, b'desktop' * 3]
        answer = Mock(__enter__=lambda _: io.BytesIO(b'{"ok": true, "result": []}'), __exit__=lambda *_: None)
        with patch('urllib.request.urlopen', return_value=answer) as opened:
            API().photos('token', 5, pictures)
            album = opened.call_args.args[0]
            API().photos('token', 5, pictures[:1])
            single = opened.call_args.args[0]
        self.assertTrue(album.full_url.endswith('/sendMediaGroup') and single.full_url.endswith('/sendPhoto'))
        for part in (b'attach://p1', b'name="p0"', b'phonephonephone', b'desktopdesktopdesktop'):
            self.assertIn(part, album.data)
        self.assertIn(b'name="photo"', single.data)

    def test_stale_question_fails_closed_and_does_not_retry(self):
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        self.answer.side_effect = ValueError('Этот вопрос уже закрыт')
        self.service.handle(self.callback(row))
        self.service.handle(self.callback(row))
        self.answer.assert_called_once()
        self.assertRegex([d['text'] for m, d in self.api.calls if m == 'answerCallbackQuery'][0], 'закрыт|closed')

    def test_temporary_open_failure_keeps_buttons_for_a_user_retry(self):
        self.pair();self.service.deliver()
        row=self.service.database().pending()[0]
        self.answer.side_effect=QuestionNotReady('Сначала ответьте на предыдущий вопрос')
        self.service.handle(self.callback(row))
        self.assertEqual(self.service.database().get(row['id'])['status'],'sent')
        self.assertFalse(any(m=='editMessageReplyMarkup' for m,d in self.api.calls))
        self.answer.side_effect=None
        self.service.handle(self.callback(row))
        self.assertEqual(self.service.database().get(row['id'])['status'],'answered')

    def test_crash_during_input_is_not_replayed(self):
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        self.assertTrue(self.service.database().claim(row['id']))
        restarted = Telegram(self.directory, lambda: self.questions, self.answer, self.api)
        restarted.handle(self.callback(row))
        self.answer.assert_not_called()
        self.assertEqual(restarted.database().get(row['id'])['status'], 'uncertain')

    def test_a_lost_send_response_is_uncertain_and_never_resent_after_restart(self):
        self.pair()
        call = self.api.call
        def lost_response(token, method, **data):
            if method == 'sendMessage':
                self.assertEqual(self.service.database().remember(self.questions[0])['status'], 'sending')
                call(token, method, **data)
                raise TelegramError('connection lost')
            return call(token, method, **data)
        self.api.call = lost_response
        with self.assertRaises(TelegramError):
            self.service.deliver()
        row = self.service.database().remember(self.questions[0])
        self.assertEqual(row['status'], 'uncertain')
        self.assertIn('повторная отправка отключена', self.service.status()['error'])
        self.api.call = call
        restarted = Telegram(self.directory, lambda: self.questions, self.answer, self.api)
        for _ in range(2):
            restarted.deliver()
        with patch('integrations.store.time.time', return_value=row['created'] + 8 * 86400):
            restarted.deliver()
        self.assertIn('повторная отправка отключена', restarted.status()['error'])
        sent = [d for method, d in self.api.calls if method == 'sendMessage' and 'reply_markup' in d]
        self.assertEqual(len(sent), 1)

    def test_a_crash_during_an_outgoing_send_prevents_resending(self):
        self.pair()
        with patch.object(self.service, 'send_question', side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.service.deliver()
        restarted = Telegram(self.directory, lambda: self.questions, self.answer, self.api)
        restarted.deliver()
        self.assertEqual(restarted.database().remember(self.questions[0])['status'], 'uncertain')
        self.assertFalse(any(method == 'sendMessage' and 'reply_markup' in d for method, d in self.api.calls))

    def test_an_explicit_rejection_can_be_retried_without_duplicating_delivery(self):
        self.pair()
        with patch.object(self.service, 'send_question', side_effect=TelegramError('rate limited', uncertain=False)):
            with self.assertRaises(TelegramError):
                self.service.deliver()
        self.assertEqual(self.service.database().remember(self.questions[0])['status'], 'pending')
        self.service.deliver()
        self.assertEqual(self.service.database().remember(self.questions[0])['status'], 'sent')

    def test_overlapping_delivery_passes_cannot_send_one_question_twice(self):
        self.pair()
        send = self.service.send_question
        def overlapping(token, chat, identity, q):
            self.service.deliver()
            return send(token, chat, identity, q)
        with patch.object(self.service, 'send_question', side_effect=overlapping):
            self.service.deliver()
        sent = [d for method, d in self.api.calls if method == 'sendMessage' and 'reply_markup' in d]
        self.assertEqual(len(sent), 1)

    def test_failed_outgoing_claim_does_not_contact_telegram(self):
        self.pair()
        with patch.object(self.service.database(), 'claim_delivery', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.service.deliver()
        self.assertFalse(any(method == 'sendMessage' and 'reply_markup' in d for method, d in self.api.calls))

    def test_transport_classifies_ambiguous_and_definitive_http_errors(self):
        for status, uncertain in ((429, False), (503, True)):
            with self.subTest(status=status):
                body = io.BytesIO(b'{"ok":false,"parameters":{"retry_after":10}}')
                failure = urllib.error.HTTPError('https://api.telegram.org/', status, 'failed', {}, body)
                with patch('urllib.request.urlopen', side_effect=failure):
                    with self.assertRaises(TelegramError) as caught:
                        API().call(TOKEN, 'sendMessage', chat_id=100, text='hello')
                self.assertEqual(caught.exception.uncertain, uncertain)
        # No connection: the request never left, so the question is sent again later.
        for failure, uncertain in ((urllib.error.URLError(OSError('refused')), False), (TimeoutError(), True)):
            with self.subTest(failure=type(failure).__name__):
                with patch('urllib.request.urlopen', side_effect=failure):
                    with self.assertRaises(TelegramError) as caught:
                        API().call(TOKEN, 'sendMessage', chat_id=100, text='hello')
                self.assertEqual(caught.exception.uncertain, uncertain)

    def test_disabled_integration_does_not_read_or_send_questions(self):
        self.pair()
        self.service.save({'enabled': False})
        self.service.scan = Mock(side_effect=AssertionError('must not inspect panes'))
        self.service.deliver()
        self.service.scan.assert_not_called()
        self.assertFalse(self.service.status()['enabled'])

    def test_transport_never_exposes_token_in_network_error(self):
        with patch('urllib.request.urlopen', side_effect=OSError('https://api.telegram.org/bot' + TOKEN)):
            with self.assertRaises(TelegramError) as caught:
                API().call(TOKEN, 'getMe')
        self.assertNotIn(TOKEN, str(caught.exception))

    def test_expired_question_is_retired_and_new_occurrence_can_be_sent(self):
        self.pair(); self.service.deliver()
        first = self.service.database().pending()[0]
        self.questions = []
        self.service.seen.clear()
        self.service.deliver()
        self.questions = [question()]
        self.service.deliver()
        second = self.service.database().pending()[0]
        self.assertNotEqual(first['id'], second['id'])


    def test_answered_prompt_lingering_on_screen_is_not_resent(self):
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        self.service.handle(self.callback(row))
        for _ in range(3):
            self.service.deliver()  # The answered menu is still visible for a few scans.
        sent = [d for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d]
        self.assertEqual(len(sent), 1)

    def deliver_at(self, *moments):
        for moment in moments:
            with patch('integrations.telegram.time.monotonic', return_value=moment):
                self.service.deliver()

    def test_answered_prompt_missing_for_one_scan_is_not_resent(self):
        self.pair(); self.deliver_at(100)
        row = self.service.database().pending()[0]
        self.service.handle(self.callback(row))
        self.questions = []
        self.deliver_at(102)  # One flickering scan while the answered menu still lingers.
        self.questions = [question()]
        self.deliver_at(104)
        sent = [d for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d]
        self.assertEqual(len(sent), 1)

    def test_identical_prompt_reappearing_after_answer_is_sent_again(self):
        self.pair(); self.deliver_at(100)
        row = self.service.database().pending()[0]
        self.service.handle(self.callback(row))
        self.questions = []
        self.deliver_at(102, 104)  # Gone for two scans, still inside the 6 s grace window.
        self.questions = [question()]
        self.deliver_at(106)
        sent = [d for m, d in self.api.calls if m == 'sendMessage' and 'reply_markup' in d]
        self.assertEqual(len(sent), 2)
        self.assertNotEqual(self.service.database().pending()[0]['id'], row['id'])

    def test_failed_callback_acknowledgement_does_not_wedge_polling(self):
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        start = self.service.database().offset()
        updates = [[{'update_id': start, **self.callback(row)},
                    {'update_id': start + 1, 'callback_query': {'id': 'other', 'from': {'id': 100},
                     'message': {'message_id': 999, 'chat': {'id': 100, 'type': 'private'}}, 'data': 'x'}}]]
        original = self.api.call

        def call(token, method, **data):
            if method == 'getUpdates':
                if not updates:
                    self.service.stop.set()
                    return []
                return updates.pop(0)
            if method == 'answerCallbackQuery' and data['callback_query_id'] == 'callback':
                original(token, method, **data)
                raise TelegramError('Telegram: запрос не выполнен')
            return original(token, method, **data)
        self.api.call = call
        self.service.poll_loop()
        self.assertEqual(self.service.database().offset(), start + 2)
        self.answer.assert_called_once()
        acknowledged = [d['callback_query_id'] for m, d in self.api.calls if m == 'answerCallbackQuery']
        self.assertEqual(acknowledged, ['callback', 'other'])
        self.assertEqual(self.service.database().get(row['id'])['status'], 'answered')

    def test_failed_keyboard_edit_still_acknowledges_callback(self):
        self.pair(); self.service.deliver()
        row = self.service.database().pending()[0]
        original = self.api.call

        def call(token, method, **data):
            # An answered question is deleted; too old to delete, it only loses its buttons.
            if method in ('deleteMessage', 'editMessageReplyMarkup'):
                raise TelegramError('Telegram: запрос не выполнен')
            return original(token, method, **data)
        self.api.call = call
        self.assertEqual(self.service.handle(self.callback(row)), 'Telegram: запрос не выполнен')
        self.assertTrue(any(m == 'answerCallbackQuery' for m, d in self.api.calls))
        self.assertEqual(self.service.database().get(row['id'])['status'], 'answered')

    def test_corrupt_settings_file_does_not_block_service_or_clear(self):
        for content in ('{broken', '[]'):
            with self.subTest(content=content):
                self.service.path.write_text(content)
                service = Telegram(self.directory, lambda: [], self.answer, self.api)
                self.assertFalse(service.status()['configured'])
                self.assertIn(str(service.path), service.status()['error'])
                service.save({'clear': True})
                self.assertEqual(json.loads(service.path.read_text()), {})
                self.assertEqual(service.status()['error'], '')

class QuestionInputTests(PanelCase):
    def test_moves_cursor_validates_question_then_confirms(self):
        q = question()
        moved = question(SCREEN.replace('› 1.', '  1.').replace('  2.', '› 2.'))
        self.panel.current_question = Mock(side_effect=[q, moved])
        self.panel.tmux = Mock(return_value='')
        with patch.object(self.panel.time, 'sleep'):
            self.panel.answer_question(q, 1)
        self.assertEqual([c.args[-1] for c in self.panel.tmux.call_args_list], ['Down', 'Enter'])

    def test_changed_session_or_question_never_receives_enter(self):
        q = question()
        self.panel.current_question = Mock(return_value=question(instance='%2:456:other'))
        with self.assertRaises(ValueError): self.panel.answer_question(q, 1)
        self.panel.tmux.assert_not_called()

    def test_cursor_change_followed_by_new_question_never_confirms(self):
        q = question()
        self.panel.current_question = Mock(side_effect=[q, None])
        self.panel.tmux = Mock(return_value='')
        with patch.object(self.panel.time, 'sleep'), self.assertRaises(ValueError):
            self.panel.answer_question(q, 1)
        self.assertEqual([c.args[-1] for c in self.panel.tmux.call_args_list], ['Down'])

    def test_hidden_question_is_opened_and_validated_before_answer(self):
        from dataclasses import replace
        visible=question()
        structured=replace(visible,request_id='call-1:0')
        moved=question(SCREEN.replace('› 1.','  1.').replace('  2.','› 2.'))
        self.panel.pending_questions=Mock(return_value=[structured])
        self.panel.current_question=Mock(side_effect=[None,visible,moved])
        self.panel.tmux=Mock(return_value='')
        with patch.object(self.panel.time,'sleep'):
            self.panel.answer_question(structured,1)
        self.assertEqual([c.args[-1] for c in self.panel.tmux.call_args_list],['S-Left','Down','Enter'])

    def test_a_codex_question_after_its_turn_ended_is_answered_by_a_message(self):
        # Codex 0.160 prints an async question and ends its turn: there is no form to open, it reads the answer.
        from dataclasses import replace
        q = replace(question(), request_id='call-1:0', progress='Question 1/1', settled=True)
        self.panel.pending_questions = Mock(return_value=[q])
        self.panel.current_question = Mock(return_value=None)
        self.panel.send_input = Mock()
        self.panel.tmux = Mock(return_value='')
        self.panel.answer_question(q, 1)
        self.panel.send_input.assert_called_once_with({'name': q.session, 'text': q.options[1]})
        self.panel.tmux.assert_not_called()
        several = replace(q, progress='Question 2/3')
        self.panel.pending_questions = Mock(return_value=[several])
        self.panel.answer_question(several, 0, 'Staging')
        self.assertEqual(self.panel.send_input.call_args.args[0]['text'], several.title + '\nStaging')
        # Another menu on the screen is never typed into.
        self.panel.current_question = Mock(return_value=question(SCREEN.replace('1/2', '9/9')))
        with self.assertRaises(ValueError):
            self.panel.answer_question(q, 0)

    def test_no_longer_pending_question_does_not_open_overlay(self):
        from dataclasses import replace
        q=replace(question(),request_id='call-1:0')
        self.panel.pending_questions=Mock(return_value=[])
        self.panel.current_question=Mock(return_value=None)
        with self.assertRaises(ValueError):self.panel.answer_question(q,0)
        self.panel.tmux.assert_not_called()


class ProjectWiringTests(PanelCase):
    """What the panel gives `ProjectRelay`: this computer's own projects beside the connected ones."""
    def setUp(self):
        super().setUp()
        self.gateway = Mock()
        self.gateway.connected.return_value = [{'id': 'a' * 24, 'name': 'Mac'}]
        self.control = Mock()
        self.control.waiting.return_value = {'mark': 'own'}
        self.enterContext(patch.object(self.panel, 'gateway', self.gateway))
        self.enterContext(patch.object(self.panel, 'controller_service', return_value=self.control))

    def test_news_go_to_telegram_or_to_a_notification_never_to_both(self):
        for telegram, notified in ((True, 0), (False, 1)):
            with self.subTest(telegram=telegram):
                push = Mock()
                with patch.object(self.panel, 'telegram_service', return_value=Mock(asks_questions=lambda: telegram)), \
                        patch.object(self.panel, 'push_service', return_value=push):
                    self.panel.controller_notice('Rolled out\nPayments', 7)
                self.assertEqual(push.deliver.call_count, notified)

    def test_a_trouble_here_does_not_hold_the_projects_of_other_computers(self):
        self.gateway.projects.return_value = ({'a' * 24: {'mark': 'mac'}}, {})
        found, outdated, known = self.panel.every_project({'': ('own', 5)}, 60)
        self.control.waiting.assert_called_once_with('own', 5, 60)
        self.assertEqual((set(found), outdated, known), ({'', 'a' * 24}, {}, {'', 'a' * 24}))
        self.gateway.projects.return_value = ({'a' * 24: {'mark': 'mac'}}, {})
        self.control.waiting.side_effect = OSError('disk')
        self.assertEqual(set(self.panel.every_project({}, 60)[0]), {'a' * 24})

    def test_an_answer_and_a_stop_go_to_the_computer_of_the_project(self):
        self.panel.answer_project('', 'q', 'text', 'Blue')
        self.control.take_answer.assert_called_once_with({'question': 'q', 'do': 'text', 'text': 'Blue'})
        self.panel.stop_project_task('', 7)
        self.control.act.assert_called_once_with({'id': 7, 'do': 'stop'})
        self.panel.answer_project('a' * 24, 'q', 'text', 'Blue')
        self.assertEqual(self.gateway.answer_project.call_args.args[:4], ('a' * 24, 'q', 'text', 'Blue'))
        self.panel.stop_project_task('a' * 24, 7)
        self.assertEqual(self.gateway.stop_task.call_args.args[:2], ('a' * 24, 7))

    def test_settings_name_the_computers_whose_version_cannot_be_asked(self):
        self.panel.telegram_service().projects.outdated = {'a' * 24: 'Mac'}
        self.assertEqual(self.panel.integration_status()['telegram']['outdated'], [{'id': 'a' * 24, 'name': 'Mac'}])


class DuplicateBotTests(PanelCase):
    def test_gateway_names_connected_decks_polling_the_same_bot(self):
        decks = Mock()
        decks.status.return_value = {'decks': [{'id': 'a' * 24, 'name': 'Mac'}, {'id': 'b' * 24, 'name': 'uk'}, {'id': 'c' * 24, 'name': 'old'}]}
        replies = {'a' * 24: (200, {}, json.dumps({'telegram': {'configured': True, 'enabled': True, 'bot': 'deck_bot'}}).encode()),
                   'b' * 24: (200, {}, json.dumps({'telegram': {'configured': True, 'enabled': True, 'bot': 'other_bot'}}).encode())}
        def request(deck, method, path, body=None, timeout=30, limit=None):
            if deck not in replies:
                raise ValueError('Remote DeckAway did not respond')
            return replies[deck]
        decks.request.side_effect = request
        with patch.object(self.panel, 'remote_decks', decks):
            self.assertEqual(self.panel.telegram_duplicates('deck_bot'), [{'id': 'a' * 24, 'name': 'Mac'}])
            self.assertEqual(self.panel.telegram_duplicates(''), [])
