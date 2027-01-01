import importlib.util
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('release_script', ROOT / 'scripts/release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
LOG = '# Changelog\n\nWords.\n\n## Unreleased\n\n- New.\n\n## 1.2.10\n\n- Ten.\n\n## 1.2.9\n\n- Nine.\n'


class ReleaseTests(unittest.TestCase):
    def test_what_waits_gets_the_next_version(self):
        text, version = release.settle(LOG, '1.2.10', '1.2.10')
        self.assertEqual(version, '1.2.11')
        self.assertEqual(text, LOG.replace('Unreleased', '1.2.11'))

    def test_a_task_with_its_own_version_keeps_it(self):
        text, version = release.settle(LOG, '1.2.10', '1.2.9')
        self.assertEqual(version, '1.2.10')
        self.assertIn('## 1.2.10\n\n- New.\n- Ten.\n\n## 1.2.9', text)
        self.assertNotIn('Unreleased', text)

    def test_nothing_waits_nothing_changes(self):
        for log in (LOG.replace('- New.\n\n', ''), LOG.replace('## Unreleased\n\n- New.\n\n', '')):
            self.assertEqual(release.settle(log, '1.2.10', '1.2.10'), (log, '1.2.10'))

    def test_notes_hold_every_version_since_the_latest_release(self):
        self.assertEqual(release.notes(LOG, '1.2.10', 'v1.2.9'), '## 1.2.10\n\n- Ten.\n')
        self.assertEqual(release.notes(LOG, '1.2.10', 'v1.2.8'), '## 1.2.10\n\n- Ten.\n\n## 1.2.9\n\n- Nine.\n')
        for latest in ('v1.2.10', 'v1.3.0'):
            self.assertEqual(release.notes(LOG, '1.2.10', latest), '')

    def test_a_version_without_a_section_is_not_released(self):
        with self.assertRaises(ValueError):
            release.notes(LOG, '1.3.0', 'v1.2.10')

    def test_every_gating_job_holds_the_release(self):
        """A new job of the workflow must not be left out of what a release waits for."""
        text = (ROOT / '.github/workflows/tests.yml').read_text(encoding='utf-8')
        jobs = re.findall(r'^  ([a-z-]+):\n', text.split('\njobs:\n')[1], re.M)
        needs = re.search(r'^  release:\n(?:.*\n)*?    needs: \[(.+)\]$', text, re.M).group(1).split(', ')
        self.assertEqual(sorted(needs), sorted(set(jobs) - {'release', 'browser-full', 'browser-audit'}))
