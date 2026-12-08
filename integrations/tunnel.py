"""Computers that dial their server: an outbound link over the server's public HTTPS address instead of a
network the server must reach (Tailscale is filtered or slow in some countries; this is ordinary TLS to a site).

A computer keeps a few idle connections open to `/api/tunnel` (a WebSocket upgrade, so any reverse proxy passes
it). When the server needs the computer it takes one and sends OPEN; the computer joins it to its own panel and
answers READY. From then on the connection carries one HTTP exchange or one terminal, exactly as a dialled TCP
connection would, and the server signs in over it with the pair key the computer gave when it joined (never a
password). Both ends ping idle connections, so proxies keep them and dead ones are noticed.

This module is the server's side (`Hub`) and what both sides share; `tunnel_client.py` is the computer's.
"""
import base64
import hashlib
import hmac
import re
import secrets
import selectors
import threading
import time

PING, OPEN, READY = b'p', b'o', b'k'
TUNNEL_ID = re.compile(r'[0-9a-f]{16}\Z')
SECRET = re.compile(r'[0-9a-f]{64}\Z')
IDLE_LIMIT = 8        # Idle connections the server keeps per computer; more are closed, oldest first.
SILENT = 75           # An idle connection that has not pinged for this long is gone (the computer pings every 20 s).
INVITE_TTL = 30 * 60
MAX_INVITES = 16
WEBSOCKET_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


class Unavailable(OSError):
    """No connection from that computer came in time: nothing was sent, so another address may be tried."""


def secret_hash(secret):
    return hashlib.sha256(b'tunnel|' + secret.encode()).hexdigest()


def credential(header):
    """`Bearer <tunnel id>.<secret>` -> (id, secret), or None."""
    match = re.fullmatch(r'Bearer ([0-9a-f]{16})\.([0-9a-f]{64})', header or '')
    return match.groups() if match else None


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + WEBSOCKET_GUID).encode()).digest()).decode()


def valid_key(key):
    try:
        return len(base64.b64decode(key, validate=True)) == 16
    except (ValueError, TypeError):
        return False


class Invites:
    """One-time codes the owner pastes on a computer to connect it: in memory, one use, half an hour."""
    def __init__(self, clock=time.monotonic):
        self.clock, self.lock, self.codes = clock, threading.Lock(), {}

    def create(self):
        secret = secrets.token_hex(32)
        with self.lock:
            now = self.clock()
            self.codes = {k: v for k, v in self.codes.items() if v > now}
            for old in sorted(self.codes, key=self.codes.get)[:max(0, len(self.codes) - MAX_INVITES + 1)]:
                del self.codes[old]
            self.codes[secret_hash(secret)] = now + INVITE_TTL
        return secret

    def redeem(self, secret):
        if not isinstance(secret, str) or not SECRET.fullmatch(secret):
            return False
        with self.lock:
            until = self.codes.pop(secret_hash(secret), 0)
        return until > self.clock()


class Hub:
    """The server's idle connections from its computers, by tunnel id, and the address each computer's panel
    has on its own side (requests name it in Host and Origin, and pair proofs name it as the address dialled).
    Every change to what the selector watches happens under the lock and before a socket is closed or handed
    out, so its thread never reads a byte meant for a request or meets a reused descriptor."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Condition()
        self.idle = {}       # tunnel id -> [[socket, last ping], ...], newest last
        self.routes = {}     # tunnel id -> 'host:port' of that computer's panel, as it reported when joining
        self.selector = selectors.DefaultSelector()
        self.thread = None

    def route(self, tid, at):
        with self.lock:
            if at:
                self.routes[tid] = at
                return
            self.routes.pop(tid, None)
            for entry in self.idle.pop(tid, []):
                self.release(entry[0], close=True)
            self.lock.notify_all()

    def at(self, tid):
        with self.lock:
            return self.routes.get(tid)

    def status(self, tid):
        with self.lock:
            return len(self.idle.get(tid, []))

    def add(self, tid, sock):
        """A computer's connection after its upgrade answer: kept until it is taken, stops pinging or closes."""
        sock.setblocking(False)
        with self.lock:
            if tid not in self.routes:
                sock.close()
                return
            links = self.idle.setdefault(tid, [])
            while len(links) >= IDLE_LIMIT:
                self.release(links.pop(0)[0], close=True)
            entry = [sock, self.clock()]
            links.append(entry)
            self.selector.register(sock, selectors.EVENT_READ, (tid, entry))
            if self.thread is None:
                self.thread = threading.Thread(target=self.watch, name='tunnel-hub', daemon=True)
                self.thread.start()
            self.lock.notify_all()

    def open(self, tid, timeout):
        """A connection to that computer's panel, ready for one HTTP exchange or terminal."""
        deadline = self.clock() + timeout
        while True:
            with self.lock:
                while not self.idle.get(tid):
                    left = deadline - self.clock()
                    if left <= 0 or tid not in self.routes:
                        raise Unavailable('the computer has no connection to this server now')
                    self.lock.wait(left)
                sock = self.idle[tid].pop()[0]  # The newest: the least likely to have died quietly.
                self.release(sock)
            try:
                sock.setblocking(True)
                sock.settimeout(max(0.5, min(5, deadline - self.clock())))
                sock.sendall(OPEN)
                while True:
                    byte = sock.recv(1)
                    if byte == READY:
                        return sock
                    if byte != PING:
                        raise OSError('the computer closed the connection')
            except OSError:
                sock.close()
                if self.clock() >= deadline:
                    raise Unavailable('the computer did not answer on its connection') from None

    def release(self, sock, close=False):
        """Stop watching (under the lock), then close or hand out."""
        try:
            self.selector.unregister(sock)
        except (KeyError, ValueError, OSError):
            pass
        if close:
            sock.close()

    def watch(self):
        while True:
            try:
                events = self.selector.select(timeout=10)
            except (OSError, ValueError):
                events = []  # A socket closed during the wait (Windows' select); the next round is clean.
                time.sleep(0.05)
            with self.lock:
                for key, _ in events:
                    tid, entry = key.data
                    if any(e is entry for e in self.idle.get(tid, [])):
                        self.answer(tid, entry)
                now = self.clock()
                for tid, links in list(self.idle.items()):
                    for entry in [e for e in links if now - e[1] > SILENT]:
                        self.drop(tid, entry)

    def answer(self, tid, entry):
        try:
            data = entry[0].recv(64)
        except BlockingIOError:
            return
        except OSError:
            data = b''
        if not data or data.strip(PING):
            self.drop(tid, entry)
            return
        entry[1] = self.clock()
        try:
            entry[0].send(PING)
        except OSError:
            self.drop(tid, entry)

    def drop(self, tid, entry):
        links = self.idle.get(tid, [])
        links[:] = [e for e in links if e is not entry]
        self.release(entry[0], close=True)


def same_secret(secret, expected_hash):
    return isinstance(expected_hash, str) and hmac.compare_digest(secret_hash(secret), expected_hash)
