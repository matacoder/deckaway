"""Per-minute load of the models this computer's relay serves: tokens, requests, requests at once.

Only counts are kept (no prompts, no model output, no keys), for a day, in ``local-load.json``.
Tokens of a running answer are counted as its chunks arrive, so a long answer fills the minutes
it ran in, and the final usage corrects the count when it ends.

``LocalNow`` says which local model can be used now and how fast it writes, for the limits line.
"""
from concurrent.futures import ThreadPoolExecutor
import math
import secrets
import threading
import time
from pathlib import Path

from .private_files import read_json, write_json

DAY_MINUTES = 24 * 60
SAVE_EVERY = 15  # seconds; a panel restart loses at most this much of the count
FIELDS = 4  # requests, output tokens, input tokens, peak requests at once


def _count(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0 else None


class Load:
    def __init__(self, directory, clock=time.time):
        self.path = Path(directory) / 'local-load.json'
        self.clock, self.lock = clock, threading.Lock()
        self.active, self.saved = {}, 0.0
        self.buckets = {}
        try:
            kept = read_json(self.path, {})
        except (OSError, ValueError):
            kept = {}  # a broken count starts again; it is only a count
        for row in kept.get('minutes', []) if isinstance(kept, dict) else []:
            if isinstance(row, list) and len(row) == FIELDS + 1 and all(_count(v) is not None for v in row):
                self.buckets[int(row[0])] = [float(v) for v in row[1:]]

    def _bucket(self):
        minute = int(self.clock() // 60)
        return self.buckets.setdefault(minute, [0.0] * FIELDS)

    def _prune(self):
        oldest = int(self.clock() // 60) - DAY_MINUTES
        for minute in [m for m in self.buckets if m <= oldest]:
            del self.buckets[minute]

    def _save(self, force=False):
        if not force and self.clock() - self.saved < SAVE_EVERY:
            return
        self.saved = self.clock()
        self._prune()
        rows = [[m, *values] for m, values in sorted(self.buckets.items())]
        try:
            write_json(self.path, {'minutes': rows})
        except (OSError, ValueError):
            pass  # A count for the page; the request it measures has already been served.

    def begin(self, binding=''):
        token = secrets.token_hex(8)
        with self.lock:
            self.active[token] = {'binding': binding, 'counted': 0}
            bucket = self._bucket()
            bucket[3] = max(bucket[3], len(self.active))
        return token

    def progress(self, token, written):
        with self.lock:
            request = self.active.get(token)
            if request is None or written <= request['counted']:
                return
            self._bucket()[1] += written - request['counted']
            request['counted'] = written
            self._save()

    def end(self, token, result):
        with self.lock:
            request = self.active.pop(token, None)
            if request is None:
                return
            bucket = self._bucket()
            bucket[0] += 1
            output = _count(result.get('output_tokens'))
            if output is not None:
                # The usage is the truth; the count while it ran was an estimate.
                bucket[1] = max(0.0, bucket[1] + output - request['counted'])
            bucket[2] += _count(result.get('input_tokens')) or 0
            self._save(force=True)

    def snapshot(self):
        with self.lock:
            self._prune()
            bindings = {r['binding'] for r in self.active.values() if r['binding']}
            return {
                'minute': int(self.clock() // 60),
                'minutes': [[m, *values] for m, values in sorted(self.buckets.items())],
                'requests': len(self.active), 'bindings': len(bindings),
            }


def live_now(activity):
    """What runs now, from the relay's per-request telemetry files (``LMStudio.status`` activity)."""
    requests = [a for a in activity if a.get('phase') != 'worker']
    leases = [a for a in activity if a.get('phase') == 'worker']
    rate = 0.0
    for sample in requests:
        written, total = _count(sample.get('written', sample.get('chunks'))), _count(sample.get('request_time_seconds'))
        first = _count(sample.get('time_to_first_token_seconds'))
        if written and total is not None and first is not None and total - first > 0.5:
            rate += written / (total - first)
    models = sorted({str(a.get('model', '')) for a in activity if a.get('model')})
    return {
        'requests': len(requests), 'leases': len(leases),
        # A request from another computer carries no session here; each is counted as its own agent.
        'agents': len({a.get('binding') for a in activity if a.get('binding')}) + sum(1 for a in requests if not a.get('binding')),
        'tokens_per_second': round(rate, 1), 'models': models[:8],
    }


CHECK_EVERY = 15  # seconds between checks while a page looks
FRESH = 60  # seconds after which an earlier check no longer says what is so now
STATES = ('generating', 'waiting', 'busy', 'ready', 'unavailable')  # the order in which one model is chosen


def model_key(profile):
    """One model of one computer, whether its profile is saved here or not."""
    descriptor = profile.get('paired_model')
    return tuple(descriptor[part] for part in ('deck', 'instance', 'profile', 'model')) if descriptor else profile['id']


def model_title(profile, used=''):
    """A server of the owner's own holds many models: its name alone does not say which one."""
    if profile.get('managed_release') or profile.get('paired_model'):
        return profile['name']
    models = profile.get('models', [])
    if not used:
        loaded = [model for model in models if model.get('loaded')] or models
        used = loaded[0]['id'] if len(loaded) == 1 else ''
    title = next((model['name'] for model in models if model['id'] == used), used)
    return ' · '.join(part for part in (profile['name'], title) if part)


def known_models(profiles, ask):
    """What each model is called and whether it can be used now; ``ask`` lists the models of the owner's own server."""
    def look(profile):
        if profile.get('managed_release') or profile.get('paired_model'):
            return {'name': model_title(profile), 'available': profile.get('status') == 'online'}
        try:
            models = ask(profile)
        except Exception:  # Any answer of a foreign server; it only means that this one cannot be used.
            models = []
        return {'name': model_title({**profile, 'models': models or profile.get('models', [])}), 'available': bool(models)}

    unique = {}
    for profile in profiles:
        unique.setdefault(model_key(profile), profile)
    if not unique:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(unique)), thread_name_prefix='local-now') as pool:
        return dict(zip(unique, pool.map(look, unique.values())))


def model_row(profile, seen):
    """`profile` as saved, with its activity; `seen` is what the last check said. One of them may be missing."""
    live = live_now((profile or {}).get('activity', []))
    rate = live['tokens_per_second']
    if live['requests']:
        state = 'generating' if rate >= 0.5 else 'waiting'
    elif live['leases']:
        state = 'busy'
    else:
        state = 'ready' if seen and seen['available'] else 'unavailable'
    name = model_title(profile, live['models'][0]) if live['models'] else seen['name'] if seen else profile['name']
    return {'name': name, 'state': state, 'tokens_per_second': rate if state == 'generating' else None}


def current_model(known, profiles):
    """The one model a page shows: the one at work, else one that can be used."""
    current = {model_key(profile): profile for profile in profiles}
    # A model at work is there even before a check has seen it; a profile removed since the check is not.
    keys = [key for key in known if key in current or isinstance(key, tuple)]
    keys += [key for key, profile in current.items() if key not in known and profile.get('activity')]
    rows = [model_row(current.get(key), known.get(key)) for key in keys]
    return min(rows, key=lambda row: (STATES.index(row['state']), -(row['tokens_per_second'] or 0), row['name']), default=None)


class LocalNow:
    """The local model beside the limits. Whether it can be used is checked in the background, only while someone
    looks, and kept in memory; its speed is counted at every request."""

    def __init__(self, check, profiles, clock=time.monotonic):
        self.check, self.profiles, self.clock = check, profiles, clock
        self.lock, self.known, self.checked_at, self.checking = threading.Lock(), {}, None, False

    def state(self):
        with self.lock:
            age = None if self.checked_at is None else self.clock() - self.checked_at
            if not self.checking and (age is None or age > CHECK_EVERY):
                self.checking = True
                threading.Thread(target=self._look, name='local-now', daemon=True).start()
            known = self.known
        return {'checked': age is not None and age <= FRESH, 'model': current_model(known, self.profiles())}

    def _look(self):
        known = {}
        try:
            known = self.check()
        except Exception as error:  # The next check must still be able to start.
            print(f'Local model check: {type(error).__name__}', flush=True)
        with self.lock:
            self.known, self.checked_at, self.checking = known, self.clock(), False
