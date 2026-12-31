"""A task stopped by used up limits: it goes on by itself, and the owner may start it at once or tell it to wait."""
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from integrations import controller_agents as agents, controller_briefs as briefs, controller_limits as limits  # noqa: E402
from integrations.controller import Controller  # noqa: E402
from test_controller import NOON, WEEK  # noqa: E402
from test_controller_routing import SMALL, RoutingCase, found  # noqa: E402

ALL = tuple(agents.PROGRAMS)
REFUSED = json.dumps({'type': 'result', 'is_error': True, 'result': "You've hit your limit"})


def window(percent, resets_at, label='Gemini · week', secs=WEEK):
    return {'label': label, 'percent': percent, 'secs': secs, 'resets_at': resets_at}


class LimitCase(RoutingCase):
    refusal = None  # What every agent leaves instead of its answer.

    def run_stage(self, run, *arguments, **more):
        super().run_stage(run, *arguments, **more)
        if self.refusal is not None and self.control.store.one('runs', run)['agent'] != 'code':
            (self.control.runs.folder(run) / 'out').write_text(self.refusal)

    def out(self, *names, left=7200):
        """The limits of these agents are used up, the others' are not known."""
        self.usage = {name: {'windows': [window(100, self.now + left)]} for name in names}

    def begun(self, title='Make it blue'):
        return self.control.add_task(self.project, self.place, title, now=True)

    def stopped(self):
        """A task whose first step nobody can take."""
        self.out(*ALL)
        task = self.begun()
        # The limit changed between admission and the first agent selection.
        with patch.object(self.control, 'preflight', return_value=None):
            self.turn(2)
        self.assertEqual((self.shown(task)['state'], self.shown(task)['choice'], self.names()), ('asks', 'limit', []))
        return task

    def pause(self, paused):
        self.control.save_project({'id': self.project, 'settings': {'paused': paused}})

    def running(self):
        return len(self.control.store.rows("SELECT id FROM tasks WHERE state='running'"))


class ReturnTest(LimitCase):
    def test_resumed_holder_no_longer_waits_for_limits(self):
        self.control.save_project({'id': self.project, 'settings': {'together': 1}})
        task = self.stopped()
        queued = self.begun('Next')
        self.assertTrue(self.shown(queued)['wait']['holders'][0]['limits'])
        self.usage = {}
        self.control.tick()
        self.assertEqual(self.state(task)['state'], 'running')
        self.assertFalse(self.shown(queued)['wait']['holders'][0]['limits'])

    def test_the_task_goes_on_by_itself_when_a_limit_returns(self):
        task = self.stopped()
        self.assertEqual(self.shown(task)['limit'], {'quiet': False, 'agents': list(ALL), 'tried': [], 'at': NOON + 7200})
        self.assertEqual(self.shown(task)['question'], 'Лимит кончился у Claude, Codex и Antigravity, поэтому этот шаг сейчас взять некому.')
        self.turn(3)
        self.assertEqual(self.names(), [])
        self.usage = {}
        self.turn()
        self.assertEqual((self.state(task)['state'], self.shown(task)['limit']), ('done', None))
        self.assertIn('Лимиты вернулись, продолжаю: Make it blue', self.events())

    def test_it_goes_on_from_the_same_step_also_after_a_restart(self):
        task = self.begun()
        self.until('architecture', task)
        self.out(*ALL)
        self.turn(3)
        self.assertEqual((self.state(task)['state'], self.state(task)['stage']), ('asks', 'build'))
        self.press(task, 'wait')
        self.control = Controller(self.root / 'config', self.tmux, lambda: self.usage, 'en', clock=lambda: self.now)
        self.control.runs.start = self.run_stage
        self.turn(2)
        self.assertTrue(self.shown(task)['limit']['quiet'])
        self.usage = {}
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual([self.names().count(stage) for stage in ('journey', 'architecture', 'build')], [1, 1, 1])

    def test_only_an_agent_fit_for_the_step_counts(self):
        task = self.begun()
        self.until('architecture', task)
        self.out(*ALL)
        self.turn(3)
        self.out('claude', 'codex')  # Antigravity never writes.
        self.turn(3)
        self.assertEqual((self.state(task)['state'], self.shown(task)['limit']['agents']), ('asks', ['claude', 'codex']))
        self.out('claude')
        self.turn()
        self.assertIn(('build', 'codex'), self.stages)

    def test_a_reset_that_has_passed_holds_nothing(self):
        task = self.stopped()
        self.now += 7201  # The limits are still those read before the reset.
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')

    def test_a_pause_holds_it(self):
        task = self.stopped()
        self.pause(True)
        self.usage = {}
        self.turn(3)
        self.assertEqual((self.state(task)['state'], self.names()), ('asks', []))
        self.pause(False)
        self.turn()
        self.assertEqual(self.state(task)['state'], 'done')

    def test_urgent_arrival_after_idle_snapshot_waits_for_a_limit_read(self):
        self.out(*ALL)
        look = self.control.look

        def arrival():
            snapshot = look()
            task = self.begun()
            self.assertEqual(self.state(task)['state'], 'queued')
            return snapshot

        with patch.object(self.control, 'look', side_effect=arrival):
            self.turn(1)
        self.assertEqual(self.state(1)['state'], 'queued')
        self.assertFalse(self.control.held())
        self.assertEqual(self.running(), 0)
        self.turn(1)
        self.assertEqual(self.shown(1)['wait']['reason'], 'limits')
        self.assertFalse(self.control.held())
        self.assertEqual(self.names(), [])

    def test_two_at_once_and_one_at_a_look(self):
        self.out(*ALL)
        tasks = [self.begun(f'Task {n}') for n in range(3)]
        self.turn(4)
        self.assertEqual([self.state(task)['state'] for task in tasks], ['queued'] * 3)
        self.assertEqual(self.shown(tasks[0])['wait']['reason'], 'limits')
        self.assertEqual(self.shown(tasks[0])['wait']['at'], self.now + 7200)
        self.assertEqual(self.control.payload(self.project)['occupied'], 0)
        self.usage, seen = {}, []
        for _ in range(60):
            self.control.tick()
            seen.append(self.running())
        self.assertEqual((seen[:3], max(seen)), ([1, 2, 2], 2))
        self.assertEqual([self.state(task)['state'] for task in tasks], ['done'] * 3)

    def test_agents_that_refuse_while_their_limits_look_free_are_tried_ever_later_and_silently(self):
        self.refusal = REFUSED
        task = self.begun()
        self.turn(6)
        self.assertEqual((self.shown(task)['choice'], self.names()), ('limit', ['journey'] * 3))
        self.assertTrue(all(r['outcome'] == {'reason': 'limit', 'events': []} for r in self.shown(task)['runs']))
        with patch.object(self.control, 'notice') as notice:
            for wait in (900, 1800, 3600, 3600):
                before = len(self.names())
                self.now += wait - 1
                self.turn(5)
                self.assertEqual(len(self.names()), before)
                self.now += 1
                self.turn(5)
                self.assertEqual((len(self.names()), self.shown(task)['choice']), (before + 3, 'limit'))
        notice.assert_not_called()
        self.assertIn('Пробую ещё раз, хотя агент недавно отказал: Make it blue', self.events())

    def test_failures_that_are_not_about_limits_wait_for_the_owner(self):
        self.answers['journey'] = [None]
        task = self.begun()
        self.turn()
        shown = self.shown(task)
        self.assertEqual((shown['state'], shown['choice'], shown['limit']), ('asks', '', None))
        self.assertTrue(shown['question'].startswith(limits.THREE))


class ButtonTest(LimitCase):
    def test_now_starts_an_agent_whatever_its_limit_also_on_a_pause(self):
        task = self.stopped()
        self.pause(True)
        self.press(task, 'now')
        self.turn(3)
        self.assertEqual((self.names(), self.state(task)['state'], self.state(task)['stage']), (['journey'], 'asks', 'architecture'))
        self.assertEqual(self.shown(task)['choice'], 'limit')

    def test_now_starts_the_search_for_a_repository_too(self):
        self.answers['place'] = [found(self.beta)]
        task = self.wish()
        self.out(*ALL)
        with patch.object(self.control, 'preflight', return_value=None):
            self.turn(2)
        self.assertEqual((self.shown(task)['stage'], self.shown(task)['choice']), ('place', 'limit'))
        self.pause(True)
        self.press(task, 'now')
        self.turn(1)
        self.assertEqual(self.names(), ['place'])

    def test_a_refused_start_names_who_was_tried(self):
        for refusal in (REFUSED, 'no answer'):  # An agent known to be out counts in whatever words it refused.
            with self.subTest(refusal=refusal):
                self.stages.clear()
                task, self.refusal = self.stopped(), refusal
                self.press(task, 'now')
                with self.assertRaises(ValueError):
                    self.press(task, 'now')
                self.turn(6)
                shown = self.shown(task)
                self.assertEqual((shown['state'], shown['choice'], shown['limit']['tried']), ('asks', 'limit', list(ALL)))
                self.assertEqual(shown['question'], 'Сейчас пробовали Claude, Codex и Antigravity: лимит ещё не вернулся.')
                self.press(task, 'stop')
                self.refusal = None

    def test_one_who_waits_is_not_asked_and_is_counted_apart(self):
        task = self.stopped()
        self.assertEqual(len(self.control.questions()), 1)
        for _ in range(2):  # A second tap changes nothing.
            self.press(task, 'wait')
        project = self.control.overview()['projects'][0]
        self.assertEqual((self.control.questions(), project['counts'], project['now']['question']), ([], {'asks': 0, 'limits': 1}, ''))
        self.assertEqual([m['text'] for m in self.control.payload(self.project)['messages'] if m['who'] == 'owner'], ['Ждать лимитов'])
        self.refusal = REFUSED
        self.press(task, 'now')
        self.turn(6)
        self.assertEqual((self.shown(task)['limit']['quiet'], self.shown(task)['limit']['tried'], self.control.questions()), (True, list(ALL), []))

    def test_another_question_is_seen_again_after_the_waiting(self):
        self.answers['architecture'] = [{**SMALL, 'question': 'Which blue?'}, SMALL]
        task = self.stopped()
        self.press(task, 'wait')
        self.usage = {}
        self.turn()
        self.assertEqual([question['text'] for question in self.control.questions()], ['Which blue?'])
        self.assertIsNone(self.shown(task)['limit'])

    def test_telegram_has_the_same_two_buttons(self):
        task = self.stopped()
        question = self.control.questions()[0]
        self.assertIn('not for an answer of the owner', briefs.listed(self.state(task), {}))
        self.assertEqual((question['actions'], question['free']), (['now', 'wait'], False))
        self.assertTrue(question['text'].endswith(limits.GOES_ON))
        with self.assertRaises(ValueError):
            self.control.take_answer({'question': question['name'], 'do': 'text', 'text': 'go'})
        self.control.take_answer({'question': question['name'], 'do': 'wait'})
        self.assertEqual((self.control.questions(), self.shown(task)['limit']['quiet']), ([], True))
        with self.assertRaises(ValueError):
            self.control.take_answer({'question': question['name'], 'do': 'now'})

    def test_buttons_are_refused_where_nothing_waits_for_limits(self):
        task = self.begun()
        for what in ('now', 'wait'):
            with self.assertRaises(ValueError):
                self.press(task, what)

    def test_without_a_fit_agent_only_another_try_is_offered(self):
        self.answers['place'] = [found(self.beta)]
        task = self.wish()
        with patch.object(agents, 'program', return_value=None):
            self.turn(3)
            question = self.control.questions()[0]
        self.assertEqual((self.shown(task)['choice'], self.shown(task)['limit'], question['actions'], question['free']), ('again', None, ['again'], False))
        self.assertIn('Claude, Codex и Antigravity не установлены', question['text'])
        self.assertIn('press of the one button in its card', briefs.listed(self.state(task), {}))
        self.pause(True)
        self.control.take_answer({'question': question['name'], 'do': 'again'})
        self.turn(1)
        self.assertEqual(self.names(), ['place'])


class ReadingTest(LimitCase):
    def test_slow_limits_hold_no_button(self):
        task, entered, release = self.stopped(), threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow():
            entered.set()
            release.wait(10)
            return {}
        self.control.usage = slow
        look = threading.Thread(target=self.control.tick, daemon=True)
        look.start()
        self.assertTrue(entered.wait(5))
        tap = threading.Thread(target=self.press, args=(task, 'stop'), daemon=True)
        tap.start()
        tap.join(5)
        self.assertFalse(tap.is_alive())
        self.assertEqual(self.state(task)['state'], 'cancelled')
        release.set()
        look.join(5)

    def test_limits_are_not_read_for_a_task_that_waits_for_an_answer(self):
        self.asking('Which bank?')
        with patch.object(self.control, 'usage') as usage:
            self.turn(3)
        usage.assert_not_called()

    def asking(self, question):
        """A task left on a question by an earlier version."""
        task = self.control.add_task(self.project, self.place, 'Old one')
        self.control.store.update('tasks', task, stage='build', data={'question': question, 'choice': '', 'asked': 1})
        self.control.store.move(task, ('queued',), 'asks')
        return task

    def test_tasks_an_earlier_version_left_begin_to_wait(self):
        self.out(*ALL)
        old = [self.asking(words) for words in (limits.NOBODY, f'{limits.THREE} ({limits.SPENT})')]
        other = self.asking(f'{limits.THREE} (Прервано)')
        with patch.object(self.control, 'usage', side_effect=OSError):
            self.turn(1)
        self.assertEqual(self.shown(old[0])['choice'], '')
        self.turn(1)
        self.assertEqual([self.shown(task)['choice'] for task in (*old, other)], ['limit', 'limit', ''])


class PartsTest(unittest.TestCase):
    def test_no_part_of_the_controller_hides_a_name_of_another(self):
        owners = {}
        for part in Controller.__mro__[:-1]:
            for name in vars(part):
                if not name.startswith('__'):
                    owners.setdefault(name, []).append(part.__name__)
        self.assertEqual({name: parts for name, parts in owners.items() if len(parts) > 1}, {})


class WordsTest(unittest.TestCase):
    def test_only_the_program_s_own_word_says_that_a_limit_is_used_up(self):
        text = 'The usage limit is shown on the card'
        for event in ({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}},
                      {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': text}]}},
                      {'type': 'result', 'is_error': False, 'result': text},
                      {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}},
                      {'type': 'item.completed', 'item': {'type': 'command_execution', 'aggregated_output': text}},
                      {'event': 'step_update', 'step': text}, {'event': 'result', 'result': {'response': text}}):
            with self.subTest(event=event):
                self.assertFalse(agents.spent(json.dumps(event), ''))
        for output, errors in ((REFUSED, ''), (json.dumps({'type': 'turn.failed', 'error': {'message': "You've hit your usage limit."}}), ''), ('', 'Quota exceeded')):
            with self.subTest(output=output, errors=errors):
                self.assertTrue(agents.spent(output, errors))

    def test_the_first_agent_to_return_is_told_by_its_last_used_up_window(self):
        usage = {'claude': {'windows': [window(100, NOON + 900)], 'short': [window(100, NOON + 300, '5 h', 5 * 3600)]},
                 'codex': {'windows': [window(100, NOON + 600), window(20, NOON + 9000)]}}
        self.assertEqual([agents.returns(usage, names, NOON) for names in (['claude'], ['claude', 'codex'], ['antigravity'], [])], [NOON + 900, NOON + 600, None, None])


if __name__ == '__main__':
    unittest.main()
