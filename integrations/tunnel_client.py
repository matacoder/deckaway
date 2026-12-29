"""This computer's links to the servers it joined by code (`tunnel.py` explains the protocol).

Each link keeps IDLE connections waiting; when the server takes one, another is dialled at once, so a server
always finds one ready. `via` dials another address (an entry point inside the country, a forwarder) while TLS
still checks the server's own name. A refused link (the server forgot this computer) stops and says so.
"""
import base64
import http.client
import ipaddress
import json
import os
import re
import secrets
import select
import socket
import ssl
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from .private_files import read_json, write_private
from .tunnel import OPEN, PING, READY, SECRET, TUNNEL_ID

IDLE = 4               # Connections kept waiting per server.
MAX_LINKS = 48         # Waiting and busy together per server: terminals hold theirs.
PING_EVERY = 20
MAX_SERVERS = 8
CODE_PREFIX = 'deckaway1.'
BACKOFF = (1, 2, 5, 10, 30, 60)


class Refused(ValueError):
    """The server answered and does not know this computer any more."""


def server_url(raw):
    """https with a host name (the certificate is checked), or plain http to a private or Tailscale IPv4."""
    if not isinstance(raw, str):
        raise ValueError('Invalid server address')
    parsed = urlsplit(raw.strip())
    try:
        port = parsed.port
    except ValueError:
        raise ValueError('Invalid server address') from None
    host = parsed.hostname or ''
    if (parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/')
            or not re.fullmatch(r'[A-Za-z0-9.-]{1,253}', host)):
        raise ValueError('Invalid server address')
    if parsed.scheme == 'http':
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            raise ValueError('A server by name must be reached over https') from None
        if address.version != 4 or address.is_global or address.is_multicast or address.is_unspecified:
            raise ValueError('Plain http is only for a private or Tailscale address')
    elif parsed.scheme != 'https':
        raise ValueError('Invalid server address')
    return f'{parsed.scheme}://{host}' + (f':{port}' if port else '')


def entry_point(raw):
    """'' or host:port to dial instead of the server's own address."""
    raw = (raw or '').strip() if isinstance(raw, str) else None
    if raw is None or (raw and not re.fullmatch(r'[A-Za-z0-9.-]{1,253}:\d{1,5}', raw)) or (
            raw and not 1 <= int(raw.rsplit(':', 1)[1]) <= 65535):
        raise ValueError('The entry point is host:port')
    return raw


def parse_code(code):
    """The code a server's owner copies: its public address and a one-time secret."""
    try:
        raw = code.strip()
        if not raw.startswith(CODE_PREFIX) or len(raw) > 2048:
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(raw[len(CODE_PREFIX):] + '=' * (-len(raw) % 4)))
        if not isinstance(data, dict) or not isinstance(data.get('s'), str) or not SECRET.fullmatch(data['s']):
            raise ValueError()
        name = data.get('n') if isinstance(data.get('n'), str) and data['n'].isprintable() else ''
        return server_url(data.get('u')), data['s'], name[:100]
    except (ValueError, AttributeError, TypeError, UnicodeError):
        raise ValueError('This is not a DeckAway connection code; copy it again on the server') from None


def make_code(url, secret, name):
    data = json.dumps({'u': url, 's': secret, 'n': name}, separators=(',', ':')).encode()
    return CODE_PREFIX + base64.urlsafe_b64encode(data).decode().rstrip('=')


def connect(link, context, timeout=10):
    """A socket to the server: TLS with the server's own name even when dialled through an entry point."""
    parsed = urlsplit(link['url'])
    https = parsed.scheme == 'https'
    target = (parsed.hostname, parsed.port or (443 if https else 80))
    if link.get('via'):
        host, port = link['via'].rsplit(':', 1)
        target = (host, int(port))
    raw = socket.create_connection(target, timeout=timeout)
    try:
        return context.wrap_socket(raw, server_hostname=parsed.hostname) if https else raw
    except (OSError, ssl.SSLError):
        raw.close()
        raise


def read_head(sock, limit=8192):
    """The answer's status and headers, read byte by byte so nothing of what follows is taken."""
    data = b''
    while not data.endswith(b'\r\n\r\n'):
        byte = sock.recv(1)
        if not byte or len(data) >= limit:
            raise OSError('the server closed the connection')
        data += byte
    lines = data.decode('latin-1').split('\r\n')
    match = re.match(r'HTTP/1\.[01] (\d{3})', lines[0])
    if not match:
        raise OSError('the server answered something else')
    return int(match.group(1))


def dial(link, context):
    """An idle connection, upgraded and waiting for the server."""
    sock = connect(link, context)
    try:
        netloc = urlsplit(link['url']).netloc
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        sock.sendall((f'GET /api/tunnel HTTP/1.1\r\nHost: {netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                      f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n'
                      f"Authorization: Bearer {link['id']}.{link['secret']}\r\n\r\n").encode('latin-1'))
        status = read_head(sock)
        if status in (401, 403, 404, 410):
            raise Refused(status)
        if status != 101:
            raise OSError(f'the server answered {status}')
        return sock
    except BaseException:
        sock.close()
        raise


def join(url, via, secret, offer, context, timeout=20):
    """Hand the server this computer's pair key under the one-time code; it answers with the link's credential."""
    link = {'url': url, 'via': via}
    sock = connect(link, context, timeout)
    connection = http.client.HTTPConnection(urlsplit(url).hostname, timeout=timeout)
    connection.sock = sock
    try:
        body = json.dumps({**offer, 'invite': secret}).encode()
        connection.request('POST', '/api/tunnel_join', body, {'Host': urlsplit(url).netloc,
                                                             'Content-Type': 'application/json'})
        response = connection.getresponse()
        answer = json.loads(response.read(65536) or b'{}')
    except (OSError, http.client.HTTPException, ValueError):
        raise ValueError('The server did not answer; check its address and the entry point') from None
    finally:
        connection.close()
    if response.status != 200 or not isinstance(answer, dict):
        error = answer.get('error') if isinstance(answer, dict) else None
        raise ValueError(error if isinstance(error, str) and len(error) < 300 else
                         'The server did not accept the code; make a new one there')
    if not TUNNEL_ID.fullmatch(str(answer.get('id'))) or not SECRET.fullmatch(str(answer.get('secret'))):
        raise ValueError('The server answered with an invalid connection')
    name = answer.get('name') if isinstance(answer.get('name'), str) and answer['name'].isprintable() else ''
    return {'id': answer['id'], 'secret': answer['secret'], 'name': name[:100]}


def pipe(a, b):
    """Both directions until either side closes; TLS may hold decrypted bytes select() cannot see."""
    a.settimeout(300)
    b.settimeout(300)
    while True:
        ready = [s for s in (a, b) if isinstance(s, ssl.SSLSocket) and s.pending()]
        if not ready:
            ready = select.select([a, b], [], [], 3600)[0]
            if not ready:
                return
        for source in ready:
            data = source.recv(65536)
            if not data:
                return
            (b if source is a else a).sendall(data)


class Pool:
    def __init__(self, link):
        self.link = link
        self.idle = self.dialing = self.busy = 0
        self.failures = 0
        self.retry_at = 0
        self.error = ''
        self.refused = False
        self.stopped = False
        self.seen = 0
        self.waiting = set()  # The idle sockets.

    def stop(self):
        """Called under the lock. Shutting down wakes a thread blocked in recv; closing would not. The plain
        socket's own method: SSLSocket.shutdown would take the TLS state from under that thread."""
        self.stopped = True
        for sock in self.waiting:
            try:
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            except OSError:
                pass  # Already gone.


class Client:
    """The links of this computer, kept in `tunnel.json` (0600: each holds its secret)."""
    def __init__(self, path, local, context=None, clock=time.monotonic):
        self.path = Path(path)
        self.local = local  # () -> (host, port) of this computer's own panel
        self.context = context or ssl.create_default_context()
        self.clock = clock
        self.lock = threading.Condition()
        self.pools = {}
        self.thread = None

    def links(self):
        try:
            saved = read_json(self.path, [])
        except (OSError, ValueError):
            saved = []
        return [link for link in saved if isinstance(link, dict) and TUNNEL_ID.fullmatch(str(link.get('id')))
                and SECRET.fullmatch(str(link.get('secret'))) and isinstance(link.get('url'), str)][:MAX_SERVERS] \
            if isinstance(saved, list) else []

    def status(self):
        with self.lock:
            rows = []
            for link in self.links():
                pool = self.pools.get(link['id'])
                rows.append({'id': link['id'], 'name': link.get('name', ''), 'url': link['url'], 'via': link.get('via', ''),
                             'connected': bool(pool and (pool.idle or pool.busy)),
                             'busy': pool.busy if pool else 0, 'refused': bool(pool and pool.refused),
                             'error': pool.error if pool else ''})
            return {'links': rows}

    def save(self, url, via, credential):
        with self.lock:
            links = [link for link in self.links() if link['url'] != url]
            if len(links) >= MAX_SERVERS:
                raise ValueError('Too many servers; disconnect one first')
            links.append({**credential, 'url': url, 'via': via, 'joined': int(time.time())})
            write_private(self.path, json.dumps(links, indent=1).encode())
            self.lock.notify_all()
        self.start()

    def forget(self, tid):
        with self.lock:
            links = self.links()
            if not any(link['id'] == tid for link in links):
                raise ValueError('This server connection is not on this computer')
            write_private(self.path, json.dumps([link for link in links if link['id'] != tid], indent=1).encode())
            pool = self.pools.pop(tid, None)
            if pool:
                pool.stop()
            self.lock.notify_all()

    def start(self):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self.manage, name='tunnel-client', daemon=True)
                self.thread.start()

    def manage(self):
        while True:
            with self.lock:
                for link in self.links():
                    pool = self.pools.get(link['id'])
                    if pool is None or pool.link != link:
                        if pool:
                            pool.stop()
                        pool = self.pools[link['id']] = Pool(link)
                    self.fill(pool)
                self.lock.wait(2)

    def fill(self, pool):
        """Dial until IDLE connections wait (called under the lock)."""
        if pool.refused or pool.stopped or self.clock() < pool.retry_at:
            return
        missing = min(IDLE - pool.idle - pool.dialing, MAX_LINKS - pool.idle - pool.dialing - pool.busy)
        if pool.failures:
            missing = min(missing, 1)  # Unreachable: one try at a time.
        for _ in range(max(0, missing)):
            pool.dialing += 1
            threading.Thread(target=self.work, args=(pool,), name='tunnel-link', daemon=True).start()

    def work(self, pool):
        try:
            sock = dial(pool.link, self.context)
        except Refused:
            self.settle(pool, dialing=-1, refused=True, error='The server does not know this computer any more')
            return
        except (OSError, ssl.SSLError) as error:
            self.settle(pool, dialing=-1, failed=True, error=f'{type(error).__name__}')
            return
        self.settle(pool, dialing=-1, idle=1)
        with self.lock:
            pool.waiting.add(sock)
        try:
            taken = self.wait(pool, sock)
        finally:
            with self.lock:
                pool.waiting.discard(sock)
            self.settle(pool, idle=-1, busy=1 if taken else 0)
        if taken:
            try:
                self.serve(sock)
            finally:
                self.settle(pool, busy=-1)
        else:
            sock.close()

    def settle(self, pool, dialing=0, idle=0, busy=0, failed=False, refused=False, error=''):
        with self.lock:
            pool.dialing += dialing
            pool.idle += idle
            pool.busy += busy
            if refused:
                pool.refused, pool.error = True, error
            elif failed:
                pool.failures += 1
                pool.retry_at = self.clock() + BACKOFF[min(pool.failures, len(BACKOFF)) - 1]
                pool.error = error
                print(f'tunnel {pool.link.get("name") or pool.link["id"][:6]}: {error}', file=sys.stderr, flush=True)
            elif idle > 0:
                pool.failures, pool.error, pool.seen = 0, '', time.time()
            self.lock.notify_all()

    def wait(self, pool, sock):
        """True once the server takes the connection; False when it died, went silent or the link was dropped."""
        sock.settimeout(PING_EVERY)
        asked = False
        while not pool.stopped:
            try:
                byte = sock.recv(1)
            except TimeoutError:
                if asked:
                    return False  # The ping before this one got no answer.
                try:
                    sock.sendall(PING)
                except OSError:
                    return False
                asked = True
                continue
            except OSError:
                return False
            if byte == PING:
                asked = False
            elif byte == OPEN:
                return True
            else:
                return False
        return False

    def serve(self, sock):
        try:
            local = socket.create_connection(self.local(), timeout=5)
        except OSError:
            sock.close()
            return
        try:
            sock.sendall(READY)
            pipe(sock, local)
        except (OSError, ssl.SSLError):
            pass
        finally:
            local.close()
            sock.close()


def local_panel(bind_host, port):
    """Where this computer's own panel listens, as the tunnel dials it, and the address pair proofs name:
    inside a container or WSL the panel only accepts the one the owner set (`lan.own_address`)."""
    host = bind_host if bind_host not in ('', '0.0.0.0', '::') else '127.0.0.1'
    return (host, port), os.environ.get('AGENT_DECK_PAIR_ADDRESS') or f'{host}:{port}'
