"""Loopback-only Anthropic pass-through and text-free per-request measurements."""
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
import errno
import hmac
import http.client
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit

from .private_files import read_json, write_json  # noqa: F401 (read_json: imported from here by pi and session_hook)

# Large local prompts can take several minutes to prefill before the first token.
UPSTREAM_IDLE_TIMEOUT = 600
UPSTREAM_CONNECT_TIMEOUT = 4
QWEN38_MODELS = ('qwen/qwen3.8-27b', 'qwen3.8-27b-heretic-abliterated-uncensored')
MODEL_REQUEST_LIMIT = 16 * 1024 * 1024
MODEL_PATHS = {'/v1/messages': '/api/model_messages', '/v1/messages/count_tokens': '/api/model_count_tokens'}

IDENTITY = re.compile(r'^[0-9a-f]{24}$')
_lock = threading.RLock()


class PairedModelError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def paired_model_descriptor(value):
    fields = {'deck', 'instance', 'profile', 'model'}
    if (not isinstance(value, dict) or value.keys() != fields
            or any(not isinstance(value[k], str) or not IDENTITY.fullmatch(value[k])
                   for k in ('deck', 'instance', 'profile'))
            or not isinstance(value['model'], str) or not 1 <= len(value['model']) <= 240
            or not value['model'].isprintable()):
        raise ValueError('Invalid paired model identity')
    return dict(value)


def model_headers(headers=None):
    incoming = {key.lower(): value for key, value in (headers or {}).items()}
    safe = {'Content-Type': 'application/json', 'Accept': 'text/event-stream, application/json'}
    for key in ('anthropic-version', 'anthropic-beta'):
        value = incoming.get(key)
        if isinstance(value, str) and 0 < len(value) <= 4096 and all(32 <= ord(c) < 127 for c in value):
            safe[key] = value
    return safe


def send_model_error(handler, status, message, response_headers=None):
    body = json.dumps({'type': 'error', 'error': {'type': 'api_error', 'message': message}}).encode()
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Connection', 'close')
    handler.send_header('Cache-Control', 'no-store')
    for key, value in (response_headers or {}).items():
        handler.send_header(key, value)
    handler.end_headers()
    handler.close_connection = True
    handler.wfile.write(body)


def private_write(path, data):
    path = Path(path)
    # These folders hold keys of model services and are this module's own, so they may be tightened.
    if path.parent.is_symlink():
        raise ValueError(f'{path.parent} is a symbolic link; remove it and retry')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    write_json(path, data)


class Bindings:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / 'model-bindings.json'

    def create(self, profile, model):
        identity = secrets.token_hex(12)
        with _lock:
            data = read_json(self.path, {})
            if len(data) >= 2000:
                raise ValueError('Too many saved model sessions')
            binding = {'profile': profile['id'], 'url': profile['url'], 'model': model}
            if 'paired_model' in profile:
                paired = paired_model_descriptor(profile['paired_model'])
                if profile['url'] or paired['model'] != model:
                    raise ValueError('The session model does not match the paired profile')
                binding['paired_model'] = paired
            data[identity] = binding
            private_write(self.path, data)
        return identity

    @staticmethod
    def matches(binding, profile):
        return (binding.get('profile') == profile.get('id') and binding.get('url') == profile.get('url')
                and binding.get('paired_model') == profile.get('paired_model'))

    def prune(self, references):
        with _lock:
            data = read_json(self.path, {})
            kept = {key:value for key,value in data.items() if key in references}
            if kept != data:
                private_write(self.path, kept)

    def get(self, identity):
        if not isinstance(identity, str) or not IDENTITY.fullmatch(identity):
            raise ValueError('Invalid model session')
        with _lock:
            item = read_json(self.path, {}).get(identity)
        if not item:
            raise ValueError('Model session not found')
        return item

    def remove(self, identity):
        with _lock:
            data = read_json(self.path, {})
            data.pop(identity, None)
            private_write(self.path, data)


def hung_up(sock):
    timeout = sock.gettimeout()
    sock.settimeout(0)
    try:
        return sock.recv(1, socket.MSG_PEEK) == b''
    except BlockingIOError:
        return False
    except OSError:
        return True
    finally:
        sock.settimeout(timeout)


def connect_verified(connection, verify):
    """Connect, then prove who listens before anything is sent. The proof takes seconds on a busy Windows computer,
    and a server may drop a silent connection meanwhile (Seppia after 5 s): then connect and prove again."""
    for _ in range(3):
        connection.connect()
        verify(connection.sock)
        if not hung_up(connection.sock):
            return
        connection.close()
    raise ConnectionAbortedError('The model server closed the connection before the request')


CHARACTERS_PER_TOKEN = 4  # English and code; Russian has fewer, so a live count is rather low than high


class Measurements:
    def __init__(self, started):
        self.started, self.first = started, None
        self.usage, self.buffer = {}, b''
        self.phase, self.chunks, self.characters = 'waiting', 0, 0

    def event(self, data):
        if not isinstance(data, dict):
            return
        if data.get('type') == 'content_block_delta':
            delta = data.get('delta', {})
            if isinstance(delta, dict) and any(delta.get(k) for k in ('text', 'thinking', 'partial_json')):
                self.chunks += 1
                self.characters += sum(len(delta[k]) for k in ('text', 'thinking', 'partial_json') if isinstance(delta.get(k), str))
                self.phase = 'thinking' if delta.get('thinking') else 'tool' if delta.get('partial_json') else 'generating'
                if self.first is None:
                    self.first = time.monotonic()
        usage = data.get('usage') or data.get('message', {}).get('usage')
        if isinstance(usage, dict):
            for key, value in usage.items():
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                    self.usage[key] = value

    def feed(self, chunk):
        self.buffer += chunk
        if len(self.buffer) > 1024 * 1024:
            self.buffer = b''
            return
        while b'\n' in self.buffer:
            line, self.buffer = self.buffer.split(b'\n', 1)
            if line.startswith(b'data:'):
                try:
                    self.event(json.loads(line[5:].strip()))
                except (ValueError, UnicodeError, AttributeError):
                    pass

    @property
    def written(self):
        """Tokens so far, until the usage tells: an engine that drafts (Seppia) sends many tokens in one chunk."""
        return max(self.chunks, self.characters // CHARACTERS_PER_TOKEN)

    def result(self):
        now = time.monotonic()
        result = {'request_time_seconds': now-self.started}
        for key in ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'):
            if key in self.usage:
                result[key] = self.usage[key]
        if self.first is not None:
            result['time_to_first_token_seconds'] = self.first-self.started
            tokens = self.usage.get('output_tokens', 0)
            duration = now-self.first
            if tokens > 1 and duration > 0:
                result['tokens_per_second'] = (tokens-1)/duration
        return result


def normalize_system_messages(payload):
    """Fold Claude's mid-conversation system instructions into one leading prompt.

    Strict local chat templates reject system roles after the first turn.
    Keep tool calls/results and all ordinary conversation turns intact.
    """
    messages = payload.get('messages')
    if not isinstance(messages, list) or not any(
        isinstance(message, dict) and message.get('role') == 'system'
        for message in messages
    ):
        return payload

    def text(content):
        if isinstance(content, str):
            return content
        if isinstance(content, list) and all(
            isinstance(block, dict) and block.get('type') == 'text'
            and isinstance(block.get('text'), str) for block in content
        ):
            return '\n\n'.join(block['text'] for block in content)
        raise ValueError('Unsupported local system message content')

    instructions = []
    if payload.get('system'):
        instructions.append(text(payload['system']))
    turns = []
    for message in messages:
        if isinstance(message, dict) and message.get('role') == 'system':
            instructions.append(text(message.get('content')))
        else:
            turns.append(message)
    return {**payload, 'system': '\n\n'.join(instructions), 'messages': turns}


def normalize_managed_effort(payload, profile):
    # Claude sends Anthropic's "high"; the pinned Qwen3.8 templates expose "xhigh" above "medium".
    config = payload.get('output_config')
    if ((profile.get('managed_release') or profile.get('paired_model')) and payload.get('model') in QWEN38_MODELS
            and isinstance(config, dict) and config.get('effort') in ('high', 'max')):
        return {**payload, 'output_config': {**config, 'effort': 'xhigh'}}
    return payload


class LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer's reverse DNS lookup can block launchd startup on macOS.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Relay:
    def __init__(self, directory, profiles, claim=lambda profile: nullcontext(), open_remote=None,
                 worker_profiles=None, worker_resolve=None, limits=None):
        self.directory, self.profiles = Path(directory), profiles
        self.limits = limits  # The day's plan over the owner's subscriptions, for the deck-limits skill.
        self.claim, self.open_remote = claim, open_remote
        self.bindings = Bindings(directory)
        self.config = self.directory / 'model-relay.json'
        self.server = None
        self.slots = threading.BoundedSemaphore(16)
        from .local_load import Load
        self.load = Load(self.directory)
        self.workers = None
        if worker_profiles is not None:
            from .local_worker import Workers
            self.workers = Workers(self.directory, profiles, worker_profiles, worker_resolve, claim)

    @contextmanager
    def _open(self, profile, path, payload, headers):
        claim = self.claim(profile)
        try:
            verify = claim.__enter__()
        except ValueError:
            raise PairedModelError(503, 'This local model is unavailable; check Local models in DeckAway Settings') from None
        try:
            if 'paired_model' in profile:
                descriptor = paired_model_descriptor(profile['paired_model'])
                if profile.get('url') or profile.get('key') or descriptor['model'] != payload['model']:
                    raise PairedModelError(409, 'The saved paired model identity has changed')
                if self.open_remote is None:
                    raise PairedModelError(503, 'Paired model connections are unavailable on this computer')
                with self.open_remote(descriptor, path, payload, headers, timeout=UPSTREAM_IDLE_TIMEOUT) as response:
                    yield response
                return

            # A managed listener is checked again on the connected socket before sending a prompt.
            upstream = urlsplit(profile['url'])
            klass = http.client.HTTPSConnection if upstream.scheme == 'https' else http.client.HTTPConnection
            connection = klass(upstream.hostname, upstream.port, timeout=min(UPSTREAM_IDLE_TIMEOUT, UPSTREAM_CONNECT_TIMEOUT))
            try:
                if verify is None:
                    connection.connect()
                else:
                    try:
                        connect_verified(connection, verify)
                    except ValueError:
                        raise PairedModelError(503, 'This local model is unavailable; check Local models in DeckAway Settings') from None
                connection.sock.settimeout(UPSTREAM_IDLE_TIMEOUT)
                if profile.get('key'):
                    headers = {**headers, 'Authorization': 'Bearer ' + profile['key'], 'x-api-key': profile['key']}
                connection.request('POST', upstream.path.rstrip('/') + path, json.dumps(payload).encode(), headers)
                with connection.getresponse() as response:
                    yield response
            finally:
                connection.close()
        finally:
            claim.__exit__(None, None, None)

    def forward(self, handler, profile, model, path, payload, headers=None, binding_id='', response_headers=None):
        def error(status, message):
            return send_model_error(handler, status, message, response_headers)

        if path not in MODEL_PATHS or not isinstance(payload, dict) or payload.get('model') != model:
            return error(400, 'Model does not match the saved session')
        if not self.slots.acquire(blocking=False):
            return error(503, 'Too many concurrent model requests')
        headers_sent = streaming = False
        live_path = load_token = None
        try:
            try:
                body = normalize_managed_effort(normalize_system_messages(payload), profile)
            except ValueError:
                return error(400, 'Unsupported local system message content')
            measurement = Measurements(time.monotonic())
            if path == '/v1/messages':
                live_path = self.directory / 'live-requests' / (secrets.token_hex(12) + '.json')
                load_token = self.load.begin(binding_id)

            def publish():
                if live_path:
                    try:
                        private_write(live_path, dict(measurement.result(), profile=profile['id'], model=model,
                                                      binding=binding_id, phase=measurement.phase,
                                                      chunks=measurement.chunks, written=measurement.written,
                                                      updated_at=time.time()))
                    except (OSError, ValueError):
                        pass

            publish()
            with self._open(profile, path, body, model_headers(headers)) as response:
                if 300 <= response.status < 400:
                    return error(502, 'Model server redirects are not supported')
                handler.send_response(response.status)
                content_type = response.getheader('Content-Type', 'application/json')
                handler.send_header('Content-Type', content_type)
                handler.send_header('Cache-Control', 'no-store')
                handler.send_header('Connection', 'close')
                for key, value in (response_headers or {}).items():
                    handler.send_header(key, value)
                handler.end_headers()
                headers_sent = handler.close_connection = True
                streaming = 'text/event-stream' in content_type
                collected = bytearray()
                last_publish = 0
                while chunk := response.read1(8192):
                    handler.wfile.write(chunk)
                    handler.wfile.flush()
                    if streaming:
                        measurement.feed(chunk)
                        if time.monotonic() - last_publish >= 0.25:
                            publish()
                            if load_token:
                                self.load.progress(load_token, measurement.written)
                            last_publish = time.monotonic()
                    elif len(collected) < 1024 * 1024:
                        collected.extend(chunk)
                if not streaming:
                    try:
                        measurement.event(json.loads(collected))
                    except (ValueError, AttributeError):
                        pass
                if response.status == 200 and path == '/v1/messages':
                    self.profiles.record(profile['id'], model, measurement.result())
        except (ValueError, KeyError, TypeError, OSError, http.client.HTTPException) as failure:
            if headers_sent and streaming:
                try:
                    handler.wfile.write(b'event: error\ndata: {"type":"error","error":{"type":"api_error","message":"Local model stream interrupted; check model load, context size and server queue."}}\n\n')
                    handler.wfile.flush()
                except OSError:
                    pass
            elif not headers_sent:
                if isinstance(failure, PairedModelError):
                    return error(failure.status, str(failure))
                return error(502, 'Local model server did not respond; check that the saved server is reachable')
        finally:
            if load_token:
                self.load.end(load_token, measurement.result())
            if live_path:
                try:
                    live_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self.slots.release()

    def start(self):
        with _lock:
            if self.server:
                return
            old = read_json(self.config, {})
            token = old.get('token') or secrets.token_hex(32)
            port = old.get('port', 0)
            if not isinstance(port, int) or not 0 <= port <= 65535:
                raise ValueError('Invalid model relay port')
            relay = self

            class Handler(BaseHTTPRequestHandler):
                protocol_version = 'HTTP/1.1'

                def setup(self):
                    super().setup()
                    self.connection.settimeout(30)

                def log_message(self, *args):
                    pass

                def error(self, status, message):
                    send_model_error(self, status, message)

                def reply(self, value, secret=None):
                    body = json.dumps(value).encode()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('Cache-Control', 'no-store')
                    if secret:
                        self.send_header('X-DeckAway-Worker-Token', secret)
                    self.end_headers()
                    self.wfile.write(body)

                def bearer(self):
                    authorization = self.headers.get('Authorization', '')
                    return (authorization.removeprefix('Bearer ') if authorization.startswith('Bearer ')
                            else self.headers.get('x-api-key', ''))

                def relay_authorized(self):
                    return hmac.compare_digest(self.bearer().encode(), token.encode())

                def payload(self, limit):
                    try:
                        length = int(self.headers.get('Content-Length', '-1'))
                    except ValueError:
                        length = -1
                    if not 0 <= length <= limit:
                        self.error(413, 'Model request too large or missing length')
                        return None
                    try:
                        body = self.rfile.read(length)
                        if len(body) != length:
                            self.error(400, 'Incomplete model request')
                            return None
                        parsed = json.loads(body)
                        if not isinstance(parsed, dict):
                            raise ValueError
                        return parsed
                    except (OSError, ValueError):
                        self.error(400, 'Invalid model request')
                        return None

                def do_GET(self):
                    if self.path == '/limits' and relay.limits is not None:
                        if not self.relay_authorized():
                            return self.error(401, 'Model relay authentication required')
                        try:
                            return self.reply(relay.limits())
                        except (ValueError, OSError):
                            return self.error(503, 'Limits are unavailable')
                    if self.path == '/workers' and relay.workers is not None:
                        if not self.relay_authorized():
                            return self.error(401, 'Model relay authentication required')
                        try:
                            return self.reply(relay.workers.list())
                        except (ValueError, OSError):
                            return self.error(503, 'The local worker model catalog is unavailable')
                    match = re.fullmatch(r'/health/([0-9a-f]{32})', self.path)
                    if not match:
                        return self.error(404, 'Unknown endpoint')
                    proof = hmac.new(token.encode(), match[1].encode(), 'sha256').hexdigest()
                    body = json.dumps({'proof':proof}).encode()
                    self.send_response(200)
                    self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length',str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def worker_post(self, match):
                    from .local_worker import WorkerError
                    if relay.workers is None:
                        return self.error(404, 'Local workers are unavailable')
                    try:
                        if self.path == '/workers/lease':
                            if not self.relay_authorized():
                                return self.error(401, 'Model relay authentication required')
                            payload = self.payload(4096)
                            if payload is not None:
                                result, secret = relay.workers.acquire(payload, relay.server.server_port)
                                return self.reply(result, secret)
                            return
                        lease, operation = match.groups()
                        bearer = self.bearer()
                        if operation in ('heartbeat', 'close'):
                            if self.payload(128) is None:
                                return
                            control = relay.workers.heartbeat if operation == 'heartbeat' else relay.workers.release
                            control(lease, bearer)
                            return self.reply({'ok': True})
                        profile, model = relay.workers.model(lease, bearer)
                        payload = self.payload(MODEL_REQUEST_LIMIT)
                        if payload is not None:
                            profile, model = relay.workers.model(lease, bearer)
                            return relay.forward(self, profile, model, '/' + operation, payload, self.headers, lease)
                    except WorkerError as failure:
                        return self.error(failure.status, str(failure))
                    except (ValueError, OSError):
                        return self.error(503, 'The local worker model is unavailable')

                def do_POST(self):
                    path = urlsplit(self.path).path
                    worker = re.fullmatch(r'/workers/([0-9a-f]{24})/(heartbeat|close|v1/messages(?:/count_tokens)?)', path)
                    if self.path == '/workers/lease' or worker:
                        return self.worker_post(worker)
                    if not self.relay_authorized():
                        return self.error(401, 'Model relay authentication required')
                    match = re.fullmatch(r'/providers/([0-9a-f]{24})(/v1/messages(?:/count_tokens)?)', path)
                    if not match:
                        return self.error(404, 'Unknown model relay endpoint')
                    payload = self.payload(MODEL_REQUEST_LIMIT)
                    if payload is None:
                        return
                    try:
                        binding = relay.bindings.get(match[1])
                        profile = relay.profiles.get(binding['profile'])
                    except (ValueError, KeyError):
                        return self.error(404, 'Saved model session is unavailable')
                    if not relay.bindings.matches(binding, profile):
                        return self.error(409, 'Saved session server differs from the current profile')
                    relay.forward(self, profile, binding['model'], match[2], payload, self.headers, match[1])

            try:
                server = LoopbackHTTPServer(('127.0.0.1',port),Handler)
            except OSError as error:
                if error.errno != errno.EADDRINUSE or not port:
                    raise
                # Another process took the saved port; pick a free one and persist it below.
                server = LoopbackHTTPServer(('127.0.0.1',0),Handler)
            server.daemon_threads = True
            server.block_on_close = False
            try:
                private_write(self.config, {'port':server.server_port,'token':token})
            except Exception:
                server.server_close()
                raise
            self.server = server
            threading.Thread(target=server.serve_forever,daemon=True,name='model-relay').start()
            if self.workers is not None:
                threading.Thread(target=self.workers.reap, daemon=True, name='deckaway-local-worker-leases').start()

    def close(self):
        if self.workers is not None:
            self.workers.close()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
