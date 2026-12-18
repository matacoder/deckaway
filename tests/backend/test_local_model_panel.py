import http.client
import io
import json
from pathlib import Path
import select
import socket
import threading
from unittest.mock import Mock, patch

from integrations.local_recipes import get_recipe
from integrations.relay import connect_verified
from support import PanelCase


class LocalModelPanelTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.recipe = get_recipe('qwen38-official-v1')
        self.release = 'a' * 24
        self.model = self.recipe['model']['alias']
        self.url = 'http://127.0.0.1:31000'
        self.context = self.recipe['parameters']['context']
        self.panel._local_inference = Mock()
        self.runtime = self.panel._local_inference
        self.runtime.available.return_value = True
        self.panel.list_sessions = Mock(return_value=[])
        self.service = self.panel.model_service()
        self.profile = self.panel.register_local_model(self.release, 'Qwen', self.url, self.model, 'runtime-secret', self.context)
        self.runtime.status.return_value = {'active': self.release, 'running': True, 'releases': [
            {'id': self.release, 'profile_id': self.profile}
        ]}

    def test_registration_pins_model_and_does_not_expose_upstream_key(self):
        self.assertEqual(self.profile, self.panel.register_local_model(
            self.release, 'Qwen', self.url, self.model, 'runtime-secret', self.context))
        profile, = self.panel.model_profiles()['profiles']
        self.assertEqual(profile['status'], 'online')
        self.assertEqual(profile['models'][0]['id'], self.model)
        self.assertEqual(profile['models'][0]['context_length'], self.recipe['parameters']['context'])
        self.assertTrue(profile['models'][0]['tool_tested'])
        self.assertNotIn('runtime-secret', json.dumps(profile))
        self.assertEqual(Path(self.service.path).stat().st_mode & 0o777, 0o600)
        for operation, data in ((self.panel.action_lm_save, {'name': 'Retarget', 'url': 'http://127.0.0.1:42000'}),
                                (self.panel.action_lm_remove, {})):
            with self.assertRaisesRegex(ValueError, 'Manage this model'):
                operation({'id': self.profile, **data})
        with self.assertRaisesRegex(ValueError, 'differs from its release'):
            self.panel.register_local_model(self.release, 'Qwen', self.url, 'another-model', 'new-secret', self.context)
        # A Windows model that moved off a port reserved after a reboot keeps its profile at the new port.
        self.assertEqual(self.profile, self.panel.register_local_model(
            self.release, 'Qwen', 'http://127.0.0.1:42000', self.model, 'new-secret', self.context))
        self.assertEqual(self.panel.model_service().profiles[self.profile]['url'], 'http://127.0.0.1:42000')

    def test_orphan_managed_profile_is_hidden_and_cannot_reach_the_upstream(self):
        self.runtime.status.return_value = {'active': None, 'running': False, 'releases': []}
        self.runtime.available.return_value = self.runtime.selected.return_value = False
        self.assertEqual(self.panel.model_profiles()['profiles'], [])
        with patch('integrations.lmstudio.request') as request:
            data = {'id': self.profile, 'model': self.model}
            profile = self.panel.action_lm_check('probe', data)['profile']
            self.assertEqual(profile['status'], 'offline')
            self.assertTrue(profile['models'][0]['tool_tested'])
            for action in ('test', 'benchmark'):
                with self.assertRaisesRegex(ValueError, 'Manage this model'):
                    self.panel.action_lm_check(action, data)
            with self.assertRaisesRegex(ValueError, 'Start the installed'):
                self.panel.grouping_model(f'lmstudio:{self.profile}:{self.model}')['complete']('sample')
            request.assert_not_called()
        self.runtime.available.assert_called_with(self.profile, managed=True)

    def test_active_requests_and_persisted_stopped_sessions_keep_model_in_use(self):
        profile = self.service.get(self.profile)
        self.assertFalse(self.panel.model_profile_in_use(self.profile))
        with self.assertRaises(RuntimeError), self.panel._model_relay.claim(profile):
            self.assertTrue(self.panel.model_profile_in_use(self.profile))
            raise RuntimeError
        self.assertFalse(self.panel.model_profile_in_use(self.profile))
        self.panel.save_state({'sessions': {'saved': {'running': False, 'source': {
            'kind': 'lmstudio', 'profile': self.profile
        }}}})
        self.assertTrue(self.panel.model_profile_in_use(self.profile))

    def test_claude_and_pi_bind_and_resume_the_same_installed_release(self):
        selected = {'source': {'kind': 'lmstudio', 'profile': self.profile, 'model': self.model}}
        sid = '11111111-1111-4111-8111-111111111111'
        with patch.object(self.panel.kimi_config, 'executable', return_value='/test/claude'), \
                patch('integrations.pi.executable', return_value='/test/pi'), \
                patch.object(self.panel, 'transcript_exists', return_value=True), \
                patch.object(self.panel._model_relay, 'server', object()):
            for agent in ('claude', 'pi'):
                with self.subTest(agent=agent):
                    source = self.panel.session_source(selected, agent)
                    self.assertIn('DeckAway · Qwen', source['label'])
                    before = self.panel._model_relay.bindings.get(source['binding'])
                    command = self.panel.agent_cmd(agent, sid, True, source=source)
                    self.assertIn(source['binding'], command)
                    self.assertNotIn('runtime-secret', command)
                    self.runtime.available.return_value = False
                    with self.assertRaisesRegex(ValueError, 'Start the installed'):
                        self.panel.agent_cmd(agent, sid, True, source=source)
                    self.runtime.available.return_value = True
                    self.assertEqual(self.panel._model_relay.bindings.get(source['binding']), before)

    def test_managed_launcher_uses_the_verified_context_without_upstream_probe(self):
        directory = self.service.directory
        binding = {'profile': self.profile, 'model': self.model, 'url': self.url}
        with patch('integrations.lmstudio.models') as probe:
            self.assertEqual(self.panel.kimi_config.local_context(directory, binding), self.recipe['parameters']['context'])
            probe.assert_not_called()

    def test_install_passes_only_model_selection_and_installs_missing_harnesses(self):
        selection = {'recipe_id': self.recipe['id'], 'gpu_id': 'gpu-a', 'candidate_id': 'candidate',
                     'roots': ['/storage/weights'], 'harnesses': True}
        jobs = {'claude': {'installed': True, 'session': ''}, 'pi': {'installed': False, 'session': ''}}
        launched = {**jobs, 'pi': {'installed': False, 'session': 'install-pi'}}
        self.runtime.install.return_value = {'job': {'state': 'running'}}
        with patch.object(self.panel, 'local_harnesses', side_effect=[jobs, launched]), \
                patch.object(self.panel, 'action_agent_install') as install:
            result = self.panel.action_local_install(selection)
        install.assert_called_once_with({'agent': 'pi'})
        self.runtime.install.assert_called_once_with(self.recipe['id'], 'gpu-a', 'candidate', ['/storage/weights'])
        self.assertEqual(result, {'state': {'job': {'state': 'running'}}, 'harnesses': launched})
        with patch.object(self.panel, 'local_harnesses', return_value=launched), \
                patch.object(self.panel, 'action_agent_install') as install:
            self.panel.action_local_harnesses({})
        install.assert_not_called()

    def test_invalid_roots_do_not_start_inventory_or_installation(self):
        for roots in (None, '/weights', {}, [22], ['/weights'] * 9, ['/wei\x00ghts']):
            with self.subTest(roots=roots), self.assertRaisesRegex(ValueError, 'model directory paths'):
                self.panel.ACTIONS['local_inventory']({'roots': roots})
            with self.subTest(roots=roots), self.assertRaisesRegex(ValueError, 'model directory paths'):
                self.panel.action_local_install({'recipe_id': self.recipe['id'], 'roots': roots})
        self.runtime.scan.assert_not_called()
        self.runtime.install.assert_not_called()

    def test_relay_checks_the_listener_again_after_connecting_without_credentials(self):
        relay = self.panel._model_relay
        binding = relay.bindings.create(self.service.get(self.profile), self.model)
        with patch('integrations.relay.LoopbackHTTPServer') as server, patch('integrations.relay.threading.Thread'):
            server.return_value.server_port = 31001
            relay.start()
        handler_type = server.call_args.args[1]
        from integrations.relay import read_json
        token = read_json(relay.config, {})['token']
        body = json.dumps({'model': self.model}).encode()
        handler = object.__new__(handler_type)
        handler.path = f'/providers/{binding}/v1/messages'
        handler.connection, handler.rfile, handler.wfile = Mock(), io.BytesIO(body), io.BytesIO()
        handler.headers = {'Authorization': 'Bearer ' + token, 'Content-Length': str(len(body))}
        handler.send_response, handler.send_header, handler.end_headers = Mock(), Mock(), Mock()
        self.runtime.available.side_effect = [False]
        with patch('integrations.relay.http.client.HTTPConnection') as upstream:
            handler_type.do_POST(handler)
        upstream.return_value.connect.assert_called_once_with()
        upstream.return_value.request.assert_not_called()
        upstream.return_value.close.assert_called_once_with()
        handler.send_response.assert_called_once_with(503)
        self.assertIn('model is unavailable', json.loads(handler.wfile.getvalue())['error']['message'])
        self.assertFalse(self.panel.model_profile_in_use(self.profile))

    def test_a_model_that_is_not_the_selected_one_is_refused_before_connecting(self):
        self.runtime.selected.return_value = False
        with patch('integrations.relay.http.client.HTTPConnection') as upstream:
            with self.assertRaisesRegex(ValueError, 'local model is unavailable'):
                with self.panel._model_relay._open(self.service.get(self.profile), '/v1/messages', {'model': self.model}, {}):
                    self.fail('A stopped model must receive no request')
        upstream.assert_not_called()

    def test_a_connection_dropped_during_a_slow_check_is_opened_and_checked_again(self):
        listener = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(listener.close)
        kept, checks = [], []

        def serve():
            listener.accept()[0].close()  # too long silent
            kept.append(listener.accept()[0])
        threading.Thread(target=serve, daemon=True).start()
        connection = http.client.HTTPConnection('127.0.0.1', listener.getsockname()[1], timeout=5)
        self.addCleanup(connection.close)

        def verify(sock):
            checks.append(sock)
            if len(checks) == 1:
                select.select([sock], [], [], 5)
        connect_verified(connection, verify)
        self.assertEqual(len(checks), 2)
        self.assertIs(connection.sock, checks[1])
        self.assertEqual(connection.sock.gettimeout(), 5)

    def test_macos_relay_passes_the_connected_socket_to_ownership_validation(self):
        relay = self.panel._model_relay
        profile = self.service.get(self.profile)
        body = {'model': self.model}
        with patch.object(self.panel.sys, 'platform', 'darwin'), patch(
            'integrations.relay.http.client.HTTPConnection'
        ) as upstream:
            self.runtime.available.side_effect = [False]
            with self.assertRaisesRegex(ValueError, 'local model is unavailable'):
                with relay._open(profile, '/v1/messages', body, {}):
                    self.fail('The unverified peer must receive no request')
        self.runtime.available.assert_called_with(self.profile, managed=True, connected=upstream.return_value.sock)
        upstream.return_value.request.assert_not_called()
        upstream.return_value.close.assert_called_once_with()

    def test_macos_grouping_passes_the_connected_socket_before_sending_a_prompt(self):
        with patch.object(self.panel.sys, 'platform', 'darwin'), patch(
            'integrations.lmstudio.http.client.HTTPConnection'
        ) as upstream:
            self.runtime.available.side_effect = [False]
            with self.assertRaisesRegex(ValueError, 'Start the installed'):
                self.panel.grouping_model(f'lmstudio:{self.profile}:{self.model}')['complete']('private prompt')
        self.runtime.available.assert_called_with(self.profile, managed=True, connected=upstream.return_value.sock)
        upstream.return_value.request.assert_not_called()
        upstream.return_value.close.assert_called_once_with()


class MacLocalModelPanelTests(PanelCase):
    def test_macos_uses_the_metal_manager_with_the_existing_switch_lock(self):
        from integrations.local_macos import MacLocalInference

        with patch.object(self.panel.sys, 'platform', 'darwin'):
            self.assertEqual(self.panel.local_model_platform(), 'macos')
            self.assertIsInstance(manager := self.panel.local_model_service(), MacLocalInference)
        self.assertIs(manager.switch_lock, self.panel._local_switch_lock)
        self.assertEqual(manager.directory, self.home / '.config/cc-panel/local-inference')

    def test_verified_macos_profile_exposes_the_small_context_to_worker_pi(self):
        from integrations.local_worker import candidate
        from integrations.pi import model_config

        model = 'qwen36'
        store = self.panel.model_service()
        identity = self.panel.register_local_model('a' * 24, 'Qwen Metal', 'http://127.0.0.1:32100', model, 'secret', 4096)
        profile = store.get(identity)
        entry = candidate(profile)
        self.assertEqual(entry['context_length'], 4096)
        self.assertNotIn('secret', repr(entry))
        config = model_config('http://127.0.0.1:32101/workers/test', model, entry['context_length'])
        model_desc, = config['providers']['agent-deck-local']['models']
        self.assertEqual(model_desc['contextWindow'], 4096)
        self.assertEqual(model_desc['maxTokens'], 1024)
        self.assertIsNone(candidate(dict(profile, models=[dict(profile['models'][0], tool_tested=False)])))
