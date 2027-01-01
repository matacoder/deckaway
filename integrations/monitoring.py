"""Read-only, origin-pinned monitoring clients. No proxies, cookies or redirects."""
import base64
import hashlib
import http.client
import json
import re
import time
import ssl
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

KINDS = {'bugsink': 'Bugsink', 'beszel': 'Beszel', 'victorialogs': 'VictoriaLogs'}
LIMIT = 2_000_000


class SourceError(ValueError):
    """Only these fixed messages may be shown to an owner."""


def reason(error, fallback):
    if isinstance(error, SourceError):
        return str(error)
    if isinstance(error, ssl.SSLCertVerificationError):
        return 'Проверьте сертификат HTTPS на сервере.'
    if isinstance(error, TimeoutError):
        return 'Сервер не ответил вовремя. Проверьте сеть и повторите.'
    return fallback


def origin(value):
    p = urlsplit(value)
    if (not p.hostname or p.username is not None or p.path not in ('', '/') or p.query or p.fragment
            or re.search(r'[\\\s?#]', value) or not (p.scheme == 'https' or
            p.scheme == 'http' and p.hostname in ('127.0.0.1', '::1'))):
        raise SourceError('Укажите адрес HTTPS без пути')
    return f'{p.scheme}://{p.netloc}'


def clean(text):
    text = re.sub(r'[\w.+-]+@[\w-]+\.[\w.-]+', '***', text)
    # Match phone groups, leaving timestamps and longer numeric IDs intact.
    text = re.sub(r'(?<!\w)(?:\+(?:[ ()-]*\d){7,15}|'
                  r'(?:[78][ -]?)?\(?\d{3}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2})(?!\d)', '***', text)
    text = re.sub(r'(?i)(bearer|token|password|secret|key)["\s:=]+\S+|[\w-]{32,}', '***', text)
    return ' '.join(text.split())[:240]


SWARM_SUFFIX = r'\.[0-9]+\.[a-z0-9]+'


def application(name):
    return re.sub(SWARM_SUFFIX + r'\Z', '', name)


def log_filter(name):
    pattern = '^' + re.escape(name) + '(' + SWARM_SUFFIX + ')?$'
    return 'container_name:~' + json.dumps(pattern)


class Client:
    def __init__(self, kind, url, key):
        self.kind, self.url = kind, origin(url)
        self.deadline = time.monotonic() + 35
        self.remaining = 12 * LIMIT
        self.live = set()
        self.auth = ''
        self.key = key
        if kind == 'beszel' and ':' in key:
            user, password = key.split(':', 1)
            self.auth = self.get('/api/collections/users/auth-with-password',
                                 body={'identity': user, 'password': password})['token']
        elif kind == 'victorialogs' and ':' in key:
            self.auth = 'Basic ' + base64.b64encode(key.encode()).decode()
        elif key:
            self.auth = key if kind == 'beszel' else 'Bearer ' + key

    def get(self, path, params=None, body=None, lines=False):
        target = urlsplit(self.url)
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        cls = http.client.HTTPSConnection if target.scheme == 'https' else http.client.HTTPConnection
        options = {}
        if target.scheme == 'https' and not ssl.get_default_verify_paths().cafile and Path('/etc/ssl/cert.pem').is_file():
            options['context'] = ssl.create_default_context(cafile='/etc/ssl/cert.pem')
        conn = cls(target.hostname, target.port, timeout=min(8, left), **options)
        headers = {'Content-Type': 'application/json'}
        if self.auth:
            headers['Authorization'] = self.auth
        try:
            conn.request('POST' if body else 'GET', path + ('?' + urlencode(params) if params else ''),
                         json.dumps(body) if body else None, headers)
            response = conn.getresponse()
            if response.status in (401,403):
                raise SourceError('Сервер отказал в доступе. Проверьте ключ и права чтения.')
            if 300 <= response.status < 400:
                raise SourceError('Сервер перенаправил запрос. Укажите конечный адрес HTTPS.')
            if response.status != 200:
                raise ValueError
            length = response.length
            raw = bytearray()
            while len(raw)<=LIMIT:
                if time.monotonic() >= self.deadline:
                    raise TimeoutError
                block = response.read1(min(65536,LIMIT+1-len(raw)))
                if not block:
                    break
                raw.extend(block)
            self.remaining -= len(raw)
            if self.remaining < 0:
                raise ValueError
            if len(raw) > LIMIT:
                raise OverflowError
            if length is not None and len(raw) != length:
                raise ValueError
            if lines:
                if raw and not raw.endswith(b'\n'):
                    raise ValueError
                return [json.loads(line) for line in raw.splitlines()]
            return json.loads(raw)
        finally:
            conn.close()

    def bugs(self, collection, **params):
        path = '/api/canonical/0/' + collection + '/'
        page = self.get(path, params)
        for _ in range(100):
            if not isinstance(page['results'],list):
                raise ValueError
            yield from page['results']
            if page['next'] is None:
                return
            nxt = urlsplit(page['next'])
            # A TLS-terminating proxy may advertise http. Only reuse the query on our pinned origin.
            target = urlsplit(self.url)
            if (nxt.path != path or nxt.netloc and
                    (nxt.netloc != target.netloc or nxt.scheme not in (target.scheme, 'http'))):
                raise ValueError
            if 'project' in params and parse_qs(nxt.query).get('project') != [str(params['project'])]:
                raise ValueError
            page = self.get(path + '?' + nxt.query)
        raise OverflowError

    def records(self, collection, **params):
        for number in range(1, 101):
            page = self.get('/api/collections/'+collection+'/records',
                            dict(params, page=number, perPage=200, sort='id'))
            if (page['page'] != number or page['totalPages'] < 0 or not isinstance(page['items'],list)
                    or number < page['totalPages'] and not page['items']):
                raise ValueError
            yield from page['items']
            if number >= page['totalPages']:
                return
        raise OverflowError

    def logs(self, query, **params):
        return self.get('/select/logsql/query', dict(params, query=query), lines=True)

    def options(self):
        if self.kind == 'victorialogs':
            rows = self.logs('_time:1d * | stats by (container_name) count() lines')
            return {name: name for r in rows if r.get('container_name') and (name := application(r['container_name']))}
        rows = (self.bugs('projects') if self.kind == 'bugsink' else self.records('systems', fields='id,name'))
        return {str(r['id']): r['name'] for r in rows}

    def window(self, name, start, end):
        # Compare with an independent count. Never page past a tie or advance on truncation.
        query = log_filter(name) + ' _msg:~"(?i)(error|panic|fatal|exception|failed|crash)"'
        params = dict(start=start, end=end)
        try:
            count, = self.logs(query+' | stats count() n', **params)
            if int(count['n']) > 1000:
                raise OverflowError
            rows = self.logs(query, limit=1001, **params)
            if len(rows) != int(count['n']):
                raise ValueError
            return rows
        except OverflowError:
            if end-start <= 1:
                raise
            mid = (start+end)//2
            return self.window(name, start, mid) + self.window(name, mid, end)

    def issues(self, identity, result):
        count = 0
        for r in self.bugs('issues', project=identity):
            if str(r['project']) != identity or type(r['is_resolved']) is not bool:
                raise ValueError
            count += 1
            if r.get('is_muted') and not r['is_resolved']:
                continue
            key = 'issue/'+str(r['id'])
            result[key] = None if r['is_resolved'] else (
                f"{r['calculated_type']} · {r['digested_event_count']} · {r['last_seen']} · {r.get('calculated_value') or ''}")
        return count

    def system(self, identity, result):
        if not re.fullmatch('[a-zA-Z0-9_-]+', identity):
            raise ValueError
        system, = self.records('systems', filter=f"id='{identity}'")
        if system['id'] != identity or system['status'] not in ('up','down','paused','pending'):
            raise ValueError
        name = system['name']
        if system['status'] in ('up','down'):
            result['server/'+identity] = name+' down' if system['status']=='down' else None
        count = 1
        for collection in ('alerts','containers'):
            for r in self.records(collection, filter=f"system='{identity}'"):
                if r['system'] != identity:
                    raise ValueError
                count += 1
                key = collection+'/'+str(r['id'])
                if collection == 'alerts':
                    if type(r['triggered']) is not bool:
                        raise ValueError
                    result[key] = name+' · '+r['name'] if r['triggered'] else None
                else:
                    container_status(result, key, name, r)
        return count

    def log_events(self, identity, start, end, result):
        count = 0
        # Only positive evidence of activity allows closing a quiet episode.
        alive, = self.logs(log_filter(identity) + ' | stats count() n',
                           start=max(start,end-300), end=end)
        if int(alive['n']) > 0:
            self.live.add(identity)
        for r in self.window(identity, start, end):
            if application(r['container_name']) != identity or not r['_time']:
                raise ValueError
            count += 1
            line = r['_msg']
            for secret in (self.key, self.auth, self.key.partition(':')[2]):
                if secret:
                    line = line.replace(secret, '***')
            line = clean(line)
            fingerprint = log_id(line)
            result[identity+'/'+fingerprint] = str(r['_time'])+' '+line
        return count

    def read(self, scope, cursor, now):
        result = {}
        if self.kind != 'victorialogs':
            read = self.issues if self.kind == 'bugsink' else self.system
            return now, sum(read(identity, result) for identity in scope), result
        target = now - 30
        position = cursor or target - 3600
        span = getattr(self, 'span', 3600) if cursor else 3600
        end = min(target, position + span)
        if end <= position:
            return position, 0, {}
        start = position - min(300, span//4) if cursor else position
        return end, sum(self.log_events(name, start, end, result) for name in dict.fromkeys(map(application, scope))), result


def log_id(line):
    normalized = re.sub(r'(?i)\b(?=[a-z0-9]*[a-z])(?=[a-z0-9]*[0-9])[a-z0-9]{4,}\b|\d+', '#', line)
    return hashlib.sha256(normalized.encode()).hexdigest()[:20]


def container_status(result, key, server, row):
    # Beszel internal/entities/container.DockerHealth (uint8, iota).
    health = row['health']
    labels = ('none', 'starting', 'healthy', 'unhealthy')
    if type(health) is int and 0 <= health < len(labels):
        health = labels[health]
    if health not in labels:
        raise ValueError
    if not isinstance(row['status'], str) or not row['status'].strip():
        raise ValueError
    status = row['status'].lower().split()[0]
    failed = ('exited', 'dead', 'restarting', 'stopped')
    if status not in (*failed, 'up', 'running', 'paused', 'created', 'removing'):
        raise ValueError
    if health == 'unhealthy' or status in failed:
        result[key] = f"{server} · {row['name']} {health} {clean(row['status'])}"
    elif status in ('up','running') and health != 'starting' and '(paused)' not in row['status'].lower():
        result[key] = None


def observe(w, vault, now):
    ref = w['credential']
    binding = json.loads(vault.values([ref], watcher=True)[ref])
    if (binding['url'], binding['kind'], binding['scope']) != (w['source']['url'], w['kind'], w['scope']):
        raise ValueError
    client = Client(w['kind'], binding['url'], binding['key'])
    client.span = w.get('span', 3600)
    try:
        cursor, count, events = client.read(w['scope'], w.get('cursor'), int(now))
    except Exception:
        if w['kind']=='victorialogs':
            w['span'] = max(1, client.span//2)
        raise
    if w['kind']=='victorialogs':
        w['span'] = min(3600, client.span + max(1, client.span//4))
    episodes = dict(w.get('episodes', {}))
    if w['kind']=='victorialogs':
        seen = dict(w.get('last_error', {}))
        for key in events:
            seen[key] = cursor
        for key, stamp in list(seen.items()):
            if cursor-stamp>=86400 and key.rsplit('/',1)[0] in client.live:
                events[key] = None
                del seen[key]
        w['last_error'] = seen
    new = []
    for key, detail in events.items():
        previous = episodes.get(key, 0)
        if detail is None:
            if previous > 0:
                episodes[key] = -previous
        elif previous <= 0:
            episodes[key] = 1-previous
            sample, label = detail, key
            for secret in (client.key, client.auth, client.key.partition(':')[2]):
                if secret:
                    sample = sample.replace(secret, '***')
                    label = label.replace(secret, '***')
            # Beszel supplies structured object names. Only the status is free text.
            sample = ' '.join(sample.split())[:800] if w['kind']=='beszel' else clean(sample)
            new.append((key, label+' '+sample))
    first = 'cursor' not in w
    w.update(episodes=episodes, cursor=cursor, count=count, complete=now, more=cursor<int(now)-(30 if w['kind']=='victorialogs' else 0))
    if not new:
        return []
    number = w['batch'] = w.get('batch', 0)+1
    # Keep every incident even for an initial snapshot larger than a proposal.
    return [dict(title=f"{KINDS[w['kind']]} · #{number}.{i//24+1} · {len(new[i:i+24])}",
                 first=first, incidents=[k for k,_ in new[i:i+24]], body='\n'.join(v for _,v in new[i:i+24])) for i in range(0,len(new),24)]
