import json
import tempfile
import unittest
from pathlib import Path

from integrations.local_load import Load, live_now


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


if __name__ == '__main__':
    unittest.main()
