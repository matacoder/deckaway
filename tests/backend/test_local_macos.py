import ctypes
import errno
import hashlib
import io
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, call, patch

from integrations import local_macos as mac
from integrations.private_files import write_private

RECIPE_ID = 'qwen36-35b-a3b-ud-iq2-m-macos-v1'
DEVICE = {'id': mac.DEVICE_ID, 'total_mib': 16384, 'eligible': True}
RECIPE = {'id': RECIPE_ID, 'min_memory_mib': 16384, 'args': ['--parallel', '1', '-ngl', 'auto']}


def result(stdout=b'', returncode=0, stderr=b''):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def sockets(pid, *endpoints, uid=None):
    uid = os.getuid() if uid is None else uid
    return f'p{pid}\0u{uid}\0\n'.encode() + b''.join(
        f'f{index + 3}\0n{address}\0\n'.encode() for index, address in enumerate(endpoints))


def connection():
    return Mock(**{'getsockname.return_value': ('127.0.0.1', 33333),
                   'getpeername.return_value': ('127.0.0.1', 32100)})


class MacInspectionTests(unittest.TestCase):
    def test_prevents_new_starts_under_warning_and_critical_memory_pressure(self):
        with patch.object(mac, 'system_command', return_value=result(b'1\n')) as command:
            mac.check_pressure()
        command.assert_called_once_with('/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level')
        for level in (b'2\n', b'4\n'):
            with self.subTest(level=level), patch.object(mac, 'system_command', return_value=result(level)):
                with self.assertRaisesRegex(mac.InferenceError, 'high memory pressure'):
                    mac.check_pressure()
        for output in (result(b'0'), result(b'unknown'), result(b'1', 1)):
            with self.subTest(output=output), patch.object(mac, 'system_command', return_value=output):
                with self.assertRaisesRegex(mac.InferenceError, 'Could not read'):
                    mac.check_pressure()

    def test_inspects_process_uid_executable_and_start_time_without_environment(self):
        executable = Path('/private/runtime/llama-server')
        pid, start_sec, start_usec = 251, 345678, 123456
        path = os.fsencode(executable)
        real_uid = os.getuid()
        response = {'start_sec': start_sec, 'start_usec': start_usec, 'uid': real_uid, 'ruid': real_uid}
        bsd = Mock()

        def info(asked_pid, flavor, _, pointer, size):
            self.assertEqual((asked_pid, flavor), (pid, 3))
            reading = ctypes.cast(pointer, ctypes.POINTER(mac.ProcessBSDInfo)).contents
            reading.pid = pid
            for key, value in response.items():
                setattr(reading, key, value)
            return size

        def path_result(asked_pid, buffer, _):
            self.assertEqual(asked_pid, pid)
            buffer.value = path
            return len(path)

        bsd.proc_pidinfo.side_effect = info
        bsd.proc_pidpath.side_effect = path_result
        with patch.object(mac, 'libproc', return_value=bsd):
            self.assertEqual(mac.process_identity(pid, executable), (start_sec, start_usec))
            self.assertIsNone(mac.process_identity(pid, executable.with_suffix('.other')))
            response['ruid'] = real_uid + 1
            self.assertIsNone(mac.process_identity(pid, executable))
            response['ruid'] = real_uid

            def change_started_at(*args):
                response['start_usec'] += 1
                return path_result(*args)

            bsd.proc_pidpath.side_effect = change_started_at
            self.assertIsNone(mac.process_identity(pid, executable))

    def test_listener_must_be_one_exact_ipv4_loopback_socket_for_the_managed_pid(self):
        pid, port = 18, 32100
        listen = '127.0.0.1:32100'
        with patch.object(mac, 'system_command', return_value=result(sockets(pid, listen))) as command:
            self.assertTrue(mac.owns_sockets(pid, port))
        command.assert_called_once_with(mac.LSOF, '-nP', '-w', '-a', '-iTCP:32100', '-sTCP:LISTEN', '-F0pufn', timeout=2)
        for output in (sockets(pid + 1, listen), sockets(pid, '*:32100'), sockets(pid, listen, listen),
                       sockets(pid, listen) + sockets(pid + 1, listen), sockets(pid, listen, uid=os.getuid() + 1),
                       sockets(pid, listen) + b'malformed'):
            with self.subTest(output=output), patch.object(mac, 'system_command', return_value=result(output)):
                self.assertFalse(mac.owns_sockets(pid, port))

    def test_connected_socket_requires_an_accepted_peer_on_the_managed_pid(self):
        pid, port = 18, 32100
        listen, peer = '127.0.0.1:32100', '127.0.0.1:32100->127.0.0.1:33333'
        client = '127.0.0.1:33333->127.0.0.1:32100'
        connected = connection()
        with patch.object(mac, 'system_command', return_value=result(sockets(pid, listen, peer) + sockets(1, client))):
            self.assertTrue(mac.owns_sockets(pid, port, connected))
        for output in (sockets(pid, listen), sockets(pid, listen, peer.replace('33333', '33334')),
                       sockets(pid, listen) + sockets(pid + 1, peer),
                       sockets(pid, listen, peer) + sockets(pid + 1, peer)):
            with self.subTest(output=output), patch.object(mac, 'system_command', return_value=result(output)):
                self.assertFalse(mac.owns_sockets(pid, port, connected))


class MacManagerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.manager = mac.MacLocalInference(Path(temporary.name) / 'managed', Mock(), Mock(return_value=False))
        self.manager._prepare_directories()
        self.release = {'id': 'a' * 24, 'profile_id': 'b' * 24, 'name': 'Qwen Metal', 'recipe_id': RECIPE_ID,
                        'model': 'qwen36', 'gpu_id': mac.DEVICE_ID, 'port': 32100, 'url': 'http://127.0.0.1:32100',
                        'executable': 'runtime/llama-server'}
        self.folder = self.manager._folder(self.release)
        self.folder.mkdir(mode=0o700)
        self.executable = self.manager._executable(self.release)
        self.executable.parent.mkdir(mode=0o700)
        self.executable.write_bytes(b'runtime')
        self.key = 'f' * 64
        write_private(self.folder / 'api-key', self.key + '\n')
        self.plist = self.folder / 'launch.plist'
        self.target = self.manager._target(self.release)

    def launchctl_print(self, *, path=None, program=None, pid=30):
        details = [
            f'{self.target} = {{', f'\tpath = {path or self.plist}', f'\tprogram = {program or mac.ENV}',
            f'\tpid = {pid}' if pid else '\tstate = not running', '\tenvironment = {',
            '\t\tLLAMA_API_KEY => accidental-inherited-secret', '\t}', '}',
        ]
        return result(('\n'.join(details) + '\n').encode())

    def test_inventory_and_selection_use_physical_unified_memory_and_opaque_candidate_ids(self):
        cached = {'id': 'a7c13e', 'path': '/owned/cache/model.gguf'}
        scan = {'gpus': [DEVICE], 'reason': '', 'candidates': [cached]}
        roots = ['/owned/cache']
        with patch.object(mac.model_inventory, 'inventory', return_value=scan) as inventory, patch.object(mac, 'check_pressure'):
            self.assertEqual(self.manager._choose(RECIPE, '', cached['id'], roots), (mac.DEVICE_ID, cached))
            inventory.assert_called_once_with(roots=roots, platform='macos')
            with self.assertRaisesRegex(mac.InferenceError, 'Apple Metal device'):
                self.manager._choose(RECIPE, 'GPU-123', cached['id'], roots)
            with self.assertRaisesRegex(mac.InferenceError, 'cached model changed'):
                self.manager._choose(RECIPE, mac.DEVICE_ID, cached['path'], roots)
            inventory.return_value = dict(scan, gpus=[dict(DEVICE, total_mib=16383)])
            with self.assertRaisesRegex(mac.InferenceError, '16 GiB of unified memory'):
                self.manager._choose(RECIPE, '', '', roots)

    def test_saved_macos_state_requires_its_device_id(self):
        self.manager._record(self.release)
        self.assertTrue(self.manager._valid_state(self.manager.state))
        self.manager._record(dict(self.release, gpu_id='GPU-123'))
        self.assertFalse(self.manager._valid_state(self.manager.state))

    def test_launch_creates_a_private_user_job_with_keyfile_and_no_cuda_or_secret(self):
        inherited = {'LLAMA_API_KEY': 'extra-untrusted-key', 'LLAMA_ARG_HOST': '0.0.0.0'}
        with patch.dict(os.environ, inherited), patch.object(self.manager, '_check_platform'), patch.object(
            mac.model_inventory, 'macos_hardware', return_value=([DEVICE], ''), create=True
        ), patch.object(self.manager, '_recipe', return_value=RECIPE), patch.object(
            self.manager, '_stop_process'
        ), patch.object(mac, 'check_pressure'), patch.object(self.manager, '_owned_pid', return_value=30), patch.object(
            mac, 'system_command', return_value=result()
        ) as command:
            self.manager._spawn(self.release)
        command.assert_called_once_with(mac.LAUNCHCTL, 'bootstrap', self.manager._domain, str(self.plist), timeout=15)
        job = plistlib.loads(self.plist.read_bytes())
        self.assertEqual(job['Program'], mac.ENV)
        args = job['ProgramArguments']
        self.assertEqual(args[:2], [mac.ENV, '-i'])
        binary = args.index(str(self.executable))
        self.assertEqual(args[binary + 1:binary + 5], ['--host', '127.0.0.1', '--port', '32100'])
        self.assertIn('--api-key-file', args)
        self.assertNotIn(self.key, repr(job))
        self.assertNotIn('CUDA_VISIBLE_DEVICES', repr(args))
        for key, value in inherited.items():
            self.assertNotIn(key, repr(job))
            self.assertNotIn(value, repr(job))
        self.assertIn(f'DYLD_LIBRARY_PATH={self.executable.parent}', args[:binary])
        self.assertEqual(self.plist.stat().st_mode & 0o777, 0o600)
        self.assertEqual(job['StandardOutPath'], os.devnull)
        self.assertEqual(job['StandardErrorPath'], os.devnull)

    def test_refuses_to_bootout_foreign_job_or_a_changed_kernel_process(self):
        write_private(self.plist, '<plist/>')
        for output in (self.launchctl_print(path='/tmp/foreign/launch.plist'),
                       self.launchctl_print(program='/tmp/foreign/llama-server')):
            with self.subTest(output=output), patch.object(mac, 'system_command', return_value=output) as command:
                with self.assertRaisesRegex(mac.InferenceError, 'does not own its launchd job'):
                    self.manager._stop_process(self.release)
                command.assert_called_once_with(mac.LAUNCHCTL, 'print', self.target)
        with patch.object(mac, 'system_command', return_value=self.launchctl_print()) as command, patch.object(
            mac, 'process_identity', side_effect=[(20, 1), (20, 2)]
        ):
            with self.assertRaisesRegex(mac.InferenceError, 'does not own its launchd job'):
                self.manager._stop_process(self.release)
            self.assertTrue(all(item.args[1] == 'print' for item in command.call_args_list))

    def test_stops_by_exact_launchd_job_and_allows_secure_removal_once_unloaded(self):
        write_private(self.plist, '<plist/>')
        running = self.launchctl_print()
        absent = result(returncode=113, stderr=b'Bad request.\nCould not find service "test" in domain for user gui: 501')
        with patch.object(mac, 'system_command', return_value=self.launchctl_print(pid=0)) as command:
            with self.assertRaisesRegex(mac.InferenceError, 'must stop'):
                self.manager._remove_files(self.release, delete=True)
            self.assertTrue(self.folder.exists())
            command.assert_called_once_with(mac.LAUNCHCTL, 'print', self.target)
        with patch.object(mac, 'system_command', side_effect=[running, running, result(), absent, absent]) as command, patch.object(
            mac, 'process_identity', side_effect=[(20, 1), (20, 1), None]
        ):
            self.manager._stop_process(self.release)
            command.assert_any_call(mac.LAUNCHCTL, 'bootout', self.target, timeout=15)
            self.manager._remove_files(self.release, delete=True)
        self.assertFalse(self.folder.exists())

    def test_ownership_recheck_rejects_pid_reuse_after_the_socket_has_been_checked(self):
        with patch.object(mac, 'process_identity', side_effect=[(10, 1), (10, 2)]), patch.object(
            self.manager, '_job_pid', return_value=18
        ), patch.object(mac, 'owns_sockets', return_value=True):
            self.assertFalse(self.manager._owns_listener(self.release, 18, connection()))

    def test_corrupted_or_foreign_key_is_rejected_before_it_can_enter_a_request(self):
        path = self.folder / 'api-key'
        write_private(path, 'invalid-key')
        with self.assertRaisesRegex(mac.InferenceError, 'API key must be a private regular file'):
            self.manager._release_key(self.release, None)
        foreign = self.folder.parent / 'foreign-key'
        write_private(foreign, self.key + '\n')
        path.unlink()
        path.symlink_to(foreign)
        with self.assertRaisesRegex(mac.InferenceError, 'API key must be a private regular file'):
            self.manager._release_key(self.release, None)

    def test_probe_sends_no_credentials_to_an_unverified_connected_peer(self):
        sock = connection()
        with patch('integrations.local_inference.http.client.HTTPConnection') as http, patch.object(
            self.manager, '_owned_pid', return_value=18
        ), patch.object(self.manager, '_owns_listener', return_value=False) as owns:
            http.return_value.sock = sock
            with self.assertRaisesRegex(mac.InferenceError, 'does not own its loopback endpoint'):
                self.manager._request(self.release, '/v1/messages', body={'prompt': 'private'})
        owns.assert_called_once_with(self.release, 18, sock)
        http.return_value.connect.assert_called_once_with()
        http.return_value.request.assert_not_called()
        http.return_value.close.assert_called_once_with()

    def test_pressure_does_not_stop_the_current_release_when_switch_is_rejected(self):
        self.manager._record(self.release)
        self.manager._save(active=self.release['id'], wanted=True)
        with patch.object(mac, 'check_pressure', side_effect=mac.InferenceError(mac.PRESSURE_ERROR)), patch.object(
            self.manager, '_stop_process'
        ) as stop:
            with self.assertRaisesRegex(mac.InferenceError, 'high memory pressure'):
                self.manager._switch(dict(self.release, id='a1' * 12))
        stop.assert_not_called()
        self.assertEqual(self.manager.state['active'], self.release['id'])
        self.assertTrue(self.manager.state['wanted'])

    def test_pressure_during_candidate_warmup_rolls_back_before_registration(self):
        self.manager._record(self.release)
        self.manager._save(active=self.release['id'], wanted=True)
        candidate = dict(self.release, id='c' * 24, profile_id='', port=32101, url='http://127.0.0.1:32101')
        for phase in ('load', 'text probe', 'tool probe', 'registration'):
            with self.subTest(phase=phase):
                self.manager.job = {}
                checked = set()
                tripped = False

                def owns_listener(release, _pid):
                    if release != candidate:
                        return True
                    checked.add('load')
                    return phase != 'load'

                def request(release, path, body=None, _timeout=4):
                    if path == '/v1/models':
                        if release == self.release:
                            checked.add('previous restored')
                        return {'data': [{'id': release['model']}]}
                    answer = {'type': 'message', 'model': release['model'], 'role': 'assistant'}
                    if 'tools' not in body:
                        checked.add('text probe')
                        return dict(answer, content=[{'type': 'text', 'text': 'ready'}])
                    checked.add('tool probe')
                    return dict(answer, stop_reason='tool_use', content=[
                        {'type': 'tool_use', 'id': 'tool1', 'name': 'deck_healthcheck', 'input': {'ok': True}},
                    ])

                def pressure():
                    nonlocal tripped
                    if self.manager.job.get('phase') == 'register':
                        checked.add('registration')
                    if phase in checked and not tripped:
                        tripped = True
                        raise mac.InferenceError(mac.PRESSURE_ERROR)

                with patch.object(mac, 'check_pressure', side_effect=pressure), patch.object(
                    self.manager, '_owned_pid', return_value=30
                ), patch.object(self.manager, '_owns_listener', side_effect=owns_listener), patch.object(
                    self.manager, '_request', side_effect=request
                ), patch.object(self.manager, '_stop_process') as stop, patch.object(mac.time, 'sleep'):
                    with self.assertRaisesRegex(mac.InferenceError, 'high memory pressure'):
                        self.manager._switch(candidate)
                self.assertTrue(tripped)
                self.assertIn('previous restored', checked)
                self.assertEqual(stop.call_args_list, [call(self.release), call(candidate)])
                self.assertEqual(self.manager.state['active'], self.release['id'])
                self.assertFalse(self.manager.transition)
                self.manager.register.assert_not_called()

    def test_running_status_does_not_stop_an_active_release_for_memory_pressure(self):
        self.manager._record(self.release)
        self.manager._save(active=self.release['id'], wanted=True)
        with patch.object(mac, 'check_pressure', side_effect=mac.InferenceError(mac.PRESSURE_ERROR)) as pressure, patch.object(
            self.manager, '_owned_pid', return_value=30
        ), patch.object(self.manager, '_owns_listener', return_value=True):
            self.assertTrue(self.manager.status()['running'])
            self.assertTrue(self.manager.available(self.release['profile_id'], managed=True))
        pressure.assert_not_called()

    def test_runtime_must_list_a_metal_device_and_uses_only_native_libraries(self):
        output = b'Available devices:\n  MTL0: Apple M5 Pro (18186 MiB, 18185 MiB free)\n'
        with patch.object(mac.subprocess, 'run', return_value=result(output)) as native:
            self.manager._preflight(self.executable, self.folder, mac.DEVICE_ID)
        self.assertEqual(native.call_args.args[0], [str(self.executable), '--list-devices'])
        self.assertEqual(native.call_args.kwargs['env']['DYLD_LIBRARY_PATH'], str(self.executable.parent))
        self.assertNotIn('LD_LIBRARY_PATH', native.call_args.kwargs['env'])
        with patch.object(mac.subprocess, 'run', return_value=result(b'CPU only')) as run:
            with self.assertRaisesRegex(mac.InferenceError, 'Metal compatibility'):
                self.manager._preflight(self.executable, self.folder, mac.DEVICE_ID)
        self.assertEqual(run.call_count, 1)

    def test_metal_preflight_retries_only_a_timeout_with_a_bounded_second_attempt(self):
        timeout = subprocess.TimeoutExpired(['llama-server', '--list-devices'], 20)
        metal = result(b'Available devices:\n  MTL0: Apple M1\n')
        with patch.object(mac.subprocess, 'run', side_effect=[timeout, metal]) as run:
            self.manager._preflight(self.executable, self.folder, mac.DEVICE_ID)
        self.assertEqual([invocation.kwargs['timeout'] for invocation in run.call_args_list], [20, 40])
        with patch.object(mac.subprocess, 'run', side_effect=timeout) as run:
            with self.assertRaisesRegex(mac.InferenceError, 'Metal compatibility'):
                self.manager._preflight(self.executable, self.folder, mac.DEVICE_ID)
        self.assertEqual([invocation.kwargs['timeout'] for invocation in run.call_args_list], [20, 40])

    def test_mac_cache_clone_verifies_a_distinct_owner_private_snapshot(self):
        source = self.folder / 'source.gguf'
        destination = self.folder / 'model.gguf'
        contents = b'GGUF original'
        source.write_bytes(contents)
        source.chmod(0o644)
        artifact = {'size': len(contents), 'sha256': hashlib.sha256(contents).hexdigest()}

        def copy_on_write(source_fd, directory, name, flags):
            self.assertEqual(flags, 0x0003)
            self.assertEqual(os.fstat(source_fd).st_ino, source.stat().st_ino)
            fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644, dir_fd=directory)
            with os.fdopen(fd, 'wb') as copy:
                copy.write(os.read(source_fd, len(contents)))
            return 0

        with patch.object(mac, 'fclonefileat', return_value=copy_on_write):
            self.assertTrue(mac.clone_cached_model(source, destination, artifact, Mock()))
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
            self.assertNotEqual(destination.stat().st_ino, source.stat().st_ino)
            destination.write_bytes(b'independent')
            self.assertEqual(source.read_bytes(), contents)
            self.assertEqual(source.stat().st_mode & 0o777, 0o644)
            with self.assertRaisesRegex(mac.InferenceError, 'pinned size and SHA-256'):
                mac.clone_cached_model(source, destination.with_suffix('.bad'),
                                       dict(artifact, sha256='0' * 64), Mock())

    def test_mac_cache_clone_rejects_a_hardlink_before_changing_source_permissions(self):
        source = self.folder / 'source.gguf'
        destination = self.folder / 'model.gguf'
        source.write_bytes(b'GGUF')
        source.chmod(0o644)

        def hardlink(_, directory, name, flags):
            os.link(source, name, dst_dir_fd=directory)
            return 0

        with patch.object(mac, 'fclonefileat', return_value=hardlink):
            with self.assertRaisesRegex(mac.InferenceError, 'independent owner-private file'):
                mac.clone_cached_model(source, destination, {'size': 4}, Mock())
        self.assertEqual(source.stat().st_mode & 0o777, 0o644)
        self.assertEqual(source.read_bytes(), b'GGUF')

    def test_unsupported_mac_clone_falls_back_only_with_enough_space_and_still_verifies(self):
        source = self.folder / 'source.gguf'
        destination = self.folder / 'model.gguf'
        source.write_bytes(b'GGUF')
        artifact = {'size': 4, 'sha256': hashlib.sha256(b'GGUF').hexdigest()}

        def unsupported(*_):
            ctypes.set_errno(errno.EXDEV)
            return -1

        with patch.object(mac, 'fclonefileat', return_value=unsupported), patch.object(mac.shutil, 'disk_usage') as disk:
            disk.return_value.free = 3
            with self.assertRaisesRegex(mac.InferenceError, 'enough free disk space'):
                self.manager._copy_model(source, destination, artifact, Mock())
            self.assertFalse(destination.exists())
            disk.return_value.free = 4
            self.manager._copy_model(source, destination, artifact, Mock())
            self.assertEqual(destination.read_bytes(), source.read_bytes())
            self.assertNotEqual(destination.stat().st_ino, source.stat().st_ino)
            with self.assertRaisesRegex(mac.InferenceError, 'pinned size and SHA-256'):
                self.manager._copy_model(source, destination.with_suffix('.bad'), dict(artifact, sha256='0' * 64), Mock())

    def test_curl_download_retries_partial_transfers_and_keeps_the_shared_integrity_gate(self):
        contents = b'verified data'
        artifact = {'size': len(contents), 'sha256': hashlib.sha256(contents).hexdigest(),
                    'url': 'https://example.test/runtime'}
        destination = self.folder / 'artifact'

        def child(data, exit_code):
            process = MagicMock()
            process.__enter__.return_value = process
            process.stdout = io.BytesIO(data)
            process.wait.return_value = exit_code
            process.poll.return_value = exit_code
            return process

        interrupted, complete = child(b'ver', 56), child(contents, 0)
        with patch.object(mac.subprocess, 'Popen', side_effect=[interrupted, complete]) as curl, patch.object(mac.time, 'sleep'):
            self.manager._download(destination, artifact, Mock())
        self.assertEqual(destination.read_bytes(), contents)
        self.assertEqual(curl.call_count, 2)
        command = curl.call_args.args[0]
        self.assertEqual(command[:2], ['/usr/bin/curl', '-q'])
        self.assertEqual(command[command.index('--proto') + 1], '=https')
        self.assertEqual(command[command.index('--proto-redir') + 1], '=https')
        self.assertEqual(curl.call_args.kwargs['stderr'], subprocess.DEVNULL)

        oversized = child(contents + b'overflow', 0)
        oversized.poll.return_value = None
        with patch.object(mac.subprocess, 'Popen', return_value=oversized):
            with self.assertRaisesRegex(mac.InferenceError, 'size or time limit'):
                self.manager._download(self.folder / 'too-large', artifact, Mock())
        oversized.kill.assert_called_once_with()
