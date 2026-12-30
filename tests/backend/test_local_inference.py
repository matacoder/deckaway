import hashlib
import io
import json
import os
from pathlib import Path
import socket
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch

from integrations import local_inference as local
from integrations.private_files import write_json, write_private


def archive(path, members):
    with tarfile.open(path, 'w:gz') as stream:
        for name, contents in members:
            member = tarfile.TarInfo(name)
            if isinstance(contents, bytes):
                member.size = len(contents)
                member.mode = 0o755
                stream.addfile(member, io.BytesIO(contents))
            else:
                member.type, member.linkname = contents
                stream.addfile(member)


def checksum(data):
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_materializes_verified_internal_library_links(self):
        runtime = self.folder / 'runtime.tar.gz'
        archive(runtime, [('llama/libtest.so', (tarfile.SYMTYPE, 'libtest.so.1')),
                          ('llama/libtest.so.1', (tarfile.SYMTYPE, 'libtest.so.1.2')),
                          ('llama/libtest.so.1.2', b'library')])
        destination = self.folder / 'runtime'
        local.extract_runtime([runtime], destination)
        link = destination / 'llama/libtest.so'
        self.assertFalse(link.is_symlink())
        self.assertEqual(link.read_bytes(), b'library')
        self.assertEqual(link.stat().st_ino, (destination / 'llama/libtest.so.1.2').stat().st_ino)

    def test_rejects_archive_paths_links_and_devices(self):
        for index, members in enumerate((
            [('../escape', b'untrusted')],
            [('/tmp/escape', b'untrusted')],
            [('lib', (tarfile.SYMTYPE, '../escape')), ('lib/file', b'untrusted')],
            [('lib', (tarfile.SYMTYPE, '/tmp')), ('lib/file', b'untrusted')],
            [('device', (tarfile.CHRTYPE, ''))],
            [('outside', (tarfile.LNKTYPE, 'existing'))],
            [('a', (tarfile.SYMTYPE, 'b')), ('b', (tarfile.SYMTYPE, 'a'))],
        )):
            with self.subTest(members=members):
                runtime = self.folder / 'runtime.tar.gz'
                archive(runtime, members)
                with self.assertRaises(local.InferenceError):
                    local.extract_runtime([runtime], self.folder / str(index))
        self.assertFalse((self.folder / 'escape').exists())

    def test_model_copy_checks_size_and_hash_without_changing_the_cache(self):
        cache = self.folder / 'cached.gguf'
        cache.write_bytes(b'GGUF original')
        destination = self.folder / 'new.gguf'
        with self.assertRaisesRegex(local.InferenceError, 'SHA-256'):
            local.copy_model(cache, destination, checksum(b'GGUF modified'), Mock())
        self.assertEqual(cache.read_bytes(), b'GGUF original')
        self.assertNotEqual(cache.stat().st_ino, destination.stat().st_ino)
        with self.assertRaisesRegex(local.InferenceError, 'size or time limit'):
            local.copy_model(cache, self.folder / 'too-large.gguf', checksum(b'GGUF'), Mock())

    def test_anthropic_probe_requires_a_structured_tool_call_and_alias(self):
        alias = 'qwen/test'
        message = {'type': 'message', 'role': 'assistant', 'model': alias}
        text = dict(message, content=[{'type': 'text', 'text': 'ready'}])
        tool = dict(message, stop_reason='tool_use',
                    content=[{'type': 'tool_use', 'id': 'tool1', 'name': 'deck_healthcheck', 'input': {'ok': True}}])
        local.probe_messages(Mock(side_effect=[text, tool]), alias)
        for answer in (dict(tool, model='wrong'), dict(tool, content=text['content']),
                       dict(tool, content=[dict(tool['content'][0], input={'ok': 'true'})])):
            with self.subTest(answer=answer), self.assertRaisesRegex(local.InferenceError, 'expected Anthropic tool'):
                local.probe_messages(Mock(side_effect=[text, answer]), alias)
        with self.assertRaisesRegex(local.InferenceError, 'did not answer'):
            local.probe_messages(Mock(return_value=dict(text, content=[{'type': 'text', 'text': ' '}])), alias)
        self.assertFalse(local.has_model({'data': [{'id': 'other'}]}, alias))


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / 'managed'
        self.register = Mock(side_effect=lambda identifier, *_: 'profile-' + identifier)
        self.in_use = Mock(return_value=False)
        self.service = local.LocalInference(self.folder, self.register, self.in_use)
        self.service._prepare_directories()

    def release(self, prefix, port, profile=True):
        identifier = prefix * 24
        release = {'id': identifier, 'profile_id': 'profile-' + identifier if profile else '',
                   'name': 'Test', 'recipe_id': 'qwen38-official-v1', 'gpu_id': 'GPU-123', 'model': 'alias',
                   'port': port, 'url': f'http://127.0.0.1:{port}', 'executable': 'runtime/llama-server'}
        folder = self.service._folder(release)
        folder.mkdir(mode=0o700)
        write_private(folder / 'api-key', 'example-secret\n')
        self.service._record(release)
        return release

    def finish(self, expected='done'):
        self.service.thread.join(3)
        self.assertFalse(self.service.thread.is_alive())
        status = self.service.status()
        self.assertEqual(status['job']['state'], expected, status)
        return status

    def removable(self, prefix, port):
        release = dict(self.release(prefix, port), profile_id='e' * 24)
        self.service._record(release)
        return release

    @unittest.skipUnless(local.PROC.is_dir(), 'looks for the process in /proc; Macs have a class of their own')
    def test_removal_requires_rollback_confirmation_and_preserves_active_weights_and_cache(self):
        active = self.release('a', 8700)
        previous = self.removable('b', 8701)
        self.service._save(active=active['id'], previous=previous['id'], wanted=False)
        self.service.unregister = Mock()
        original = self.folder.parent / 'cache.gguf'
        original.write_bytes(b'source')
        (self.service._folder(previous) / 'model.gguf').symlink_to(original)
        with self.assertRaisesRegex(local.InferenceError, 'active managed model'):
            self.service.remove(active['id'], True)
        with self.assertRaisesRegex(local.InferenceError, 'Confirm removal'):
            self.service.remove(previous['id'])
        self.service.remove(previous['id'], True)
        status = self.finish()
        self.assertEqual(status['active'], active['id'])
        self.assertIsNone(status['previous'])
        self.assertTrue(self.service._folder(active).is_dir())
        self.assertFalse(self.service._folder(previous).exists())
        self.assertEqual(original.read_bytes(), b'source')
        self.service.unregister.assert_called_once_with(previous['id'], previous['profile_id'])

    def test_removal_refuses_in_use_running_or_foreign_release(self):
        previous = self.removable('b', 8701)
        self.in_use.return_value = True
        self.service.remove(previous['id'])
        self.assertIn('saved or running session', self.finish('error')['job']['error'])
        self.in_use.return_value = False
        with patch.object(self.service, '_owned_pid', return_value=42):
            self.service.remove(previous['id'])
            self.assertIn('process is still running', self.finish('error')['job']['error'])
        original = self.folder.parent / 'external'
        original.mkdir()
        (original / 'weights.gguf').write_bytes(b'external file')
        folder = self.service._folder(previous)
        folder.rename(folder.with_suffix('.test'))
        folder.symlink_to(original, target_is_directory=True)
        self.service.remove(previous['id'])
        self.assertIn('owner-private', self.finish('error')['job']['error'])
        self.assertEqual((original / 'weights.gguf').read_bytes(), b'external file')
        self.assertEqual(self.service.state['releases'][previous['id']], previous)

    @unittest.skipUnless(local.PROC.is_dir(), 'looks for the process in /proc; Macs have a class of their own')
    def test_removal_recovery_completes_private_profile_purge_after_restart(self):
        active = self.release('a', 8700)
        previous = self.removable('b', 8701)
        self.service._save(active=active['id'], previous=previous['id'], wanted=False)
        self.service.unregister = Mock(side_effect=OSError)
        self.service.remove(previous['id'], True)
        status = self.finish('error')
        self.assertIsNone(status['previous'])
        self.assertTrue(next(row['removing'] for row in status['releases'] if row['id'] == previous['id']))
        self.assertFalse(self.service._folder(previous).exists())
        unregister = Mock()
        self.service = local.LocalInference(self.folder, self.register, self.in_use, unregister=unregister)
        self.service.restore()
        self.finish()
        self.assertEqual(set(self.service.state['releases']), {active['id']})
        unregister.assert_called_once_with(previous['id'], previous['profile_id'])

    def test_single_job_and_refuses_switch_while_current_profile_is_bound(self):
        active = self.release('a', 8700)
        previous = self.release('b', 8701)
        self.service._save(active=active['id'], previous=previous['id'], wanted=True)
        checked, unblock = threading.Event(), threading.Event()

        def in_use(_profile):
            checked.set()
            unblock.wait(2)
            return True

        # Use the switch lock to hold the job at its transition while checking duplicate submissions.
        with self.service.switch_lock, patch.object(self.service, '_stop_process') as stop:
            self.in_use.side_effect = in_use
            self.service.rollback()
            with self.assertRaisesRegex(local.InferenceError, 'already running'):
                self.service.rollback()
            unblock.set()
        status = self.finish('error')
        self.assertTrue(checked.is_set())
        self.assertIn('saved or running session', status['job']['error'])
        self.assertEqual(status['active'], active['id'])
        stop.assert_not_called()

    def test_failed_rollback_restores_previous_running_process_at_same_endpoint(self):
        active = self.release('a', 8700)
        previous = self.release('b', 8701)
        self.service._save(active=active['id'], previous=previous['id'], wanted=True)
        operations = Mock()
        operations.launch.side_effect = [local.InferenceError('Model warm-up failed'), None]
        with patch.object(self.service, '_launch', operations.launch), patch.object(self.service, '_stop_process', operations.stop):
            self.service.rollback()
            status = self.finish('error')
        self.assertEqual(status['active'], active['id'])
        self.assertEqual(status['previous'], previous['id'])
        self.assertEqual(operations.mock_calls, [call.stop(active), call.launch(previous, smoke=True),
                                                call.stop(previous), call.launch(active)])
        self.register.assert_not_called()

    def test_successful_rollback_registers_only_after_smoke_test(self):
        active = self.release('a', 8700)
        previous = self.release('b', 8701)
        self.service._save(active=active['id'], previous=previous['id'], wanted=True)
        with patch.object(self.service, '_launch') as launch, patch.object(self.service, '_stop_process') as stop:
            self.service.rollback()
            status = self.finish()
        launch.assert_called_once_with(previous, smoke=True)
        stop.assert_called_once_with(active)
        self.assertEqual(status['active'], previous['id'])
        self.assertEqual(status['previous'], active['id'])
        self.assertNotIn('example-secret', json.dumps(status))
        self.register.assert_called_once_with(previous['id'], previous['name'], previous['url'],
                                               previous['model'], 'example-secret', 131072)

    def test_any_installed_model_starts_in_place_of_the_active_one(self):
        active, previous, third = self.release('a', 8700), self.release('b', 8701), self.release('c', 8702)
        self.service._save(active=active['id'], previous=previous['id'], wanted=True)
        for wrong in ('d' * 24, None, '../x'):
            with self.assertRaisesRegex(local.InferenceError, 'not found'):
                self.service.switch(wrong)
        with patch.object(self.service, '_launch') as launch, patch.object(self.service, '_stop_process') as stop:
            self.service.switch(third['id'])
            status = self.finish()
        launch.assert_called_once_with(third, smoke=True)
        stop.assert_called_once_with(active)
        self.assertEqual((status['active'], status['previous']), (third['id'], active['id']))
        with patch.object(self.service, 'start') as start:
            self.service.switch(third['id'])
        start.assert_called_once_with()

    def test_stop_ignores_stale_pid_and_relay_refuses_foreign_listener(self):
        active = self.release('a', 8700)
        self.service._save(active=active['id'], wanted=True)
        write_json(self.service._folder(active) / 'process.json', {'pid': os.getpid(), 'start': '1'})
        with patch.object(local, 'owns_process', return_value=False), patch.object(
            local.os, 'pidfd_open', create=True
        ) as pidfd, patch.object(local, 'model_request') as request:
            self.assertFalse(self.service.available(active['profile_id'], managed=True))
            self.assertFalse(self.service.available('unrecorded', managed=True))
            self.assertTrue(self.service.available('manual'))
            with self.assertRaisesRegex(local.InferenceError, 'does not own'):
                self.service._request(active, '/v1/models')
            self.service.stop()
            self.finish()
        pidfd.assert_not_called()
        request.assert_not_called()

    def test_a_foreign_listener_is_never_probed_or_replaced(self):
        with socket.socket() as socket_owner:
            socket_owner.bind(('127.0.0.1', 0))
            socket_owner.listen()
            active = self.release('a', socket_owner.getsockname()[1])
            self.service._save(active=active['id'])
            with patch.object(self.service, '_spawn') as spawn, patch.object(local, 'model_request') as request:
                self.service.start()
                status = self.finish('error')
            self.assertIn('already in use', status['job']['error'])
            spawn.assert_not_called()
            request.assert_not_called()
            self.assertGreaterEqual(socket_owner.fileno(), 0)

    def test_restore_cleans_interrupted_switch_before_restarting_active(self):
        active = self.release('a', 8700)
        staged = self.release('b', 8701, profile=False)
        self.service._save(active=active['id'], wanted=True)
        self.service = local.LocalInference(self.folder, self.register, self.in_use)
        operations = Mock()
        with patch.object(self.service, '_owned_pid', return_value=None), patch.object(
            self.service, '_discover_process', operations.discover
        ), patch.object(self.service, '_stop_process', operations.stop), patch.object(self.service, '_start', operations.start):
            self.service.restore()
            self.finish()
        self.assertEqual(operations.mock_calls, [call.discover(active), call.discover(staged),
                                                call.stop(staged), call.start(active)])
        self.assertFalse(self.service._folder(staged).exists())

    def test_restore_cleans_staging_and_a_release_journaled_before_rename(self):
        stage = self.service.releases_dir / '.stage-interrupted'
        stage.mkdir()
        (stage / 'model.gguf').write_bytes(b'incomplete')
        staged = self.release('b', 8701, profile=False)
        (self.service._folder(staged) / 'api-key').unlink()
        self.service._folder(staged).rmdir()
        self.service = local.LocalInference(self.folder, self.register, self.in_use)
        self.service.restore()
        status = self.finish()
        self.assertEqual(status['releases'], [])
        self.assertFalse(stage.exists())
        self.assertNotIn(staged['id'], self.service.state['releases'])

    def test_canonicalizes_a_symlinked_parent_but_rejects_a_symlinked_state_folder(self):
        alias = self.folder.parent / 'alias'
        alias.symlink_to(self.folder.parent, target_is_directory=True)
        canonical = local.LocalInference(alias / self.folder.name, self.register, self.in_use)
        direct = local.LocalInference(alias, self.register, self.in_use)
        self.assertEqual(canonical.directory, self.folder.resolve())
        self.assertEqual(direct.status()['job']['state'], 'error')

    def test_spawn_keeps_process_identity_if_process_record_cannot_be_written(self):
        release = self.release('a', 8700)
        process = Mock(pid=123, poll=Mock(return_value=None))
        with patch.object(local.subprocess, 'Popen', return_value=process) as popen, patch.object(
            local, 'process_start', return_value='1234'
        ), patch.object(local, 'owns_process', return_value=True) as owns, patch.object(
            local, 'write_json', side_effect=OSError
        ):
            with self.assertRaises(OSError):
                self.service._spawn(release)
            self.assertEqual(self.service._owned_pid(release), process.pid)
        owns.assert_called_once_with(process.pid, '1234', self.service._executable(release), release['id'])
        command = popen.call_args.args[0]
        self.assertIn('--api-key-file', command)
        self.assertNotIn('example-secret', command)
        self.assertEqual(popen.call_args.kwargs['env']['CUDA_VISIBLE_DEVICES'], release['gpu_id'])

    def test_malformed_state_fails_closed_without_breaking_manual_profiles(self):
        active = self.release('a', 8700)
        self.service._save(active=active['id'], releases={active['id']: dict(active, port='corrupt')})
        service = local.LocalInference(self.folder, self.register, self.in_use)
        self.assertEqual(service.restore()['job']['state'], 'error')
        self.assertFalse(service.available(active['profile_id'], managed=True))
        self.assertTrue(service.available('manual'))
        self.assertEqual(json.loads(service.path.read_text())['active'], active['id'])

    def test_install_rechecks_cached_candidate_and_preserves_original(self):
        fixture = self.folder / 'fixture.tar.gz'
        archive(fixture, [('llama/llama-server', b'executable')])
        runtime = fixture.read_bytes()
        model = b'GGUF fixture model'
        cache = self.folder.parent / 'cached.gguf'
        cache.write_bytes(model)
        recipe = {'id': 'qwen38-official-v1', 'name': 'Test', 'min_vram_mib': 24000, 'parameters': {'context': 1024},
                  'model': dict(checksum(model), alias='alias'),
                  'runtime': {'artifacts': [dict(checksum(runtime), url='https://example.test/runtime')],
                              'executable': 'llama-server'}}
        hardware = {'supported': True, 'gpus': [{'eligible': True, 'id': 'GPU-123',
                    'total_mib': 24576, 'free_mib': 23000}],
                    'candidates': [{'id': 'cached', 'path': str(cache)}]}
        roots = (str(cache.parent),)
        device = os.open(os.devnull, os.O_RDONLY)
        self.addCleanup(os.close, device)

        def download(destination, artifact, progress):
            local.transfer(io.BytesIO(runtime), destination, artifact, progress)

        with patch.object(local, 'get_recipe', return_value=recipe), patch.object(
            local, 'inventory', return_value=hardware
        ) as inventory, patch.object(local.os, 'pidfd_open', side_effect=lambda _: os.dup(device), create=True), patch.object(
            local, 'download', side_effect=download
        ) as fetched, patch.object(local, 'free_port', return_value=8700), patch.object(
            self.service, '_preflight'
        ), patch.object(self.service, '_launch') as launch:
            self.service.install(recipe['id'], 'GPU-123', 'cached', roots)
            status = self.finish()
        inventory.assert_called_once_with(roots=roots)
        fetched.assert_called_once()
        self.assertEqual(self.register.call_args.args[-1], 1024)
        release = self.service.state['releases'][status['active']]
        self.assertEqual(launch.call_args.args[0]['id'], release['id'])
        installed = self.service._folder(release) / 'model.gguf'
        self.assertEqual(installed.read_bytes(), model)
        self.assertEqual(cache.read_bytes(), model)
        self.assertNotEqual(installed.stat().st_ino, cache.stat().st_ino)
        self.assertEqual((self.service._folder(release) / 'api-key').stat().st_mode & 0o777, 0o600)

    def test_install_refuses_bound_current_release_before_inventory_and_download(self):
        active = self.release('a', 8700)
        self.service._save(active=active['id'], wanted=True)
        self.in_use.return_value = True
        with patch.object(local, 'inventory') as inventory, patch.object(local, 'download') as download:
            self.service.install(active['recipe_id'])
            status = self.finish('error')
        self.assertIn('saved or running session', status['job']['error'])
        inventory.assert_not_called()
        download.assert_not_called()

    def test_wrong_model_alias_fails_before_anthropic_probes_can_run(self):
        release = self.release('a', 8700)
        with patch.object(self.service, '_owned_pid', return_value=12), patch.object(local, 'owns_listener', return_value=True), patch.object(
            self.service, '_request', return_value={'data': [{'id': 'different'}]}
        ) as request:
            with self.assertRaisesRegex(local.InferenceError, 'expected model alias'):
                self.service._wait_model(release)
        request.assert_called_once_with(release, '/v1/models')


if __name__ == '__main__':
    unittest.main()
