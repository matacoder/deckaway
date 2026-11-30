import unittest

from integrations.activity import Activity, REDRAW_GRACE


class ActivityTests(unittest.TestCase):
    def test_a_resize_redraw_is_not_activity_but_later_output_is(self):
        activity, key = Activity(), ('api', '1')
        self.assertEqual(activity.shown(key, '100x30', 1000, 1000.5), 1000)
        self.assertEqual(activity.shown(key, '100x30', 1004, 1004.5), 1004)  # Ordinary output.
        # A phone attaches: the window shrinks and the agent redraws, seen in the same scan.
        self.assertEqual(activity.shown(key, '50x40', 1010, 1010.5), 1004)
        # The scan landed between the resize and the redraw: the next one still knows it was the resize.
        self.assertEqual(activity.shown(key, '100x30', 1020, 1020.0), 1004)
        self.assertEqual(activity.shown(key, '100x30', 1021, 1022.0), 1004)
        later = int(1020 + REDRAW_GRACE) + 1
        self.assertEqual(activity.shown(key, '100x30', later, later + 0.5), later)

    def test_closed_sessions_are_forgotten(self):
        activity = Activity()
        activity.shown(('a', '1'), '1x1', 5, 5)
        activity.shown(('b', '1'), '1x1', 5, 5)
        activity.forget({('b', '1')})
        self.assertEqual(set(activity.seen), {('b', '1')})

    def test_invisible_keepalive_output_does_not_keep_a_noisy_agent_busy(self):
        activity, key = Activity(), ('agy', '1')
        screen = ['prompt > ']
        reads = []
        def read():
            reads.append(screen[0])
            return screen[0]
        # First poll establishes the visible baseline.
        self.assertEqual(activity.shown(key, '120x30', 1000, 1000.5, screen=read), 1000)
        # Same timestamp: no capture-pane needed.
        self.assertEqual(activity.shown(key, '120x30', 1000, 1002.0, screen=read), 1000)
        self.assertEqual(len(reads), 1)
        # Agent emits invisible mode sequences every 2 s: tmux timestamp advances, screen stays identical.
        self.assertEqual(activity.shown(key, '120x30', 1004, 1004.5, screen=read), 1000)
        self.assertEqual(activity.shown(key, '120x30', 1008, 1008.5, screen=read), 1000)
        # Actual output changes the visible screen -> activity advances.
        screen[0] = 'prompt > working...\n'
        self.assertEqual(activity.shown(key, '120x30', 1012, 1012.5, screen=read), 1012)
        # Finished working; keepalives continue with unchanged screen -> stays at 1012 so UI goes idle.
        self.assertEqual(activity.shown(key, '120x30', 1018, 1018.5, screen=read), 1012)
        # Resize + post-resize keepalive re-baselines without a false busy pulse.
        screen[0] = 'prompt > working... (narrow)\n'
        self.assertEqual(activity.shown(key, '60x30', 1020, 1020.0, screen=read), 1012)
        self.assertEqual(activity.shown(key, '60x30', 1025, 1025.0, screen=read), 1012)
        self.assertEqual(activity.shown(key, '60x30', 1027, 1027.0, screen=read), 1012)

    def test_sampled_screen_activity_works_with_a_fixed_multiplexer_timestamp(self):
        activity, key = Activity(), ('windows', '1')
        visible = ['prompt']
        reads = []
        def read():
            reads.append(visible[0])
            return visible[0]

        self.assertEqual(activity.observed(key, '120x30', 900, 1000, read), 900)
        visible[0] = 'agent is working'
        self.assertEqual(activity.observed(key, '120x30', 900, 1000.5, read), 900)
        self.assertEqual(len(reads), 1)
        self.assertEqual(activity.observed(key, '120x30', 900, 1001, read), 1001)
        self.assertEqual(activity.observed(key, '120x30', 900, 1002, read), 1001)
        visible[0] = 'agent is\nworking'
        self.assertEqual(activity.observed(key, '60x30', 900, 1003, read), 1001)
        self.assertEqual(activity.observed(key, '60x30', 900, 1008, read), 1001)
        visible[0] = 'agent completed'
        self.assertEqual(activity.observed(key, '60x30', 900, 1009, read), 1009)
