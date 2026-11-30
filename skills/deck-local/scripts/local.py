#!/usr/bin/env python3
"""Run a noninteractive local worker through DeckAway, from the caller's directory."""
import argparse
from contextlib import contextmanager
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

TASK_LIMIT = 128 * 1024
OUTPUT_LIMIT = 256 * 1024
CONTROL_LIMIT = 512 * 1024
TOKEN = re.compile(r'[0-9a-f]{64}\Z')
IDENTITY = re.compile(r'[0-9a-f]{24}\Z')
ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/+:-]{0,239}\Z')


class WorkerFailure(ValueError):
    pass


class RelayClient:
    def __init__(self, port, token):
        self.port, self.token = port, token

    def request(self, method, path, body=None, *, bearer=None, timeout=36):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        nonce = secrets.token_hex(16)
        try:
            connection.connect()
            socket = connection.sock
            connection.request('GET', '/health/' + nonce)
            with connection.getresponse() as health:
                raw = health.read(4097)
                proof = json.loads(raw) if health.status == 200 and len(raw) <= 4096 else {}
            wanted = hmac.new(self.token.encode(), nonce.encode(), 'sha256').hexdigest()
            received = proof.get('proof') if isinstance(proof, dict) else None
            if (not isinstance(received, str) or not hmac.compare_digest(received, wanted)
                    or connection.sock is not socket):
                raise WorkerFailure('The DeckAway relay could not be verified')
            socket.settimeout(timeout)
            headers = {'Authorization': 'Bearer ' + (self.token if bearer is None else bearer)}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers['Content-Type'] = 'application/json'
            connection.request(method, path, data, headers)
            with connection.getresponse() as result:
                status = result.status
                token = result.getheader('X-DeckAway-Worker-Token')
                raw = result.read(CONTROL_LIMIT + 1)
            if len(raw) > CONTROL_LIMIT:
                raise WorkerFailure('The local worker relay sent an oversized response')
            if status != 200:
                reasons = {400: 'The relay rejected the local worker request',
                           401: 'The local worker lease or relay sign-in expired',
                           404: 'Update DeckAway to use local workers',
                           409: 'The chosen local model is unavailable or changed',
                           503: 'The local worker relay or selected model is unavailable'}
                raise WorkerFailure(reasons.get(status, 'The local worker request failed'))
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise WorkerFailure('The local worker relay returned invalid data')
            return value, token
        except (OSError, UnicodeError, http.client.HTTPException, json.JSONDecodeError):
            raise WorkerFailure('The local worker relay did not respond') from None
        finally:
            connection.close()


def locator():
    locations = [Path.home() / '.config' / 'cc-panel' / 'integrations' / 'model-relay.json']
    if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
        locations.append(Path(os.environ['LOCALAPPDATA']) / 'DeckAway' / 'worker' / 'model-relay.json')
    for path in locations:
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                continue
            if os.name != 'nt' and (info.st_uid != os.getuid() or info.st_mode & 0o077):
                continue
            with path.open('rb') as stream:
                raw = stream.read(4097)
            data = json.loads(raw) if len(raw) <= 4096 else None
            if (isinstance(data, dict) and type(data.get('port')) is int and 1 <= data['port'] <= 65535
                    and isinstance(data.get('token'), str) and TOKEN.fullmatch(data['token'])):
                yield RelayClient(data['port'], data['token'])
        except (OSError, ValueError, UnicodeError):
            continue


def catalog():
    failure = WorkerFailure('Local workers are unavailable. Open DeckAway and configure a managed or paired model')
    for client in locator():
        try:
            rows = client.request('GET', '/workers')[0].get('models')
            if not isinstance(rows, list) or len(rows) > 256 or not all(valid_entry(row) for row in rows):
                raise WorkerFailure('The relay returned an invalid worker model list')
            return client, rows
        except WorkerFailure as error:
            failure = error
    raise failure


def valid_entry(row):
    return (isinstance(row, dict) and isinstance(row.get('id'), str) and IDENTITY.fullmatch(row['id'])
            and isinstance(row.get('model'), str) and ALIAS.fullmatch(row['model'])
            and isinstance(row.get('name'), str) and row['name'].isprintable()
            and row.get('source') in ('managed', 'paired') and type(row.get('context_length')) is int
            and 4 <= row['context_length'] <= 10000000)


def select(rows, profile):
    if profile:
        choices = [row for row in rows if profile in (row['id'], row['name'], row['model'])]
    else:
        managed = [row for row in rows if row['source'] == 'managed']
        choices = managed or rows
    if len(choices) == 1:
        return choices[0]
    if choices:
        raise WorkerFailure('More than one model matches. Run list and use its exact profile ID')
    raise WorkerFailure('No verified model matches. Start a managed model or connect its DeckAway computer')


def harness_executable(name):
    home = Path.home()
    if os.name != 'nt':
        local = home / '.local' / 'bin' / name
        executable = shutil.which(name) or (str(local) if os.access(local, os.X_OK) else None)
        return [executable] if executable else None
    executable = shutil.which(name + '.exe')
    if not executable:
        local = home / '.local' / 'bin' / (name + '.exe')
        executable = str(local) if local.is_file() else None
    if executable:
        return [executable]
    if name == 'pi' and (node := shutil.which('node.exe')) and (launcher := shutil.which('pi.cmd')):
        # Run the installed npm entry point with Node. No shell or .cmd quoting is needed.
        modules = Path(launcher).parent / 'node_modules'
        for vendor in ('@earendil-works', '@mariozechner'):
            package = modules / vendor / 'pi-coding-agent' / 'dist'
            for program in (package / 'bundle' / 'cli.js', package / 'cli.js'):
                if program.is_file():
                    return [node, str(program)]
    return None


def choose_harness(choice):
    for name in ('pi', 'claude') if choice == 'auto' else (choice,):
        if executable := harness_executable(name):
            return name, executable
    raise WorkerFailure('Install Pi or Claude Code in the operating system running this session')


def write_pi_json(path, value):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as stream:
        json.dump(value, stream)


def child_command(name, executable, lane, token, port, scratch, write, bash):
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(('ANTHROPIC_', 'CLAUDE_', 'OPENAI_', 'GEMINI_', 'GOOGLE_API_KEY',
                                          'PI_CODING_', 'AGENT_DECK_LOCAL_TOKEN', 'PANEL_PASSWORD'))
           and key.upper() not in ('TMUX', 'TMUX_PANE', 'CLAUDECODE')}
    alias, context = lane['model'], lane['context_length']
    env.update(DECKAWAY_LOCAL_WORKER='1', NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')
    if name == 'pi':
        write_pi_json(scratch / 'models.json', lane['pi_config'])
        # Pi's usual compaction reserve and recent history exceed this model's context.
        if context <= 16384 + 20000:
            budget = context // 4
            write_pi_json(scratch / 'settings.json', {'compaction': {'reserveTokens': budget, 'keepRecentTokens': budget}})
        env.update(PI_CODING_AGENT_DIR=str(scratch), PI_OFFLINE='1', AGENT_DECK_LOCAL_TOKEN=token)
        tools = ['read', 'grep', 'find', 'ls'] + (['edit', 'write'] if write else []) + (['bash'] if bash else [])
        return executable + ['--print', '--provider', 'agent-deck-local', '--model', alias,
                             '--no-session', '--no-extensions', '--no-skills', '--no-prompt-templates',
                             '--no-themes', '--no-approve', '--tools', ','.join(tools)], env

    base = f"http://127.0.0.1:{port}/workers/{lane['lease']}"
    env.update(ANTHROPIC_AUTH_TOKEN=token, ANTHROPIC_BASE_URL=base, ANTHROPIC_MODEL=alias,
               CLAUDE_CODE_SUBAGENT_MODEL=alias, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
               CLAUDE_CONFIG_DIR=str(scratch), CLAUDE_CODE_DISABLE_BACKGROUND_TASKS='1',
               CLAUDE_CODE_MAX_CONTEXT_TOKENS=str(context), DISABLE_AUTOUPDATER='1',
               ENABLE_TOOL_SEARCH='false')
    for tier in ('FABLE', 'OPUS', 'SONNET', 'HAIKU'):
        env['ANTHROPIC_DEFAULT_' + tier + '_MODEL'] = alias
    tools = ['Read', 'Grep', 'Glob'] + (['Edit', 'Write'] if write else []) + (['Bash'] if bash else [])
    mcp = scratch / 'mcp.json'
    mcp.write_text('{"mcpServers":{}}', encoding='utf-8')
    return executable + ['--print', '--model', alias, '--output-format', 'json',
                         '--no-session-persistence', '--disable-slash-commands', '--setting-sources=',
                         '--strict-mcp-config', '--mcp-config', str(mcp), '--tools', ','.join(tools),
                         '--allowedTools', ','.join(tools), '--permission-mode', 'default'], env


@contextmanager
def windows_job(process):
    import ctypes
    from ctypes import wintypes

    class Limits(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 2), ('flags', wintypes.DWORD), ('min_working', ctypes.c_size_t),
                    ('max_working', ctypes.c_size_t), ('active', wintypes.DWORD), ('affinity', ctypes.c_size_t),
                    ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('limits', Limits), ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise WorkerFailure('Could not create the Windows local worker process job')
    try:
        limits = Extended()
        limits.limits.flags = 0x2000
        if (not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                or not kernel.AssignProcessToJobObject(job, int(process._handle))):
            raise WorkerFailure('Could not isolate the Windows local worker process tree')
        yield
    finally:
        kernel.CloseHandle(job)


@contextmanager
def owned_process(command, env):
    process = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, start_new_session=os.name != 'nt')
    try:
        if os.name == 'nt':
            with windows_job(process):
                yield process
        else:
            yield process
    finally:
        if process.poll() is None:
            if os.name == 'nt':
                process.kill()
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        process.wait()
        process.stdin.close()
        process.stdout.close()


def execute(command, env, task, timeout, heartbeat):
    output = bytearray()
    overflow = threading.Event()

    def send(process):
        try:
            process.stdin.write(task)
            process.stdin.close()
        except (OSError, ValueError):
            pass

    def read(process):
        try:
            while block := os.read(process.stdout.fileno(), 8192):
                room = OUTPUT_LIMIT - len(output)
                output.extend(block[:room])
                if len(block) > room:
                    overflow.set()
        except (OSError, ValueError):
            pass

    deadline = time.monotonic() + timeout
    next_ping = time.monotonic() + 12
    with owned_process(command, env) as process:
        producer = threading.Thread(target=send, args=(process,), daemon=True)
        reader = threading.Thread(target=read, args=(process,), daemon=True)
        producer.start()
        reader.start()
        while process.poll() is None:
            now = time.monotonic()
            if now >= deadline:
                raise WorkerFailure('The local worker reached its time limit')
            if now >= next_ping:
                heartbeat()
                next_ping = now + 12
            time.sleep(0.15)
        reader.join(2)
        return process.returncode, bytes(output), overflow.is_set() or reader.is_alive()


def run(client, row, options):
    if os.environ.get('DECKAWAY_LOCAL_WORKER'):
        raise WorkerFailure('A local worker cannot start a nested worker')
    task = sys.stdin.buffer.read(TASK_LIMIT + 1)
    if not task.strip() or len(task) > TASK_LIMIT:
        raise WorkerFailure('Supply a nonempty task on standard input, up to 128 KiB')
    try:
        task.decode('utf-8')
    except UnicodeError:
        raise WorkerFailure('The local worker task must be UTF-8') from None
    name, executable = choose_harness(options.harness)
    data, token = client.request('POST', '/workers/lease', {
        'id': row['id'], 'model': row['model'], 'timeout': options.timeout,
    })
    lease = data.get('lease')
    if (not valid_entry(data) or data['id'] != row['id'] or data['model'] != row['model']
            or not isinstance(lease, str) or not IDENTITY.fullmatch(lease)
            or not isinstance(token, str) or not TOKEN.fullmatch(token)):
        raise WorkerFailure('The relay returned an invalid worker lease')
    stream_path = '/workers/' + lease

    def heartbeat():
        client.request('POST', stream_path + '/heartbeat', {}, bearer=token, timeout=3)

    try:
        base = f'http://127.0.0.1:{client.port}{stream_path}'
        config = data.get('pi_config')
        providers = config.get('providers') if isinstance(config, dict) else None
        provider = providers.get('agent-deck-local') if isinstance(providers, dict) else None
        if (not isinstance(provider, dict) or len(providers) != 1 or provider.get('baseUrl') != base
                or provider.get('apiKey') != '$' + '{AGENT_DECK_LOCAL_TOKEN}'
                or provider.get('api') != 'anthropic-messages' or not isinstance(provider.get('models'), list)
                or len(provider['models']) != 1 or not isinstance(provider['models'][0], dict)
                or provider['models'][0].get('id') != data['model']):
            raise WorkerFailure('The relay returned an invalid worker configuration')
        with tempfile.TemporaryDirectory(prefix='deckaway-worker-') as directory:
            command, env = child_command(name, executable, data, token, client.port, Path(directory),
                                         options.allow_write, options.allow_bash)
            code, raw, truncated = execute(command, env, task, options.timeout, heartbeat)
        text = raw.decode('utf-8', 'replace')
        text = text.replace(token, '[redacted]').replace(client.token, '[redacted]')
        if name == 'claude' and not truncated:
            try:
                answer = json.loads(text)
                text = answer['result'] if isinstance(answer.get('result'), str) else ''
                if answer.get('is_error') or answer.get('permission_denials'):
                    code = code or 1
            except (ValueError, TypeError, KeyError, AttributeError):
                code = code or 1
        return {'ok': code == 0, 'profile': data['name'], 'id': data['id'], 'model': data['model'],
                'harness': name, 'exit_code': code, 'output': text, 'truncated': truncated}
    finally:
        try:
            client.request('POST', stream_path + '/close', {}, bearer=token, timeout=3)
        except WorkerFailure:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    listing = commands.add_parser('list')
    listing.add_argument('--json', action='store_true')
    work = commands.add_parser('run')
    work.add_argument('--profile')
    work.add_argument('--harness', choices=('auto', 'pi', 'claude'), default='auto')
    work.add_argument('--timeout', type=int, default=600, choices=range(1, 1801), metavar='SECONDS')
    work.add_argument('--allow-write', action='store_true')
    work.add_argument('--allow-bash', action='store_true')
    options = parser.parse_args()
    try:
        if options.action == 'run' and os.environ.get('DECKAWAY_LOCAL_WORKER'):
            raise WorkerFailure('A local worker cannot start a nested worker')
        client, rows = catalog()
        if options.action == 'list':
            if options.json:
                print(json.dumps({'models': rows}))
            else:
                for row in rows:
                    print(f"{row['id']}  {row['name']}  {row['model']}  ({row['source']})")
                if not rows:
                    print('No verified managed or paired local models are available')
            return 0
        result = run(client, select(rows, options.profile), options)
        print(json.dumps(result))
        return 0 if result['ok'] else 1
    except KeyboardInterrupt:
        print(json.dumps({'ok': False, 'error': 'The local worker was cancelled'}))
        return 130
    except (WorkerFailure, OSError) as error:
        reason = str(error) if isinstance(error, WorkerFailure) else f'Local worker failed ({type(error).__name__})'
        print(json.dumps({'ok': False, 'error': reason}))
        return 1


if __name__ == '__main__':
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    if hasattr(signal, 'SIGHUP'):
        signal.signal(signal.SIGHUP, interrupt)
    sys.exit(main())
