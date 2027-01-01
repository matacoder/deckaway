"""Automatic small builds borrow locally without changing explicit local requests."""
from unittest.mock import Mock, patch

from test_controller_local import LocalCase, MODEL, SMALL, BACK, OK, launcher


class LendingTest(LocalCase):
    def automatic_task(self):
        task = self.control.add_task(self.project, self.place, 'Small change', now=True)
        self.turn()
        return task

    def test_small_build_is_lent_and_recorded(self):
        task = self.automatic_task()
        self.assertEqual(self.state(task)['state'], 'done')
        run, = self.built(task)
        self.assertEqual((run['agent'], run['local']['name'], run['local']['end']), ('local', MODEL['name'], 'done'))

    def test_medium_and_large_do_not_ask_for_models(self):
        for size in ('M', 'L'):
            with self.subTest(size=size):
                self.answers['architecture'] = [{**SMALL, 'size': size}]
                self.control.models = Mock(return_value=[MODEL])
                task = self.automatic_task()
                self.assertEqual(self.state(task)['state'], 'done')
                self.assertNotEqual(self.built(task)[0]['agent'], 'local')
                self.control.models.assert_not_called()

    def test_absent_busy_and_outdated_models_use_cloud(self):
        for models in ([], [dict(MODEL, busy=True)], [dict(MODEL, leases=False)]):
            with self.subTest(models=models):
                self.lent = models
                task = self.automatic_task()
                self.assertEqual(self.state(task)['state'], 'done')
                self.assertTrue(all(run['agent'] != 'local' for run in self.built(task)))
                self.assertNotIn('model_wait', self.state(task)['data'])

    def test_every_local_failure_falls_back_without_spending_an_attempt(self):
        for code in (launcher.UNAVAILABLE, launcher.NO_AGENT, launcher.BUSY, launcher.LATE, launcher.LOST, launcher.BROKEN, None):
            with self.subTest(code=code):
                self.outcomes = [code]
                seen = []
                launch = self.control.launch

                def observe(project, task):
                    builds = self.built(task['id'])
                    if task['stage'] == 'build' and builds and builds[-1]['state'] == 'failed':
                        seen.append((task['data'].get('fails', 0), task['data'].get('tried', [])))
                    return launch(project, task)

                with patch.object(self.control, 'launch', side_effect=observe):
                    task = self.automatic_task()
                self.assertEqual(self.state(task)['state'], 'done')
                first, cloud = self.built(task)
                self.assertEqual(first['agent'], 'local')
                self.assertNotEqual(cloud['agent'], 'local')
                self.assertEqual(seen[0], (0, []))

    def test_returned_work_is_fixed_in_cloud_and_marked(self):
        self.answers['code_review'] = [BACK, OK]
        task = self.automatic_task()
        first, cloud = self.built(task)
        self.assertEqual(first['local']['mark']['reason'], 'review')
        self.assertNotEqual(cloud['agent'], 'local')
        self.assertEqual(self.state(task)['state'], 'done')

    def test_conflicts_and_preserved_work_are_not_candidates(self):
        task = self.control.add_task(self.project, self.place, 'Small change', now=True)
        row = self.state(task)
        for flag in ('fitting', 'resolving', 'refitted', 'aside', 'fresh', 'redo', 'sent'):
            with self.subTest(flag=flag):
                self.assertFalse(self.control.lends({**row, 'stage': 'build', 'data': {'size': 'S', flag: True}}))

    def test_catalog_is_read_outside_lock(self):
        def models():
            self.assertFalse(self.control.lock._is_owned())
            return [MODEL]
        self.control.models = models
        self.assertEqual(self.state(self.automatic_task())['state'], 'done')

    def test_empty_automatic_build_uses_cloud_without_replanning(self):
        start = self.control.runs.start

        def empty(run, argv, tree, *args):
            start(run, argv, tree, *args)
            if self.control.store.one('runs', run)['agent'] == 'local':
                from pathlib import Path
                (Path(tree) / 'a.txt').write_text('one\n')

        with patch.object(self.control.runs, 'start', side_effect=empty):
            task = self.automatic_task()
        self.assertEqual(self.state(task)['state'], 'done')
        self.assertEqual(len(self.built(task)), 2)
        self.assertEqual(self.names().count('architecture'), 1)

    def test_fallback_keeps_partial_work_and_the_writer_turn(self):
        self.control.add_repo({'id': self.place, 'settings': {'base': 'main', 'ship': 'true', 'auto': 'yes'}})
        self.outcomes = [launcher.LOST]
        start = self.control.runs.start
        observed = []

        def partial(run, argv, tree, *args):
            from pathlib import Path
            row = self.control.store.one('runs', run)
            if row['stage'] == 'build' and row['agent'] != 'local':
                observed.append(((Path(tree) / 'partial.txt').read_text(), self.state(row['task'])['data']['writing']))
            start(run, argv, tree, *args)
            if row['agent'] == 'local':
                (Path(tree) / 'partial.txt').write_text('unfinished')

        with patch.object(self.control.runs, 'start', side_effect=partial):
            task = self.automatic_task()
        self.assertEqual(observed, [('unfinished', True)])
        self.assertEqual(self.state(task)['state'], 'done')

    def test_start_error_and_cut_off_run_go_straight_to_cloud(self):
        for failure in ('start', 'cut_off'):
            with self.subTest(failure=failure):
                start, code = self.control.runs.start, self.control.runs.code

                def broken_start(run, *args):
                    if self.control.store.one('runs', run)['agent'] == 'local' and failure == 'start':
                        raise OSError('cannot start')
                    return start(run, *args)

                def cut_off(run):
                    if self.control.store.one('runs', run)['agent'] == 'local' and failure == 'cut_off':
                        return None
                    return code(run)

                with patch.object(self.control.runs, 'start', side_effect=broken_start), \
                        patch.object(self.control.runs, 'code', side_effect=cut_off):
                    task = self.automatic_task()
                self.assertEqual(self.state(task)['state'], 'done')
                self.assertEqual(len(self.built(task)), 2)
                self.assertEqual(self.state(task)['data']['fails'], 0)

    def test_failed_checks_mark_local_work_and_cloud_fixes_it(self):
        self.control.save_project({'id': self.project, 'settings': {'checks': 'test -f passed || { touch passed; exit 1; }'}})
        task = self.automatic_task()
        first, cloud = self.built(task)
        self.assertEqual(first['local']['mark']['reason'], 'checks')
        self.assertNotEqual(cloud['agent'], 'local')
        self.assertEqual(self.state(task)['state'], 'done')

    def test_previous_build_attempt_prevents_a_second_loan(self):
        task = self.control.add_task(self.project, self.place, 'Small change', now=True)
        self.control.store.add('runs', task=task, stage='build', round=1, agent='codex', model='', state='failed', started=self.now, report={})
        row = self.state(task)
        self.assertFalse(self.control.lends({**row, 'stage': 'build', 'data': {'size': 'S'}}))

    def test_writer_turn_is_kept_while_awaiting_the_catalog(self):
        self.control.add_repo({'id': self.place, 'settings': {'base': 'main', 'ship': 'true', 'auto': 'yes'}})
        task = self.control.add_task(self.project, self.place, 'Small change', now=True)
        for _ in range(20):
            self.control.tick()
            row = self.state(task)
            if row['stage'] == 'build' and not row['data'].get('run'):
                break
        self.assertEqual(row['stage'], 'build')
        self.assertTrue(row['data']['writing'])
        self.assertIsNone(self.control.automatic_catalog)
        self.control.tick()
        self.assertEqual(self.built(task)[0]['agent'], 'local')
