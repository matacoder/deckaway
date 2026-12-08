import io
import json
from pathlib import Path
import tempfile
from unittest.mock import Mock

from support import PanelCase
from integrations.preferences import ProjectDirectory


class ProjectDirectoryTests(PanelCase):
    def test_change_is_immediate_persistent_and_keeps_existing_sessions(self):
        old = self.panel.resolve_path({'project': 'old'}, 'demo')
        directory = str(self.home / 'dev with spaces')
        self.assertEqual(self.panel.ACTIONS['project_directory']({'directory': directory}), {'directory': directory})
        self.assertEqual(self.panel.resolve_path({'project': 'new'}, 'demo'), str(Path(directory) / 'new'))
        self.assertTrue(Path(old).is_dir())
        restored = ProjectDirectory(self.home, self.home / 'projects')
        self.assertEqual(restored.get(), directory)
        self.assertEqual(restored.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(restored.save('~/dev'), str(self.home / 'dev'))

    def test_invalid_paths_and_panel_secrets_do_not_change_setting(self):
        original = self.panel.project_directory.get()
        file = self.home / 'file'
        file.write_text('test')
        (self.home / '.config/cc-panel').mkdir(parents=True, exist_ok=True)
        (self.home / 'secret-link').symlink_to(self.home / '.config/cc-panel')
        for invalid in ('', None, [], 'relative/path', str(file), str(self.home / '.config/cc-panel'), str(self.home / 'secret-link')):
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                self.panel.project_directory.save(invalid)
            self.assertEqual(self.panel.project_directory.get(), original)
        outside = self.enterContext(tempfile.TemporaryDirectory(dir='/tmp'))
        self.assertEqual(self.panel.project_directory.save(outside), str(Path(outside).resolve()))

    def handler(self, authorized=True, same_origin=True):
        handler = object.__new__(self.panel.Handler)
        handler.path = '/api/project_directory'
        handler.authorized = Mock(return_value=authorized)
        handler.same_origin = Mock(return_value=same_origin)
        handler.send_json = Mock()
        payload = json.dumps({'directory': str(self.home / 'dev')}).encode()
        handler.headers = {'Content-Type': 'application/json', 'Content-Length': str(len(payload))}
        handler.rfile = io.BytesIO(payload)
        return handler

    def test_api_requires_authentication_and_same_origin_for_writes(self):
        for authorized, origin in ((False, True), (True, False)):
            handler = self.handler(authorized, origin)
            handler.post_request()
            self.assertFalse((self.home / 'dev').exists())
            if authorized:
                self.assertEqual(handler.send_json.call_args.args[0], 403)
        handler = self.handler()
        handler.post_request()
        self.assertEqual(handler.send_json.call_args.args, (200, {'ok': True, 'directory': str(self.home / 'dev')}))
        handler.get_request()
        self.assertEqual(handler.send_json.call_args.args, (200, {'directory': str(self.home / 'dev')}))

    def test_broken_saved_settings_fall_back_to_defaults_instead_of_crashing(self):
        from contextlib import redirect_stderr
        from integrations.preferences import NetworkSettings
        path = self.home / '.config/cc-panel/projects.json'
        (self.home / 'secret-link').symlink_to(self.home / '.config/cc-panel')
        for content in ('{broken', '[]', '{}', json.dumps({'directory': str(self.home / 'secret-link')})):
            with self.subTest(content=content):
                path.write_text(content)
                errors = io.StringIO()
                with redirect_stderr(errors):
                    settings = ProjectDirectory(self.home, self.home / 'projects')
                self.assertEqual(settings.get(), str(self.home / 'projects'))
                self.assertIn(str(path), errors.getvalue())
                with self.assertRaises(ValueError):
                    settings.save(str(self.home / 'secret-link'))
        network = self.home / '.config/cc-panel/network.json'
        for content in ('{broken', '[["name", "x"]]', '{"name": 5}'):
            with self.subTest(content=content):
                network.write_text(content)
                errors = io.StringIO()
                with redirect_stderr(errors):
                    self.assertEqual(NetworkSettings(self.home).get(), {'name': '', 'public_url': '', 'isolate_terminals': False, 'show_results': True, 'lan': False, 'near': True, 'auto_titles': True, 'screen_digests': False, 'sleep_days': 3, 'daily_restart': True, 'share_network': False})
                self.assertIn(str(network), errors.getvalue())
        network.write_text(json.dumps({'name': 'Deck', 'public_url': 'https://deck.example'}))
        self.assertEqual(NetworkSettings(self.home).get()['name'], 'Deck')
        settings = NetworkSettings(self.home)
        self.assertFalse(settings.save({'name': 'Deck', 'public_url': '', 'show_results': False})['show_results'])
        # A save without the switch (an older browser, the isolation toggle) keeps the stored choice.
        self.assertFalse(settings.save({'name': 'Deck', 'public_url': ''})['show_results'])
        self.assertFalse(NetworkSettings(self.home).get()['show_results'])
        with self.assertRaises(ValueError):
            settings.save({'name': 'Deck', 'public_url': '', 'show_results': 'yes'})
        self.assertFalse(settings.save({'name': 'Deck', 'public_url': '', 'auto_titles': False})['auto_titles'])
        self.assertFalse(settings.save({'name': 'Deck', 'public_url': ''})['auto_titles'])
        with self.assertRaises(ValueError):
            settings.save({'name': 'Deck', 'public_url': '', 'auto_titles': 1})
        self.assertFalse(settings.get()['screen_digests'])
        self.assertTrue(settings.save({'name': 'Deck', 'public_url': '', 'screen_digests': True})['screen_digests'])
        self.assertTrue(NetworkSettings(self.home).get()['screen_digests'])
        with self.assertRaises(ValueError):
            settings.save({'name': 'Deck', 'public_url': '', 'screen_digests': 'on'})
