"""Loopback relay leases for noninteractive local model workers."""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time

from .pi import model_config
from .relay import IDENTITY, paired_model_descriptor, private_write

MAX_WORKERS = 8
MAX_RUNTIME = 3600  # A stage of a controller; the skill's own workers ask for at most half of it.
HEARTBEAT_TTL = 45
TOKEN = re.compile(r'[0-9a-f]{64}\Z')
ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/+:-]{0,239}\Z')


class WorkerError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def candidate(profile):
    """Return only verified, leaseable metadata, never a profile credential or endpoint."""
    if not isinstance(profile, dict):
        return None
    paired = profile.get('paired_model')
    if paired:
        paired = paired_model_descriptor(paired)
        identity = hashlib.sha256(('deckaway-paired:' + json.dumps(paired, sort_keys=True)).encode()).hexdigest()[:24]
        if profile.get('id') not in ('', identity) or profile.get('url') or profile.get('key'):
            return None
        source = 'paired'
    elif profile.get('managed_release'):
        identity, source = profile.get('id'), 'managed'
    else:
        return None
    name = profile.get('name')
    models = profile.get('models')
    if (not isinstance(identity, str) or not IDENTITY.fullmatch(identity)
            or not isinstance(name, str) or not 1 <= len(name) <= 240 or not name.isprintable()
            or not isinstance(models, list) or len(models) != 1 or not isinstance(models[0], dict)):
        return None
    model = models[0]
    alias, context = model.get('id'), model.get('context_length')
    if (not isinstance(alias, str) or not ALIAS.fullmatch(alias) or model.get('tool_tested') is not True
            or type(context) is not int or not 4 <= context <= 10000000
            or (paired and alias != paired['model'])):
        return None
    return {'id': identity, 'name': name, 'source': source, 'model': alias, 'context_length': context}


def profile_scope(profile):
    return tuple(profile.get(key) for key in ('id', 'url', 'managed_release', 'paired_model', 'key'))


class Workers:
    def __init__(self, directory, profiles, catalog, resolve, claim, clock=time.monotonic):
        self.directory, self.profiles = directory, profiles
        self.catalog, self.resolve, self.claim = catalog, resolve, claim
        self.clock = clock
        self.lock = threading.RLock()
        self.leases = {}
        self.exclusive = None
        self.capacity = threading.BoundedSemaphore(MAX_WORKERS)
        self.stopped = threading.Event()

    def _available(self):
        rows = {}
        for profile in self.catalog():
            try:
                if entry := candidate(profile):
                    rows.setdefault(entry['id'], (entry, profile))
            except ValueError:
                continue
        return rows

    def list(self):
        return {'models': [entry for entry, _ in self._available().values()]}

    def _tracker(self, lease):
        return self.directory / 'live-requests' / f'worker-{lease}.json'

    def _publish(self, lease, record):
        try:
            private_write(self._tracker(lease), {
                'profile': record['entry']['id'], 'model': record['entry']['model'],
                'phase': 'worker', 'binding': lease, 'chunks': 0,
                'updated_at': time.time(), 'request_time_seconds': self.clock() - record['started'],
            })
        except (OSError, ValueError):
            pass  # This file is display telemetry; the live claim is the authority.

    def acquire(self, payload, port):
        identity, alias, timeout = (payload.get(key) for key in ('id', 'model', 'timeout'))
        if (not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or not isinstance(alias, str)
                or type(timeout) is not int or not 1 <= timeout <= MAX_RUNTIME):
            raise WorkerError(400, 'Invalid local worker model or timeout')
        if not self.capacity.acquire(blocking=False):
            raise WorkerError(429 if payload.get('alone') is True else 503, 'Too many local workers are running')
        claim, entered, registered = None, False, False
        try:
            selected = self._available().get(identity)
            if selected is None or selected[0]['model'] != alias:
                raise WorkerError(409, 'The selected worker model is no longer available')
            entry, source = selected
            profile = self.resolve(source) if self.resolve else source
            resolved = candidate(profile)
            if (not isinstance(profile, dict) or profile.get('id') != identity
                    or profile.get('paired_model') != source.get('paired_model')
                    or profile.get('managed_release') != source.get('managed_release')
                    or not resolved or any(resolved[key] != entry[key] for key in ('id', 'source', 'model', 'context_length'))
                    or profile_scope(self.profiles.get(identity)) != profile_scope(profile)):
                raise WorkerError(409, 'The selected worker model changed')
            entry = resolved
            alone = payload.get('alone') is True
            claim = (self.exclusive if alone and self.exclusive else self.claim)(profile)
            renew = claim.__enter__()
            entered = True
            lease, token = secrets.token_hex(12), secrets.token_hex(32)
            started = self.clock()
            record = {'renew': renew if alone and self.exclusive else None, 'entry': entry, 'scope': profile_scope(profile),
                      'token': hashlib.sha256(token.encode()).digest(), 'claim': claim, 'started': started,
                      'deadline': started + timeout, 'expires': min(started + timeout, started + HEARTBEAT_TTL)}
            with self.lock:
                if alone and any(row['entry']['id'] == identity for row in self.leases.values()):
                    raise WorkerError(429, 'Model busy')
                if self.stopped.is_set():
                    raise WorkerError(503, 'The local worker relay is closing')
                self._publish(lease, record)
                self.leases[lease] = record
                registered = True
            base = f'http://127.0.0.1:{port}/workers/{lease}'
            return {**entry, 'lease': lease, 'pi_config': model_config(base, alias, entry['context_length'])}, token
        except WorkerError:
            raise
        except (ValueError, OSError):
            raise WorkerError(503, 'The selected worker model could not be claimed') from None
        finally:
            if not registered:
                try:
                    if entered:
                        claim.__exit__(None, None, None)
                finally:
                    self.capacity.release()

    def _dispose(self, lease, record):
        try:
            self._tracker(lease).unlink(missing_ok=True)
        except OSError:
            pass
        try:
            record['claim'].__exit__(None, None, None)
        finally:
            self.capacity.release()

    def _authorized(self, lease, token):
        record = self.leases.get(lease)
        if (not record or record['expires'] <= self.clock() or not TOKEN.fullmatch(token)
                or not hmac.compare_digest(hashlib.sha256(token.encode()).digest(), record['token'])):
            raise WorkerError(401, 'The local worker lease is invalid or expired')
        return record

    def model(self, lease, token):
        with self.lock:
            record = self._authorized(lease, token)
            profile = self.profiles.get(record['entry']['id'])
            current = candidate(profile)
            if (profile_scope(profile) != record['scope'] or not current
                    or current['model'] != record['entry']['model']):
                raise WorkerError(409, 'The leased worker model changed')
            return profile, record['entry']['model']

    def heartbeat(self, lease, token):
        with self.lock:
            record = self._authorized(lease, token)
            renew = record['renew']
        if renew:
            renew()
        with self.lock:
            record = self._authorized(lease, token)
            record['expires'] = min(record['deadline'], self.clock() + HEARTBEAT_TTL)
            self._publish(lease, record)

    def release(self, lease, token):
        with self.lock:
            record = self._authorized(lease, token)
            del self.leases[lease]
        self._dispose(lease, record)

    def expire(self, closing=False):
        with self.lock:
            now = self.clock()
            expired = {lease: record for lease, record in self.leases.items() if closing or record['expires'] <= now}
            for lease in expired:
                del self.leases[lease]
        for lease, record in expired.items():
            self._dispose(lease, record)

    def reap(self):
        while not self.stopped.wait(2):
            self.expire()

    def close(self):
        self.stopped.set()
        self.expire(closing=True)
