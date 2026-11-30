"""When a session last showed something new, without the redraw a resize causes.

tmux counts any output as activity, and an agent redraws its whole screen when its window changes size,
which happens whenever a terminal attaches somewhere (a phone, another tab, a page coming back). Pages
read activity as "working", so every attach looked like a short burst of work that had just finished.
Some TUIs (such as Antigravity CLI) also emit invisible terminal-mode sequences every couple of seconds
while idle; for those, a bumped tmux timestamp counts only when the visible screen actually changed.
A restart the panel makes by itself (integrations/upkeep.py) is held the same way.
"""
import hashlib
import threading

# A redraw follows the resize within moments, but a scan may land between the two.
REDRAW_GRACE = 3


class Activity:
    def __init__(self):
        self.lock = threading.Lock()
        self.seen = {}  # (name, created) -> {'size', 'shown', 'until', ...}

    def shown(self, key, size, activity, now, screen=None):
        """The activity to report: tmux's own, unless it came from a resize or invisible keepalive output."""
        with self.lock:
            seen = self.seen.get(key)
            if seen is None:
                if screen is None:
                    self.seen[key] = {'size': size, 'shown': activity, 'until': 0}
                    return activity
            elif size != seen['size']:
                seen.update(size=size, until=now + REDRAW_GRACE, raw=activity, screen=None)
                return seen['shown']
            elif screen is None:
                if activity > seen['shown'] and activity > seen['until']:
                    seen['shown'] = activity
                return seen['shown']
            elif activity <= seen.get('raw', seen['shown']) or activity <= seen['until']:
                return seen['shown']
        # Capture outside self.lock: tmux calls must not stall other sessions' polls.
        digest = hashlib.sha256(screen().encode('utf-8', 'replace')).hexdigest()
        with self.lock:
            seen = self.seen.get(key)
            if seen is None:
                self.seen[key] = {'size': size, 'shown': activity, 'until': 0, 'raw': activity, 'screen': digest}
                return activity
            if size != seen['size'] or activity <= seen['until']:
                return seen['shown']
            seen['raw'] = max(seen.get('raw', 0), activity)
            if seen.get('screen') is None:
                seen['screen'] = digest
            elif digest != seen['screen']:
                seen['screen'] = digest
                if activity > seen['shown']:
                    seen['shown'] = activity
            return seen['shown']

    def observed(self, key, size, created, now, screen):
        """Observe output when the multiplexer only reports the session's creation time."""
        with self.lock:
            seen = self.seen.setdefault(key, {'size': size, 'shown': created, 'until': 0, 'screen': None})
            if seen['size'] != size:
                seen.update(size=size, until=now + REDRAW_GRACE, screen=None)
            if now <= seen['until'] or now - seen.get('sampled', 0) < 1:
                return seen['shown']
            seen['sampled'] = now
        text = screen()
        digest = hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest() if text else None
        with self.lock:
            if digest is None or self.seen.get(key) is not seen or seen['size'] != size or now <= seen['until']:
                return seen['shown']
            if seen['sampled'] == now:
                if seen['screen'] is not None and seen['screen'] != digest:
                    seen['shown'] = int(now)
                seen['screen'] = digest
            return seen['shown']

    def hold(self, key, until):
        """Activity up to `until` is not shown: the redraw of an agent the panel itself restarts or stops."""
        with self.lock:
            if key in self.seen:
                self.seen[key]['until'] = max(self.seen[key]['until'], until)
                self.seen[key]['screen'] = None

    def forget(self, live):
        with self.lock:
            self.seen = {key: value for key, value in self.seen.items() if key in live}
