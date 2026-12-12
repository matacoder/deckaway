import json
import shutil
import socket
import subprocess
import threading
import time
import unittest
import uuid

from integrations import screen_stream
from integrations.screen_stream import Watch, patch, relay, run


def apply(old, change):
    drop, ins = change
    return old[:len(old) - drop] + ins


def frames(written):
    out = []
    for chunk in b"".join(written).decode().split("\n\n"):
        if chunk.startswith("event: "):
            name, data = chunk.split("\n", 1)
            out.append((name[7:], json.loads(data[6:])))
        elif chunk:
            out.append(("ping", None))
    return out


class PatchTests(unittest.TestCase):
    def test_a_changed_tail_is_only_the_lines_that_changed(self):
        old = ["a", "b", "c", "spinner 1", ""]
        new = ["a", "b", "c", "spinner 2", ""]
        self.assertEqual(patch(old, new), (2, ["spinner 2", ""]))
        self.assertEqual(apply(old, patch(old, new)), new)

    def test_a_scrolled_window_keeps_what_left_it(self):
        full = [f"line {i}" for i in range(10)]
        window = full[4:] + ["line 10", "line 11"]
        change = patch(full[4:], window[2:])
        self.assertEqual(change, (0, ["line 10", "line 11"]))
        # The page holds more than the window: the lines that scrolled out stay where they were.
        page = full + []
        self.assertEqual(page[:len(page) - change[0]] + change[1], full + ["line 10", "line 11"])

    def test_the_longest_overlap_wins_over_a_repeated_line(self):
        old = ["", "x", "", "a", "b", "c"]
        new = ["", "a", "b", "c", "d"]
        self.assertEqual(apply(old, patch(old, new))[-5:], new)
        self.assertEqual(patch(old, new), (0, ["d"]))

    def test_nothing_changed_and_no_overlap(self):
        self.assertIsNone(patch(["a", ""], ["a", ""]))
        self.assertIs(patch(["a", "b"], ["c", "d"]), False)
        self.assertIs(patch(["a"], []), False)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class FakeWatch:
    """Each wait advances the clock; `signals` says which waits see output."""
    def __init__(self, clock, signals):
        self.clock, self.signals = clock, list(signals)

    def wait(self, timeout):
        dirty = self.signals.pop(0) if self.signals else False
        self.clock.now += 0.01 if dirty else timeout
        return dirty


class RunTests(unittest.TestCase):
    def test_full_then_patches_then_heartbeat_then_reconnect(self):
        clock, written = Clock(), []
        screens = iter(["a\nb\n", "a\nb\nc\n", "a\nb\nc\n"])
        captures = []

        def capture(lines):
            captures.append(lines)
            return next(screens)

        run(written.append, capture, FakeWatch(clock, [True, False, True, False]), clock, lifetime=40)
        got = frames(written)
        self.assertEqual(got[0], ("full", {"text": "a\nb\n"}))
        self.assertEqual(got[1], ("patch", {"drop": 1, "ins": ["c", ""]}))
        self.assertIn(("ping", None), got)
        self.assertEqual(got[-1], ("again", {}))
        self.assertEqual(captures, [screen_stream.FULL, screen_stream.TAIL, screen_stream.TAIL])
        self.assertEqual(sum(1 for name, _ in got if name == "patch"), 1)  # an unchanged capture sends nothing

    def test_a_cleared_screen_is_sent_whole_and_a_closed_session_ends_it(self):
        clock, written = Clock(), []
        screens = iter(["a\nb\n", "x\ny\n", "x\ny\n", None])
        run(written.append, lambda lines: next(screens), FakeWatch(clock, [True, False, True]), clock, lifetime=100)
        self.assertEqual([name for name, _ in frames(written)], ["full", "full", "gone"])

    def test_output_that_never_stops_still_makes_frames(self):
        clock, written = Clock(), []
        count = iter(range(1000))
        signals = [True] * 200
        run(written.append, lambda lines: "".join(f"{i}\n" for i in range(next(count))),
            FakeWatch(clock, signals), clock, lifetime=0.5)
        patches = [data for name, data in frames(written) if name == "patch"]
        self.assertGreaterEqual(len(patches), 2)  # the deadline cuts a frame though the pane is never quiet


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class ControlModeTests(unittest.TestCase):
    def test_the_watch_sees_output_and_never_resizes_the_window(self):
        socket_name = "deck-test-" + uuid.uuid4().hex[:8]
        command = ["tmux", "-L", socket_name]
        subprocess.run([*command, "-f", "/dev/null", "new-session", "-d", "-s", "w", "-x", "120", "-y", "30",
                        "sleep 1; echo hello; sleep 30"], check=True)
        watch = Watch(command, "=w:")
        try:
            deadline, seen = time.monotonic() + 5, False
            while time.monotonic() < deadline and not seen:
                if watch.wait(0.2):
                    seen = "hello" in screen_stream.capture_command(command, "=w:")(50)
            self.assertTrue(seen)
            size = subprocess.run([*command, "display", "-p", "-t", "=w:", "#{window_width}x#{window_height}"],
                                  capture_output=True, text=True).stdout.strip()
            self.assertEqual(size, "120x30")
            self.assertIn("ignore-size", watch.proc.args)
            self.assertNotIn("read-only", " ".join(watch.proc.args))
            # Typing into a watched session must keep working (tmux 3.5+ refused it with a read-only watcher).
            sent = subprocess.run([*command, "send-keys", "-t", "=w:", "x"], capture_output=True, text=True)
            self.assertEqual(sent.returncode, 0, sent.stderr)
        finally:
            watch.close()
            subprocess.run([*command, "kill-server"], capture_output=True)
        self.assertIsNone(screen_stream.capture_command(command, "=w:")(50))

    def test_rows_padded_to_the_edge_stay_apart_without_joining(self):
        # ConPTY (an agent in Windows) clears each row with spaces up to its end; -J would glue the rows.
        socket_name = "deck-test-" + uuid.uuid4().hex[:8]
        command = ["tmux", "-L", socket_name]
        subprocess.run([*command, "-f", "/dev/null", "new-session", "-d", "-s", "w", "-x", "40", "-y", "10",
                        "printf 'first%35s' ''; printf 'second%34s' ''; sleep 30"], check=True)
        try:
            deadline, text = time.monotonic() + 5, ""
            while time.monotonic() < deadline and "second" not in text:
                time.sleep(0.1)
                text = screen_stream.capture_command(command, "=w:", join=())(50) or ""
            self.assertEqual(text.split("\n")[:2], ["first", "second"])
            self.assertIn("first" + " " * 35 + "second", screen_stream.capture_command(command, "=w:")(50))
        finally:
            subprocess.run([*command, "kill-server"], capture_output=True)


class RelayTests(unittest.TestCase):
    def test_the_stream_passes_through_until_the_page_leaves(self):
        page, page_end = socket.socketpair()
        computer, computer_end = socket.socketpair()
        for end in (page, page_end, computer, computer_end):
            self.addCleanup(end.close)
        result = {}
        thread = threading.Thread(target=lambda: result.update(r=relay(page_end, computer_end, b"GET /x\r\n\r\n")))
        thread.start()
        self.assertEqual(computer.recv(100), b"GET /x\r\n\r\n")
        computer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\nevent: full\n")
        computer.sendall(b"data: {}\n\n")
        got = b""
        while b"data: {}\n\n" not in got:
            got += page.recv(4096)
        self.assertTrue(got.startswith(b"HTTP/1.1 200 OK\r\n"))
        self.assertIn(b"event: full\ndata: {}\n\n", got)
        page.close()
        thread.join(5)
        self.assertIsNone(result["r"])

    def test_an_earlier_computer_without_the_stream_is_refused(self):
        page, page_end = socket.socketpair()
        computer, computer_end = socket.socketpair()
        for end in (page, page_end, computer, computer_end):
            self.addCleanup(end.close)
        computer.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\n\r\n{}")
        self.assertEqual(relay(page_end, computer_end, b"GET /x\r\n\r\n")[0], 404)
        page.setblocking(False)
        with self.assertRaises(BlockingIOError):
            page.recv(10)  # nothing was sent to the page: the gateway answers it with JSON


if __name__ == "__main__":
    unittest.main()
