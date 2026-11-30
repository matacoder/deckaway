import hmac
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from integrations import pi
from integrations.relay import Bindings, private_write
from support import PanelCase

SID = '11111111-1111-4111-8111-111111111111'


class PiLaunchTests(unittest.TestCase):
    def enterContext(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(self.tmp)
        self.profile = {'id': 'a'*24, 'url': 'http://localhost:1234', 'key': 'upstream-secret', 'models': [{'id': 'qwen', 'context_length': 65536}]}
        private_write(self.directory/'lmstudio.json', {self.profile['id']: self.profile})
        self.identity = Bindings(self.directory).create(self.profile, 'qwen')
        private_write(self.directory/'model-relay.json', {'port': 12345, 'token': 'relay-secret'})
        self.connection = Mock()
        self.connection.getresponse.return_value.status = 200
        self.connection.getresponse.return_value.read.return_value = json.dumps({'proof': hmac.new(b'relay-secret', b'0'*32, 'sha256').hexdigest()}).encode()
        self.enterContext(patch.object(pi, 'executable', return_value='/test/pi'))
        self.enterContext(patch('http.client.HTTPConnection', return_value=self.connection))
        self.enterContext(patch('secrets.token_hex', return_value='0'*32))

    def launch(self, **kwargs):
        return pi.prepare_local(self.directory, self.identity, SID, **kwargs)

    def test_local_configuration_is_private_and_contains_no_credentials(self):
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'cloud-secret'}):
            binary, args, env = self.launch(name='test')
        home = Path(env['PI_CODING_AGENT_DIR'])
        raw = (home/'models.json').read_text()
        self.assertNotIn('relay-secret', raw)
        self.assertNotIn('upstream-secret', raw)
        self.assertNotIn('cloud-secret', json.dumps(args))
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        self.assertEqual(env['AGENT_DECK_LOCAL_TOKEN'], 'relay-secret')
        self.assertEqual(env['PI_OFFLINE'], '1')
        self.assertEqual((home/'models.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual(home.stat().st_mode & 0o777, 0o700)
        provider = json.loads(raw)['providers']['agent-deck-local']
        self.assertEqual(provider['models'][0]['contextWindow'], 65536)
        self.assertEqual(args[args.index('--session-id')+1], SID)
        self.assertNotIn('--continue', args)

    def test_small_managed_model_fits_compaction_only_in_its_private_agent_home(self):
        self.profile['managed_release'] = 'b' * 24
        self.profile['models'][0]['context_length'] = 8192
        private_write(self.directory/'lmstudio.json', {self.profile['id']: self.profile})
        user_home = self.directory/'fake-user-home'
        global_settings = user_home/'.pi/agent/settings.json'
        personal = {'compaction': {'reserveTokens': 32000}, 'theme': 'personal'}
        private_write(global_settings, personal)

        with patch.dict(os.environ, {'PI_CODING_AGENT_DIR': str(global_settings.parent)}), \
                patch.object(Path, 'home', return_value=user_home):
            _, _, env = self.launch()
            settings = Path(env['PI_CODING_AGENT_DIR'])/'settings.json'
            self.assertEqual(json.loads(settings.read_text()), {
                'compaction': {'reserveTokens': 2048, 'keepRecentTokens': 2048},
            })
            self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
            private_write(settings, {
                'theme': 'private', 'compaction': {'enabled': False, 'reserveTokens': 16000, 'keepRecentTokens': 512},
            })
            self.launch()
        self.assertEqual(json.loads(settings.read_text()), {
            'theme': 'private', 'compaction': {'enabled': False, 'reserveTokens': 2048, 'keepRecentTokens': 512},
        })
        self.assertEqual(json.loads(global_settings.read_text()), personal)

    def test_large_managed_and_small_manual_models_keep_existing_settings(self):
        _, _, env = self.launch()
        settings = Path(env['PI_CODING_AGENT_DIR'])/'settings.json'
        private_write(settings, {'compaction': {'reserveTokens': 16384}, 'theme': 'private'})
        original = settings.read_bytes()
        for descriptor in ({'managed_release': 'b' * 24}, {}):
            profile = {**self.profile, **descriptor}
            profile['models'][0]['context_length'] = 131072 if descriptor else 8192
            private_write(self.directory/'lmstudio.json', {profile['id']: profile})
            self.launch()
            self.assertEqual(settings.read_bytes(), original)

    def test_small_paired_model_gets_the_same_private_compaction_budget(self):
        profile = {
            'id': 'a' * 24, 'url': '', 'models': [{'id': 'qwen', 'context_length': 16384}],
            'paired_model': {'deck': 'b' * 24, 'instance': 'c' * 24, 'profile': 'd' * 24, 'model': 'qwen'},
        }
        private_write(self.directory/'lmstudio.json', {profile['id']: profile})
        with patch('secrets.token_hex', return_value='e' * 24):
            self.identity = Bindings(self.directory).create(profile, 'qwen')
        _, _, env = self.launch()
        settings = Path(env['PI_CODING_AGENT_DIR'])/'settings.json'
        self.assertEqual(json.loads(settings.read_text())['compaction'], {
            'reserveTokens': 4096, 'keepRecentTokens': 4096,
        })

    def test_resume_requires_exact_conversation_and_project(self):
        _, _, env = self.launch()
        sessions = Path(env['PI_CODING_AGENT_DIR'])/'sessions'
        with self.assertRaises(ValueError): self.launch(resume=True, cwd=self.tmp)
        file = sessions/('2026_'+SID+'.jsonl')
        file.write_text(json.dumps({'type': 'session', 'id': SID, 'cwd': self.tmp})+'\n')
        args = self.launch(resume=True, cwd=self.tmp)[1]
        self.assertEqual(args[args.index('--session')+1], str(file))
        alias = self.directory/'project-alias'
        alias.symlink_to(self.tmp, target_is_directory=True)
        self.assertEqual(self.launch(resume=True, cwd=str(alias))[1], args)
        with self.assertRaises(ValueError): self.launch(resume=True, cwd='/different-project')
        file.unlink(); file.symlink_to(self.directory/'lmstudio.json')
        with self.assertRaises(ValueError): self.launch(resume=True, cwd=self.tmp)

    def test_relay_and_profile_changes_fail_closed(self):
        self.connection.getresponse.return_value.read.return_value = b'{"proof":"wrong"}'
        with self.assertRaises(ValueError): self.launch()
        private_write(self.directory/'model-relay.json', {'port': True, 'token': 'relay-secret'})
        with self.assertRaises(ValueError): self.launch()
        self.profile['url'] = 'http://different-host:1234'
        private_write(self.directory/'lmstudio.json', {self.profile['id']: self.profile})
        with self.assertRaises(ValueError): self.launch()

    def test_invalid_id_or_missing_runtime(self):
        with self.assertRaises(ValueError): pi.prepare_local(self.directory, self.identity, '../wrong')
        with patch.object(pi, 'executable', return_value=None):
            with self.assertRaises(ValueError): self.launch()


class PiPanelTests(PanelCase):
    def test_pi_requires_local_source(self):
        for payload in ({}, {'source': {'kind': 'default'}}, {'source': {'kind': 'kimi', 'model': 'k3'}}):
            with self.assertRaises(ValueError): self.panel.session_source(payload, 'pi')
        with self.assertRaises(ValueError): self.panel.agent_cmd('pi', SID)

    def test_pi_local_source_and_command(self):
        service = self.panel.model_service()
        profile = service.save({'name': 'Local', 'url': 'http://localhost:1234'})
        service.profiles[profile['id']]['models'] = [{'id': 'qwen'}]; service.persist()
        with patch.object(pi, 'executable', return_value='/test/pi'):
            source = self.panel.session_source({'source': {'kind': 'lmstudio', 'profile': profile['id'], 'model': 'qwen'}}, 'pi')
        self.panel._model_relay.server = Mock()
        cmd = self.panel.agent_cmd('pi', SID, resume=True, source=source)
        self.assertIn('pi-local', cmd)
        self.assertIn('--deck-resume', cmd)
        self.assertIn(SID, cmd)
        self.assertNotIn('--continue', cmd)
        self.assertTrue(self.panel.is_running('pi', 'node'))
        self.assertFalse(self.panel.is_running('pi', 'bash'))
        # macOS names a natively installed Claude Code by its version file.
        for agent in ('claude', 'claude-kimi'):
            self.assertTrue(self.panel.is_running(agent, '2.1.296'))
            self.assertFalse(self.panel.is_running(agent, 'zsh'))
        self.assertFalse(self.panel.is_running('codex', '2.1.296'))
        self.assertFalse(self.panel.is_running('claude', '2.1'))
