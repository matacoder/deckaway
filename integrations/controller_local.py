"""Runs a controller's stage on one of the owner's local models: Claude Code on a lease of the panel's model relay.

A program of its own, started by full path with `python -I` (`wrap`), so neither the project's folder nor this one can
replace a module; it imports only the standard library. It takes the model, keeps the lease while the agent works and
gives it back at the end, after an error and when it is stopped. The exit code says what went wrong with the model
(`controller_judge.py` words it), so that a computer switched off is never taken for bad work. The keys are only in
the agent's environment and are cut out of everything it prints.
"""
from contextlib import ExitStack
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

BUSY = 85
UNAVAILABLE, NO_AGENT, LATE, LOST, BROKEN = 80, 81, 82, 83, 84
LONGEST = 3500  # Under the controller's own limit and the lease's: this program ends first and says why.
PING = 12
HEARTBEAT_TTL = 45  # Same as local_worker. This launcher runs in isolation.
TOOLS = 'Read,Grep,Glob,Edit,Write,Bash'
FOREIGN = ('ANTHROPIC_', 'CLAUDE_', 'OPENAI_', 'GEMINI_', 'GOOGLE_API_KEY', 'AGENT_DECK_LOCAL_TOKEN', 'PANEL_PASSWORD')
CONTROL_LIMIT = 512 * 1024
STOP = {'held': False, 'asked': False}

# These files also run by absolute path with -I. Load only their installed sibling.
if __package__:
    from . import controller_windows as windows
else:
    import importlib.util
    _spec = importlib.util.spec_from_file_location('deckaway_controller_windows', Path(__file__).with_name('controller_windows.py'))
    windows = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(windows)


def wrap(model, argv):
    """The command of a stage for this model, around the one a cloud agent would get."""
    return [windows.python() if windows.native() else sys.executable, '-I', str(Path(__file__).resolve()), model['id'], model['model'], *argv,
            '--tools', TOOLS, '--setting-sources=', '--disable-slash-commands', '--no-session-persistence']


class Failure(Exception):
    def __init__(self, code, words):
        super().__init__(words)
        self.code = code


class Relay:
    def __init__(self, home=None):
        try:
            found = json.loads(((home or Path.home()) / '.config/cc-panel/integrations/model-relay.json').read_text(**windows.text_options()))
            self.port, self.token = int(found['port']), str(found['token'])
        except (OSError, ValueError, KeyError, TypeError):
            raise Failure(UNAVAILABLE, 'The model relay is not running') from None

    def ask(self, method, path, body=None, bearer=None, timeout=60):
        """-> (status, answer, lease key). The relay proves it knows the key before anything is sent to it."""
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        try:
            nonce = secrets.token_hex(16)
            connection.request('GET', '/health/' + nonce)
            verified = connection.sock
            with connection.getresponse() as health:
                proof = json.loads(health.read(4096)).get('proof')
            wanted = hmac.new(self.token.encode(), nonce.encode(), 'sha256').hexdigest()
            if not isinstance(proof, str) or not hmac.compare_digest(proof, wanted) or connection.sock is not verified:
                raise OSError('unverified relay')
            verified.settimeout(timeout)
            connection.request(method, path, None if body is None else json.dumps(body),
                               {'Authorization': 'Bearer ' + (bearer or self.token), 'Content-Type': 'application/json'})
            with connection.getresponse() as answer:
                return answer.status, json.loads(answer.read(CONTROL_LIMIT)), answer.getheader('X-DeckAway-Worker-Token')
        except (ValueError, AttributeError, http.client.HTTPException) as error:
            raise OSError(type(error).__name__) from None
        finally:
            connection.close()


class Lease:
    def __init__(self, relay, identity, alias):
        self.relay, self.identity, self.alias = relay, identity, alias
        try:
            status, given, self.key = relay.ask('POST', '/workers/lease', {'id': identity, 'model': alias, 'timeout': LONGEST, 'alone': True})
        except OSError:
            raise Failure(UNAVAILABLE, 'The model relay did not answer') from None
        if status == 429:
            raise Failure(BUSY, 'The model is busy')
        if status != 200 or not self.key:
            raise Failure(UNAVAILABLE, 'The model is unavailable or busy')
        self.expires = time.monotonic() + HEARTBEAT_TTL
        self.path, self.context = '/workers/' + given['lease'], given['context_length']

    def held(self):
        try:
            started = time.monotonic()
            status = self.relay.ask('POST', self.path + '/heartbeat', {}, self.key,
                                    timeout=min(18, max(0.1, self.expires - started)))[0]
            if status == 429:
                raise Failure(LOST, 'The model was reserved by another worker')
            if status == 200:
                self.expires = started + HEARTBEAT_TTL
            return status == 200
        except OSError:
            return False

    def listed(self):
        """Does the model still answer? The lease outlives a model that was stopped or whose computer went away."""
        try:
            status, answer, _ = self.relay.ask('GET', '/workers')
            return status == 200 and any(row.get('id') == self.identity for row in answer.get('models', []))
        except OSError:
            return False

    def give_back(self):
        try:
            self.relay.ask('POST', self.path + '/close', {}, self.key, timeout=18)
        except OSError:
            pass  # It runs out by itself within a minute.


def environment(lease, scratch, given):
    """The owner's own sign-in and settings stay out; every inner request names this very model, or the relay refuses it."""
    env = {name: value for name, value in given.items() if not name.upper().startswith(FOREIGN) and name not in ('CLAUDECODE', 'TMUX', 'TMUX_PANE')}
    for name in ('NO_PROXY', 'no_proxy'):
        env[name] = ','.join(filter(None, [given.get(name), '127.0.0.1,localhost']))
    env.update(DECKAWAY_LOCAL_WORKER='1', ANTHROPIC_BASE_URL=f'http://127.0.0.1:{lease.relay.port}{lease.path}', ANTHROPIC_AUTH_TOKEN=lease.key,
               ANTHROPIC_MODEL=lease.alias, CLAUDE_CODE_SUBAGENT_MODEL=lease.alias, CLAUDE_CONFIG_DIR=str(scratch),
               CLAUDE_CODE_MAX_CONTEXT_TOKENS=str(lease.context), ENABLE_TOOL_SEARCH='false', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
               CLAUDE_CODE_DISABLE_BACKGROUND_TASKS='1', CLAUDE_CODE_ATTRIBUTION_HEADER='0', DISABLE_AUTOUPDATER='1', API_TIMEOUT_MS='3000000')
    env.update({f'ANTHROPIC_DEFAULT_{tier}_MODEL': lease.alias for tier in ('FABLE', 'OPUS', 'SONNET', 'HAIKU')})
    return env


def pour(source, target, secret, seen=None):
    """Line by line, so the history sees the work as it goes; a key never reaches it."""
    for line in source:
        for key in secret:
            line = line.replace(key, b'[key]')
        target.write(line)
        target.flush()
        if seen is not None and line.startswith(b'{') and b'"result"' in line:
            seen[:] = [line]


def refused(lines):
    """Claude Code tells of a failed request (a prompt too long, a broken stream) in its result."""
    try:
        return bool(lines) and json.loads(lines[-1]).get('is_error') is True
    except (ValueError, AttributeError):
        return False


def stopped(*_):
    if STOP['held']:  # The agent is being started: it can be ended only once its process is known.
        STOP['asked'] = True
        return
    for number in ((signal.SIGTERM,) if windows.native() else (signal.SIGTERM, signal.SIGHUP)):  # The second signal must not cut the cleaning short.
        signal.signal(number, signal.SIG_IGN)
    raise SystemExit(LOST)


def end(process):
    if windows.native():
        return windows.end_local(process)
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def watch(process, lease):
    deadline, ping = time.monotonic() + LONGEST, time.monotonic() + PING
    while process.poll() is None:
        if time.monotonic() >= deadline:
            raise Failure(LATE, 'The model did not finish in time')
        if time.monotonic() >= ping:
            renewed = time.monotonic() < lease.expires and lease.held()
            if time.monotonic() >= lease.expires:
                raise Failure(LOST, 'The connection to the model relay was lost')
            ping = min(lease.expires, time.monotonic() + (PING if renewed else 1))
        time.sleep(0.15)


def work(lease, argv, source=None, out=None, err=None):
    source, out, err = source or sys.stdin.buffer, out or sys.stdout.buffer, err or sys.stderr.buffer
    results, secret = [], (lease.key.encode(), lease.relay.token.encode())
    with tempfile.TemporaryDirectory(prefix='deckaway-local-', ignore_cleanup_errors=True) as scratch, ExitStack() as cleanup:
        STOP['held'] = True
        if windows.native():
            process = cleanup.enter_context(windows.local_process(argv, environment(lease, scratch, os.environ), source, scratch))
        else:
            process = subprocess.Popen(argv, env=environment(lease, scratch, os.environ), stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        readers = [threading.Thread(target=pour, args=(process.stdout, out, secret, results), daemon=True),
                   threading.Thread(target=pour, args=(process.stderr, err, secret), daemon=True)]
        for reader in readers:
            reader.start()
        try:
            STOP['held'] = False
            if STOP['asked']:
                stopped()
            watch(process, lease)
        finally:
            end(process)
            for reader in readers:
                reader.join(3)
    if process.returncode == 0 and not refused(results):
        return 0
    # The agent often gives up before the next ping: a panel restarted meanwhile is not the model's failure.
    if not lease.held():
        raise Failure(LOST, 'The connection to the model relay was lost')
    if not lease.listed():
        raise Failure(UNAVAILABLE, 'The model stopped answering')
    return BROKEN


def main(argv):
    identity, alias, *command = argv
    try:
        program = windows.program('claude') if windows.native() else shutil.which(command[0])
        if not program:
            raise Failure(NO_AGENT, 'Claude Code is not installed on this computer')
        lease = Lease(Relay(), identity, alias)
        try:
            return work(lease, [program, *command[1:]])
        finally:
            lease.give_back()
    except Failure as failure:
        print(failure, file=sys.stderr, flush=True)
        return failure.code


if __name__ == '__main__':
    windows.speak_utf8()
    signal.signal(signal.SIGTERM, stopped)
    if not windows.native():
        signal.signal(signal.SIGHUP, stopped)
    sys.exit(main(sys.argv[1:]))
