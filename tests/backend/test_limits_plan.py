import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import http.client

from integrations import limits_plan
from integrations.lmstudio import LMStudio
from integrations.relay import Relay, read_json
from support import ROOT

DAY = 86400
NOW = 1_800_000_000


def week(used, day, label='неделя'):
    """A weekly window in its `day`-th day, half of that day gone."""
    start = NOW - (day - 1) * DAY - DAY // 2
    return {'label': label, 'percent': used, 'resets_at': start + 7 * DAY, 'secs': 7 * DAY}


class PlanTests(unittest.TestCase):
    def test_the_plan_is_the_pages_plan_and_the_spare_is_what_today_allows(self):
        [claude] = limits_plan.plan({'claude': {'plan': 'max', 'windows': [week(20, 3)]}}, now=NOW)['agents']
        [w] = claude['windows']
        # Day 3 of 7 ends with 4/7 of the week planned to be left: 57%.
        self.assertEqual((w['left'], w['day'], w['plan'], w['spare']), (80, 3, 57, 23))
        self.assertEqual(claude['state'], 'plenty')
        self.assertIn('23% spare to use today', claude['explanation'][0])
        self.assertEqual(w['day_ends_in_hours'], 12.0)

    def test_states_order_the_agents_and_say_why(self):
        usage = {
            'claude': {'windows': [week(60, 3)]},                       # 40 left, plan 57: over pace
            'codex': {'windows': [week(30, 3)]},                        # 70 left: 13 spare, under a day's share
            'antigravity': {'windows': [week(10, 2, 'неделя Gemini'),
                                        {'label': '5 ч Gemini', 'percent': 99, 'resets_at': NOW + 3600, 'secs': 18000}]},
            'kimi': {'error': 'no key'},
        }
        result = limits_plan.plan(usage, [{'id': 'a' * 24, 'name': 'Qwen', 'model': 'qwen', 'source': 'managed',
                                           'context_length': 131072, 'url': 'http://secret'}], now=NOW)
        states = [(a['agent'], a['state']) for a in result['agents']]
        self.assertEqual(states, [('codex', 'on_pace'), ('claude', 'over_pace'), ('antigravity', 'blocked'),
                                  ('kimi', 'unknown')])
        claude = result['agents'][1]
        self.assertIn('17% over plan, about 2 day(s) of share to make up', claude['explanation'][0])
        self.assertEqual(result['agents'][2]['windows'][1]['window'], '5h Gemini')
        self.assertNotIn('url', result['local_models'][0])
        self.assertIn('Spend first: Codex', result['summary'])
        self.assertIn('1 local model', result['summary'])

    def test_an_untouched_window_has_no_reset_and_no_plan(self):
        [agent] = limits_plan.plan({'antigravity': {'windows': [
            {'label': 'неделя Claude и GPT', 'percent': 0, 'resets_at': None, 'secs': 7 * DAY}]}}, now=NOW)['agents']
        self.assertEqual(agent['windows'][0]['window'], 'week Claude and GPT')
        self.assertNotIn('plan', agent['windows'][0])
        self.assertIn('untouched', agent['explanation'][0])


def skill_script():
    spec = importlib.util.spec_from_file_location('limits_skill', ROOT / 'skills/deck-limits/scripts/limits.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RelayTests(unittest.TestCase):
    def test_agents_on_this_computer_read_the_plan_with_the_relay_token_only(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name) / 'integrations'
        answer = {'computer': 'mac', **limits_plan.plan({'codex': {'windows': [week(30, 3)]}}, now=NOW)}
        relay = Relay(directory, LMStudio(directory), limits=lambda: answer)
        relay.start()
        self.addCleanup(relay.close)
        config = read_json(relay.config, {})
        connection = http.client.HTTPConnection('127.0.0.1', config['port'], timeout=3)
        connection.request('GET', '/limits', headers={'Authorization': 'Bearer wrong'})
        self.assertEqual(connection.getresponse().status, 401)
        connection.close()
        script = skill_script()
        with patch.object(script, 'relays', return_value=iter([(config['port'], config['token'])])):
            data = script.ask()
        self.assertEqual(data['agents'][0]['agent'], 'codex')
        text = script.report(data)
        self.assertIn('Limits on mac', text)
        self.assertIn('Codex: on_pace', text)

    def test_the_script_says_what_to_do_when_deckaway_is_missing(self):
        script = skill_script()
        with patch.object(script, 'relays', return_value=iter([])), patch('sys.stderr', io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                script.ask()
        self.assertIn('update it', str(raised.exception))
        if os.name != 'nt':
            self.assertTrue(os.access(ROOT / 'skills/deck-limits/scripts/limits.py', os.X_OK))
        self.assertEqual(json.loads(json.dumps(limits_plan.plan({}, now=NOW)))['summary'],
                         'No limits known on this computer.')


if __name__ == '__main__':
    unittest.main()
