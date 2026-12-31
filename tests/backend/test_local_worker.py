from contextlib import contextmanager
import importlib.util
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from integrations.local_worker import WorkerError, Workers
from integrations.lmstudio import LMStudio
from integrations.pi import model_config
from integrations.relay import Relay, read_json
from support import ROOT


def skill_client():
    spec = importlib.util.spec_from_file_location('worker_skill', ROOT / 'skills/deck-local/scripts/local.py')
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    return client


class WorkerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / 'fixture'
        self.profiles = LMStudio(self.directory)
        identity = self.profiles.register_managed('a' * 24, 'Local model', 'http://127.0.0.1:4321',
                                                  'qwen/qwen3.8-27b', 'model-key', 131072)
        self.managed = self.profiles.get(identity)
        self.manual = self.profiles.save({'name': 'Manual', 'url': 'http://127.0.0.1:1234', 'key': 'manual-key'})
        self.claims = []
        self.tick = 10

    @contextmanager
    def claim(self, profile):
        self.claims.append(profile['id'])
        try:
            yield
        finally:
            self.claims.remove(profile['id'])

    def request(self, profile=None, timeout=100):
        profile = profile if profile else self.managed
        return {'id': profile['id'], 'model': profile['models'][0]['id'], 'timeout': timeout}

    def test_only_one_controller_can_claim_the_same_model(self):
        from concurrent.futures import ThreadPoolExecutor
        workers = Workers(self.directory, self.profiles, lambda: [self.managed], None, self.claim)
        self.addCleanup(workers.close)

        def acquire(_):
            try:
                workers.acquire(dict(self.request(), alone=True), 8791)
                return 200
            except WorkerError as error:
                return error.status

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(acquire, range(2))), [200, 429])
        self.assertEqual(len(self.claims), 1)

    def test_only_verified_models_and_lease_holds_exact_claim_through_heartbeat(self):
        workers = Workers(self.directory, self.profiles, lambda: [self.managed, self.manual],
                          None, self.claim, clock=lambda: self.tick)
        self.addCleanup(workers.close)
        rows = workers.list()['models']
        self.assertEqual([row['id'] for row in rows], [self.managed['id']])
        receipt, token = workers.acquire(self.request(), 8791)
        lease = receipt['lease']
        self.assertEqual(self.claims, [self.managed['id']])
        self.assertTrue((self.directory / 'live-requests' / f'worker-{lease}.json').exists())
        self.assertNotIn(token, json.dumps(receipt))
        self.assertNotIn(token, repr(workers.leases))
        self.assertNotIn('model-key', json.dumps(receipt))
        with self.assertRaises(WorkerError):
            workers.model(lease, '0' * 64)
        self.tick = 50
        workers.heartbeat(lease, token)
        self.tick = 80
        workers.expire()
        self.assertEqual(workers.model(lease, token)[1], self.managed['models'][0]['id'])
        workers.release(lease, token)
        self.assertEqual(self.claims, [])
        self.assertFalse(list((self.directory / 'live-requests').glob('*.json')))

    def test_absolute_and_orphan_expiry_release_the_model(self):
        workers = Workers(self.directory, self.profiles, lambda: [self.managed],
                          None, self.claim, clock=lambda: self.tick)
        receipt, token = workers.acquire(self.request(timeout=30), 8791)
        self.tick = 30
        workers.heartbeat(receipt['lease'], token)
        self.tick = 41
        workers.expire()
        self.assertEqual(self.claims, [])
        self.tick = 50
        receipt, token = workers.acquire(self.request(timeout=100), 8791)
        self.tick = 96
        workers.expire()
        self.assertEqual(self.claims, [])
        with self.assertRaises(WorkerError):
            workers.model(receipt['lease'], token)

    def test_listing_an_unattached_pair_does_not_persist_until_explicit_lease(self):
        paired = {'deck': 'd' * 24, 'instance': 'e' * 24, 'profile': 'f' * 24, 'model': 'qwen/qwen3.8-27b'}
        synthetic = {'id': '', 'name': 'Paired RED', 'url': '', 'paired_model': paired,
                     'models': [{'id': paired['model'], 'context_length': 131072, 'tool_tested': True}]}

        def attach(profile):
            return self.profiles.get(self.profiles.register_paired(profile))

        workers = Workers(self.directory, self.profiles, lambda: [synthetic], attach, self.claim)
        self.addCleanup(workers.close)
        selection = workers.list()['models'][0]
        self.assertNotIn(selection['id'], self.profiles.profiles)
        lease, _ = workers.acquire({'id': selection['id'], 'model': selection['model'], 'timeout': 80}, 8791)
        self.assertEqual(self.profiles.get(lease['id'])['paired_model'], paired)
        self.assertEqual(self.profiles.get(self.manual['id'])['url'], 'http://127.0.0.1:1234')

    def test_control_and_lease_credentials_are_isolated_through_loopback_api(self):
        relay = Relay(self.directory, self.profiles, self.claim, worker_profiles=lambda: [self.managed, self.manual])
        relay.start()
        self.addCleanup(relay.close)
        config = read_json(relay.config, {})
        client = skill_client().RelayClient(config['port'], config['token'])
        self.assertEqual(client.request('GET', '/workers')[0]['models'][0]['model'], self.managed['models'][0]['id'])
        receipt, scoped = client.request('POST', '/workers/lease', self.request())
        self.assertNotEqual(config['token'], scoped)
        self.assertNotIn(scoped, json.dumps(receipt))
        connection = http.client.HTTPConnection('127.0.0.1', config['port'], timeout=3)
        self.addCleanup(connection.close)
        lease = '/workers/' + receipt['lease']
        for path, model, bearer, status in (
            (lease + '/v1/messages', receipt['model'], config['token'], 401),
            ('/workers/lease', receipt['model'], scoped, 401),
            (lease + '/v1/messages?beta=true', 'another/model', scoped, 400),
        ):
            connection.request('POST', path, json.dumps({'model': model}), {'Authorization': 'Bearer ' + bearer})
            response = connection.getresponse()
            self.assertEqual(response.status, status)
            response.read()
        client.request('POST', lease + '/close', {}, bearer=scoped)
        self.assertEqual(self.claims, [])

    def test_client_sends_task_only_in_stdin_and_isolates_worker_environment(self):
        skill = skill_client()
        relay = Relay(self.directory, self.profiles, self.claim, worker_profiles=lambda: [self.managed])
        relay.start()
        self.addCleanup(relay.close)
        config = read_json(relay.config, {})
        client = skill.RelayClient(config['port'], config['token'])
        row = client.request('GET', '/workers')[0]['models'][0]
        task = b'private task content'
        options = SimpleNamespace(harness='pi', timeout=60, allow_write=False, allow_bash=False)

        def capture(command, env, supplied, *_):
            self.assertNotIn(task.decode(), command)
            self.assertNotIn('user-api-secret', env.values())
            self.assertNotIn('TMUX_PANE', env)
            self.assertEqual(supplied, task)
            self.assertEqual(env['DECKAWAY_LOCAL_WORKER'], '1')
            tools = command[command.index('--tools') + 1].split(',')
            self.assertEqual(tools, ['read', 'grep', 'find', 'ls'])
            self.assertIn('--no-skills', command)
            self.assertNotIn('model-key', env.values())
            return 0, env['AGENT_DECK_LOCAL_TOKEN'].encode(), False

        env = {'TMUX_PANE': '%7', 'ANTHROPIC_API_KEY': 'user-api-secret'}
        with patch.dict(skill.os.environ, env), patch.object(skill.sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(task))), \
                patch.object(skill, 'choose_harness', return_value=('pi', ['pi'])), patch.object(skill, 'execute', side_effect=capture):
            receipt = skill.run(client, row, options)
        self.assertEqual(receipt['output'], '[redacted]')
        self.assertTrue(receipt['ok'])
        self.assertEqual(self.claims, [])

    def test_client_runs_in_caller_directory_and_times_out_its_own_child(self):
        skill = skill_client()
        # Execute a harmless local process which reads the stdin task and writes only a fixture file.
        project = self.directory / 'project with spaces'
        project.mkdir()
        task = b'task input only'
        before = Path.cwd()
        try:
            os.chdir(project)
            result = skill.execute(
                [sys.executable, '-c',
                 'from pathlib import Path; import sys; Path("proof").write_bytes(sys.stdin.buffer.read())'],
                dict(os.environ), task, 10, lambda: None,
            )
            self.assertEqual(result, (0, b'', False))
            self.assertEqual((project / 'proof').read_bytes(), task)
            with self.assertRaisesRegex(skill.WorkerFailure, 'time limit'):
                skill.execute([sys.executable, '-c', 'import time; time.sleep(5)'],
                              dict(os.environ), b'', 0.1, lambda: None)
        finally:
            os.chdir(before)

    def test_pi_worker_adjusts_only_compact_contexts_in_its_private_scratch(self):
        skill = skill_client()
        for context, budget in ((8192, 2048), (16384, 4096), (131072, None)):
            with self.subTest(context=context), tempfile.TemporaryDirectory() as directory:
                scratch = Path(directory)
                lane = {'model': 'qwen', 'context_length': context,
                        'pi_config': model_config('http://127.0.0.1:12345/workers/' + 'a' * 24, 'qwen', context)}
                _, env = skill.child_command('pi', ['pi'], lane, 'worker-token', 12345, scratch, False, False)
                self.assertEqual(env['PI_CODING_AGENT_DIR'], str(scratch))
                self.assertEqual(json.loads((scratch/'models.json').read_text()), lane['pi_config'])
                settings = scratch/'settings.json'
                if budget is None:
                    self.assertFalse(settings.exists())
                else:
                    self.assertEqual(json.loads(settings.read_text()), {
                        'compaction': {'reserveTokens': budget, 'keepRecentTokens': budget},
                    })
                    if os.name != 'nt':
                        self.assertEqual(settings.stat().st_mode & 0o777, 0o600)

    def test_nested_worker_is_refused_without_contacting_relay_or_starting_harness(self):
        skill = skill_client()
        with patch.dict(skill.os.environ, {'DECKAWAY_LOCAL_WORKER': '1'}), patch.object(
            skill.sys, 'argv', ['local.py', 'run']
        ), patch.object(skill, 'catalog') as catalog, patch('builtins.print') as printed:
            self.assertEqual(skill.main(), 1)
        catalog.assert_not_called()
        self.assertIn('nested worker', printed.call_args.args[0])
