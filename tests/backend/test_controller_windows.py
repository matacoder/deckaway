"""Windows decisions without changing os.name (which would break pathlib on Linux)."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from integrations import controller_agents as agents, controller_windows as windows
from integrations.controller_runs import Runs, git


class NativeControllerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.native = patch.object(windows, 'native', return_value=True)
        self.native.start()
        self.addCleanup(self.native.stop)

    def app(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return str(path)

    def test_programs_find_native_installs_without_scripts_or_checkout_search(self):
        paths = {'claude': '.local/bin/claude.exe', 'codex': 'local/Programs/OpenAI/Codex/bin/codex.exe',
                 'antigravity': 'local/agy/bin/agy.exe'}
        with patch.dict(windows.os.environ, {'USERPROFILE': str(self.root), 'LOCALAPPDATA': str(self.root / 'local'), 'PATH': '.;;relative'}):
            for agent, relative in paths.items():
                path = Path(self.app(relative))
                self.assertEqual(agents.program(agent), str(path))
                path.unlink()
                path.with_suffix('.ps1').touch()
                path.with_suffix('.cmd').touch()
                self.assertIsNone(agents.program(agent))
            found = self.app('tools/codex.exe')
            with patch.dict(windows.os.environ, {'PATH': str(self.root / 'tools')}):
                self.assertEqual(agents.program('codex'), found)

    def test_sh_is_found_only_beside_the_real_git_application(self):
        git_path = self.app('Program Files/Git/cmd/git.exe')
        correct = self.app('Program Files/Git/bin/sh.exe')
        self.app('checkout/sh.exe')
        with patch.object(windows, 'git_program', return_value=git_path), patch.dict(windows.os.environ, {'PATH': str(self.root / 'checkout')}):
            self.assertEqual(windows.shell(), correct)
            Path(correct).unlink()
            fallback = self.app('Program Files/Git/usr/bin/sh.exe')
            self.assertEqual(windows.shell(), fallback)
            Path(fallback).unlink()
            with self.assertRaisesRegex(ValueError, 'Git for Windows'):
                windows.shell()

    def test_git_is_an_application_and_longpaths_does_not_change_config(self):
        path = self.app('Program Files/Git/cmd/git.exe')
        with patch.dict(windows.os.environ, {'ProgramFiles': str(self.root / 'Program Files')}):
            self.assertEqual(windows.git_program(), path)
            with patch.object(windows.subprocess, 'run', return_value=Mock(returncode=0, stdout='ok')) as run:
                self.assertEqual(git(self.root, 'status'), 'ok')
                self.assertEqual(run.call_args.args[0], [path, '-c', 'core.longpaths=true', '-C', str(self.root), 'status'])
                self.assertEqual(run.call_args.kwargs['encoding'], 'utf-8')
                self.assertEqual(run.call_args.kwargs['creationflags'], 0x08000000)

    def test_command_lines_and_permissions_have_no_brief_or_native_claude_sandbox(self):
        with patch.object(agents, 'program', return_value='C:/Apps/agent.exe'):
            argv = agents.command('claude', 'build', 'haiku', 'C:/Рабочая папка', checks='python check.py')
            settings = json.loads(argv[argv.index('--settings') + 1])
            self.assertNotIn('sandbox', settings)
            self.assertTrue(settings['disableAllHooks'])
            self.assertEqual(settings['permissions']['allow'], ['Bash(python check.py)'])
            self.assertIn('--setting-sources=', argv)
            self.assertNotIn('--dangerously-skip-permissions', argv)
            self.assertIn('Bash(git push:*)', argv[argv.index('--disallowedTools') + 1])
            argv = agents.command('codex', 'build', '', 'C:/Рабочая папка')
            self.assertEqual(argv[-3:], ['-C', 'C:/Рабочая папка', '-'])
            self.assertEqual(argv[argv.index('-s') + 1], 'workspace-write')
            self.assertIn('approval_policy="never"', argv)
            self.assertEqual(windows.probe('codex.exe')[-3:], ['/d', '/c', 'ver'])
            self.assertNotIn('true', windows.probe('codex.exe'))

    def test_sandboxed_runs_the_native_probe_without_a_model_request(self):
        with patch.dict(agents._sandbox, {}, clear=True), patch.object(agents, 'program', return_value='C:/Apps/codex.exe'), \
                patch.object(agents.subprocess, 'run', return_value=Mock(returncode=0)) as run:
            self.assertTrue(agents.sandboxed())
            self.assertEqual(run.call_args.args[0], windows.probe('C:/Apps/codex.exe'))
            self.assertEqual(run.call_args.kwargs['input'], '')
            self.assertEqual(run.call_args.kwargs['creationflags'], 0x08000000)

    def test_no_checks_means_no_claude_shell_and_posix_command_is_unchanged(self):
        mode = windows.claude_mode('', agents.REFUSED)
        self.assertIn('Bash', json.loads(mode[mode.index('--settings') + 1])['permissions']['deny'])
        with patch.object(windows, 'native', return_value=False), patch.object(agents, 'program', return_value='/bin/claude'):
            argv = agents.command('claude', 'build', 'haiku', '/tree')
            self.assertEqual(argv[argv.index('--settings') + 1], agents.SANDBOX)
            self.assertEqual(windows.shell_argv('-n'), ['sh', '-n'])
            self.assertEqual(windows.git_argv('status'), ['git', 'status'])
            self.assertEqual(windows.options(), {})

    def test_run_routes_lifecycle_without_using_tmux_or_pid_signals(self):
        tmux = Mock(side_effect=AssertionError('no terminal for headless Windows runs'))
        runs = Runs(self.root, tmux)
        brief = 'Задание ' * 20000
        with patch.object(windows, 'start') as start, patch.object(windows, 'alive', return_value=True), patch.object(windows, 'stop') as stop:
            runs.start(7, ['C:/Apps/agent.exe', '-'], self.root, brief, ('/bin',))
            self.assertEqual((runs.folder(7) / 'in').read_text(encoding='utf-8'), brief)
            start.assert_called_once_with(runs.folder(7), ['C:/Apps/agent.exe', '-'], self.root, None)
            self.assertTrue(runs.alive(7))
            runs.end(7, 3)
            stop.assert_called_with(runs.folder(7), 3)
            runs.stop(7)
            stop.assert_called_with(runs.folder(7))
            self.assertIsNone(runs.code(7))
            windows.atomic(runs.folder(7) / 'exit', '125')
            self.assertEqual(runs.code(7), 125)

    def test_restart_and_reused_pid_are_decided_by_creation_time_on_held_handle(self):
        folder = self.root
        (folder / 'process.json').write_text(json.dumps({'pid': 19, 'created': 111, 'job': 'fixture'}))
        dll = Mock()
        dll.OpenProcess.return_value = 41
        dll.WaitForSingleObject.return_value = 258
        with patch.object(windows, 'kernel', return_value=dll), patch.object(windows, 'stamp', return_value=111):
            self.assertTrue(windows.alive(folder))
        dll.CloseHandle.assert_called_with(41)
        with patch.object(windows, 'kernel', return_value=dll), patch.object(windows, 'stamp', return_value=222):
            windows.stop(folder)
            self.assertFalse(windows.alive(folder))
        dll.OpenJobObjectW.assert_not_called()
        dll.TerminateJobObject.assert_not_called()

    def test_stop_drains_the_job_and_waits_for_the_original_supervisor(self):
        dll = Mock()
        dll.OpenJobObjectW.return_value = 71
        dll.WaitForSingleObject.return_value = 0

        @contextmanager
        def identity(_):
            yield dll, 41, {'job': 'unique-job'}

        with patch.object(windows, 'identity', identity), patch.object(windows, 'drain') as drain:
            windows.stop(self.root)
            dll.TerminateJobObject.assert_called_once_with(71, 125)
            drain.assert_called_once_with(dll, 71, 5)
            dll.WaitForSingleObject.assert_called_once_with(41, 5000)

    def test_environment_preserves_push_block_and_adds_only_per_process_git_config(self):
        with patch.object(windows, 'shell', return_value='C:/Git/bin/sh.exe'), patch.object(windows, 'git_program', return_value='C:/Git/cmd/git.exe'), patch.object(windows, 'program', return_value=None):
            env = windows.environment(agents.NO_PUSH)
        self.assertEqual(env['GIT_CONFIG_COUNT'], '2')
        self.assertEqual(env['GIT_CONFIG_KEY_1'], 'core.longpaths')
        self.assertEqual(env['GIT_CONFIG_VALUE_1'], 'true')
        self.assertEqual(env['GIT_CONFIG_KEY_0'], agents.NO_PUSH['GIT_CONFIG_KEY_0'])
        self.assertNotIn('PANEL_PASSWORD', env)
        self.assertEqual(env['PYTHONIOENCODING'], 'utf-8')

    def test_supervisor_assigns_before_gate_and_drains_before_atomic_exit(self):
        events, dll, child = [], Mock(), Mock()
        child._handle = 51
        dll.AssignProcessToJobObject.side_effect = lambda *a: events.append('assign') or True
        child.stdin.write.side_effect = lambda *a: events.append('gate')
        child.wait.side_effect = lambda: events.append('wait') or 0
        child.poll.return_value = 0
        def publish(path, text):
            events.append(path.name)
        with patch.object(windows, 'kernel', return_value=dll), patch.object(windows, 'job_limits'), \
                patch.object(windows, 'stamp', return_value=123), patch.object(windows, 'atomic', publish), \
                patch.object(windows.subprocess, 'Popen', return_value=child), \
                patch.object(windows, 'drain', side_effect=lambda *a: events.append('drain')):
            windows.supervise(self.root)
        self.assertEqual(events, ['assign', 'process.json', 'gate', 'wait', 'drain', 'exit'])
        dll.TerminateJobObject.assert_called_once()
        child.stdin.close.assert_called_once()

    def test_pending_launch_survives_restart_and_cancel_prevents_agent_start(self):
        windows.atomic(self.root / 'command.json', '{}')
        with patch.object(windows, 'kernel', return_value=Mock()):
            self.assertTrue(windows.alive(self.root))
        windows.atomic(self.root / 'cancel', '1')
        with patch.object(windows, 'kernel', return_value=Mock()), patch.object(windows, 'job_limits'), \
                patch.object(windows, 'drain'), patch.object(windows.subprocess, 'Popen') as launch:
            windows.supervise(self.root)
        launch.assert_not_called()
        self.assertEqual((self.root / 'exit').read_text(), '125')
        self.assertFalse(windows.pending(self.root))
        windows.stop(self.root / 'missing')

    def test_junctions_are_refused_where_symbolic_links_are_refused(self):
        path = Mock()
        path.is_symlink.return_value = False
        path.lstat.return_value.st_file_attributes = 0x400
        self.assertTrue(windows.linked(path))
        path.lstat.return_value.st_file_attributes = 0
        self.assertFalse(windows.linked(path))
        path.lstat.side_effect = PermissionError()
        self.assertTrue(windows.linked(path))
        with patch.object(windows, 'native', return_value=False):
            self.assertFalse(windows.linked(path))

    def test_windows_path_keys_and_pythonw_launcher(self):
        self.assertEqual(windows.path_key(r'C:\Work Space\Пример'), windows.path_key('c:/work space/пример'))
        with patch.object(windows.sys, 'executable', str(self.root / 'pythonw.exe')):
            self.assertEqual(windows.python(), str(self.root / 'python.exe'))

    def test_removal_retries_open_files_and_does_not_hide_final_failure(self):
        with patch.object(windows.shutil, 'rmtree', side_effect=[PermissionError(), None]) as remove, patch.object(windows.time, 'sleep'):
            windows.remove(self.root)
            self.assertEqual(remove.call_count, 2)
        with patch.object(windows.shutil, 'rmtree', side_effect=PermissionError()), patch.object(windows.time, 'sleep'):
            with self.assertRaises(PermissionError):
                windows.remove(self.root)
        self.assertEqual(windows.folder_name('NUL'), 'project-NUL')
        self.assertEqual(windows.folder_name('notes: draft?'), 'notes  draft')

    def test_supervisor_arguments_stay_short_even_with_large_argv(self):
        brief_folder = self.root
        (brief_folder / 'exit').write_text('0')
        process = Mock()
        process.wait.return_value = 0
        with patch.object(windows.subprocess, 'Popen', return_value=process) as launch, patch.object(windows, 'environment', return_value={}):
            windows.start(brief_folder, ['agent.exe', 'x' * 40000], self.root, {})
        argv = launch.call_args.args[0]
        self.assertLess(len(subprocess.list2cmdline(argv)), 1000)
        self.assertNotIn('x' * 40000, argv)
        self.assertEqual(json.loads((brief_folder / 'command.json').read_text())['argv'][1], 'x' * 40000)

class DetachTest(unittest.TestCase):
    def test_a_job_that_forbids_leaving_it_keeps_the_run(self):
        started = object()
        with patch.object(windows.subprocess, 'Popen', side_effect=[PermissionError(), started]) as popen:
            self.assertIs(windows.detached(['x'], {}), started)
        flags = [call.kwargs['creationflags'] for call in popen.call_args_list]
        self.assertEqual([bool(flag & 0x01000000) for flag in flags], [True, False])
        with patch.object(windows.subprocess, 'Popen', side_effect=PermissionError()), self.assertRaises(PermissionError):
            windows.detached(['x'], {})

