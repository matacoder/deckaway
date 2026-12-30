import contextlib
import io
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from integrations.local_load import Load, LocalNow, current_model, known_models, live_now


class Clock:
    def __init__(self, now=6_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.clock = Clock()

    def load(self):
        return Load(self.dir.name, self.clock)

    def test_counts_tokens_as_they_stream_and_corrects_with_usage(self):
        load = self.load()
        token = load.begin('session-a')
        load.progress(token, 40)
        self.clock.now += 60
        load.progress(token, 100)
        load.end(token, {'output_tokens': 90, 'input_tokens': 500})
        minutes = load.snapshot()['minutes']
        self.assertEqual([row[2] for row in minutes], [40, 50])
        self.assertEqual(minutes[-1][1], 1)
        self.assertEqual(minutes[-1][3], 500)

    def test_peak_counts_requests_at_once(self):
        load = self.load()
        tokens = [load.begin(name) for name in ('a', 'b', 'b')]
        snapshot = load.snapshot()
        self.assertEqual((snapshot['requests'], snapshot['bindings']), (3, 2))
        for token in tokens:
            load.end(token, {})
        self.assertEqual(load.snapshot()['minutes'][0][4], 3)
        self.assertEqual(load.snapshot()['requests'], 0)

    def test_keeps_one_day_in_a_private_file(self):
        load = self.load()
        load.end(load.begin(), {'output_tokens': 7})
        path = Path(self.dir.name) / 'local-load.json'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.load().snapshot()['minutes'][0][2], 7)
        self.clock.now += 24 * 3600 + 60
        self.assertEqual(self.load().snapshot()['minutes'], [])

    def test_broken_file_starts_again(self):
        (Path(self.dir.name) / 'local-load.json').write_text('{"minutes": [[1, "x"]]')
        self.assertEqual(self.load().snapshot()['minutes'], [])
        (Path(self.dir.name) / 'local-load.json').write_text(json.dumps({'minutes': [[1, 'x', 0, 0, 0]]}))
        self.assertEqual(self.load().snapshot()['minutes'], [])

    def test_live_now(self):
        now = live_now([
            {'phase': 'generating', 'chunks': 100, 'request_time_seconds': 12, 'time_to_first_token_seconds': 2, 'binding': 's1', 'model': 'm'},
            {'phase': 'waiting', 'chunks': 0, 'request_time_seconds': 1, 'binding': 's2', 'model': 'm'},
            {'phase': 'worker', 'binding': 'lease', 'model': 'm'},
            {'phase': 'waiting', 'request_time_seconds': 1, 'binding': '', 'model': 'm'},
        ])
        self.assertEqual(now, {'requests': 3, 'leases': 1, 'agents': 4, 'tokens_per_second': 10.0, 'models': ['m']})
        # An engine that sends many tokens at once is measured by what it wrote.
        fast = live_now([{'phase': 'generating', 'chunks': 100, 'written': 4000, 'request_time_seconds': 12,
                          'time_to_first_token_seconds': 2, 'binding': 's1', 'model': 'm'}])
        self.assertEqual(fast['tokens_per_second'], 400.0)


def writes(rate, model='m'):
    return {'phase': 'generating', 'written': rate * 10, 'request_time_seconds': 12, 'time_to_first_token_seconds': 2, 'model': model}


WAITS = {'phase': 'waiting', 'request_time_seconds': 1, 'model': 'm'}
LEASE = {'phase': 'worker', 'binding': 'lease', 'model': 'm'}


def managed(identity, *activity, status='online'):
    return {'id': identity, 'name': 'Model ' + identity, 'managed_release': 'r', 'status': status, 'activity': list(activity)}


class CurrentModelTest(unittest.TestCase):
    def shown(self, *profiles):
        model = current_model(known_models(profiles, lambda profile: []), profiles)
        return model and (model['name'], model['state'], model['tokens_per_second'])

    def test_every_state(self):
        self.assertIsNone(self.shown())
        self.assertEqual(self.shown(managed('a')), ('Model a', 'ready', None))
        self.assertEqual(self.shown(managed('a', status='offline')), ('Model a', 'unavailable', None))
        self.assertEqual(self.shown(managed('a', LEASE)), ('Model a', 'busy', None))
        self.assertEqual(self.shown(managed('a', LEASE, WAITS)), ('Model a', 'waiting', None))
        self.assertEqual(self.shown(managed('a', LEASE, writes(42))), ('Model a', 'generating', 42.0))
        # A speed that rounds to nothing is not one.
        self.assertEqual(self.shown(managed('a', writes(0.4))), ('Model a', 'waiting', None))

    def test_the_model_at_work_comes_first_then_the_faster_then_the_name(self):
        idle, off = managed('a'), managed('b', status='offline')
        self.assertEqual(self.shown(off, managed('c'), idle)[0], 'Model a')
        self.assertEqual(self.shown(idle, managed('c', LEASE))[0], 'Model c')
        self.assertEqual(self.shown(managed('c', LEASE), managed('d', WAITS))[0], 'Model d')
        self.assertEqual(self.shown(managed('d', WAITS), managed('e', writes(5)), managed('f', writes(50)))[0], 'Model f')

    def test_work_is_shown_before_the_first_check_and_a_removed_model_is_not(self):
        self.assertEqual(current_model({}, [managed('a', writes(7))])['state'], 'generating')
        self.assertIsNone(current_model({}, [managed('a')]))
        self.assertIsNone(current_model({'a': {'name': 'Model a', 'available': True}}, []))

    def test_a_connected_model_is_one_model_saved_or_not(self):
        descriptor = {'deck': 'd', 'instance': 'i', 'profile': 'p', 'model': 'm'}
        saved = {'id': 's', 'name': 'Saved', 'paired_model': descriptor, 'status': 'online'}
        found = {'id': '', 'name': 'Found', 'paired_model': dict(descriptor), 'status': 'online'}
        self.assertEqual([row['name'] for row in known_models([saved, found], None).values()], ['Saved'])
        known = known_models([found], None)
        self.assertEqual(current_model(known, [])['name'], 'Found')
        # Saved the moment an agent took it: the same model at work, not a second one.
        self.assertEqual(current_model(known, [{**saved, 'activity': [writes(9)]}])['state'], 'generating')

    def test_one_broken_server_does_not_hide_another(self):
        def ask(profile):
            if profile['id'] == 'bad':
                raise OSError('http://secret-address')
            return [{'id': 'x', 'name': 'Model X', 'loaded': True}, {'id': 'y', 'name': 'Model Y', 'loaded': False}]
        servers = [{'id': 'bad', 'name': 'A', 'models': []}, {'id': 'good', 'name': 'Studio', 'models': []}]
        known = known_models(servers, ask)
        self.assertEqual(known, {'bad': {'name': 'A', 'available': False}, 'good': {'name': 'Studio · Model X', 'available': True}})
        self.assertEqual(current_model(known, servers), {'name': 'Studio · Model X', 'state': 'ready', 'tokens_per_second': None})


class LocalNowTest(unittest.TestCase):
    def setUp(self):
        self.clock, self.checks = Clock(), 0
        self.go, self.known = threading.Event(), {'a': {'name': 'Model a', 'available': True}}
        self.now = LocalNow(self.check, lambda: [managed('a')], self.clock)

    def check(self):
        self.checks += 1
        self.go.wait(5)
        if self.known is None:
            raise ValueError('http://secret-address')
        return self.known

    def settle(self):
        self.go.set()
        deadline = time.monotonic() + 5
        while self.now.checking and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertFalse(self.now.checking)

    def test_answers_at_once_and_checks_one_at_a_time(self):
        pool = [threading.Thread(target=self.now.state) for _ in range(8)]
        for thread in pool:
            thread.start()
        for thread in pool:
            thread.join(5)
        self.assertEqual(self.now.state(), {'checked': False, 'model': None})
        self.settle()
        self.assertEqual(self.checks, 1)
        self.assertEqual(self.now.state(), {'checked': True, 'model': {'name': 'Model a', 'state': 'ready', 'tokens_per_second': None}})

    def test_checks_again_only_when_someone_looks_after_a_while(self):
        self.now.state()
        self.settle()
        self.clock.now += 15
        self.now.state()
        self.settle()
        self.assertEqual(self.checks, 1)
        self.clock.now += 100
        self.assertFalse(self.now.state()['checked'])
        self.settle()
        self.assertEqual((self.checks, self.now.state()['checked']), (2, True))

    def test_a_failed_check_names_no_address_and_the_next_one_starts(self):
        self.known = None
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.now.state()
            self.settle()
        self.assertEqual(log.getvalue(), 'Local model check: ValueError\n')
        self.assertEqual(self.now.state(), {'checked': True, 'model': None})
        self.known = {'a': {'name': 'Model a', 'available': True}}
        self.clock.now += 16
        self.now.state()
        self.settle()
        self.assertEqual(self.now.state()['model']['state'], 'ready')


if __name__ == '__main__':
    unittest.main()
