from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from support import ROOT, PanelCase
sys.path.insert(0, str(ROOT))
from integrations import files as F


class FileBrowserTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / 'dev/api'
        self.project.mkdir(parents=True)
        (self.project / '.env').write_text('TOKEN=old\n')
        (self.project / 'src').mkdir()
        (self.home / '.config/cc-panel').mkdir(parents=True)
        (self.home / '.config/cc-panel/env').write_text('PANEL_PASSWORD=secret\n')

    def test_listing_shows_folders_first_and_hidden_files_but_never_the_panel_settings(self):
        data = F.listing(self.home, str(self.project))
        self.assertEqual([e['name'] for e in data['entries']], ['src', '.env'])
        self.assertEqual(data['parent'], str(self.home / 'dev'))
        config = F.listing(self.home, str(self.home / '.config'))
        self.assertEqual(config['entries'], [])
        for path in (str(self.home / '.config/cc-panel'), str(self.home / '.config/cc-panel/env')):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'ключи панели'):
                F.listing(self.home, path) if path.endswith('panel') else F.read_text(self.home, path)

    def test_paths_outside_home_and_symlinks_are_reachable_except_panel_secrets(self):
        outside = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(outside.cleanup)
        outside_dir = Path(outside.name).resolve()
        (outside_dir / 'notes.txt').write_text('outside ok\n')
        (self.project / 'linked').symlink_to(outside_dir)
        (self.project / 'secret-link').symlink_to(self.home / '.config/cc-panel')
        names = [e['name'] for e in F.listing(self.home, str(self.project))['entries']]
        self.assertIn('linked', names)
        self.assertNotIn('secret-link', names)
        self.assertEqual(F.read_text(self.home, str(outside_dir / 'notes.txt'))['content'], 'outside ok\n')
        self.assertEqual(F.read_text(self.home, str(self.project / 'linked/notes.txt'))['content'], 'outside ok\n')
        # Parent navigation reaches all the way up to filesystem root.
        at_home = F.listing(self.home, str(self.home))
        self.assertEqual(at_home['parent'], str(self.home.parent))
        at_root = F.listing(self.home, '/')
        self.assertIsNone(at_root['parent'])
        # Creating a folder works anywhere outside ~/.config/cc-panel.
        made = F.make_dir(self.home, str(outside_dir / 'sub'))
        self.assertTrue(Path(made['path']).is_dir())
        with self.assertRaises(FileExistsError):
            F.make_dir(self.home, str(outside_dir / 'sub'))
        for bad in (str(self.project / 'secret-link/env'), str(self.home / '.config/cc-panel/sub'), 'relative/path', ''):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                F.make_dir(self.home, bad) if bad.endswith('/sub') else F.read_text(self.home, bad)

    def test_text_is_read_and_binary_or_large_files_are_refused(self):
        data = F.read_text(self.home, str(self.project / '.env'))
        self.assertEqual(data['content'], 'TOKEN=old\n')
        (self.project / 'blob.bin').write_bytes(b'\x00\x01')
        (self.project / 'big.txt').write_bytes(b'x' * (F.MAX_TEXT + 1))
        for name in ('blob.bin', 'big.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                F.read_text(self.home, str(self.project / name))

    def test_images_and_pdf_are_previewed_by_content_never_html_or_svg(self):
        import base64
        (self.project / 'shot.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * 20)
        (self.project / 'doc.pdf').write_bytes(b'%PDF-1.7\n...')
        (self.project / 'fake.png').write_text('<svg onload=alert(1)></svg>')
        png = F.read_preview(self.home, str(self.project / 'shot.png'))
        self.assertEqual((png['type'], base64.b64decode(png['data'])[:4]), ('image/png', b'\x89PNG'))
        self.assertEqual(F.read_preview(self.home, str(self.project / 'doc.pdf'))['type'], 'application/pdf')
        with self.assertRaisesRegex(ValueError, 'PNG, JPEG'):
            F.read_preview(self.home, str(self.project / 'fake.png'))
        with self.assertRaises(ValueError):
            F.read_preview(self.home, str(self.home / '.config/cc-panel/env'))
        (self.project / 'huge.pdf').write_bytes(b'%PDF-' + b'0' * F.MAX_PREVIEW)
        with self.assertRaisesRegex(ValueError, '10 МБ'):
            F.read_preview(self.home, str(self.project / 'huge.pdf'))

    def test_any_file_downloads_except_the_panel_settings_and_huge_ones(self):
        (self.project / 'plan.zip').write_bytes(b'PK\x03\x04\x00')
        self.assertEqual(F.read_download(self.home, str(self.project / 'plan.zip')), ('plan.zip', b'PK\x03\x04\x00'))
        outside = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(outside.cleanup)
        ext = Path(outside.name).resolve() / 'ext.bin'
        ext.write_bytes(b'EXT')
        self.assertEqual(F.read_download(self.home, str(ext)), ('ext.bin', b'EXT'))
        (self.project / 'secret-link').symlink_to(self.home / '.config/cc-panel')
        for path in (str(self.home / '.config/cc-panel/env'), str(self.project / 'secret-link/env'), str(self.project)):
            with self.subTest(path=path), self.assertRaises((ValueError, FileNotFoundError)):
                F.read_download(self.home, path)
        with patch.object(F, 'MAX_DOWNLOAD', 4), self.assertRaisesRegex(ValueError, '40 МБ'):
            F.read_download(self.home, str(self.project / 'plan.zip'))

    def test_save_keeps_mode_and_refuses_to_overwrite_a_file_that_changed(self):
        env = self.project / '.env'
        env.chmod(0o640)
        opened = F.read_text(self.home, str(env))
        saved = F.save_text(self.home, str(env), 'TOKEN=new\n', opened['hash'])
        self.assertEqual(env.read_text(), 'TOKEN=new\n')
        self.assertEqual(env.stat().st_mode & 0o777, 0o640)
        with self.assertRaisesRegex(FileExistsError, 'изменился'):
            F.save_text(self.home, str(env), 'TOKEN=stale\n', opened['hash'])
        self.assertEqual(saved['hash'], F.digest(b'TOKEN=new\n'))
        self.assertEqual(sorted(p.name for p in self.project.iterdir()), ['.env', 'src'])  # No temp files left.

    def test_parallel_saves_allow_only_one_writer_for_the_same_original_content(self):
        import threading
        for create in (False, True):
            with self.subTest(create=create):
                target = self.project / ('new.txt' if create else '.env')
                alias = self.project / ('new-alias' if create else 'env-alias')
                alias.symlink_to(target)
                expected = None if create else F.read_text(self.home, str(target))['hash']
                replacing, release, started, finished = (threading.Event() for _ in range(4))
                original, results = F.os.replace, []
                def replace(source, destination):
                    if threading.current_thread().name == 'first-save':
                        replacing.set()
                        if not release.wait(2):
                            raise TimeoutError('Test did not release first save')
                    original(source, destination)
                def save(path, content):
                    started.set()
                    try:
                        F.save_text(self.home, str(path), content, expected)
                        results.append('saved')
                    except FileExistsError:
                        results.append('conflict')
                    finally:
                        finished.set()
                first = threading.Thread(target=save, args=(target, 'first'), name='first-save')
                second = threading.Thread(target=save, args=(alias, 'second'))
                with patch.object(F.os, 'replace', side_effect=replace):
                    first.start()
                    try:
                        self.assertTrue(replacing.wait(1))
                        started.clear()
                        second.start()
                        self.assertTrue(started.wait(1))
                        self.assertFalse(finished.wait(0.1), 'Second writer bypassed the pending save')
                    finally:
                        release.set()
                        first.join(2)
                        if second.ident:
                            second.join(2)
                self.assertFalse(first.is_alive() or second.is_alive())
                self.assertEqual(results, ['saved', 'conflict'])
                self.assertEqual(target.read_text(), 'first')

    def test_new_files_are_private_and_never_replace_an_existing_one(self):
        secret = self.project / 'src/.env.local'
        F.save_text(self.home, str(secret), 'KEY=pasted\n', None)
        self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(FileExistsError, 'уже есть'):
            F.save_text(self.home, str(secret), 'KEY=other\n', None)
        with self.assertRaises(ValueError):
            F.save_text(self.home, str(self.home / '.config/cc-panel/env'), 'PANEL_PASSWORD=x\n', None)


    def test_windows_app_private_roots_are_hidden_without_hiding_other_files(self):
        appdata = self.home / 'redirected-appdata'
        deck = appdata / 'DeckAway'
        private = F.windows_private_roots(appdata)
        for folder in private:
            folder.mkdir(parents=True)
            (folder / 'key').write_text('private')
        (deck / 'uploads').mkdir()
        (deck / 'uploads/id.txt').write_text('ordinary')
        alias = self.project / 'private-alias'
        alias.symlink_to(deck / 'inference')
        worker_alias = self.project / 'worker-alias'
        worker_alias.symlink_to(deck / 'worker')
        (deck / 'agent-config/public-alias').symlink_to(deck / 'uploads')
        self.assertEqual([item['name'] for item in F.listing(self.home, str(deck), private_roots=private)['entries']],
                         ['uploads'])
        self.assertNotIn('private-alias', [item['name'] for item in
                                         F.listing(self.home, str(self.project), private_roots=private)['entries']])
        for path in (deck / 'agent-config/key', deck / 'inference/key', deck / 'versions/key', alias / 'key',
                     deck / 'worker/key', worker_alias / 'key', deck / 'agent-config/public-alias/id.txt'):
            for operation in (F.read_text, F.read_preview, F.read_download, F.make_dir):
                with self.subTest(path=path, operation=operation), self.assertRaisesRegex(ValueError, 'ключи панели'):
                    operation(self.home, str(path), private_roots=private)
            with self.assertRaisesRegex(ValueError, 'ключи панели'):
                F.save_text(self.home, str(path), 'replacement', None, private_roots=private)
        self.assertEqual(F.read_text(self.home, str(deck / 'uploads/id.txt'), private_roots=private)['content'],
                         'ordinary')

    def test_wsl_can_identify_standard_windows_private_roots_without_a_probe(self):
        standard = Path('/mnt/d/Users/Default/AppData/Local/DECKAWAY/Inference/releases/key')
        worker = Path('/mnt/d/Users/Default/AppData/Local/DECKAWAY/Worker/model-relay.json')
        redirect = Path('/mnt/d/AppData-redirected/DeckAway/agent-config')
        self.assertTrue(F._blocked(standard, self.home))
        self.assertTrue(F._blocked(worker, self.home))
        self.assertTrue(F._blocked(Path(str(redirect).upper().replace('/MNT/', '/mnt/') + '/launch.json'),
                                   self.home, {redirect}))
        self.assertFalse(F._blocked(Path('/mnt/d/dev/DeckAway/inference/notes.md'), self.home))

    def test_windows_mode_uses_windows_home_and_drives_without_showing_linux_root(self):
        mnt = self.home / 'fake-mnt'
        (mnt / 'c/Users/dmata/pc').mkdir(parents=True)
        (mnt / 'd/work').mkdir(parents=True)
        (mnt / 'wsl').mkdir(parents=True)
        drives = F.windows_drives(self.home, windows_home=str(mnt / 'c/Users/dmata'), mnt=str(mnt))
        self.assertEqual(drives['path'], F.WINDOWS_DRIVES)
        self.assertIsNone(drives['parent'])
        self.assertEqual(drives['runtime'], 'windows')
        self.assertEqual([e['name'] for e in drives['entries']], ['C:\\', 'D:\\'])
        self.assertEqual([e['path'] for e in drives['entries']], ['/mnt/c', '/mnt/d'])
        # Listing in windows_mode reports the Windows home and expands ~ to it.
        win_home = str(mnt / 'c/Users/dmata')
        listed = F.listing(self.home, '~', display_home=win_home, windows_mode=True)
        self.assertEqual(listed['path'], str(Path(win_home).resolve()))
        self.assertEqual(listed['home'], str(Path(win_home).resolve()))
        self.assertEqual(listed['runtime'], 'windows')
        # Ascending from a Windows drive root (/mnt/c) goes to the virtual Drives view, never Linux /mnt or /.
        with patch.object(F, 'DRIVE_ROOT', F.re.compile(F.re.escape(str(mnt / 'c')) + r'\Z')):
            at_drive = F.listing(self.home, str(mnt / 'c'), display_home=win_home, windows_mode=True)
            self.assertEqual(at_drive['parent'], F.WINDOWS_DRIVES)


class SymlinkedConfigTests(unittest.TestCase):
    def test_the_panel_folder_stays_closed_when_config_is_a_symlink(self):
        import os
        tmp = tempfile.TemporaryDirectory(dir='/tmp'); self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        (home / 'dotfiles/config/cc-panel').mkdir(parents=True)
        (home / 'dotfiles/config/cc-panel/env').write_text('PANEL_PASSWORD=secret\n')
        os.symlink(home / 'dotfiles/config', home / '.config')  # stow-style dotfiles
        for path in (home / '.config/cc-panel/env', home / 'dotfiles/config/cc-panel/env'):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'ключи панели'):
                F.read_text(home, str(path))
        self.assertEqual(F.listing(home, str(home / '.config'))['entries'], [])
        self.assertEqual(F.listing(home, str(home / 'dotfiles/config'))['entries'], [])


class PanelFileTests(PanelCase):
    def test_file_errors_reach_the_user_as_clear_messages(self):
        with self.assertRaisesRegex(ValueError, 'Папка не найдена|недоступны'):
            # The panel's idea of home (patched in tests), not the runner's.
            self.panel.files_payload({'path': [self.panel.os.path.expanduser('~') + '/no-such-folder-agent-deck']})
        with self.assertRaisesRegex(ValueError, 'сессия не найдена'):
            self.panel.files_payload({'name': ['../x']})

    def test_any_other_file_system_error_is_a_clear_message(self):
        with self.assertRaisesRegex(ValueError, 'недоступны'):
            self.panel.files_payload({'path': [self.panel.os.path.expanduser('~') + '/' + 'x' * 300]})

    def test_a_file_named_on_a_session_screen_is_read_from_where_its_agent_works(self):
        home = self.panel.os.path.expanduser('~')
        Path(home, 'projects/demo/plans').mkdir(parents=True)
        Path(home, 'projects/demo/plans/db.md').write_text('# Plan\n')
        self.panel.session_folder = Mock(return_value=home + '/projects/demo')
        self.panel.tmux = Mock(return_value=home + '/projects/demo\n')
        data = self.panel.file_payload({'name': ['demo'], 'path': ['plans/db.md']})
        self.assertEqual((data['path'], data['content']), (str(Path(home, 'projects/demo/plans/db.md').resolve()), '# Plan\n'))
        Path(home, '.config/cc-panel').mkdir(parents=True, exist_ok=True)
        Path(home, '.config/cc-panel/env').write_text('PANEL_PASSWORD=secret\n')
        with self.assertRaisesRegex(ValueError, 'ключи панели'):
            self.panel.file_payload({'name': ['demo'], 'path': ['../../.config/cc-panel/env']})


    def test_wsl_file_api_respects_redirected_windows_private_roots_for_every_operation(self):
        redirects = self.home / 'appdata'
        private = redirects / 'DeckAway/agent-config'
        private.mkdir(parents=True)
        key = private / 'launch.json'
        key.write_text('private')
        alias = self.home / 'alias'
        alias.symlink_to(private)
        service = Mock()
        service.status.return_value = {'local_app_data': str(redirects)}
        self.panel._windows = service
        with patch('integrations.windows.in_wsl', return_value=True):
            for operation in (self.panel.files_payload, self.panel.file_payload,
                              self.panel.file_preview_payload, self.panel.download_file):
                with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, 'ключи панели'):
                    operation({'path': [str(alias / 'launch.json')]})
            for operation in (self.panel.action_file_save, self.panel.action_file_mkdir,
                              self.panel.action_open_folder):
                with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, 'ключи панели'):
                    operation({'path': str(alias / 'new'), 'content': 'outside'})
