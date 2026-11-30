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

    def test_windows_claude_codex_and_antigravity_limits_are_loaded_on_wsl(self):
        import base64, tempfile, time
        from pathlib import Path
        from integrations import windows as W

        with tempfile.TemporaryDirectory(dir='/tmp') as base:
            win_home = Path(base)
            (win_home / '.claude').mkdir()
            fresh_exp = (time.time() + 3600) * 1000
            (win_home / '.claude/.credentials.json').write_text(json.dumps({
                'claudeAiOauth': {'accessToken': 'win-tok', 'expiresAt': fresh_exp, 'subscriptionType': 'max'}
            }))
            # Even if WSL has an expired token, the fresher Windows token wins.
            (self.home / '.claude').mkdir(exist_ok=True)
            (self.home / '.claude/.credentials.json').write_text(json.dumps({
                'claudeAiOauth': {'accessToken': 'old-tok', 'expiresAt': (time.time() - 60) * 1000}
            }))
            (win_home / '.codex').mkdir()
            (win_home / '.codex/auth.json').write_text(json.dumps({'tokens': {'access_token': 'cx-tok', 'account_id': 'a1'}}))

            b64 = base64.b64encode(OUTPUT.encode('utf-8')).decode('ascii')
            run = Mock(return_value=Mock(returncode=0, stdout='DECKAWAY_B64:' + b64 + '\n', stderr=''))
            win_service = W.Windows(run=run, wsl=lambda: True, find=lambda: 'powershell.exe')
            win_service.found = (0, {'available': True, 'ready': True, 'home': str(win_home),
                                     'windows_home': 'C:\\Users\\me', 'agents': ['claude', 'codex', 'antigravity'],
                                     'signed_in': {'claude': True, 'codex': True, 'antigravity': False}})
            win_service.clock = lambda: 0
            self.panel._windows = win_service

            self.assertEqual(self.panel.claude_credentials()['claudeAiOauth']['accessToken'], 'win-tok')
            self.assertEqual(self.panel.codex_auth_path(), str(win_home / '.codex/auth.json'))

            with patch('integrations.agents.executable', return_value=None):
                agy = self.panel.antigravity_usage()
            self.assertEqual(agy['windows'][0]['label'], 'неделя Gemini')
            self.assertEqual(run.call_args.kwargs['encoding'], 'utf-8')
            self.assertEqual(run.call_args.kwargs['errors'], 'replace')

            def fake_http(url, headers):
                if 'anthropic' in url:
                    return {'seven_day': {'utilization': 25, 'resets_at': '2026-12-05T13:33:00Z'}}
                return {'plan_type': 'pro', 'rate_limit': {'primary_window': {'limit_window_seconds': 18000, 'used_percent': 10, 'reset_at': 1}}}

            with patch.object(W, 'in_wsl', return_value=True), \
                 patch('integrations.agents.executable', return_value=None), \
                 patch.object(self.panel, 'agent_status', return_value={'installed': False, 'logged_in': False}), \
                 patch.object(self.panel, 'http_json', side_effect=fake_http):
                data = self.panel.usage()
            self.assertEqual(data['claude']['windows'][0]['percent'], 25)
            self.assertEqual(data['codex']['windows'][0]['percent'], 10)
            self.assertEqual(data['antigravity']['windows'][0]['label'], 'неделя Gemini')
