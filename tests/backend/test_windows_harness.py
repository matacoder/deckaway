import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from integrations import windows_harness
from integrations.relay import private_write
from support import PanelCase

SID = '123e4567-e89b-42d3-a456-426614174000'
BINDING = 'a' * 24
TOKEN = 'b' * 64
PATH = '/mnt/c/Users/me/project'


class WindowsHarnessTests(unittest.TestCase):
    def test_windows_launcher_uses_private_stdin_configuration_and_local_provider(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            private_write(directory / 'model-relay.json', {'port': 32100, 'token': TOKEN})
            windows = Mock()
            windows._powershell_line.side_effect = lambda script: script
            with patch.object(windows_harness, 'invoke', return_value={'ready': True}) as invoke:
                cmd = windows_harness.command(windows, directory, 'pi', PATH, SID, True, False, BINDING,
                                              'qwen', 131072, search='http://127.0.0.1:8888')
            script, payload = invoke.call_args.args
            self.assertIs(script, windows_harness.PREPARE)
            self.assertEqual(payload['launchData']['token'], TOKEN)
            self.assertEqual(payload['launchData']['project'], 'C:\\Users\\me\\project')
            provider = payload['models']['providers']['agent-deck-local']
            self.assertEqual(provider['models'][0]['contextWindow'], 131072)
            self.assertEqual(provider['apiKey'], '${AGENT_DECK_LOCAL_TOKEN}')
            self.assertIn('web_search', payload['extension'])
            self.assertIn('SetAccessRuleProtection', script)
            self.assertIn('Test-LocalRelay', cmd)
            self.assertIn('Find-PiSession', cmd)
            self.assertNotIn(TOKEN, cmd)

    def test_claude_gets_only_requested_mcp_and_exact_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            private_write(directory / 'model-relay.json', {'port': 32100, 'token': TOKEN})
            windows = Mock()
            windows._powershell_line.side_effect = lambda script: script
            with patch.object(windows_harness, 'invoke', return_value={'ready': True}) as invoke:
                cmd = windows_harness.command(windows, directory, 'claude', PATH, SID, False, False, BINDING,
                                              'qwen', 131072, search='http://127.0.0.1:8888')
            config = invoke.call_args.args[1]
            self.assertEqual(config['settings']['env']['CLAUDE_CODE_MAX_CONTEXT_TOKENS'], '131072')
            self.assertEqual(set(config['mcp']['mcpServers']), {'deckaway-search'})
            self.assertIn('--strict-mcp-config', cmd)
            self.assertNotIn(TOKEN, cmd)


class WindowsModelPanelTests(PanelCase):
    def test_native_and_legacy_wsl_choose_windows_inference_even_when_probe_is_unavailable(self):
        windows = Mock()
        self.panel._windows = windows
        for native, wsl in ((True, False), (False, True)):
            self.panel._local_inference = None
            with self.subTest(native=native), patch.object(self.panel, 'NATIVE_WINDOWS', native), \
                    patch('integrations.windows.in_wsl', return_value=wsl), \
                    patch('integrations.local_windows.WindowsLocalInference') as manager:
                self.assertIs(self.panel.local_model_service(), manager.return_value)
                self.assertIs(manager.call_args.kwargs['windows'], windows)
                self.assertEqual(self.panel.local_model_platform(), 'windows')

    def test_windows_model_binding_is_preserved_on_creation_restart_and_restore(self):
        self.panel._windows = windows = Mock()
        windows.folder.return_value = PATH
        windows.status.return_value = {'ready': True, 'agents': ['claude', 'pi']}
        self.panel.tmux = Mock(return_value=PATH)
        self.panel.create_session = Mock()
        self.panel.session_exists = Mock(return_value=False)
        profile = self.panel.model_service().save({'name': 'Local', 'url': 'http://127.0.0.1:31000'})
        self.panel._model_relay.server = Mock()
        service = self.panel.model_service()
        service.profiles[profile['id']]['models'] = [{'id': 'qwen', 'context_length': 131072}]
        service.persist()
        selected = {'kind': 'lmstudio', 'profile': profile['id'], 'model': 'qwen'}
        with patch('integrations.windows_harness.command', return_value='native-command') as command, \
                patch.object(self.panel.uuid, 'uuid4', return_value=SID):
            self.panel.action_new({'name': 'win', 'agent': 'pi', 'runtime': 'windows',
                                   'windows_path': 'C:\\Users\\me\\project', 'source': selected})
            exact = self.panel.create_session.call_args.args
            bound = exact[-1]
            self.assertEqual(exact[:6], ('win', PATH, 'pi', False, SID, 'native-command'))
            self.assertEqual({k: bound[k] for k in selected}, selected)
            self.assertEqual(command.call_args.args[4:9], (SID, False, False, bound['binding'], 'qwen'))
            self.panel.restore_windows_session('win', PATH, {'running': True, 'agent': 'pi', 'sid': SID,
                                                           'source': bound, 'runtime': 'windows'})
            self.assertEqual(self.panel.create_session.call_args.args[-1], bound)
            self.assertEqual(command.call_args.args[4:9], (SID, True, False, bound['binding'], 'qwen'))
            self.panel.session_exists.return_value = True
            self.panel.opt = Mock(side_effect=lambda name, key: {
                '@cc_runtime': 'windows', '@cc_agent': 'pi', '@cc_sid': SID, '@cc_source': json.dumps(bound)
            }.get(key, ''))
            with patch.object(self.panel, 'stop_children'):
                self.panel.action_restart({'name': 'win'})
            self.assertEqual(command.call_args.args[4:9], (SID, True, False, bound['binding'], 'qwen'))
        windows.command.assert_not_called()

    def test_native_recovery_retries_managed_conversation_while_other_panes_restore(self):
        runtime = self.panel._local_inference = Mock()
        runtime.available.return_value = True
        # Listener ownership alone can be observed before llama-server has loaded the model.
        runtime.status.return_value = {
            'running': True, 'job': {'state': 'running', 'action': 'restore', 'phase': 'start'},
        }
        windows = self.panel._windows = Mock()
        windows.status.return_value = {'ready': True, 'agents': ['claude', 'pi']}
        windows.command.return_value = 'ordinary-powershell'
        path = str(self.home)
        url = 'http://127.0.0.1:31000'
        service = self.panel.model_service()
        profile = service.register_managed('a' * 24, 'Qwen', url, 'qwen', 'runtime-key', 131072)
        self.panel._model_relay.server = Mock()
        identity = self.panel._model_relay.bindings.create(service.get(profile), 'qwen')
        binding = {'kind': 'lmstudio', 'profile': profile, 'binding': identity, 'model': 'qwen'}
        exact = {'path': path, 'agent': 'pi', 'sid': SID, 'runtime': 'windows', 'source': binding, 'running': True}
        cloud = {'path': path, 'agent': 'claude', 'sid': SID, 'runtime': 'windows', 'running': True}
        shell = {'path': path, 'agent': 'shell', 'runtime': 'windows', 'running': False}
        saved = {'pi': exact, 'claude': cloud, 'terminal': shell}
        self.panel.save_state({'server_pid': 'windows-native', 'sessions': saved})
        self.panel.tmux = Mock(return_value='')
        live = {}
        self.panel.live_sessions = Mock(side_effect=lambda: dict(live))

        def create(name, folder, agent, skip, sid, command, source=None):
            live[name] = saved[name]

        self.panel.create_session = Mock(side_effect=create)
        with patch.object(self.panel, 'NATIVE_WINDOWS', True), \
                patch('integrations.windows_harness.command', return_value='exact-pi-command') as command:
            self.panel.sync_state()
            self.assertEqual(self.panel.load_state(), {
                'server_pid': 'windows-native', 'sessions': saved, 'pending_restore': ['pi'],
            })
            self.assertEqual(set(live), {'claude', 'terminal'})
            command.assert_not_called()
            runtime.available.assert_not_called()

            runtime.status.return_value = {'running': True, 'job': {'state': 'done', 'action': 'restore'}}
            runtime.available.return_value = False
            self.panel.sync_state()
            self.assertEqual(self.panel.load_state()['pending_restore'], ['pi'])
            self.assertNotIn('pi', live)

            runtime.available.return_value = True
            self.panel.sync_state()
            self.assertEqual(self.panel.load_state(), {'server_pid': 'windows-native', 'sessions': saved})
            self.panel.create_session.assert_called_with('pi', path, 'pi', False, SID, 'exact-pi-command', binding)
            self.assertEqual(command.call_args.args[4:9], (SID, True, False, identity, 'qwen'))

    def test_native_shell_is_busy_if_the_pane_reports_a_foreground_program(self):
        with patch.object(self.panel, 'NATIVE_WINDOWS', True):
            for command in ('powershell.exe', 'Pwsh.exe', 'cmd.exe'):
                with self.subTest(command=command):
                    self.assertFalse(self.panel.is_running('shell', command, 'windows'))
            for command in ('git.exe', 'node.exe', 'python.exe'):
                with self.subTest(command=command):
                    self.assertTrue(self.panel.is_running('shell', command, 'windows'))
