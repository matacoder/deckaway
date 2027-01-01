"""Authenticated DeckAway connections over known numeric addresses: Tailscale, or the local network.

A connection may know several addresses of one computer. The saved password goes by itself only to the
Tailscale address its owner entered; every other address must first prove the key agreed at sign-in
(`lan.py`), so a local address that belongs to someone else in another network gets nothing."""
import copy
from contextlib import contextmanager
import gzip
import http.client
import io
from http.cookies import SimpleCookie
import json
import re
import secrets
import sys
import time
import threading
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import deck_transport as transport
from . import lan
from .deck_discovery import Discovery
# Callers and tests name these through this module.
from .deck_transport import (BAD_URL, POLL_LIMIT, PROXY_LIMIT, LimitedReader, Unreachable, deck_url,  # noqa: F401
                             http_request, remote_path, terminal_query_ok)
from .lan import NONCE, deck_proof, gateway_proof, is_tailnet
from .tunnel import same_secret, secret_hash
from .names import unique_name
from .relay import (MODEL_PATHS, MODEL_REQUEST_LIMIT, PairedModelError, model_headers,
                    paired_model_descriptor, private_write, read_json)

PUBLIC = ('id', 'name', 'url', 'username')
IDENTITY = re.compile(r'[0-9a-f]{24}\Z')
MAX_ADDRESSES = 4
# A panel on macOS resets connections beyond its listen queue (5 before 1.71): a phone's page asks one
# computer for many things at once through the gateway, so the gateway keeps only a few in flight.
PER_DECK = 4
CONNECT_TIMEOUT = 4   # With another address to try, a sleeping one must not hold the request for the whole timeout.
SLOW = 'Remote DeckAway did not respond in time; retry'
RETRY_AFTER = 60      # An address that did not answer is left alone this long while another one works.
PROOF_TTL = 60        # A local address is asked for the pair key again this often, and after every failure.


def unpacked(result, limit):
    status, headers, payload = result
    if next((v for k, v in headers.items() if k.lower() == 'content-encoding'), '').lower() != 'gzip':
        return result
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
            plain = stream.read(limit + 1)
    except (OSError, EOFError):
        raise ValueError('Remote DeckAway sent a damaged packed answer') from None
    if len(plain) > limit:
        raise ValueError('Remote response is too large')
    return status, {k: v for k, v in headers.items() if k.lower() not in ('content-encoding', 'content-length')}, plain


SECURE_PANEL = re.compile(r'https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net:\d{1,5}')


class RemoteDecks(Discovery):
    def __init__(self, directory, local_url, instance=lambda: '', local_address=lambda: lan.lan_address()):
        self.directory = Path(directory)
        self.path = self.directory / 'decks.json'
        self.local_url = local_url
        self.instance, self.local_address = instance, local_address
        self.proven = {}    # deck -> {address: until when its proof of the pair key holds}
        self.network = None  # Our local address when the proofs were taken: another network voids them.
        self.down = {}      # (deck, address) -> when it may be tried again
        self.routes = {}    # deck -> address of its last answered request
        self.unpaired = set()  # Decks before pairing existed: asked once per run, not on every sign-in.
        self.lock = threading.RLock()
        self.slots = {}     # deck -> semaphore of its requests in flight
        if self.directory.is_symlink() or self.path.is_symlink():
            raise ValueError('Deck configuration must not be a symlink')
        self.profiles = read_json(self.path, {})
        if not isinstance(self.profiles, dict) or not all(isinstance(p, dict) and set(PUBLIC) <= p.keys() for p in self.profiles.values()):
            raise ValueError('Deck configuration must be a JSON object of saved connections')
        self.cookies = {}
        # One login per deck at a time: parallel requests after a restart would trip the remote rate limit.
        self.login_locks = {}
        self.discovery = {'phase': 'idle', 'results': []}

    def status(self):
        with self.lock:
            decks = []
            for p in self.profiles.values():
                urls = self.addresses(p)
                route = self.routes.get(p['id'], urls[0])
                link = p.get('tunnel')
                decks.append({**{k: p[k] for k in PUBLIC}, 'urls': urls, 'route': route if route in urls else urls[0],
                              'instance': p.get('instance', ''),
                              # Connections the computer holds open to this server now: 0 = its link is down.
                              'link': transport.TUNNELS.status(link['id']) if link and transport.TUNNELS else None})
            return {'decks': decks, 'discovery': copy.deepcopy(self.discovery)}

    @staticmethod
    def addresses(profile):
        """Every known address: Tailscale first (encrypted), the local network as the other way in, the
        computer's own link to this server last (it works from anywhere, through one more hop)."""
        urls = [profile['url']] + [u for u in profile.get('urls', []) if u != profile['url']]
        return sorted(urls, key=lambda url: (transport.tunnel_id(url) is not None, not is_tailnet(urlsplit(url).hostname)))

    def candidates(self, profile):
        urls, now = self.addresses(profile), time.monotonic()
        with self.lock:
            up = [u for u in urls if self.down.get((profile['id'], u), 0) <= now]
        return up or urls  # All marked: try them anyway, a single address behaves as it always did.

    def fail(self, identity, url):
        """This address did not answer or did not prove itself: use another one for a while."""
        with self.lock:
            self.down[(identity, url)] = time.monotonic() + RETRY_AFTER
            self.proven.get(identity, {}).pop(url, None)

    def get(self, identity):
        with self.lock:
            if not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or identity not in self.profiles:
                raise ValueError('DeckAway connection not found')
            profile = copy.deepcopy(self.profiles[identity])
            profile['url'] = deck_url(profile['url'])
            return profile

    def login(self, profile, url=None):
        url = url or profile['url']
        body = urlencode({'username': profile['username'], 'password': profile['password']}).encode()
        try:
            status, headers, _ = transport.http_request(url, 'POST', '/login', body,
                {'Origin': transport.origin(url), 'Content-Type': 'application/x-www-form-urlencoded'}, timeout=10, limit=1024*1024)
            cookie = SimpleCookie(next((v for k,v in headers.items() if k.lower() == 'set-cookie'), ''))
            location = next((v for k,v in headers.items() if k.lower() == 'location'), '/')
            if status not in (302, 303) or location != '/' or 'cc_auth' not in cookie:
                raise ValueError('Could not sign in to DeckAway; check the login and password')
            token = cookie['cc_auth'].value
            if not re.fullmatch(r'[A-Za-z0-9_.=-]+', token):
                raise ValueError('Invalid remote login response')
            return 'cc_auth=' + token
        except Unreachable:
            raise
        except (OSError, http.client.HTTPException):
            raise ValueError('Remote DeckAway is unavailable') from None

    def prove(self, url, pair, sign_in):
        """Ask the machine at this address for the pair key's proof before it gets anything of ours; with
        `sign_in` the gateway then proves the same key and receives a cookie, without the password."""
        ours, at = secrets.token_hex(16), transport.dialled(url)
        wrong = ValueError('Another machine answers at this address')
        try:
            status, _, body = transport.http_request(url, 'GET', f"/api/pair_challenge?id={pair['id']}&nonce={ours}&at={at}", timeout=5, limit=65536)
            answer = json.loads(body) if status == 200 else {}
            theirs, proof = answer.get('nonce', ''), answer.get('proof', '')
            if (not isinstance(theirs, str) or not re.fullmatch(NONCE, theirs) or not isinstance(proof, str)
                    or not secrets.compare_digest(proof.encode('ascii', 'replace'), deck_proof(pair['key'], theirs, ours, at).encode())):
                raise wrong
            if not sign_in:
                return None
            body = json.dumps({'id': pair['id'], 'nonce': theirs, 'proof': gateway_proof(pair['key'], theirs, ours, at)}).encode()
            status, headers, _ = transport.http_request(url, 'POST', '/api/pair_login', body,
                {'Origin': transport.origin(url), 'Content-Type': 'application/json'}, timeout=10, limit=65536)
            cookie = SimpleCookie(next((v for k, v in headers.items() if k.lower() == 'set-cookie'), ''))
            if status != 200 or 'cc_auth' not in cookie or not re.fullmatch(r'[A-Za-z0-9_.=-]+', cookie['cc_auth'].value):
                raise wrong
            return 'cc_auth=' + cookie['cc_auth'].value
        except Unreachable:
            raise
        except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError):
            raise wrong from None

    def pair(self, url, cookie):
        """A key for later sign-ins without the password, and the computer's own id; None from a panel
        that cannot pair yet."""
        try:
            status, _, body = transport.http_request(url, 'POST', '/api/pair', b'{}',
                {'Cookie': cookie, 'Origin': transport.origin(url), 'Content-Type': 'application/json'}, timeout=10, limit=65536)
            answer = json.loads(body) if status == 200 else {}
            pair = {'id': answer['id'], 'key': answer['key']}
            if not re.fullmatch(r'[0-9a-f]{16}', pair['id']) or not re.fullmatch(r'[0-9a-f]{64}', pair['key']):
                return None
            instance = answer.get('instance', '')
            return pair, instance if isinstance(instance, str) and len(instance) <= 64 else ''
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
            return None

    def kept_pair(self, old, url):
        """The key this connection already has, while the computer still answers to it: a new one on every
        edit would push other gateways' keys out of the computer's short list."""
        if not old.get('pair'):
            return None
        try:
            self.prove(url, old['pair'], False)
        except (OSError, ValueError):
            return None
        return old['pair'], old.get('instance', '')

    def cookie_for(self, profile, url, stale):
        identity, here = profile['id'], self.local_address()
        with self.lock:
            if here != self.network:
                self.network, self.proven = here, {}
            cookie = self.cookies.get(identity)
            proven = self.proven.get(identity, {}).get(url, 0) > time.monotonic()
        fresh = bool(cookie) and not (stale is not None and cookie == stale)
        if url == profile['url'] and is_tailnet(urlsplit(url).hostname):
            return cookie if fresh else self.learn_pair(profile, self.login(profile, url))
        pair = profile.get('pair')
        if not pair:
            raise ValueError('Reconnect this DeckAway: its local network address needs a new sign-in')
        if proven and fresh:
            return cookie
        cookie = self.prove(url, pair, not fresh) or cookie
        with self.lock:
            self.proven.setdefault(identity, {})[url] = time.monotonic() + PROOF_TTL
        return cookie

    def save(self, data):
        name, username, password = data.get('name', ''), data.get('username', ''), data.get('password', '')
        url = deck_url(data.get('url'))
        tunnelled = transport.tunnel_id(url) is not None  # Joined by code: no login of its own here.
        if (not all(isinstance(v, str) for v in (name, username)) or not name.strip() or not (username.strip() or tunnelled)
                or len(name) > 100 or not name.isprintable() or len(username) > 100):
            raise ValueError('Enter a connection name and login')
        username = username.strip()
        if url == self.local_url:
            raise ValueError('This is the current DeckAway')
        identity = data.get('id') or secrets.token_hex(12)
        old = self.get(identity) if data.get('id') else {}
        if tunnelled and old.get('url') != url:
            raise ValueError('A computer joins through its link with a code from this server, not by its address')
        if not isinstance(password, str) or len(password) > 4096:
            raise ValueError('Invalid DeckAway password')
        # Reusing a password is allowed only for the same saved destination and login.
        same = bool(old) and old.get('url') == url and old.get('username') == username
        typed, password = bool(password), password or (old.get('password', '') if same else '')
        if same and tunnelled:
            typed = False  # Its pair key signs in; a password typed here would go nowhere.
        elif not password:
            raise ValueError('Enter the DeckAway password')
        extras = data.get('urls', old.get('urls', []) if old.get('url') == url else [])
        if not isinstance(extras, list) or len(extras) > MAX_ADDRESSES:
            raise ValueError(BAD_URL)
        extras = [u for u in dict.fromkeys(deck_url(u) for u in extras) if u not in (url, self.local_url)]
        profile = {'id': identity, 'name': name.strip(), 'url': url, 'username': username, 'password': password}
        try:
            # A typed password is the owner's own action: the only time it goes to an address of the local
            # network. A rename of a saved connection signs in the way every later request does.
            cookie = self.login(profile) if typed or not same else self.cookie_for(old, url, None)
        except Unreachable:
            raise ValueError('Remote DeckAway is unavailable') from None
        try:
            status, _, body = transport.http_request(url, 'GET', '/api/version', headers={'Cookie': cookie}, timeout=10, limit=1024*1024)
            if status != 200 or not isinstance(json.loads(body).get('version'), str):
                raise ValueError('The destination is not an authenticated DeckAway')
        except (OSError, http.client.HTTPException, ValueError, AttributeError):
            raise ValueError('Could not verify the remote DeckAway') from None
        paired = self.kept_pair(old, url) if same else None
        paired = paired or self.pair(url, cookie)
        if paired:
            profile['pair'], profile['instance'] = paired
            if profile['instance'] and profile['instance'] == self.instance():
                raise ValueError('This is the current DeckAway')
        elif not is_tailnet(urlsplit(url).hostname):
            raise ValueError('Update DeckAway on that computer first: this version cannot be connected over the local network')
        if paired and extras:
            profile['urls'] = extras  # Without a pair key another address could never be trusted.
        if old.get('tunnel') and f"tunnel://{old['tunnel']['id']}" in self.addresses(profile):
            profile['tunnel'] = old['tunnel']
        self.keep(profile, old, cookie)
        return {k: profile[k] for k in PUBLIC}

    def keep(self, profile, old, cookie):
        """Write a verified connection down and start its addresses afresh."""
        identity, url = profile['id'], profile['url']
        if old and old.get('tunnel') and old['tunnel'] != profile.get('tunnel'):
            transport.TUNNELS and transport.TUNNELS.route(old['tunnel']['id'], None)
        with self.lock:
            names = {p['name'].casefold() for key,p in self.profiles.items() if key != identity}
            profile['name'] = unique_name(profile['name'], lambda n: n.casefold() in names, 100)
            self.profiles[identity] = profile
            try:
                private_write(self.path, self.profiles)
            except Exception:
                if old:self.profiles[identity] = old
                else:self.profiles.pop(identity, None)
                raise
            if cookie:
                self.cookies[identity] = cookie
                self.proven[identity] = {url: time.monotonic() + PROOF_TTL}
            else:
                self.cookies.pop(identity, None)
                self.proven.pop(identity, None)
            self.routes.pop(identity, None)
            for key in [k for k in self.down if k[0] == identity]:
                del self.down[key]

    def remove(self, identity):
        self.get(identity)
        with self.lock:
            old = self.profiles.pop(identity)
            try:private_write(self.path, self.profiles)
            except Exception:
                self.profiles[identity] = old
                raise
            self.cookies.pop(identity, None)
            self.proven.pop(identity, None)
            self.routes.pop(identity, None)
        self.sync_tunnels()

    def sync_tunnels(self):
        """Tell the hub which computers may hold connections to it and where their panels say they listen."""
        hub = transport.TUNNELS
        if hub is None:
            return
        with self.lock:
            wanted = {p['tunnel']['id']: p['tunnel']['at'] for p in self.profiles.values() if isinstance(p.get('tunnel'), dict)}
        for tid in set(hub.routes) - set(wanted):
            hub.route(tid, None)
        for tid, at in wanted.items():
            hub.route(tid, at)

    def tunnel_allowed(self, tid, secret):
        """Whether a connection dialled in with this credential belongs to a computer saved here."""
        with self.lock:
            saved = next((p['tunnel'] for p in self.profiles.values()
                          if isinstance(p.get('tunnel'), dict) and p['tunnel'].get('id') == tid), None)
        return bool(saved) and same_secret(secret, saved.get('hash'))

    def adopt_tunnel(self, offer):
        """A computer joined with a one-time code: its link becomes a connection, or one more address of the
        connection it already has. It sent a pair key, so this server signs in to it without a password."""
        name, instance, at, pair = (offer.get(k) for k in ('name', 'instance', 'at', 'pair'))
        if (not isinstance(name, str) or not name.strip() or len(name) > 100 or not name.isprintable()
                or not isinstance(instance, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', instance)
                or not isinstance(at, str) or not re.fullmatch(lan.ADDRESS, at) or not isinstance(pair, dict)
                or not re.fullmatch(r'[0-9a-f]{16}', str(pair.get('id'))) or not re.fullmatch(r'[0-9a-f]{64}', str(pair.get('key')))):
            raise ValueError('The computer sent an invalid connection request')
        if instance == self.instance():
            raise ValueError('This is the current DeckAway')
        tid, secret = secrets.token_hex(8), secrets.token_hex(32)
        url = f'tunnel://{tid}'
        with self.lock:
            old = next((copy.deepcopy(p) for p in self.profiles.values() if p.get('instance') == instance), {})
            if old:
                profile = copy.deepcopy(old)
                urls = [u for u in profile.get('urls', []) if transport.tunnel_id(u) is None]
                if transport.tunnel_id(profile['url']) is not None:
                    profile['url'] = url  # Joined again: the new link replaces the old one.
                else:
                    profile['urls'] = urls[:MAX_ADDRESSES - 1] + [url]
                profile['pair'] = {'id': pair['id'], 'key': pair['key']}  # Just made there: surely valid.
            else:
                profile = {'id': secrets.token_hex(12), 'name': name.strip(), 'url': url, 'username': '', 'password': '',
                           'pair': {'id': pair['id'], 'key': pair['key']}, 'instance': instance}
            profile['tunnel'] = {'id': tid, 'hash': secret_hash(secret), 'at': at}
        self.keep(profile, old, None)
        self.sync_tunnels()
        return {'id': tid, 'secret': secret, 'deck': profile['id']}

    def authentication(self, identity, language='en', stale=None, deadline=None):
        """Pass the rejected cookie as `stale` to force a new login unless another request already did.
        deadline (monotonic): give up waiting for another request's login by then."""
        profile = self.get(identity)
        with self.lock:
            gate = self.login_locks.setdefault(identity, threading.Lock())
        if not gate.acquire(timeout=-1 if deadline is None else max(0, deadline - time.monotonic())):
            raise ValueError(SLOW)
        try:
            cookie, error = None, None
            for url in self.candidates(profile):
                try:
                    cookie = self.cookie_for(profile, url, stale)
                    break
                except Unreachable:
                    self.fail(identity, url)
                    error = ValueError('Remote DeckAway is unavailable')
                except ValueError as failure:
                    if len(self.addresses(profile)) == 1:
                        raise
                    self.fail(identity, url)
                    error = error or failure
            if cookie is None:
                raise error
            with self.lock:
                if self.profiles.get(identity) != profile:
                    raise ValueError('DeckAway connection changed; retry the request')
                self.cookies[identity] = cookie
                self.routes[identity] = url
        finally:
            gate.release()
        if re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', language):
            cookie += '; cc_lang=' + language
        # Callers talk to `url`: here it is the address that answered, not always the saved one.
        return {**profile, 'url': url}, cookie

    def direct(self, identity, language='en'):
        """A link that opens the computer's own panel signed in, once: its address is the one the owner entered,
        the secret after `#` comes from the computer itself (`integrations/direct.py`)."""
        if transport.tunnel_id(self.get(identity)['url']) is not None:
            raise ValueError('This computer is reached only through its link to this server: open its panel on it')
        profile, cookie = self.authentication(identity, language)
        try:
            status, _, body = transport.http_request(profile['url'], 'POST', '/api/direct_link', b'{}',
                {'Cookie': cookie, 'Origin': transport.origin(profile['url']), 'Content-Type': 'application/json'}, timeout=10, limit=65536)
            answer = json.loads(body) if status == 200 else {}
            token, local, secure = answer.get('token'), answer.get('lan'), answer.get('https')
        except (OSError, http.client.HTTPException, ValueError, AttributeError):
            raise ValueError('Remote DeckAway did not respond; retry') from None
        if status == 404:
            raise ValueError('Update DeckAway on that computer first: this version cannot be opened directly')
        if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{64}', token):
            raise ValueError('The computer did not give a sign-in link; reconnect it and retry')
        # Its own HTTPS door (Tailscale's name and certificate) comes first: only a secure page gets the microphone.
        if isinstance(secure, str) and SECURE_PANEL.fullmatch(secure):
            return secure + '/direct#' + token
        # Its local network address rides along: a browser in that network continues there (`direct.PAGE`).
        local = '@' + local if isinstance(local, str) and re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}', local) else ''
        return self.get(identity)['url'] + '/direct#' + token + local

    def learn_pair(self, profile, cookie):
        """A connection saved before pairing existed gets its key at a password sign-in, asked once per run.
        Returns the cookie; the saved profile changes underneath, which the caller's check then reports."""
        with self.lock:
            if profile.get('pair') or profile['id'] in self.unpaired:
                return cookie
            self.unpaired.add(profile['id'])
        paired = self.pair(profile['url'], cookie)
        with self.lock:
            if paired and self.profiles.get(profile['id']) == profile:
                updated = {**profile, 'pair': paired[0], 'instance': paired[1]}
                self.profiles[profile['id']] = updated
                try:
                    private_write(self.path, self.profiles)
                    profile.update(updated)  # The caller goes on with what is now saved.
                except (OSError, ValueError):
                    self.profiles[profile['id']] = {k: v for k, v in profile.items()}
        return cookie

    def slot(self, identity):
        with self.lock:
            return self.slots.setdefault(identity, threading.BoundedSemaphore(PER_DECK))

    def request(self, identity, method, path, body=None, language='en', timeout=30, content_type='application/json',
                limit=PROXY_LIMIT, compressed=False):
        """compressed: the deck may send gzip (ttyd's page is 730 KB, 190 KB packed); the body comes back plain.
        timeout: until the answer begins, waiting for a free slot and for another request's login included, so
        requests queued for a computer that went quiet do not add up their waits (a sign-in of its own still
        takes up to its own 10 s)."""
        deadline = time.monotonic() + timeout
        path = remote_path(path)
        if method not in ('GET','POST'):
            raise ValueError('Unsupported remote method')
        stale, rejected, retried = None, 0, False
        for _ in range(3 + MAX_ADDRESSES):
            profile, cookie = self.authentication(identity, language, stale, deadline)
            # Attachment transfers can outlive several polls of the project.
            slot = self.slot((identity, 'controller_files') if urlsplit(path).path == '/api/controller_file' else identity)
            if not slot.acquire(timeout=max(0, deadline - time.monotonic())):
                raise ValueError(SLOW)
            try:
                try:
                    result = transport.http_request(profile['url'], method, path, body,
                        {'Cookie': cookie, 'Origin': transport.origin(profile['url']), 'Content-Type': content_type,
                         'Accept-Encoding': 'gzip' if compressed else 'identity'},
                        timeout=timeout, limit=limit, connect=CONNECT_TIMEOUT if profile.get('urls') else None,
                        deadline=deadline)
                finally:
                    slot.release()
                result = unpacked(result, limit)
            except Unreachable:
                # Nothing was sent, so the request may go to the computer's other address.
                self.fail(identity, profile['url'])
                if len(self.addresses(self.get(identity))) == 1:
                    # A relayed link drops a connection now and then; a read that was never sent is tried once more.
                    if method == 'GET' and not retried and deadline - time.monotonic() > 1:
                        retried = True
                        time.sleep(0.2)
                        continue
                    raise ValueError('Remote DeckAway did not respond; reconnect or retry') from None
                continue
            except (OSError, http.client.HTTPException):
                # Never retry an ambiguous mutation after a transport failure.
                raise ValueError('Remote DeckAway did not respond; reconnect or retry') from None
            location = next((v for k,v in result[1].items() if k.lower() == 'location'), '')
            if result[0] != 401 and not (result[0] in (302,303) and location == '/login'):
                if result[0] in (301,302,303,307,308):
                    raise ValueError('Remote redirects are not supported')
                return result
            stale, rejected = cookie.split('; cc_lang=', 1)[0], rejected + 1
            if rejected == 2:
                break
        raise ValueError('Remote authentication expired; reconnect this DeckAway' if rejected else
                         'Remote DeckAway did not respond; reconnect or retry')

    def request_stream(self, identity, path, stream, length, language='en', timeout=300):
        """Raw upload relayed in chunks, so the gateway never holds a whole file in memory. A streamed body
        cannot be sent twice, so the login is refreshed first and a later 401 is reported, never replayed."""
        path = remote_path(path)
        self.request(identity, 'GET', '/api/version', language=language, timeout=10)
        profile, cookie = self.authentication(identity, language)
        body = LimitedReader(stream, length)
        try:
            result = transport.http_request(profile['url'], 'POST', path, body,
                {'Cookie': cookie, 'Origin': transport.origin(profile['url']), 'Content-Type': 'application/octet-stream',
                 'Content-Length': str(length), 'Accept-Encoding': 'identity'}, timeout=timeout, limit=1024*1024)
        except (OSError, http.client.HTTPException) as error:
            # How far it got tells a browser that sent less than it declared from a computer that stopped reading.
            print(f'deck upload: {type(error).__name__} after {length - body.remaining} of {length} bytes',
                  file=sys.stderr, flush=True)
            raise ValueError('Remote DeckAway did not respond; retry the upload') from None
        if result[0] in (301,302,303,307,308,401):
            raise ValueError('Remote DeckAway did not accept the upload; retry it')
        return result

    def _model_authentication(self, identity, instance, deadline, excluded=()):
        try:
            profile = self.get(identity)
        except ValueError:
            raise PairedModelError(412, 'Reconnect the computer that provides this model') from None
        pair = profile.get('pair')
        if (not isinstance(pair, dict) or not isinstance(pair.get('id'), str) or not isinstance(pair.get('key'), str)
                or not re.fullmatch(r'[0-9a-f]{16}', pair['id']) or not re.fullmatch(r'[0-9a-f]{64}', pair['key'])
                or not isinstance(profile.get('instance'), str) or not IDENTITY.fullmatch(profile['instance'])):
            raise PairedModelError(412, 'Reconnect this computer before using its paired models')
        if profile['instance'] != instance:
            raise PairedModelError(409, 'The saved model belongs to a different DeckAway installation')
        with self.lock:
            gate = self.login_locks.setdefault(identity, threading.Lock())
        if not gate.acquire(timeout=max(0, deadline - time.monotonic())):
            raise PairedModelError(503, SLOW)
        try:
            here = self.local_address()
            with self.lock:
                if here != self.network:
                    self.network, self.proven = here, {}
                saved_cookie = self.cookies.get(identity)
            for raw_url in self.candidates(profile):
                if time.monotonic() >= deadline:
                    break
                url = deck_url(raw_url)
                if url in excluded:
                    continue
                with self.lock:
                    proven = self.proven.get(identity, {}).get(url, 0) > time.monotonic()
                reused = bool(proven and saved_cookie and not excluded)
                try:
                    # Even a saved Tailscale route must prove its pair before it receives a prompt.
                    cookie = saved_cookie if reused else self.prove(url, pair, not saved_cookie) or saved_cookie
                except (Unreachable, ValueError):
                    self.fail(identity, url)
                    continue
                if not cookie:
                    continue
                with self.lock:
                    if self.profiles.get(identity) != profile or self.network != here:
                        raise PairedModelError(409, 'The connected DeckAway changed; retry the model request')
                    if not reused:
                        self.proven.setdefault(identity, {})[url] = time.monotonic() + PROOF_TTL
                    self.cookies[identity] = cookie
                    self.routes[identity] = url
                    return profile, url, cookie
        finally:
            gate.release()
        raise PairedModelError(502, 'The connected DeckAway did not respond to the pair check')

    def _model_routes(self, identity, instance, deadline):
        attempted = set()
        saved = None
        while len(attempted) < MAX_ADDRESSES and time.monotonic() < deadline:
            profile, url, cookie = self._model_authentication(identity, instance, deadline, attempted)
            if saved is not None and profile != saved:
                raise PairedModelError(409, 'The connected DeckAway changed; retry the model request')
            saved = profile
            yield profile, url, cookie
            # The caller continues only when its connect failed before any bytes were sent.
            attempted.add(url)
            if all(deck_url(address) in attempted for address in self.addresses(profile)):
                return

    def _check_model_route(self, profile, url):
        here = self.local_address()
        identity = profile['id']
        with self.lock:
            if (self.profiles.get(identity) != profile or self.network != here
                    or self.proven.get(identity, {}).get(url, 0) <= time.monotonic()):
                raise PairedModelError(409, 'The connected DeckAway changed; retry the model request')

    def _expired_model_cookie(self, identity, cookie):
        with self.lock:
            if self.cookies.get(identity) == cookie:
                self.cookies.pop(identity, None)

    def model_catalog(self, identity):
        """Read the model list of the paired installation, through its authenticated panel."""
        try:
            instance = self.get(identity).get('instance')
        except ValueError:
            raise PairedModelError(412, 'Reconnect this computer before using its paired models') from None
        deadline = time.monotonic() + 18
        slot = self.slot(identity)
        if not slot.acquire(timeout=max(0, deadline - time.monotonic())):
            raise PairedModelError(503, SLOW)
        try:
            for profile, url, cookie in self._model_routes(identity, instance, deadline):
                self._check_model_route(profile, url)
                try:
                    status, _, body = transport.http_request(url, 'GET', '/api/model_catalog',
                        headers={'Cookie': cookie, 'Origin': transport.origin(url), 'Accept-Encoding': 'identity'},
                        timeout=12, limit=256 * 1024, connect=CONNECT_TIMEOUT, deadline=deadline)
                except Unreachable:
                    self.fail(identity, url)
                    continue
                except (OSError, ValueError, http.client.HTTPException):
                    raise PairedModelError(502, 'The connected DeckAway model catalog is unreachable') from None
                break
            else:
                raise PairedModelError(502, 'The connected DeckAway model catalog is unreachable') from None
        finally:
            slot.release()
        if status == 401:
            self._expired_model_cookie(identity, cookie)
            raise PairedModelError(401, 'The connected DeckAway sign-in expired; retry or reconnect')
        if status == 404:
            raise PairedModelError(404, 'Update DeckAway on the computer that runs the model')
        try:
            result = json.loads(body) if status == 200 else None
        except (ValueError, UnicodeError):
            result = None
        if not isinstance(result, dict) or result.get('instance') != instance:
            raise PairedModelError(409, 'The model catalog did not match the paired DeckAway installation')
        if not isinstance(result.get('models'), list) or not isinstance(result.get('name'), str):
            raise PairedModelError(502, 'The connected DeckAway returned an invalid model catalog')
        return result

    @contextmanager
    def open_model(self, descriptor, path, payload, headers=None, timeout=600, *, lease_key=None):
        """Yield the authenticated response immediately after headers. A submitted prompt is never replayed."""
        descriptor = paired_model_descriptor(descriptor)
        identity, instance, provider = (descriptor[k] for k in ('deck', 'instance', 'profile'))
        if (path != '/lease' and path not in MODEL_PATHS) or not isinstance(payload, dict) or payload.get('model') != descriptor['model']:
            raise PairedModelError(400, 'The request does not match the paired model')
        body = json.dumps(payload, ensure_ascii=False).encode()
        if len(body) > MODEL_REQUEST_LIMIT:
            raise PairedModelError(413, 'Paired model request is too large')
        deadline = time.monotonic() + timeout
        slot = self.slot((identity, "lease") if path == "/lease" else identity)
        if not slot.acquire(timeout=max(0, deadline - time.monotonic())):
            raise PairedModelError(503, SLOW)
        connection = response = None
        try:
            for profile, url, cookie in self._model_routes(identity, instance, deadline):
                wait = deadline - time.monotonic()
                if wait <= 0:
                    raise PairedModelError(502, 'The connected DeckAway model server did not respond')
                try:
                    if transport.tunnel_id(url) is None:
                        parsed = urlsplit(url)
                        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=min(wait, CONNECT_TIMEOUT))
                    else:
                        connection = transport.Connection(url, timeout=min(wait, CONNECT_TIMEOUT))
                    connection.connect()
                except OSError:
                    self.fail(identity, url)
                    if connection is not None:
                        connection.close()
                    connection = None
                    continue
                break
            else:
                raise PairedModelError(502, 'The connected DeckAway model server did not respond')
            self._check_model_route(profile, url)
            try:
                sock = connection.sock
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                request_headers = {**model_headers(headers), 'Cookie': cookie, 'Origin': transport.origin(url),
                                   'X-DeckAway-Instance': instance, 'X-DeckAway-Model-Profile': provider,
                                   'Accept-Encoding': 'identity'}
                if path == '/lease':
                    request_headers['X-DeckAway-Lease'] = lease_key
                connection.request('POST', '/api/model_lease' if path == '/lease' else MODEL_PATHS[path], body, request_headers)
                response = connection.getresponse()
                sock.settimeout(timeout)
            except (OSError, http.client.HTTPException):
                raise PairedModelError(502, 'The connected DeckAway model server did not respond') from None
            if response.status == 401:
                self._expired_model_cookie(identity, cookie)
                # A peer session expired. The caller's own relay/API credential is still valid.
                raise PairedModelError(503, 'The connected DeckAway sign-in expired; retry or reconnect')
            if 300 <= response.status < 400:
                raise PairedModelError(502, 'Connected DeckAway model redirects are not supported')
            if (response.getheader('X-DeckAway-Instance') != instance
                    or response.getheader('X-DeckAway-Model-Profile') != provider):
                raise PairedModelError(409, 'The model response did not match the paired DeckAway and profile')
            yield response
        finally:
            try:
                if response is not None:
                    response.close()
            finally:
                try:
                    if connection is not None:
                        connection.close()
                finally:
                    slot.release()

    def terminal_socket(self, identity, language='en'):
        for _ in range(1 + MAX_ADDRESSES):
            profile, cookie = self.authentication(identity, language)
            try:
                # A computer with one address may take its time: Tailscale builds the path to a waking machine.
                link = transport.dial(profile['url'], CONNECT_TIMEOUT if profile.get('urls') else 10)
                link.settimeout(10)
                return link, transport.origin(profile['url']), cookie
            except OSError:
                self.fail(identity, profile['url'])
                if len(self.addresses(self.get(identity))) == 1:
                    break
        raise ValueError('Remote terminal is unavailable')



class UnavailableDecks:
    """Stands in when decks.json is unreadable so the panel still starts and never overwrites it."""
    def __init__(self, message):
        self.message = message

    def status(self):
        return {'decks': [], 'discovery': {'phase': 'idle', 'results': []}}

    def unavailable(self, *args, **kwargs):
        raise ValueError(self.message)

    get = save = remove = discover = request = request_stream = terminal_socket = authentication = direct = unavailable
    adopt_tunnel = unavailable

    def tunnel_allowed(self, *args):
        return False

    def sync_tunnels(self):
        pass
    model_catalog = open_model = unavailable

    def fail(self, *args):
        pass
