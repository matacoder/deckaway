import json
from unittest.mock import Mock, patch

from support import PanelCase
from integrations import usage

# What `agy -p /usage --output-format json` printed (1.5.19), descriptions shortened.
OUTPUT = json.dumps({"conversation_id": "", "status": "SUCCESS", "response": "Gemini Models\tWeekly Limit Remaining\t95%\n",
    "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.9452096819877625, "reset_time": "2026-12-05T13:33:00Z"},
            {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.8187252879142761, "reset_time": "2026-11-28T18:33:00Z"}]},
        {"name": "Claude and GPT models", "buckets": [
            {"id": "3p-5h", "window": "5h", "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"},
            {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"}]}]}}})


class AntigravityUsageTests(PanelCase):
    def test_weekly_and_five_hour_windows_per_model_group_with_the_weekly_gemini_one_first(self):
        windows = usage.antigravity(OUTPUT)['windows']
        self.assertEqual([(w['label'], round(w['percent'], 1), w['secs']) for w in windows],
                         [('неделя Gemini', 5.5, 604800), ('5 ч Gemini', 18.1, 18000),
                          ('неделя Claude и GPT', 0.0, 604800), ('5 ч Claude и GPT', 0.0, 18000)])
        self.assertEqual(windows[0]['resets_at'], 1796477580)
        self.assertIsNone(windows[2]['resets_at'])  # Untouched: Antigravity reports the epoch.

    def test_anything_but_its_usage_is_an_error_not_a_crash(self):
        for output in ('', 'not json', '[]', json.dumps({"status": "SUCCESS", "response": "hi"}),
                       json.dumps({"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": [{"window": "weekly"}]}]}}})):
            self.assertEqual(usage.antigravity(output), {'error': 'Antigravity не вернул лимиты'}, output)

    def test_the_panel_asks_the_program_itself_without_letting_it_update(self):
        run = Mock(return_value=Mock(stdout=OUTPUT))
        with patch('integrations.agents.executable', return_value='/home/demo/.local/bin/agy'), \
                patch.object(self.panel.subprocess, 'run', run):
            data = self.panel.antigravity_usage()
        self.assertEqual(data['windows'][0]['label'], 'неделя Gemini')
        args, options = run.call_args
        self.assertEqual(args[0], ['/home/demo/.local/bin/agy', '-p', '/usage', '--output-format', 'json'])
        self.assertEqual((options['input'], options['env']['AGY_CLI_DISABLE_AUTO_UPDATE']), ('', 'true'))
        self.assertNotIn('shell', options)
