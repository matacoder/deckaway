import base64
import io
import json
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from integrations import local_windows as local
from integrations.private_files import write_json


class TransportTests(unittest.TestCase):
    def test_short_bootstrap_with_native_unicode_payload_and_no_secrets_in_argv(self):
        service = Mock()
        service.run.return_value = SimpleNamespace(returncode=0, stdout='{"ready":true}')
        payload = {'path': 'C:\\Users\\\u043c\u043e\u0434\u0435\u043b\u0438\\space path', 'key': 'private-test'}
        with patch.object(local, 'native_windows', return_value=True), patch.object(
            local.Path, 'is_file', return_value=True
        ):
            self.assertEqual(local.invoke('test body ' * 4000, payload, windows=service), {'ready': True})
        args = service.run.call_args.args[0]
        self.assertEqual(args[-2], '-EncodedCommand')
        self.assertLess(len(args[-1]), 5000)
        self.assertEqual(base64.b64decode(args[-1]).decode('utf-16-le'), local._BOOTSTRAP)
        self.assertEqual(json.loads(service.run.call_args.kwargs['input'])['payload'], payload)
        self.assertNotIn('private-test', ' '.join(args))
        service.program.assert_not_called()

    def test_wsl_transport_uses_interop_and_sanitizes_failed_process_output(self):
        service = Mock()
        service.program.return_value = 'powershell.exe'
        service.socket = ''
        service.lock = Mock()
        service.lock.__enter__ = Mock()
        service.lock.__exit__ = Mock()
        service.run.side_effect = subprocess.TimeoutExpired(['secret-argv'], 10, stderr=b'secret-stderr')
        with patch.object(local, 'native_windows', return_value=False), patch.object(
            local, 'interop', return_value={'WSL_INTEROP': '/run/WSL/chosen'}
        ), self.assertRaisesRegex(local.InferenceError, r'\(TimeoutExpired\)$'):
            local.invoke('test', {}, windows=service)
        self.assertEqual(service.run.call_args.kwargs['env']['WSL_INTEROP'], '/run/WSL/chosen')

    def test_linux_ipv4_and_ipv6_listeners_shadow_windows_even_if_only_one_table_matches(self):
        with patch.object(local, 'native_windows', return_value=False), patch(
            'builtins.open', side_effect=[io.StringIO('header\n'), io.StringIO('header\n0 0000:21FC 0:0 0A\n')]
        ):
            self.assertFalse(local.unshadowed(8700))
        with patch.object(local, 'native_windows', return_value=True), patch('builtins.open') as opens:
            self.assertTrue(local.unshadowed(8700))
        opens.assert_not_called()


class ManagerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'control'
        self.register = Mock(return_value='registered')
        self.in_use = Mock(return_value=False)
        self.windows = Mock(program=Mock(return_value=None))
        self.service = local.WindowsLocalInference(self.root, self.register, self.in_use, windows=self.windows)
        self.patch_control(self.service)
        self.recipe = local.get_recipe('qwen38-official-v1', 'windows')
        self.gpu = 'GPU-7ac05fff-731c-a4c1-6847-480aa99834a0'
        self.scan = {'supported': True, 'gpus': [{'id': self.gpu, 'eligible': True, 'total_mib': 24576,
                                                'free_mib': 24000}],
                     'candidates': [{'id': 'candidate', 'path': 'D:\\Models\\cached model.gguf'}]}

    def patch_control(self, service):
        control = patch.object(service, '_prepare_control_state')
        control.start()
        self.addCleanup(control.stop)

    def finish(self, expected='done'):
        self.service.thread.join(5)
        self.assertFalse(self.service.thread.is_alive())
        status = self.service.status()
        self.assertEqual(status['job']['state'], expected, status)
        return status

    def tracked(self, identifier, port, profile='known'):
        release = {'id': identifier * 24, 'profile_id': profile, 'name': self.recipe['name'],
                   'recipe_id': self.recipe['id'], 'model': self.recipe['model']['alias'], 'gpu_id': self.gpu,
                   'port': port, 'url': f'http://127.0.0.1:{port}' if port else ''}
        self.service._record(release)
        return release

    def test_install_passes_pinned_windows_assets_and_cached_copy_to_native_only(self):
        key = 'a' * 64
        own = Mock(side_effect=[{'port': 8700}, {'owned': False}, {'running': True, 'key': key}])
        with patch.object(self.service, 'scan', return_value=self.scan), patch.object(
            local, 'unshadowed', return_value=True
        ), patch.object(self.service, '_native', own), patch.object(
            local, 'model_request', return_value={'data': [{'id': self.recipe['model']['alias']}]}
        ) as request:
            self.service.install(self.recipe['id'], self.gpu, 'candidate', ['D:\\Models'])
            status = self.finish()
        self.assertEqual([item.args[0] for item in own.call_args_list], ['stage', 'inspect', 'start'])
        payload = own.call_args_list[0].kwargs
        self.assertEqual(payload['recipe']['runtime']['executable'], 'llama-server.exe')
        self.assertEqual(payload['candidate'], self.scan['candidates'][0]['path'])
        request.assert_called_once_with(8700, '/v1/models', key)
        self.register.assert_called_once_with(status['active'], self.recipe['name'], 'http://127.0.0.1:8700',
                                               self.recipe['model']['alias'], key, 131072)
        self.assertNotIn(key, self.service.path.read_text())
        self.assertFalse((self.root / 'releases').exists())

    def test_strata_recipe_sends_the_patcher_and_waits_for_its_first_start(self):
        recipe = local.get_recipe('qwen38-flash-next-heretic-256k-v1', 'windows')
        key = 'b' * 64
        own = Mock(side_effect=[{'port': 8701}, {'owned': False}, {'running': True, 'key': key}])
        shard, other = recipe['model']['files'][1], recipe['model']['files'][0]
        found = [{'id': 'a', 'path': 'C:\\Users\\me\\models\\UD-Q4_K_XL\\' + shard['name'], 'name': shard['name'], 'size': shard['size']},
                 {'id': 'b', 'path': 'C:\\other\\' + shard['name'], 'name': shard['name'], 'size': shard['size'] - 1},
                 {'id': 'c', 'path': 'C:\\hf\\blobs\\abc', 'name': other['name'], 'size': other['size']}]
        scan = dict(self.scan, candidates=found)
        with patch.object(self.service, 'scan', return_value=scan), patch.object(
            local, 'unshadowed', return_value=True
        ), patch.object(self.service, '_native', own), patch.object(
            local, 'model_request', return_value={'data': [{'id': recipe['model']['alias']}]}
        ):
            self.service.install(recipe['id'], self.gpu)
            status = self.finish()
        stage, start = own.call_args_list[0], own.call_args_list[2]
        self.assertEqual(stage.kwargs['recipe']['engine'], 'strata')
        self.assertIn('def apply(model_dir, patch_path, key', stage.kwargs['patcher'])
        self.assertEqual(stage.kwargs['timeout'], 12 * 3600)
        reuse = stage.kwargs['reuse']
        self.assertEqual(reuse[shard['name']], [found[0]['path']])  # same name and size only
        self.assertEqual(reuse[other['name']], ['C:\\hf\\blobs\\abc'])  # a cache blob, named by its snapshot entry
        self.assertEqual(reuse[recipe['model']['patch']['file']['name']], [])
        self.assertEqual(start.kwargs['label'], 'flash-next-huihui-abliterated-v2')
        self.assertEqual(start.kwargs['minutes'], 40)
        self.assertGreater(start.kwargs['timeout'], 40 * 60)
        self.register.assert_called_once_with(status['active'], recipe['name'], 'http://127.0.0.1:8701',
                                               recipe['model']['alias'], key, 262144)

    def test_basalt_recipe_sends_the_gate_the_cached_pack_and_its_settings(self):
        recipe = local.get_recipe('qwen4-35b-a3b-basalt-256k-v1', 'windows')
        key = 'd' * 64
        own = Mock(side_effect=[{'port': 8702}, {'owned': False}, {'running': True, 'key': key}])
        pack = recipe['model']['files'][0]
        found = [{'id': 'a', 'path': 'C:\\Users\\me\\basalt\\models\\' + pack['name'], 'name': pack['name'], 'size': pack['size']}]
        with patch.object(self.service, 'scan', return_value=dict(self.scan, candidates=found)), patch.object(
            local, 'unshadowed', return_value=True
        ), patch.object(self.service, '_native', own), patch.object(
            local, 'model_request', return_value={'data': [{'id': recipe['model']['alias']}]}
        ):
            self.service.install(recipe['id'], self.gpu)
            status = self.finish()
        stage, start = own.call_args_list[0], own.call_args_list[2]
        self.assertEqual(stage.kwargs['recipe']['engine'], 'basalt')
        self.assertIn('def handler(upstream, gate)', stage.kwargs['gate'])
        self.assertEqual(stage.kwargs['reuse'], {pack['name']: [found[0]['path']]})
        self.assertNotIn('patcher', stage.kwargs)
        self.assertEqual(start.kwargs['basalt'], recipe['basalt'])
        self.assertEqual(start.kwargs['minutes'], 10)
        self.register.assert_called_once_with(status['active'], recipe['name'], 'http://127.0.0.1:8702',
                                               recipe['model']['alias'], key, 262144)

    def test_the_heretic_basalt_recipe_offers_the_built_pack_and_its_sources_for_reuse(self):
        recipe = local.get_recipe('qwen4-35b-a3b-heretic-basalt-256k-v1', 'windows')
        build = recipe['model']['build']
        items = [recipe['model']['files'][0], build['source'], build['base']]
        found = [{'path': 'C:\\m\\' + item['name'], 'name': item['name'], 'size': item['size']} for item in items]
        found.append({'path': 'C:\\m\\other', 'name': items[0]['name'], 'size': 1})
        self.assertEqual(local.reusable(recipe, found), {item['name']: ['C:\\m\\' + item['name']] for item in items})

    def test_the_basalt_script_builds_a_pack_only_when_no_pinned_copy_exists(self):
        script = local._SCRIPT
        fetch = script[script.index('function Get-ModelFile'):script.index('function Invoke-Patcher')]
        self.assertLess(fetch.index('if (-not $Artifact.url) { return' ), fetch.index('Save-Download $Artifact'))
        stage = script[script.index('function Stage-BasaltModel'):script.index('function Write-BasaltConfig')]
        self.assertIn('if (-not (Get-ModelFile $model $pack', stage)
        self.assertIn('Build-BasaltPack $Data $Stage $root $pack', stage)
        self.assertIn("Join-Path $root 'data\\profiles'", stage)
        build = script[script.index('function Build-BasaltPack'):script.index('function Stage-BasaltModel')]
        self.assertIn("'--sections-from', $base", build)
        self.assertIn("'-I', (Join-Path $Root 'tools\\convert\\convert.py')", build)
        self.assertLess(build.index('$convert.ExitCode'), build.index('Test-Pinned $Pack'))
        pinned = script[script.index('function Save-Pinned'):script.index('function Basalt-ModelSpace')]
        self.assertLess(pinned.index('CreateDirectory($Folder)'), pinned.index('Save-Download'))
        # A failure the script did not name reports the innermost .NET type and the function, never its text.
        self.assertIn("'^at ([A-Za-z-]+)'", local._BOOTSTRAP)
        self.assertNotIn('$inner.Message', local._BOOTSTRAP)

    def test_the_basalt_script_keeps_its_key_in_a_file_and_the_engine_behind_the_gate(self):
        script = local._SCRIPT
        self.assertLess(script.index('function Run-BasaltOperation'), script.index('if ($DeckAwayPayload) {'))
        start = script[script.index('function Start-Basalt'):script.index('function Run-BasaltOperation')]
        self.assertIn("'--api-key-file', (Join-Path $Folder 'api-key')", start)
        self.assertNotIn("'--api-key',", start)
        self.assertIn("'--listen', [string]$Data.port", start)
        self.assertIn("$inner = Windows-Port (@($Data.reserved) + @($Data.port))", start)
        config = script[script.index('function Write-BasaltConfig'):script.index('function Start-Basalt')]
        self.assertIn("host='127.0.0.1';port=$Inner", config)
        self.assertNotIn('api', config.lower().replace('$data', ''))
        stage = script[script.index('function Stage-BasaltModel'):script.index('function Write-BasaltConfig')]
        self.assertIn("('..\\' + (Safe-ZipPath $runtime.root))", stage)  # `python -m serve.server` finds Basalt's package
        self.assertIn('psutil, serve', stage)

    def test_seppia_recipe_sends_the_files_found_on_the_computer_and_its_own_arguments(self):
        recipe = local.get_recipe('qwen4-35b-a3b-heretic-seppia-256k-v1', 'windows')
        key = 'e' * 64
        own = Mock(side_effect=[{'port': 8703}, {'owned': False}, {'running': True, 'key': key}])
        file = recipe['model']['files'][0]
        found = [{'id': 'a', 'path': 'E:\\models\\' + file['name'], 'name': file['name'], 'size': file['size']}]
        with patch.object(self.service, 'scan', return_value=dict(self.scan, candidates=found)), patch.object(
            local, 'unshadowed', return_value=True
        ), patch.object(self.service, '_native', own), patch.object(
            local, 'model_request', return_value={'data': [{'id': recipe['model']['alias']}]}
        ):
            self.service.install(recipe['id'], self.gpu)
            status = self.finish()
        stage, start = own.call_args_list[0], own.call_args_list[2]
        self.assertEqual(stage.kwargs['reuse'], {file['name']: [found[0]['path']]})
        self.assertNotIn('gate', stage.kwargs)
        self.assertEqual(start.kwargs['args'], recipe['args'])
        self.assertNotIn('basalt', start.kwargs)
        self.register.assert_called_once_with(status['active'], recipe['name'], 'http://127.0.0.1:8703',
                                               recipe['model']['alias'], key, 262144)

    def test_the_seppia_script_serves_only_a_checked_file_and_keeps_its_key_off_the_command_line(self):
        script = local._SCRIPT
        self.assertIn("-in 'strata', 'basalt', 'seppia'", script)
        self.assertLess(script.index('function Run-SeppiaOperation'), script.index('if ($DeckAwayPayload) {'))
        start = script[script.index('function Start-Seppia'):script.index('function Run-SeppiaOperation')]
        self.assertIn("'--api-key-file', (Join-Path $Folder 'api-key')", start)
        self.assertNotIn("'--api-key',", start)
        self.assertIn("'--host', '127.0.0.1'", start)
        self.assertIn("'--cors-origin', 'off'", start)
        self.assertLess(start.index('Seppia-Model $Folder $manifest'), start.index('Start-Native $exe'))
        place = script[script.index('function Place-SeppiaModel'):script.index('function Seppia-Space')]
        self.assertIn('(Test-Pinned $path $files[0]) -and (File-Stamp $path) -ceq $stamp', place)
        model = script[script.index('function Seppia-Model'):script.index('function Start-Seppia')]
        self.assertIn('(File-Stamp $path) -cne $Manifest.stamp', model)
        self.assertTrue(script.isascii())

    def test_the_windows_script_carries_strata_and_never_puts_its_key_on_a_command_line(self):
        script = local._SCRIPT
        self.assertNotIn('__STRATA__', script)
        self.assertLess(script.index('function Run-StrataOperation'), script.index('if ($DeckAwayPayload) {'))
        start = script[script.index('function Start-Strata'):script.index('function Run-StrataOperation')]
        self.assertIn("'--api-key-env', 'DECKAWAY_MODEL_KEY'", start)
        self.assertIn("'--access', 'local'", start)
        self.assertNotIn("'--api-key'", start)
        self.assertTrue(script.isascii())

    def test_wsl_shadow_is_refused_before_keyed_probe_and_registration(self):
        with patch.object(self.service, 'scan', return_value=self.scan), patch.object(
            local, 'unshadowed', side_effect=[True, True, False]
        ), patch.object(self.service, '_native', side_effect=[
            {'port': 8700}, {'owned': False}, {'running': True, 'key': 'a' * 64}, {}, {}
        ]) as native, patch.object(local, 'model_request') as request:
            self.service.install(self.recipe['id'])
            status = self.finish('error')
        self.assertIn('shadowed inside WSL', status['job']['error'])
        self.assertEqual([item.args[0] for item in native.call_args_list], ['stage', 'inspect', 'start', 'stop', 'cleanup'])
        self.register.assert_not_called()
        request.assert_not_called()

    def test_existing_gpu_use_is_not_terminated_and_avoids_artifact_transfer(self):
        self.scan['gpus'][0]['free_mib'] = 12000
        with patch.object(self.service, 'scan', return_value=self.scan), patch.object(self.service, '_native') as native:
            self.service.install(self.recipe['id'])
            status = self.finish('error')
        self.assertIn('use the model already running', status['job']['error'])
        native.assert_not_called()

    def test_native_restore_discards_interrupted_release_before_starting_active(self):
        active = self.tracked('a', 8700)
        interrupted = self.tracked('b', 0, '')
        self.service._save(active=active['id'], wanted=True)
        self.service = local.WindowsLocalInference(self.root, self.register, self.in_use, windows=Mock())
        self.patch_control(self.service)
        with patch.object(self.service, '_native') as native, patch.object(
            self.service, '_start'
        ) as start, patch.object(self.service, '_available', return_value=False):
            self.service.restore()
            self.finish()
        native.assert_called_once_with('cleanup', interrupted)
        start.assert_called_once_with(active)
        self.assertEqual(set(self.service.state['releases']), {active['id']})

    def test_native_removal_never_calls_stop_or_removes_another_release(self):
        active = self.tracked('a', 8700)
        previous = self.tracked('b', 8701, 'e' * 24)
        self.service._save(active=active['id'], previous=previous['id'], wanted=True)
        self.service.unregister = Mock()
        with patch.object(self.service, '_native', return_value={'removed': True}) as native, patch.object(
            self.service, '_available', return_value=True
        ):
            self.service.remove(previous['id'], True)
            status = self.finish()
        retired = dict(previous, profile_id='', retired_profile_id=previous['profile_id'])
        self.assertEqual(native.call_args_list, [
            call('can-remove', previous, timeout=60), call('purge', retired, timeout=60),
        ])
        self.assertEqual((status['active'], status['previous'], status['running']), (active['id'], None, True))
        self.service.unregister.assert_called_once_with(previous['id'], previous['profile_id'])

    def test_a_start_on_a_port_reserved_after_reboot_moves_the_release_and_its_profile(self):
        active = self.tracked('a', 56324)
        other = self.tracked('b', 8701, 'e' * 24)
        self.service._save(active=active['id'], wanted=True)
        key = 'c' * 64
        with patch.object(self.service, 'scan', return_value=self.scan), patch.object(
            local, 'unshadowed', return_value=True
        ), patch.object(self.service, '_native', side_effect=[
            {'owned': False}, {'running': True, 'key': key, 'port': 48324}
        ]) as native, patch.object(local, 'model_request', return_value={'data': [{'id': active['model']}]}) as request:
            self.service.job = {}
            self.service._launch(dict(active))
        self.assertEqual(native.call_args_list[1].kwargs['reserved'], [other['port']])
        moved = self.service.state['releases'][active['id']]
        self.assertEqual((moved['port'], moved['url']), (48324, 'http://127.0.0.1:48324'))
        request.assert_called_once_with(48324, '/v1/models', key)
        self.register.assert_called_once_with(active['id'], active['name'], 'http://127.0.0.1:48324',
                                               active['model'], key, self.recipe['parameters']['context'])

    def test_a_moved_port_that_another_release_holds_is_refused(self):
        active = self.tracked('a', 56324)
        self.tracked('b', 8701, 'e' * 24)
        with patch.object(self.service, 'scan', return_value=self.scan), patch.object(
            local, 'unshadowed', return_value=True
        ), patch.object(self.service, '_native', side_effect=[
            {'owned': False}, {'running': True, 'key': 'c' * 64, 'port': 8701}
        ]), self.assertRaisesRegex(local.InferenceError, 'valid model loopback port'):
            self.service.job = {}
            self.service._launch(dict(active))
        self.assertEqual(self.service.state['releases'][active['id']]['port'], 56324)

    def test_the_script_picks_ports_below_the_range_wsl_reserves(self):
        script = local._SCRIPT
        self.assertIn('Get-Random -Minimum 20000 -Maximum 49000', script)
        self.assertEqual(script.count('Usable-Port $Data'), 4)
        self.assertIn("return @{running=$true;key=$key;port=$Data.port}", script)

    def test_unowned_listener_cannot_serve_managed_profile(self):
        active = self.tracked('a', 8700)
        self.service._save(active=active['id'], wanted=True)
        with patch.object(local, 'unshadowed', return_value=True), patch.object(
            self.service, '_native', return_value={'running': False}
        ) as native:
            self.assertFalse(self.service.available('known', managed=True))
            self.assertFalse(self.service.available('missing', managed=True))
            self.assertTrue(self.service.available('manual'))
        self.assertEqual(native.call_args_list, [call('inspect', active)])

    def test_a_request_is_refused_by_the_state_alone_and_the_check_looks_at_one_process(self):
        active = self.tracked('a', 8700)
        with patch.object(self.service, '_native') as native:
            self.assertFalse(self.service.selected('known'))
            self.service._save(active=active['id'], wanted=True)
            self.assertTrue(self.service.selected('known'))
            self.assertFalse(self.service.selected('missing'))
            self.service.transition = True
            self.assertFalse(self.service.selected('known'))
        native.assert_not_called()
        listener = local._SCRIPT[local._SCRIPT.index('function Release-Listener'):local._SCRIPT.index('function Strata-Python')]
        self.assertNotIn('Release-Processes', listener)
        self.assertIn('StartsWith($Folder.TrimEnd', listener)
        self.assertEqual(local._SCRIPT.count('owned=[bool]($process -or (Release-Processes $Folder).Count)'), 3)

    def test_native_state_refuses_remotely_addressed_release(self):
        active = self.tracked('a', 8700)
        state = dict(self.service.state, active=active['id'], releases={active['id']: dict(active, url='http://other:8700')})
        write_json(self.service.path, state)
        fresh = local.WindowsLocalInference(self.root, self.register, self.in_use)
        self.assertEqual(fresh.status()['job']['state'], 'error')
        self.assertFalse(fresh.available('known', managed=True))


if __name__ == '__main__':
    unittest.main()
