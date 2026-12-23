import json
import os
import stat
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

from integrations import backups, skill_share
from support import PanelCase


def make_skill(home, name='beszel', agent='.claude', text=None):
    folder = Path(home, agent, 'skills', name)
    (folder / 'scripts').mkdir(parents=True)
    (folder / 'SKILL.md').write_text(text or f'---\nname: {name}\ndescription: Watch servers\n---\nRead ~/.config/beszel/env\n')
    tool = folder / 'scripts' / 'run.py'
    tool.write_text('from pathlib import Path\nENV = Path.home() / ".config/beszel/env"\n')
    tool.chmod(0o755)
    (folder / '__pycache__').mkdir()
    (folder / '__pycache__' / 'x.pyc').write_bytes(b'cache')
    return folder


class SkillShareTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.a, self.b = Path(self.dir.name, 'a'), Path(self.dir.name, 'b')
        for home in (self.a, self.b):
            (home / '.claude').mkdir(parents=True)
        make_skill(self.a)
        settings = self.a / '.config/beszel/env'
        settings.parent.mkdir(parents=True)
        settings.write_text('BESZEL_PASSWORD=p\n')
        (self.a / '.config/cc-panel').mkdir()
        (self.a / '.config/cc-panel/vault.json').write_text('{}')

    def test_a_computer_lists_its_skills_with_the_settings_files_they_name(self):
        [item] = skill_share.installed(self.a)
        self.assertEqual((item['name'], item['agents'], item['description']), ('beszel', ['Claude'], 'Watch servers'))
        self.assertEqual(item['settings'], ['.config/beszel/env'])
        self.assertFalse(item['bundled'])

    def test_a_skill_travels_with_its_settings_and_replaces_nothing_without_a_trash_copy(self):
        entry = skill_share.take(self.a, 'beszel')
        self.assertNotIn('__pycache__/x.pyc', entry['files'])
        own = self.b / '.claude/skills/beszel'
        own.mkdir(parents=True)
        (own / 'SKILL.md').write_text('mine')
        (self.b / '.config/beszel').mkdir(parents=True)
        (self.b / '.config/beszel/env').write_text('OLD=1\n')
        result = skill_share.put(self.b, 'beszel', json.loads(json.dumps(entry)))
        self.assertEqual(result, {'agents': ['Claude'], 'settings': ['.config/beszel/env']})
        installed = self.b / '.claude/skills/beszel'
        self.assertTrue(installed.joinpath('scripts/run.py').stat().st_mode & stat.S_IXUSR)
        self.assertEqual((self.b / '.config/beszel/env').read_text(), 'BESZEL_PASSWORD=p\n')
        self.assertEqual(stat.S_IMODE((self.b / '.config/beszel/env').stat().st_mode), 0o600)
        trashed = sorted(p.name for p in (self.b / skill_share.TRASH).rglob('*') if p.is_file())
        self.assertEqual(trashed, ['SKILL.md', 'env'])
        self.assertEqual(skill_share.installed(self.b)[0]['hashes'], [entry['hash']])

    def test_a_windows_profile_without_the_skill_or_its_keys_is_shown_as_such(self):
        windows = Path(self.dir.name, 'windows')
        (windows / '.claude').mkdir(parents=True)
        [item] = skill_share.installed_everywhere([(self.a, ''), (windows, 'Windows ')])
        self.assertEqual(item['hashes'][1:], [''])
        make_skill(windows)
        [item] = skill_share.installed_everywhere([(self.a, ''), (windows, 'Windows ')])
        self.assertEqual(item['agents'], ['Claude', 'Windows Claude'])
        self.assertEqual(len(set(item['hashes'])), 1)
        self.assertEqual(item['settings'], [])
        self.assertEqual(skill_share.installed_everywhere([(self.a, ''), (Path(self.dir.name, 'none'), 'Windows ')]),
                         skill_share.installed(self.a))

    def test_a_skill_is_written_where_files_cannot_change_mode(self):
        """A Windows drive in WSL shows every file as root's and refuses chmod; the skill still lands."""
        entry = json.loads(json.dumps(skill_share.take(self.a, 'beszel')))
        real_chmod, real_stat = Path.chmod, Path.stat

        def chmod(path, mode, **kwargs):
            raise PermissionError(1, 'Operation not permitted')

        def stat_as_root(path, **kwargs):
            info = real_stat(path, **kwargs)
            return os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink, 0, 0, *info[6:10]))
        with mock.patch.object(Path, 'chmod', chmod), mock.patch.object(Path, 'stat', stat_as_root):
            result = skill_share.put(self.b, 'beszel', entry)
        self.assertEqual(result['settings'], ['.config/beszel/env'])
        self.assertTrue((self.b / '.claude/skills/beszel/SKILL.md').is_file())
        with mock.patch.object(Path, 'chmod', chmod), self.assertRaises(PermissionError):
            skill_share.put(self.b, 'beszel', entry)
        self.assertIs(Path.chmod, real_chmod)

    def test_paths_outside_the_skill_or_deckaway_settings_are_refused(self):
        entry = skill_share.take(self.a, 'beszel')
        for bad in ('../x', '/etc/passwd', 'a/../../x'):
            with self.assertRaises(ValueError):
                skill_share.put(self.b, 'beszel', {**entry, 'files': {**entry['files'], bad: entry['files']['SKILL.md']}})
        skill_share.put(self.b, 'beszel', {**entry, 'settings': {'.config/cc-panel/vault.json': 'e30='}})
        self.assertFalse((self.b / '.config/cc-panel/vault.json').exists())
        for name in ('deck-local', '../x', ''):
            with self.assertRaises(ValueError):
                skill_share.take(self.a, name)

    def test_the_shared_store_lists_no_contents_and_stays_within_the_backup_size(self):
        store = skill_share.Store(self.a, clock=lambda: 5.0)
        listed = store.keep('beszel', skill_share.take(self.a, 'beszel'), 'Mac')
        self.assertEqual(listed[0]['settings'], ['.config/beszel/env'])
        self.assertNotIn('BESZEL', json.dumps(listed))
        self.assertEqual(stat.S_IMODE(store.path.stat().st_mode), 0o600)
        big = {'files': {'SKILL.md': {'b64': 'A' * (skill_share.STORE_LIMIT + 10)}}}
        with self.assertRaises(ValueError):
            store.keep('big', big, 'Mac')
        self.assertEqual([item['name'] for item in store.forget('beszel')], [])

    def test_backups_carry_the_vault_and_the_shared_skills(self):
        skill_share.Store(self.a).keep('beszel', skill_share.take(self.a, 'beszel'), 'Mac')
        files = backups.unpack(backups.pack(self.a))
        self.assertIn('deck/vault.json', files)
        self.assertIn('deck/shared-skills.json', files)


class GatewayTests(PanelCase):
    def setUp(self):
        super().setUp()
        (self.home / '.claude').mkdir(exist_ok=True)
        make_skill(self.home)
        self.calls = []

        def request(identity, method, path, body, timeout=20):
            self.calls.append((identity, path))
            data = json.loads(body)
            if path == '/api/skill_put':
                return 200, {}, json.dumps(skill_share.put(self.remote, data['name'], data['entry'])).encode()
            if path == '/api/vault_set':
                return 200, {}, b'{"names": []}'
            return 404, {}, b'{"error": "no"}'
        self.remote = Path(self.home, 'remote')
        (self.remote / '.claude').mkdir(parents=True)
        self.panel.remote_decks = SimpleNamespace(request=request)

    def test_the_gateway_shares_its_skill_and_installs_it_on_another_computer(self):
        deck = 'c' * 24
        shared = self.panel.skills_share({'deck': '', 'name': 'beszel', 'from': 'uk'})['shared']
        self.assertEqual(shared[0]['name'], 'beszel')
        done = self.panel.skills_install({'name': 'beszel', 'decks': [deck]})['done']
        self.assertEqual(done[deck]['agents'], ['Claude'])
        self.assertTrue((self.remote / '.claude/skills/beszel/SKILL.md').is_file())
        self.assertEqual(self.calls, [(deck, '/api/skill_put')])

    def test_a_wsl_computer_puts_the_skill_and_its_keys_into_the_windows_profile_too(self):
        windows = Path(self.home, 'windows')
        (windows / '.claude').mkdir(parents=True)
        entry = skill_share.take(self.home, 'beszel')
        entry['settings'] = {'.config/beszel/env': 'S0VZPTEK'}
        with mock.patch.object(self.panel, 'windows_skill_context', return_value=(None, str(windows), {})):
            done = self.panel.skill_put({'name': 'beszel', 'entry': json.loads(json.dumps(entry))})
        self.assertEqual(done, {'agents': ['Claude', 'Windows Claude'], 'settings': ['.config/beszel/env']})
        self.assertEqual((windows / '.config/beszel/env').read_text(), 'KEY=1\n')
        self.assertTrue((windows / '.claude/skills/beszel/SKILL.md').is_file())

    def test_a_secret_is_copied_to_the_computers_chosen(self):
        self.panel.vault_service().set('TOKEN', 'v')
        deck = 'd' * 24
        self.assertEqual(self.panel.vault_copy({'name': 'TOKEN', 'source': '', 'decks': [deck]}), {'done': {deck: 'ok'}})
        self.assertEqual(self.calls, [(deck, '/api/vault_set')])


if __name__ == '__main__':
    unittest.main()
