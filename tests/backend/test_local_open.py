from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from integrations import local_open
from support import PanelCase


class LocalOpenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / 'dev/app'
        self.project.mkdir(parents=True)
        self.note = self.project / 'README.md'
        self.note.write_text('# hi\n')
        (self.home / '.config/cc-panel').mkdir(parents=True)
        (self.home / '.config/cc-panel/env').write_text('PANEL_PASSWORD=secret\n')

    def test_supported_detects_macos_wsl_and_linux_desktop_only(self):
        self.assertTrue(local_open.supported(platform='darwin', wsl=False, which=lambda n: '/usr/bin/open' if n == 'open' else None))
        self.assertTrue(local_open.supported(platform='linux', wsl=True, which=lambda n: '/mnt/c/Windows/explorer.exe' if n == 'explorer.exe' else None))
        self.assertTrue(local_open.supported(platform='linux', wsl=False, which=lambda n: '/usr/bin/xdg-open' if n == 'xdg-open' else None, environ={'DISPLAY': ':0'}))
        self.assertTrue(local_open.supported(platform='linux', wsl=False, which=lambda n: '/usr/bin/xdg-open' if n == 'xdg-open' else None, environ={'WAYLAND_DISPLAY': 'wayland-0'}))
        self.assertFalse(local_open.supported(platform='linux', wsl=False, which=lambda n: '/usr/bin/xdg-open' if n == 'xdg-open' else None, environ={}))

    def test_macos_opens_folders_and_reveals_files_without_executing(self):
        popen = Mock()
        local_open.open_path(self.home, str(self.project), platform='darwin', wsl=False,
                             which=lambda n: '/usr/bin/open', popen=popen)
        self.assertEqual(popen.call_args.args[0], ['/usr/bin/open', str(self.project)])
        local_open.open_path(self.home, str(self.note), platform='darwin', wsl=False,
                             which=lambda n: '/usr/bin/open', popen=popen)
        self.assertEqual(popen.call_args.args[0], ['/usr/bin/open', '-R', str(self.note)])

    def test_wsl_opens_explorer_with_windows_path_and_select_for_files(self):
        popen = Mock()
        run = Mock(return_value=SimpleNamespace(returncode=0, stdout='\\\\wsl.localhost\\Ubuntu\\tmp\\app\n'))
        with patch.object(local_open.windows, 'interop', return_value={'WSL_INTEROP': '/run/WSL/7_interop'}):
            local_open.open_path(self.home, str(self.project), platform='linux', wsl=True,
                                 which=lambda n: '/mnt/c/Windows/explorer.exe', environ={}, popen=popen, run=run)
            self.assertEqual(popen.call_args.args[0], ['/mnt/c/Windows/explorer.exe', '\\\\wsl.localhost\\Ubuntu\\tmp\\app'])
            self.assertEqual(popen.call_args.kwargs['env']['WSL_INTEROP'], '/run/WSL/7_interop')
            local_open.open_path(self.home, str(self.note), platform='linux', wsl=True,
                                 which=lambda n: '/mnt/c/Windows/explorer.exe', environ={}, popen=popen, run=run)
            self.assertEqual(popen.call_args.args[0], ['/mnt/c/Windows/explorer.exe', '/select,\\\\wsl.localhost\\Ubuntu\\tmp\\app'])

    def test_linux_desktop_opens_parent_folder_for_files_never_executes(self):
        popen = Mock()
        local_open.open_path(self.home, str(self.note), platform='linux', wsl=False,
                             which=lambda n: '/usr/bin/xdg-open', environ={'DISPLAY': ':0'}, popen=popen)
        self.assertEqual(popen.call_args.args[0], ['/usr/bin/xdg-open', str(self.project)])

    def test_panel_secrets_and_missing_paths_are_rejected(self):
        popen = Mock()
        with self.assertRaisesRegex(ValueError, 'ключи панели'):
            local_open.open_path(self.home, str(self.home / '.config/cc-panel'), platform='darwin', wsl=False,
                                 which=lambda n: '/usr/bin/open', popen=popen)
        with self.assertRaises(FileNotFoundError):
            local_open.open_path(self.home, str(self.home / 'missing-folder'), platform='darwin', wsl=False,
                                 which=lambda n: '/usr/bin/open', popen=popen)
        popen.assert_not_called()


class PanelLocalOpenTests(PanelCase):
    def test_open_folder_and_file_mkdir_actions_are_wired(self):
        target = self.home / 'work'
        target.mkdir()
        with patch('integrations.local_open.open_path', return_value={'path': str(target)}) as opened:
            self.assertEqual(self.panel.ACTIONS['open_folder']({'path': str(target)}), {'path': str(target)})
            opened.assert_called_once()
        made = self.panel.ACTIONS['file_mkdir']({'path': str(target / 'sub')})
        self.assertEqual(made, {'path': str((target / 'sub').resolve())})
        self.assertTrue((target / 'sub').is_dir())
        caps = self.panel.host_capabilities()
        self.assertIn('platform', caps)
        self.assertIn('wsl', caps)
        self.assertIn('can_open_folder', caps)


if __name__ == '__main__':
    unittest.main()
