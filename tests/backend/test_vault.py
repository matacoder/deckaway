import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from integrations import vault
from integrations.decisions import Decisions
from integrations.vault import Vault, main, write_dotenv
from support import PanelCase


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name, 'cfg', 'vault.json')
        self.vault = Vault(self.path, clock=lambda: 1000.0)

    def test_names_leave_without_values_and_the_file_is_private(self):
        self.vault.set('OPENAI_API_KEY', 'sk-1')
        self.assertEqual(self.vault.names(), [{'name': 'OPENAI_API_KEY', 'updated': 1000.0}])
        self.assertNotIn('sk-1', json.dumps(self.vault.names()))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.vault.values(['OPENAI_API_KEY']), {'OPENAI_API_KEY': 'sk-1'})
        with self.assertRaises(KeyError):
            self.vault.values(['OPENAI_API_KEY', 'MISSING'])
        self.vault.remove('OPENAI_API_KEY')
        self.assertEqual(self.vault.names(), [])

    def test_names_are_environment_names_and_values_are_bounded(self):
        for bad in ('1KEY', 'A-B', 'A B', '', None):
            with self.assertRaises(ValueError):
                self.vault.set(bad, 'x')
        for bad in ('', None, 'a\0b', 'x' * (vault.VALUE_LIMIT + 1)):
            with self.assertRaises(ValueError):
                self.vault.set('KEY', bad)

    def test_a_dotenv_keeps_its_other_lines_and_quotes_what_needs_it(self):
        env = Path(self.dir.name, '.env')
        env.write_text('# app\nexport TOKEN=old\nOTHER=1\n')
        write_dotenv(env, {'TOKEN': 'new', 'PHRASE': 'a b "c" $d'})
        self.assertEqual(env.read_text(), '# app\nTOKEN=new\nOTHER=1\nPHRASE="a b \\"c\\" \\$d"\n')
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.vault = Vault(Path(self.dir.name, 'vault.json'))
        self.decisions = Decisions(Path(self.dir.name, 'd.sqlite3'))
        self.env = {'TMUX': '/tmp/tmux-1/agent-deck,77,1', 'TMUX_PANE': '%3'}

    def command(self, argv, stdin=''):
        out, err = io.StringIO(), io.StringIO()
        with patch('integrations.decisions.identity', return_value=('api', 10, '/p')), \
                patch.object(vault.sys, 'stdout', out), patch.object(vault.sys, 'stderr', err):
            code = main(argv, io.StringIO(stdin), self.env, self.vault, self.decisions)
        return code, out.getvalue() + err.getvalue()

    def test_a_missing_value_is_asked_for_once_as_a_decision_of_this_session(self):
        code, output = self.command(['need', 'DB_URL', '--why', 'tests need the staging database'])
        self.assertEqual(code, 0)
        self.assertIn('[secret.DB_URL] asked', output)
        self.command(['need', 'DB_URL'])
        items = self.decisions.items('api')
        self.assertEqual([(i['key'], i['context']) for i in items], [('secret.DB_URL', 'tests need the staging database')])
        self.assertEqual(self.command(['set', 'DB_URL'], 'postgres://x\n')[0], 0)
        self.assertIn('Here already: DB_URL', self.command(['need', 'DB_URL'])[1])
        self.assertEqual(self.command(['list'])[1].strip(), 'DB_URL')

    def test_run_gives_values_to_the_command_only_and_write_fills_a_dotenv(self):
        self.vault.set('TOKEN', 'secret-value')
        target = Path(self.dir.name, 'out.txt')
        code, output = self.command(['run', 'TOKEN', '--', sys.executable, '-c',
                                     f'import os;open({str(target)!r},"w").write(os.environ["TOKEN"])'])
        self.assertEqual(code, 0)
        self.assertEqual(target.read_text(), 'secret-value')
        self.assertNotIn('secret-value', output)
        env = Path(self.dir.name, '.env')
        code, output = self.command(['write', str(env), 'TOKEN'])
        self.assertEqual((code, env.read_text()), (0, 'TOKEN=secret-value\n'))
        self.assertNotIn('secret-value', output)
        code, output = self.command(['run', 'NOPE', '--', 'true'])
        self.assertEqual(code, 1)
        self.assertIn('need NAME', output)
        self.assertEqual(self.command(['bogus'])[0], 2)


class GrantTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.panel.list_sessions = Mock(return_value=[{'name': 'api', 'created': 10, 'title': 'api'}])
        self.queued = []
        self.panel.schedule_service = Mock(return_value=SimpleNamespace(
            add=lambda name, text, trigger, identity=None: self.queued.append((name, text))))

    def ask(self, name='DB_URL'):
        return self.panel.decisions_service().ask('api', 10, '/p', {'key': 'secret.' + name, 'question': 'q'})

    def test_a_value_from_this_computer_answers_the_request_without_its_text(self):
        self.panel.vault_service().set('DB_URL', 'postgres://secret')
        item = self.ask()
        self.panel.vault_grant({'deck': '', 'id': item['id'], 'name': 'DB_URL', 'source': ''})
        sent = self.panel.decisions_service().items('api')[0]
        self.assertEqual(sent['status'], 'sent')
        self.assertIn('run DB_URL', sent['answer'])
        self.assertNotIn('postgres://secret', sent['answer'] + json.dumps(self.queued))
        self.assertEqual(self.queued[0][0], 'api')

    def test_a_fill_must_match_an_open_request_for_that_name(self):
        item = self.ask()
        with self.assertRaises(ValueError):
            self.panel.vault_fill({'id': item['id'], 'name': 'OTHER', 'value': 'x'})
        with self.assertRaises(ValueError):
            self.panel.vault_fill({'id': 'nope', 'name': 'DB_URL', 'value': 'x'})
        self.assertEqual(self.panel.vault_service().names(), [])

    def test_between_two_computers_the_gateway_takes_from_one_and_fills_the_other(self):
        calls = []

        def request(identity, method, path, body, timeout=20):
            calls.append((identity, path, json.loads(body)))
            answer = {'values': {'DB_URL': 'v'}} if path == '/api/vault_take' else {'ok': True}
            return 200, {}, json.dumps(answer).encode()
        self.panel.remote_decks = SimpleNamespace(request=request)
        source, target = 'a' * 24, 'b' * 24
        self.panel.vault_grant({'deck': target, 'id': 'i1', 'name': 'DB_URL', 'source': source})
        self.assertEqual(calls, [(source, '/api/vault_take', {'names': ['DB_URL']}),
                                 (target, '/api/vault_fill', {'id': 'i1', 'name': 'DB_URL', 'value': 'v'})])

    def test_a_computer_without_the_value_says_so(self):
        with self.assertRaises(ValueError):
            self.panel.vault_take({'names': ['NOPE']})
        self.assertFalse(os.path.exists(self.home / '.config/cc-panel/vault.json'))


if __name__ == '__main__':
    unittest.main()
