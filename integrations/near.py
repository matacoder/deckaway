"""A computer's terminal served straight from that computer, over HTTPS Safari already trusts.

The gateway's page normally reaches a connected computer's terminal through the gateway: from a browser
on that very computer (or next to it) every keystroke then crosses to the gateway and back. With this
switched on, the computer answers on its own Tailscale name with Tailscale's certificate, on a second
port that serves nothing but terminals under a signed path. The gateway's page asks for that path
through the gateway, and uses it only when the browser reaches the address by itself.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path

PORT = 8791
PANEL_PORT = 8792
TTL = 12 * 3600
REFRESH = 24 * 3600
RETRY = 600
NAME = r'[A-Za-z0-9_-]{1,32}'
ROUTE = re.compile(r'^/n/(' + NAME + r')/([0-9a-f]{1,12})\.([A-Za-z0-9_-]{8,400})\.([0-9a-f]{64})(/t(?:[/?].*)?)$')
ORIGIN = re.compile(r'https?://[A-Za-z0-9.-]{1,253}(?::\d{1,5})?')
IN_LOG = re.compile(r'/n/[^/\s]+/[^/\s]+/')
PING = '/n/ping'
MAC_APP = Path('/Applications/Tailscale.app/Contents/MacOS/Tailscale')
# Started by launchd, the Mac app's binary opens the app instead of answering; this makes it the CLI.
CLI_ENV = {'TAILSCALE_BE_CLI': '1'}
PEM = re.compile(rb'-----BEGIN ([A-Z ]+)-----\r?\n.+?-----END \1-----\r?\n?', re.S)


def port():
    raw = os.environ.get('AGENT_DECK_NEAR_PORT', '')
    return int(raw) if raw.isdigit() and 0 < int(raw) < 65536 else PORT


def panel_port():
    """The whole panel over HTTPS with the same certificate, so a browser gives it the microphone."""
    raw = os.environ.get('AGENT_DECK_HTTPS_PORT', '')
    return int(raw) if raw.isdigit() and 0 < int(raw) < 65536 else PANEL_PORT


def tailscale_binary():
    found = shutil.which('tailscale')
    return found or (str(MAC_APP) if MAC_APP.is_file() else None)


def _encode(origin):
    return base64.urlsafe_b64encode(origin.encode()).decode().rstrip('=')


def _decode(raw):
    try:
        return base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None


def _signature(key, epoch, name, origin, expiry):
    message = f'near-terminal:{name}:{origin}:{expiry}:{epoch}'
    return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


def link_path(key, epoch, name, origin, now=None):
    """The path that opens one session's terminal, framed only by `origin`, for TTL seconds."""
    if not re.fullmatch(NAME, name or ''):
        raise ValueError('Invalid session name')
    if not isinstance(origin, str) or not ORIGIN.fullmatch(origin):
        raise ValueError('Invalid page origin')
    expiry = format(int((now or time.time()) + TTL), 'x')
    return f'/n/{name}/{expiry}.{_encode(origin)}.{_signature(key, epoch, name, origin, expiry)}/t/?arg=' + '%3Dcc-' + name


def check(key, epoch, path, now=None):
    """(session, origin, prefix, ttyd path) for a valid signed path, else None."""
    match = ROUTE.match(path)
    if not match:
        return None
    name, expiry, raw, signature, rest = match.groups()
    origin = _decode(raw)
    if not origin or not ORIGIN.fullmatch(origin) or int(expiry, 16) < (now or time.time()):
        return None
    if not hmac.compare_digest(signature, _signature(key, epoch, name, origin, expiry)):
        return None
    return name, origin, path[:len(path) - len(rest)], rest


class Certificate:
    """Tailscale's certificate for this machine's own name, kept in a private folder."""
    def __init__(self, folder, run=subprocess.run, binary=tailscale_binary):
        self.folder, self.run, self.binary = Path(folder), run, binary
        self.cert, self.key = self.folder / 'near.crt', self.folder / 'near.key'

    def name(self):
        binary = self.binary()
        if not binary:
            raise ValueError('Tailscale is not installed on this computer')
        result = self.run([binary, 'status', '--json'], input='', capture_output=True, text=True, timeout=10, check=True,
                          env={**os.environ, **CLI_ENV})
        try:
            status = json.loads(result.stdout)
        except ValueError:
            raise ValueError('Tailscale did not answer: check that the Tailscale app or service is running') from None
        if status.get('BackendState') != 'Running':
            raise ValueError('Connect this computer to Tailscale')
        name = str((status.get('Self') or {}).get('DNSName') or '').rstrip('.')
        if not name or not status.get('MagicDNSSuffix'):
            raise ValueError('Turn on MagicDNS in the Tailscale admin console')
        if name not in (status.get('CertDomains') or []):
            raise ValueError('Turn on HTTPS Certificates in the Tailscale admin console (DNS page)')
        return name

    def refresh(self, step=lambda name: None):
        """Fetches or renews the certificate; returns the machine name it is for. `step` hears what is being done."""
        step('check')
        name = self.name()
        step('issue')
        # Both to stdout: the sandboxed Mac App Store CLI cannot write into our folder, and we write it privately.
        try:
            result = self.run([self.binary(), 'cert', '--cert-file', '-', '--key-file', '-', name],
                              input=b'', capture_output=True, timeout=120, check=True, env={**os.environ, **CLI_ENV})
        except subprocess.CalledProcessError as error:
            told = (error.stderr or b'').decode('utf-8', 'replace').lower()
            raise ValueError('Allow this user to get certificates: sudo tailscale set --operator=$USER'
                             if 'access denied' in told or 'permission' in told
                             else 'Tailscale could not issue a certificate for this computer') from None
        blocks = [(kind, whole.group(0)) for whole in PEM.finditer(result.stdout or b'') for kind in [whole.group(1)]]
        chain = b''.join(block for kind, block in blocks if kind == b'CERTIFICATE')
        keys = [block for kind, block in blocks if kind.endswith(b'PRIVATE KEY')]
        if not chain or len(keys) != 1:
            raise ValueError('Tailscale returned no certificate for this computer')
        from .private_files import write_private
        for path, data in ((self.cert, chain), (self.key, keys[0])):
            try:
                same = path.read_bytes() == data
            except OSError:
                same = False
            if not same:  # An unchanged certificate keeps the open door as it is.
                write_private(path, data)
        os.chmod(self.folder, 0o700)
        return name

    def context(self):
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(self.cert), str(self.key))
        return context

    def stamp(self):
        try:
            return (self.cert.stat().st_mtime_ns, self.key.stat().st_mtime_ns)
        except OSError:
            return None


class Listener:
    """The HTTPS door, open while its switch is on and a certificate is at hand; renewed once a day."""
    def __init__(self, enabled, serve, host, certificate, clock=time.time, pause=60, panel=None):
        self.enabled, self.serve, self.host, self.certificate = enabled, serve, host, certificate
        self.clock, self.pause, self.panel = clock, pause, panel
        self.lock, self.refreshing, self.step = threading.Lock(), threading.Lock(), None
        self.server, self.name, self.error, self.checked, self.stamp, self.started = None, None, None, 0, None, False
        self.panel_server, self.panel_error = None, None

    def usable_host(self):
        if self.host in ('0.0.0.0', '::'):
            return self.host
        from .lan import is_tailnet
        return self.host if is_tailnet(self.host) else None

    def close(self):
        for server in (self.server, self.panel_server):
            if server:
                server.shutdown()
                server.server_close()
        self.server, self.panel_server, self.name, self.panel_error = None, None, None, None

    def sync(self, force=False):
        """Opens, renews or closes the door. The certificate is fetched outside the lock: the first one can
        take a minute, and the status must answer meanwhile."""
        with self.lock:
            if not self.enabled():
                self.close()
                self.error = None
                return self.status_locked()
            if not self.usable_host():
                self.close()
                self.error = 'The panel does not listen on a Tailscale address'
                return self.status_locked()
            # A broken setup is tried again every ten minutes, a working one renewed once a day.
            if not force and self.clock() - self.checked < (RETRY if not self.server else REFRESH):
                return self.status_locked()
            if not self.refreshing.acquire(blocking=False):
                return self.status_locked()  # Another pass is already asking Tailscale.
            self.checked = self.clock()
            if force:
                self.error = None  # The switch was just pressed: an old failure is not the answer to that.
        try:
            try:
                name, error = self.certificate.refresh(step=self.at), None
            except (ValueError, OSError, subprocess.SubprocessError) as failure:
                name = None
                error = str(failure) if isinstance(failure, ValueError) else f'Tailscale check failed ({type(failure).__name__})'
            with self.lock:
                return self.apply(name, error)
        finally:
            self.refreshing.release()

    def at(self, step):
        with self.lock:
            self.step = step

    def apply(self, name, error):
        self.error, self.step = error, None
        if not self.enabled():
            self.close()  # Switched off while the certificate was on its way.
            self.error = None
            return self.status_locked()
        if error and not self.server:
            return self.status_locked()
        name = name or self.name  # A failed renewal keeps the certificate in use; the next day tries again.
        stamp = self.certificate.stamp()
        if self.server and stamp == self.stamp and name == self.name:
            if not self.panel_server:
                self.open_panel()  # Its port was busy the last time.
            return self.status_locked()
        self.close()
        try:
            self.server = self.serve(self.usable_host(), port(), self.certificate.context())
        except (OSError, ssl.SSLError) as failure:
            self.error = f'Port {port()} could not be opened ({type(failure).__name__})'
            return self.status_locked()
        self.name, self.stamp = name, stamp
        threading.Thread(target=self.server.serve_forever, name='agent-deck-near', daemon=True).start()
        print(f'cc-panel terminals also on https://{name}:{port()}', flush=True)
        self.open_panel()
        return self.status_locked()

    def open_panel(self):
        # A second door: terminals keep theirs, which has no API, cookie or sign-in.
        if not self.panel:
            return
        try:
            self.panel_server = self.panel(self.usable_host(), panel_port(), self.certificate.context())
        except (OSError, ssl.SSLError) as failure:
            self.panel_error = f'Port {panel_port()} could not be opened ({type(failure).__name__})'
            return
        threading.Thread(target=self.panel_server.serve_forever, name='agent-deck-https', daemon=True).start()
        print(f'cc-panel also on https://{self.name}:{panel_port()}', flush=True)

    def sync_later(self):
        """The switch answers at once; the certificate follows and the page asks again."""
        threading.Thread(target=self.sync, kwargs={'force': True}, name='agent-deck-near-switch', daemon=True).start()
        with self.lock:
            return {**self.status_locked(), 'pending': self.enabled() is True and not self.server}

    def status_locked(self):
        address = f'https://{self.name}:{port()}' if self.server and self.name else None
        panel = f'https://{self.name}:{panel_port()}' if self.panel_server and self.name else None
        return {'near': self.enabled() is True, 'address': address, 'error': self.error, 'port': port(),
                'pending': self.refreshing.locked(), 'step': self.step if self.refreshing.locked() else None,
                'panel': panel, 'panel_error': self.panel_error}

    def status(self):
        with self.lock:
            return self.status_locked()

    def start(self):
        with self.lock:
            if self.started:
                return
            self.started = True
        threading.Thread(target=self.loop, name='agent-deck-near-watch', daemon=True).start()

    def loop(self):
        while True:
            try:
                self.sync()
            except Exception as error:  # The gateway path keeps working; the next pass tries again.
                print(f'Near terminal check failed: {type(error).__name__}', flush=True)
            time.sleep(self.pause)


def fetch(backend, path):
    """One GET to ttyd over an open socket: (status line, headers, body). Its page is read whole to be rewritten."""
    backend.sendall((f'GET {path} HTTP/1.1\r\nHost: localhost\r\nAccept-Encoding: identity\r\n'
                     'Connection: close\r\n\r\n').encode('latin-1'))
    data = b''
    while True:
        chunk = backend.recv(65536)
        if not chunk:
            break
        data += chunk
        if len(data) > 16 * 1024 * 1024:
            raise ValueError('ttyd answer is too large')
    head, _, body = data.partition(b'\r\n\r\n')
    rows = head.decode('latin-1').split('\r\n')
    headers = {}
    for row in rows[1:]:
        key, separator, value = row.partition(':')
        if separator:
            headers[key.strip().lower()] = value.strip()
    if 'chunked' in headers.get('transfer-encoding', '').lower():
        body = unchunk(body)
    elif headers.get('content-length', '').isdigit():
        body = body[:int(headers['content-length'])]
    parts = rows[0].split()
    if len(parts) < 2 or not parts[1].isdigit():
        raise ValueError('Invalid ttyd answer')
    return int(parts[1]), headers, body


def unchunk(body):
    out = b''
    while body:
        size, _, body = body.partition(b'\r\n')
        length = int(size.split(b';')[0] or b'0', 16)
        if not length:
            break
        out, body = out + body[:length], body[length + 2:]
    return out


def handshake(connection, context, timeout=10):
    """TLS on an accepted connection, in its own handler thread so a slow client holds nobody else."""
    connection.settimeout(timeout)
    try:
        return context.wrap_socket(connection, server_side=True)
    except (ssl.SSLError, OSError, socket.timeout):
        connection.close()
        raise
