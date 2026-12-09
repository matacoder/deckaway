"""Private LM Studio profiles and bounded discovery: known Tailscale peers and the local network."""
import concurrent.futures
import copy
import hashlib
import http.client
import ipaddress
import json
import math
from pathlib import Path
import secrets
from .names import unique_name
import shutil
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit
from . import lan
from .lan import is_lan, neighbours
from .relay import IDENTITY, paired_model_descriptor, private_write, read_json

TAILNET_IPV6 = ipaddress.ip_network('fd7a:115c:a1e0::/48')


class RemoteError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__('Authentication required' if status in (401, 403) else 'Server request failed (%s)' % status)


def endpoint(value):
    if not isinstance(value, str) or any(ord(c) < 33 for c in value):
        raise ValueError('Invalid server URL')
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('Use an HTTP or HTTPS URL without credentials')
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise ValueError('Invalid port')
    return value.rstrip('/').removesuffix('/v1')


def request(url, path, method='GET', body=None, key='', timeout=3, *, verify=None):
    parsed = urlsplit(endpoint(url))
    connection = (http.client.HTTPSConnection if parsed.scheme == 'https' else http.client.HTTPConnection)(parsed.hostname, parsed.port, timeout=timeout)
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json', 'anthropic-version': '2023-06-01'}
    if key:
        headers.update({'Authorization': 'Bearer ' + key, 'x-api-key': key})
    try:
        if verify is not None:
            connection.connect()
            verify(connection.sock)
        connection.request(method, parsed.path.rstrip('/') + path, json.dumps(body) if body is not None else None, headers)
        response = connection.getresponse()
        if response.status != 200:
            raise RemoteError(response.status)
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError('Server response too large')
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError('Invalid server response')
        return result
    finally:
        connection.close()


def models(url, key='', timeout=3):
    result = None
    for path in ('/api/v1/models', '/api/v0/models', '/v1/models'):
        try:
            result = request(url, path, key=key, timeout=timeout)
            break
        except RemoteError as error:
            if error.status != 404:
                raise
    if result is None:
        raise ValueError('Model API unavailable')
    output = []
    for item in (result.get('models') or result.get('data') or [])[:128]:
        if not isinstance(item, dict) or item.get('type') in ('embedding', 'embeddings'):
            continue
        identity = item.get('key') or item.get('id')
        if not isinstance(identity, str) or not identity or len(identity) > 240 or not identity.isprintable():
            continue
        instances = item.get('loaded_instances') or []
        config = instances[0].get('config', {}) if instances and isinstance(instances[0], dict) else {}
        quant = item.get('quantization')
        output.append({'id': identity, 'name': str(item.get('display_name') or identity)[:240], 'loaded': bool(instances) or item.get('state') == 'loaded', 'context_length': config.get('context_length'), 'max_context_length': item.get('max_context_length'), 'quantization': quant.get('name') if isinstance(quant, dict) else quant, 'trained_for_tool_use': (bool(item.get('capabilities', {}).get('trained_for_tool_use')) if isinstance(item.get('capabilities'), dict) else 'tool_use' in (item.get('capabilities') or [])), 'tool_tested': False})
    return output


METRICS = ('tokens_per_second', 'time_to_first_token_seconds', 'input_tokens', 'output_tokens', 'total_output_tokens', 'reasoning_output_tokens', 'model_load_time_seconds', 'request_time_seconds', 'cache_read_input_tokens', 'cache_creation_input_tokens')


class LMStudio:
    def __init__(self, directory, local_address=lambda: lan.lan_address()):
        self.directory = Path(directory)
        self.path = self.directory / 'lmstudio.json'
        if self.directory.is_symlink() or self.path.is_symlink():
            raise ValueError('Private configuration must not be a symlink')
        self.lock = threading.RLock()
        self.profiles = read_json(self.path, {})
        self.job = {'phase': 'idle', 'results': [], 'checked': 0, 'total': 0, 'error': ''}
        self.cancel = threading.Event()
        self.local_address = local_address

    def public(self, profile):
        return copy.deepcopy({k: v for k, v in profile.items() if k != 'key'}) | {'key_saved': bool(profile.get('key'))}

    def status(self):
        with self.lock:
            # The relay may belong to an older panel process after a restart.
            self.profiles = read_json(self.path, self.profiles)
            profiles = [self.public(p) for p in self.profiles.values()]
            live = []
            for path in list((self.directory / 'live-requests').glob('*.json'))[:128]:
                try:
                    sample = read_json(path, {})
                    age = time.time() - sample.get('updated_at', 0)
                    if 0 <= age <= 660:
                        sample['request_time_seconds'] = sample.get('request_time_seconds', 0) + age
                        live.append(sample)
                    elif age > 660:
                        path.unlink(missing_ok=True)
                except (ValueError, OSError, TypeError):
                    continue
            for profile in profiles:
                profile['activity'] = [s for s in live if s.get('profile') == profile['id']]
            return {'available': True, 'profiles': profiles, 'discovery': copy.deepcopy(self.job)}

    def get(self, identity):
        with self.lock:
            if not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or identity not in self.profiles:
                raise ValueError('Unknown LM Studio profile')
            return copy.deepcopy(self.profiles[identity])

    def persist(self):
        private_write(self.path, self.profiles)

    def save(self, data):
        if 'paired_model' in data:
            raise ValueError('Paired models are added from a connected DeckAway computer')
        url = endpoint(data.get('url', ''))
        name = data.get('name', '')
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or not name.isprintable():
            raise ValueError('Invalid profile name')
        key = data.get('key', '')
        if not isinstance(key, str) or len(key) > 4096 or any(ord(c) < 32 or ord(c) > 126 for c in key):
            raise ValueError('Invalid API key')
        if 'clear_key' in data and not isinstance(data['clear_key'], bool):
            raise ValueError('Invalid clear_key value')
        with self.lock:
            identity = data.get('id') or secrets.token_hex(12)
            old = self.get(identity) if data.get('id') else {}
            if 'paired_model' in old:
                raise ValueError('Paired model connections cannot be edited as server URLs')
            p = old if old.get('url') == url else {'models': [], 'status': 'unchecked', 'error': '', 'performance': {}, 'measurements': {}}
            used = {p['name'].casefold() for key, p in self.profiles.items() if key != identity}
            name = unique_name(name.strip(), lambda candidate: candidate.casefold() in used, 100)
            p.update(id=identity, name=name, url=url, key='' if data.get('clear_key') else key or (old.get('key', '') if old.get('url') == url else ''))
            self.profiles[identity] = p
            self.persist()
            return self.public(p)

    def register_managed(self, release_id, name, url, model, key, context):
        url = endpoint(url)
        parsed = urlsplit(url)
        if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port or parsed.path or not key:
            raise ValueError('Managed models require an authenticated loopback server')
        identity = hashlib.sha256(('deckaway-local:' + release_id).encode()).hexdigest()[:24]
        with self.lock:
            old = self.profiles.get(identity)
            # The url may change: a Windows model moves off a port reserved after a reboot.
            if old and (old.get('managed_release') != release_id
                        or [item['id'] for item in old['models']] != [model]):
                raise ValueError('Saved local model profile differs from its release')
            profile = dict(old or {}, id=identity, name=name, url=url, key=key, managed_release=release_id,
                           status='online', error='', models=[dict(id=model, name=model, loaded=True,
                               context_length=context, max_context_length=context, trained_for_tool_use=True,
                               tool_tested=True)])
            profiles = {**self.profiles, identity: profile}
            private_write(self.path, profiles)
            self.profiles = profiles
            return identity

    def register_paired(self, metadata):
        descriptor = paired_model_descriptor(metadata.get('paired_model'))
        name = metadata.get('name')
        models = metadata.get('models')
        if (not isinstance(name, str) or not name.strip() or len(name) > 100 or not name.isprintable()
                or not isinstance(models, list) or len(models) != 1 or not isinstance(models[0], dict)
                or models[0].get('id') != descriptor['model']):
            raise ValueError('Invalid paired model catalog entry')
        model = models[0]
        context = model.get('context_length')
        if context is not None and (type(context) is not int or not 4 <= context <= 10000000):
            raise ValueError('Invalid paired model context size')
        alias = descriptor['model']
        identity = hashlib.sha256(('deckaway-paired:' + json.dumps(descriptor, sort_keys=True)).encode()).hexdigest()[:24]
        with self.lock:
            old = self.profiles.get(identity)
            if old is not None and (old.get('paired_model') != descriptor or old.get('url') or 'key' in old):
                raise ValueError('Saved paired model differs from the verified catalog')
            used = {p['name'].casefold() for key, p in self.profiles.items() if key != identity}
            name = unique_name(name.strip(), lambda candidate: candidate.casefold() in used, 100)
            entry = dict(id=alias, name=alias, loaded=True, context_length=context, max_context_length=context,
                         trained_for_tool_use=model.get('trained_for_tool_use') is True,
                         tool_tested=model.get('tool_tested') is True)
            profile = dict(old or {}, id=identity, name=name, url='', paired_model=descriptor, status='online',
                           error='', models=[entry])
            profiles = {**self.profiles, identity: profile}
            private_write(self.path, profiles)
            self.profiles = profiles
            return identity

    def remove(self, identity):
        with self.lock:
            self.get(identity)
            del self.profiles[identity]
            self.persist()

    def remove_managed(self, release, identity):
        with self.lock:
            profile = self.profiles.get(identity)
            if profile is None:
                return
            if profile.get('managed_release') != release:
                raise ValueError('The managed release does not own this model profile')
            profiles = {key: value for key, value in self.profiles.items() if key != identity}
            private_write(self.path, profiles)
            self.profiles = profiles

    def probe(self, identity):
        p = self.get(identity)
        if 'paired_model' in p:
            raise ValueError('Refresh paired model availability from its connected DeckAway computer')
        try:
            found = models(p['url'], p.get('key', ''))
            verified = {m['id'] for m in p['models'] if m.get('tool_tested')}
            for model in found:
                model['tool_tested'] = model['id'] in verified
            updates = {'models': found, 'status': 'online', 'error': ''}
        except Exception as error:
            updates = {'status': 'needs_key' if isinstance(error, RemoteError) and error.status in (401, 403) else 'offline', 'error': 'Authentication required' if isinstance(error, RemoteError) and error.status in (401, 403) else 'Could not connect to model API'}
        with self.lock:
            current = self.profiles.get(identity)
            if current is None or current['url'] != p['url']:
                raise ValueError('Profile changed during request')
            current.update(updates, last_checked=time.time())
            self.persist()
            return self.public(current)

    def selected(self, data):
        p = self.get(data.get('id'))
        model = data.get('model')
        if model not in [m['id'] for m in p['models']]:
            raise ValueError('Select a known model')
        return p, model

    def test(self, data):
        p, model = self.selected(data)
        if 'paired_model' in p:
            raise ValueError('Run the tool test on the DeckAway computer that owns this model')
        try:
            answer = request(p['url'], '/v1/messages', 'POST', {'model': model, 'max_tokens': 512, 'messages': [{'role': 'user', 'content': 'Call deck_healthcheck with ok=true.'}], 'tools': [{'name': 'deck_healthcheck', 'description': 'Connection test', 'input_schema': {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']}}], 'tool_choice': {'type': 'any'}}, p.get('key', ''), 30)
            ok = any(isinstance(item, dict) and item.get('type') == 'tool_use' and item.get('name') == 'deck_healthcheck' and item.get('input', {}).get('ok') is True for item in answer.get('content', []))
            result = {'ok': ok}
            if not ok:
                result['error'] = 'Model did not return a valid tool call'
            with self.lock:
                if identity := self.profiles.get(p['id']):
                    if identity['url'] != p['url']:
                        raise ValueError('Profile changed during request')
                    for item in identity['models']:
                        if item['id'] == model:
                            item['tool_tested'] = ok
                    self.persist()
        except Exception:
            result = {'ok': False, 'error': 'Tool test failed'}
        return {'profile': self.public(self.get(p['id'])), 'result': result}

    def record(self, identity, model, metrics, source='session'):
        clean = {k: v for k, v in metrics.items() if k in METRICS and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0}
        with self.lock:
            if identity not in self.profiles:
                return
            sample = dict(clean, model=model, source=source, measured_at=time.time())
            self.profiles[identity]['performance'] = sample
            self.profiles[identity].setdefault('measurements', {}).setdefault(source, {})[model] = sample
            self.persist()

    def benchmark(self, data):
        p, model = self.selected(data)
        if 'paired_model' in p:
            raise ValueError('Run model benchmarks on the DeckAway computer that owns this model')
        try:
            answer = request(p['url'], '/api/v1/chat', 'POST', {'model': model, 'input': 'Count from 1 to 20.', 'max_output_tokens': 96, 'store': False}, p.get('key', ''), 60)
            stats = answer.get('stats')
            if not isinstance(stats, dict) or not any(k in stats for k in METRICS):
                raise ValueError('No measured statistics')
            if self.get(p['id'])['url'] != p['url']:
                raise ValueError('Profile changed during benchmark')
            self.record(p['id'], model, stats, 'benchmark')
            result = {'ok': True}
        except Exception:
            result = {'ok': False, 'error': 'Benchmark unavailable; requires native LM Studio chat statistics'}
        return {'profile': self.public(self.get(p['id'])), 'result': result}

    def merge_local(self, ports):
        """One row per server: a machine found both over Tailscale and in the local network keeps its
        Tailscale row; one found only locally gets its Tailscale name when Tailscale knows it."""
        try:
            names = self.local_names(self.tailscale_nodes(), self.local_address())  # Read again: probing made the direct paths.
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
            names = {}
        with self.lock:
            over_tailscale = {(row['name'], urlsplit(row['url']).port) for row in self.job['results'] if not is_lan(urlsplit(row['url']).hostname)}
            kept = []
            for row in self.job['results']:
                parsed = urlsplit(row['url'])
                name = names.get(parsed.hostname) if is_lan(parsed.hostname) else None
                if name and (name, parsed.port) in over_tailscale:
                    continue
                kept.append({**row, 'name': name} if name else row)
            self.job['results'] = kept

    def discover(self, data):
        if data.get('cancel') is True:
            self.cancel.set()
            return self.status()['discovery']
        ports = data.get('ports', [1234])
        if not isinstance(ports, list) or not 1 <= len(ports) <= 8 or any(type(p) is not int or not 1 <= p <= 65535 for p in ports):
            raise ValueError('Choose up to eight valid ports')
        with self.lock:
            if self.job['phase'] == 'running':
                return copy.deepcopy(self.job)
            self.cancel.clear()
            self.job = {'phase': 'running', 'results': [], 'checked': 0, 'total': 0, 'error': ''}
        threading.Thread(target=self._discover, args=(list(dict.fromkeys(ports)),), daemon=True).start()
        return self.status()['discovery']

    def tailscale_nodes(self):
        binary = shutil.which('tailscale')
        mac = Path('/Applications/Tailscale.app/Contents/MacOS/Tailscale')
        binary = binary or (str(mac) if mac.is_file() else None)
        if not binary:
            raise ValueError('Tailscale is not installed')
        result = subprocess.run([binary, 'status', '--json'], capture_output=True, text=True, timeout=5, check=True, input="")
        nodes = json.loads(result.stdout)
        return [nodes.get('Self', {})] + list((nodes.get('Peer') or {}).values())

    @staticmethod
    def tailscale_targets(nodes, ports):
        targets, seen = [], set()
        for node in nodes:
            if node.get('Online') is False:
                continue
            for raw in node.get('TailscaleIPs', []):
                try:
                    ip = ipaddress.ip_address(raw)
                    if ip not in lan.TAILNET and ip not in TAILNET_IPV6:
                        continue
                except ValueError:
                    continue
                if str(ip) in seen:
                    continue
                seen.add(str(ip))
                host = '[' + str(ip) + ']' if ip.version == 6 else str(ip)
                targets.extend((str(node.get('HostName') or node.get('DNSName') or ip)[:100], 'http://' + host + ':' + str(port)) for port in ports)
                break
            if len(seen) >= 128:
                break
        return targets

    @staticmethod
    def local_names(nodes, own):
        """Local address -> Tailscale name of the same machine: Tailscale reports where it reaches a peer
        directly, and a peer in our network is reached at its local address."""
        names = {}
        for index, node in enumerate(nodes):
            name = str(node.get('HostName') or node.get('DNSName') or '')[:100]
            direct = str(node.get('CurAddr') or '').rsplit(':', 1)[0]
            for address in ([own] if index == 0 and own else []) + [direct]:
                if name and is_lan(address):
                    names[address] = name
        return names

    def local_targets(self, ports, pool):
        """Machines of the local network with one of the ports open; nothing else there is asked for models."""
        own = self.local_address()
        if not own:
            return []
        pairs = [(address, port) for port in ports for address in neighbours(own) + [own]]
        def is_open(pair):
            if self.cancel.is_set():
                return False
            try:
                socket.create_connection(pair, timeout=0.4).close()
                return True
            except OSError:
                return False
        return [(address, f'http://{address}:{port}') for (address, port), found in zip(pairs, pool.map(is_open, pairs)) if found]

    def _discover(self, ports):
        try:
            try:
                nodes = self.tailscale_nodes()
            except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
                nodes = None  # A computer without Tailscale still has its local network.
            with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
                local = self.local_targets(ports, pool)
            if nodes is None and not self.local_address():
                raise ValueError('No network to search')
            targets = self.tailscale_targets(nodes or [], ports) + local
            with self.lock:
                self.job['total'] = len(targets)
            deadline = time.monotonic() + 30
            def check(target):
                if self.cancel.is_set() or time.monotonic() >= deadline:
                    return False
                name, url = target
                try:
                    return {'name': name, 'url': url, 'status': 'online', 'models': models(url, timeout=1.5)}
                except RemoteError as error:
                    return {'name': name, 'url': url, 'status': 'needs_key', 'models': []} if error.status in (401, 403) else None
                except Exception:
                    return None
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                for found in pool.map(check, targets):
                    with self.lock:
                        if found is not False:
                            self.job['checked'] += 1
                        if found:
                            self.job['results'].append(found)
            self.merge_local(ports)
            with self.lock:
                self.job['phase'] = 'cancelled' if self.cancel.is_set() else 'error' if self.job['checked'] < self.job['total'] else 'done'
                if self.job['phase'] == 'error':
                    self.job['error'] = 'Discovery timed out; some nodes were not checked'
        except Exception:
            with self.lock:
                self.job.update(phase='error', error='Could not search: neither Tailscale nor a local network was found')
