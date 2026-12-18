"""Managed local llama-server generations and their loopback Anthropic endpoints."""
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import select
import shutil
import signal
import socket
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from .local_recipes import get_recipe
from .model_inventory import inventory
from .private_files import read_json, write_json, write_private

LOOPBACK = '127.0.0.1'
CHUNK = 1024 * 1024
TRANSFER_TIMEOUT = 8 * 60 * 60
LOAD_TIMEOUT = 8 * 60
ARCHIVE_LIMIT = 12 * 1024**3
RELEASE_ID = re.compile(r'[0-9a-f]{24}\Z')
GPU_ID = re.compile(r'GPU-[0-9a-fA-F-]+\Z')
PROC = Path('/proc')


class InferenceError(ValueError):
    """A fixed, user-facing error with no upstream output or credentials."""


class EndpointError(InferenceError):
    def __init__(self, status):
        self.status = status
        super().__init__(f'The managed endpoint returned HTTP {status}')


class HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_download_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise InferenceError('The managed download must use HTTPS')


def verify_artifact(source, artifact, progress, write=None):
    digest = hashlib.sha256()
    size = artifact['size']
    done = 0
    deadline = time.monotonic() + TRANSFER_TIMEOUT
    read = getattr(source, 'read1', source.read)
    while block := read(CHUNK):
        done += len(block)
        if done > size or time.monotonic() > deadline:
            raise InferenceError('The managed download exceeded its size or time limit')
        digest.update(block)
        if write is not None:
            write(block)
        progress(done, size)
    if done != size or digest.hexdigest() != artifact['sha256']:
        raise InferenceError('The file does not match the pinned size and SHA-256')


def transfer(source, destination, artifact, progress):
    with destination.open('xb') as output:
        verify_artifact(source, artifact, progress, output.write)
        output.flush()
        os.fsync(output.fileno())


def download(destination, artifact, progress, *, open_artifact=None):
    check_download_url(artifact['url'])
    if open_artifact is None:
        opener = build_opener(HTTPSRedirects())
        def open_artifact(url):
            return opener.open(url, timeout=25)
    for attempt in range(3):
        try:
            with open_artifact(artifact['url']) as response:
                transfer(response, destination, artifact, progress)
            return
        except (URLError, ConnectionError, TimeoutError, http.client.HTTPException):
            destination.unlink(missing_ok=True)
            if attempt == 2:
                raise InferenceError('The managed download failed after three attempts') from None
            time.sleep(2 ** attempt)


def copy_model(source, destination, artifact, progress):
    # The inventory returns real files, including canonical paths for symlinked caches.
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise InferenceError('The selected cached model is no longer a regular file')
        transfer(stream, destination, artifact, progress)


def archive_path(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or '..' in path.parts or not path.parts or '\\' in name
            or len(name) > 512 or len(path.parts) > 12):
        raise InferenceError('The runtime archive contains an unsafe path')
    return path


def extract_runtime(archives, destination):
    """Extract regular files in a private empty directory and materialize internal library links."""
    destination.mkdir(mode=0o700)
    files = set()
    links = {}
    expanded = 0
    entries = 0
    for archive in archives:
        with tarfile.open(archive, 'r|gz') as package:
            for member in package:
                entries += 1
                if entries > 10000:
                    raise InferenceError('The runtime archive contains too many entries')
                path = archive_path(member.name)
                target = destination.joinpath(*path.parts)
                if member.isdir():
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                    continue
                if path in files or path in links:
                    raise InferenceError('The runtime archives contain a duplicate file')
                if member.issym():
                    links[path] = path.parent / archive_path(member.linkname)
                    continue
                if not member.isreg() or member.issparse() or member.size < 0:
                    raise InferenceError('The runtime archive contains a special file')
                expanded += member.size
                if expanded > ARCHIVE_LIMIT:
                    raise InferenceError('The runtime archive exceeds its extraction limit')
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with package.extractfile(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output, CHUNK)
                target.chmod(0o700 if member.mode & 0o111 else 0o600)
                files.add(path)
    for path, source in links.items():
        seen = {path}
        while source in links and source not in seen:
            seen.add(source)
            source = links[source]
        if source not in files:
            raise InferenceError('A runtime library link must refer to an extracted file')
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # No symlinks are placed on disk. Shared inodes keep the runtime libraries small.
        os.link(destination.joinpath(*source.parts), target)


def process_start(pid):
    fields = (PROC / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
    return fields[19] if fields[0] != 'Z' else ''


def owns_process(pid, start, executable, release_id):
    if not isinstance(pid, int) or pid <= 1 or not start:
        return False
    try:
        folder = PROC / str(pid)
        if folder.stat().st_uid != os.getuid() or process_start(pid) != start:
            return False
        if os.readlink(folder / 'exe') != str(executable):
            return False
        marker = ('DECKAWAY_INFERENCE_RELEASE=' + release_id).encode()
        if marker not in (folder / 'environ').read_bytes().split(b'\0'):
            return False
        return process_start(pid) == start
    except (OSError, IndexError, ValueError):
        return False


def owns_listener(pid, port):
    folder = PROC / str(pid)
    address = f'0100007F:{port:04X}'
    try:
        listeners = set()
        with (folder / 'net/tcp').open() as table:
            next(table, None)
            for line in table:
                entry = line.split()
                if len(entry) >= 10 and entry[1] == address and entry[3] == '0A':
                    listeners.add('socket:[' + entry[9] + ']')
        if len(listeners) != 1:
            return False
        for descriptor in (folder / 'fd').iterdir():
            with contextlib.suppress(FileNotFoundError):
                if os.readlink(descriptor) in listeners:
                    return True
    except OSError:
        return False
    return False


def model_request(port, path, key, body=None, timeout=4, *, verify=None):
    connection = http.client.HTTPConnection(LOOPBACK, port, timeout=timeout)
    headers = {'Accept': 'application/json', 'Content-Type': 'application/json',
               'Authorization': 'Bearer ' + key, 'x-api-key': key, 'anthropic-version': '2023-06-01'}
    try:
        if verify is not None:
            connection.connect()
            verify(connection.sock)
        connection.request('GET' if body is None else 'POST', path,
                           None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        if response.status != 200:
            raise EndpointError(response.status)
        raw = response.read(CHUNK + 1)
        if len(raw) > CHUNK:
            raise InferenceError('The managed endpoint returned oversized JSON')
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise InferenceError('The managed endpoint returned invalid JSON')
        return result
    finally:
        connection.close()


def has_model(response, alias):
    items = response.get('data')
    return isinstance(items, list) and any(isinstance(item, dict) and item.get('id') == alias for item in items)


def probe_messages(request, alias):
    body = {'model': alias, 'max_tokens': 256, 'temperature': 0,
            'extra_params': {'reasoning_effort': 'none'},
            'messages': [{'role': 'user', 'content': 'Reply with the word ready.'}]}
    answer = request(body)
    if not has_content(answer, alias, lambda item: item.get('type') == 'text'
                       and isinstance(item.get('text'), str) and item['text'].strip()):
        raise InferenceError('The managed model did not answer the Anthropic message test')
    body['messages'] = [{'role': 'user', 'content': 'Call deck_healthcheck with ok=true.'}]
    body['tools'] = [{'name': 'deck_healthcheck', 'description': 'Report whether the connection works',
                      'input_schema': {'type': 'object', 'properties': {'ok': {'type': 'boolean'}},
                                       'required': ['ok']}}]
    body['tool_choice'] = {'type': 'tool', 'name': 'deck_healthcheck'}
    answer = request(body)
    if answer.get('stop_reason') != 'tool_use' or not has_content(
        answer, alias, lambda item: item.get('type') == 'tool_use' and item.get('name') == 'deck_healthcheck'
        and isinstance(item.get('id'), str) and item['id'] and isinstance(item.get('input'), dict)
        and item['input'].get('ok') is True
    ):
        raise InferenceError('The managed model did not produce the expected Anthropic tool call')


def has_content(answer, alias, predicate):
    content = answer.get('content')
    return (answer.get('type') == 'message' and answer.get('role') == 'assistant'
            and answer.get('model') == alias and isinstance(content, list)
            and any(isinstance(item, dict) and predicate(item) for item in content))


def free_port(excluded):
    for _ in range(20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind((LOOPBACK, 0))
            port = listener.getsockname()[1]
            if port not in excluded:
                return port
    raise InferenceError('Could not reserve another loopback port for the managed model')


def valid_retirement(release):
    if 'retired_profile_id' not in release:
        return True
    retired = release['retired_profile_id']
    return not release['profile_id'] and isinstance(retired, str) and RELEASE_ID.fullmatch(retired) is not None


def valid_state(state, valid_device=GPU_ID.fullmatch):
    if not isinstance(state, dict) or state.keys() != {'active', 'previous', 'wanted', 'releases'}:
        return False
    releases = state['releases']
    if not isinstance(state['wanted'], bool) or not isinstance(releases, dict):
        return False
    text = ('id', 'profile_id', 'name', 'recipe_id', 'model', 'gpu_id', 'url', 'executable')
    for identifier, release in releases.items():
        if (not RELEASE_ID.fullmatch(identifier) or not isinstance(release, dict)
                or any(not isinstance(release.get(field), str) for field in text)
                or release['id'] != identifier or not valid_device(release['gpu_id'])
                or not valid_retirement(release)):
            return False
        port = release.get('port')
        if type(port) is not int or not 1 <= port <= 65535 or release['url'] != f'http://{LOOPBACK}:{port}':
            return False
        executable = archive_path(release['executable'])
        if executable.parts[0] != 'runtime' or executable.name != 'llama-server':
            return False
    return all(identifier is None or (isinstance(identifier, str) and identifier in releases
                                      and releases[identifier]['profile_id'])
               for identifier in (state['active'], state['previous']))


class LocalInference:
    def __init__(self, directory, register, in_use, switch_lock=None, *, unregister=lambda release, profile: None):
        directory = Path(directory).absolute()
        # /proc/<pid>/exe reports the canonical path, including when the home directory is an alias.
        self.directory = directory.parent.resolve() / directory.name
        self.releases_dir = self.directory / 'releases'
        self.path = self.directory / 'state.json'
        self.register = register
        self.unregister = unregister
        self.in_use = in_use
        self.switch_lock = switch_lock if switch_lock is not None else threading.RLock()
        self.lock = threading.RLock()
        self.processes = {}
        self.transition = False
        self.job = None
        self.thread = None
        empty = {'active': None, 'previous': None, 'wanted': False, 'releases': {}}
        self.state = empty
        self.state_error = False
        try:
            if self.directory.is_symlink():
                raise ValueError
            saved = read_json(self.path, empty)
            if not self._valid_state(saved):
                raise ValueError
            self.state = saved
        except (OSError, ValueError):
            self.state_error = True
            self.job = {'action': 'restore', 'state': 'error', 'phase': 'restore', 'done': 0, 'total': 0,
                        'error': 'The saved managed model state could not be read'}

    def scan(self, roots=()):
        return inventory(roots=roots)

    _valid_state = staticmethod(valid_state)

    def _recipe(self, identity):
        return get_recipe(identity)

    def status(self):
        with self.lock:
            active = self.state['active']
            releases = [
                {**{field: release[field] for field in ('id', 'profile_id', 'name', 'recipe_id', 'model', 'gpu_id', 'url')},
                 'removing': 'retired_profile_id' in release}
                for release in self.state['releases'].values() if release['profile_id'] or release.get('retired_profile_id')
            ]
            release = self.state['releases'].get(active)
            running = bool(release and self._available(release))
            return {'active': active, 'previous': self.state['previous'], 'releases': releases,
                    'running': running, 'job': dict(self.job) if self.job else None}

    def selected(self, profile_id):
        """Whether this profile's release is the one meant to run now, by the saved state alone."""
        with self.lock:
            active = self.state['releases'].get(self.state['active'])
            return bool(active and active['profile_id'] == profile_id and self.state['wanted'] and not self.transition)

    def available(self, profile_id, *, managed=False, connected=None):
        """Gate the relay without probing HTTP or accidentally sending a key to a replaced listener."""
        with self.lock:
            for release in self.state['releases'].values():
                if release['profile_id'] == profile_id:
                    return release['id'] == self.state['active'] and self._available(release, connected)
            return not managed

    def _available(self, release, connected=None):
        if self.transition or not self.state['wanted']:
            return False
        pid = self._owned_pid(release)
        return bool(pid and self._owns_listener(release, pid, connected))

    def install(self, recipe_id, gpu_id='', candidate_id='', roots=()):
        recipe = self._recipe(recipe_id)
        if not isinstance(gpu_id, str) or not isinstance(candidate_id, str):
            raise InferenceError('Invalid managed model selection')
        return self._begin('install', self._install, recipe, gpu_id, candidate_id, roots, name=recipe['name'])

    def start(self):
        with self.lock:
            release = self.state['releases'].get(self.state['active'])
            if not release:
                raise InferenceError('Install a managed local model first')
            return self._begin('start', self._start, release, name=release.get('name', ''))

    def stop(self):
        with self.lock:
            release = self.state['releases'].get(self.state['active'])
            if not release:
                raise InferenceError('There is no managed local model to stop')
            return self._begin('stop', self._stop, release, name=release.get('name', ''))

    def rollback(self):
        with self.lock:
            release = self.state['releases'].get(self.state['previous'])
            if not release:
                raise InferenceError('There is no previous managed local model')
            return self._begin('rollback', self._switch, release, name=release.get('name', ''))

    def switch(self, identifier):
        """Starts any installed model in place of the active one."""
        if not isinstance(identifier, str) or not RELEASE_ID.fullmatch(identifier):
            raise InferenceError('Installed managed model not found')
        with self.lock:
            if identifier == self.state['active']:
                return self.start()
            release = self.state['releases'].get(identifier)
            if not release or 'retired_profile_id' in release:
                raise InferenceError('Installed managed model not found')
            return self._begin('start', self._switch, release, name=release.get('name', ''))

    def remove(self, identifier, lose_rollback=False):
        if (not isinstance(identifier, str) or not RELEASE_ID.fullmatch(identifier)
                or type(lose_rollback) is not bool):
            raise InferenceError('Select one installed model to remove')
        with self.lock:
            self._removable_release(identifier, lose_rollback)
            return self._begin('remove', self._remove, identifier, lose_rollback)

    def _removable_release(self, identifier, lose_rollback):
        if identifier == self.state['active']:
            raise InferenceError('The active managed model cannot be removed')
        release = self.state['releases'].get(identifier)
        if not release or not (release['profile_id'] or release.get('retired_profile_id')):
            raise InferenceError('Installed managed model not found')
        if release['profile_id'] and not RELEASE_ID.fullmatch(release['profile_id']):
            raise InferenceError('Installed managed model profile is invalid')
        if identifier == self.state['previous'] and not lose_rollback:
            raise InferenceError('Confirm removal of the rollback model')
        return release

    def _remove(self, identifier, lose_rollback):
        with self.switch_lock:
            with self.lock:
                release = self._removable_release(identifier, lose_rollback)
            if 'retired_profile_id' not in release:
                self._check_unused(release)
                self._remove_files(release, delete=False)
                release = dict(release, retired_profile_id=release['profile_id'], profile_id='')
                with self.lock:
                    releases = dict(self.state['releases'], **{identifier: release})
                    previous = self.state['previous']
                    self._save(releases=releases, previous=None if previous == identifier else previous)
        self._finish_removal(release)

    def _finish_removal(self, release):
        self._remove_files(release, delete=True)
        self.unregister(release['id'], release['retired_profile_id'])
        with self.lock:
            self._unrecord(release)

    def _resume_removals(self, releases):
        failures = False
        for release in releases:
            if 'retired_profile_id' in release:
                try:
                    self._finish_removal(release)
                except (OSError, ValueError):
                    failures = True
        if failures:
            raise InferenceError('A managed model could not be removed. Retry its removal in Settings')

    def _private_release(self, release):
        folder = self._folder(release)
        for path in (self.directory, self.releases_dir, folder):
            try:
                info = path.lstat()
            except FileNotFoundError:
                return
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise InferenceError('The managed release directory must be an owner-private ordinary directory')
        return folder

    def _check_removal_process(self, release):
        if not self._owned_pid(release):
            self._discover_process(release)
        if self._owned_pid(release):
            raise InferenceError('The managed release process is still running')

    def _remove_files(self, release, *, delete):
        if (folder := self._private_release(release)) is None:
            return
        self._check_removal_process(release)
        if delete:
            if not shutil.rmtree.avoids_symlink_attacks:
                raise InferenceError('This system cannot securely remove the managed release directory')
            shutil.rmtree(folder)

    def restore(self):
        with self.lock:
            if self.state_error or not (self.state['releases'] or self.releases_dir.is_dir()):
                return self.status()
            return self._begin('restore', self._restore)

    def _begin(self, action, operation, *args, name=''):
        with self.lock:
            if self.state_error:
                raise InferenceError('The saved managed model state could not be read')
            if self.job and self.job['state'] == 'running':
                raise InferenceError('A managed model operation is already running')
            # The page says which model a failure was about: the one chosen to install is not the one installed.
            self.job = {'action': action, 'state': 'running', 'phase': action, 'done': 0, 'total': 0, 'name': name}
            self.thread = threading.Thread(target=self._work, args=(operation, args),
                                           name='agent-deck-local-inference', daemon=True)
            self.thread.start()
            return self.status()

    def _work(self, operation, args):
        try:
            operation(*args)
        except Exception as error:
            with self.lock:
                message = (str(error) if isinstance(error, InferenceError)
                           else f'Managed model {self.job["phase"]} failed ({type(error).__name__})')
                self.job.update(state='error', error=message)
        else:
            with self.lock:
                self.job['state'] = 'done'

    def _progress(self, phase, done=0, total=0):
        with self.lock:
            self.job.update(phase=phase, done=done, total=total)

    def _save(self, **changes):
        state = dict(self.state, **changes)
        write_json(self.path, state)
        self.state = state

    def _record(self, release):
        self._save(releases=dict(self.state['releases'], **{release['id']: release}))

    def _unrecord(self, release):
        remaining = dict(self.state['releases'])
        remaining.pop(release['id'], None)
        self._save(releases=remaining)

    def _folder(self, release):
        if not RELEASE_ID.fullmatch(release['id']):
            raise InferenceError('The saved managed release ID is invalid')
        return self.releases_dir / release['id']

    def _prepare_directories(self):
        for directory in (self.directory, self.releases_dir):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if directory.is_symlink() or directory.stat().st_mode & 0o077:
                raise InferenceError('The managed model directory must be private and must not be a symlink')

    def _choose(self, recipe, gpu_id, candidate_id, roots):
        scanned = self.scan(roots)
        if not scanned['supported']:
            raise InferenceError('Managed models require Linux x86-64 and a supported NVIDIA GPU with 24 GB of memory')
        cards = [card for card in scanned['gpus'] if card['eligible'] and GPU_ID.fullmatch(card['id'])
                 and card['total_mib'] >= recipe['min_vram_mib']]
        if gpu_id:
            cards = [card for card in cards if card['id'] == gpu_id]
        if not cards:
            raise InferenceError('Select an eligible NVIDIA GPU with 24 GB of memory')
        card = max(cards, key=lambda card: card['free_mib'])
        candidate = next((item for item in scanned['candidates'] if item['id'] == candidate_id), None)
        if candidate_id and candidate is None:
            raise InferenceError('The cached model changed or disappeared. Scan again to select it')
        return card['id'], candidate

    def _check_platform(self):
        try:
            os.close(os.pidfd_open(os.getpid()))
        except (AttributeError, OSError):
            raise InferenceError('This Linux kernel does not support managed process handles') from None

    def _download(self, destination, artifact, progress):
        download(destination, artifact, progress)

    def _copy_model(self, source, destination, artifact, progress):
        copy_model(source, destination, artifact, progress)

    def _stage_space(self, recipe, candidate):
        return recipe['model']['size'] + 2 * sum(artifact['size'] for artifact in recipe['runtime']['artifacts'])

    def _install(self, recipe, gpu_id, candidate_id, roots):
        self._progress('inventory')
        with self.switch_lock:
            with self.lock:
                outgoing = self.state['releases'].get(self.state['active'])
            self._check_unused(outgoing)
        gpu, candidate = self._choose(recipe, gpu_id, candidate_id, roots)
        self._check_platform()
        self._prepare_directories()
        release_id = secrets.token_hex(12)
        with tempfile.TemporaryDirectory(dir=self.releases_dir, prefix='.stage-') as temporary:
            staging = Path(temporary)
            artifacts = recipe['runtime']['artifacts']
            model = recipe['model']
            if shutil.disk_usage(staging).free < self._stage_space(recipe, candidate):
                raise InferenceError('The managed model directory does not have enough free disk space')
            paths = []
            self._progress('download')
            for index, artifact in enumerate(artifacts):
                path = staging / f'runtime-{index}.tar.gz'
                self._download(path, artifact, lambda done, total: self._progress('download', done, total))
                paths.append(path)
            self._progress('extract')
            extract_runtime(paths, staging / 'runtime')
            for path in paths:
                path.unlink()
            executable = self._find_executable(staging, recipe)
            self._progress('preflight')
            self._preflight(executable, staging, gpu)
            if candidate:
                self._copy_model(candidate['path'], staging / 'model.gguf', model,
                                 lambda done, total: self._progress('verify', done, total))
            else:
                self._download(staging / 'model.gguf', model,
                               lambda done, total: self._progress('download', done, total))
            write_private(staging / 'api-key', secrets.token_hex(32) + '\n')
            with self.lock:
                port = free_port({release['port'] for release in self.state['releases'].values()})
                release = {'id': release_id, 'profile_id': '', 'name': recipe['name'], 'recipe_id': recipe['id'],
                           'model': model['alias'], 'gpu_id': gpu, 'port': port, 'url': f'http://{LOOPBACK}:{port}',
                           'executable': str(executable.relative_to(staging))}
                # A crash after this write leaves a known uncommitted release, even if the rename is incomplete.
                self._record(release)
                try:
                    os.replace(staging, self._folder(release))
                except Exception:
                    self._unrecord(release)
                    raise
        try:
            self._switch(release)
        except Exception:
            self._discard(release)
            raise

    def _discard(self, release):
        # Leave evidence for restore if a launched process could not be stopped.
        if self._owned_pid(release):
            return
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(self._folder(release))
        with self.lock:
            self._unrecord(release)

    @staticmethod
    def _find_executable(folder, recipe):
        executables = [path for path in (folder / 'runtime').rglob(recipe['runtime']['executable'])
                       if path.is_file() and os.access(path, os.X_OK)]
        if len(executables) != 1:
            raise InferenceError('The managed runtime archive must contain one executable llama-server')
        return executables[0]

    def _environment(self, executable, folder, gpu):
        libraries = sorted({str(path.parent) for path in (folder / 'runtime').rglob('*.so*') if path.is_file()})
        if Path('/usr/lib/wsl/lib').is_dir():
            libraries.append('/usr/lib/wsl/lib')
        return {'PATH': '/usr/bin:/bin', 'HOME': str(Path.home()), 'LANG': 'C',
                'CUDA_VISIBLE_DEVICES': gpu, 'LD_LIBRARY_PATH': ':'.join([str(executable.parent), *libraries]),
                'DECKAWAY_INFERENCE_RELEASE': folder.name}

    def _preflight(self, executable, folder, gpu):
        result = subprocess.run([str(executable), '--version'], input=b'', capture_output=True, timeout=15,
                                cwd=folder, env=self._environment(executable, folder, gpu))
        if not result.returncode:
            return
        if b'libgomp.so.1' in result.stderr:
            raise InferenceError('The managed runtime requires libgomp.so.1. Install the GNU OpenMP package (libgomp1 on Debian or Ubuntu)')
        raise InferenceError('The managed runtime could not load. Check the NVIDIA driver and Ubuntu 24.04 runtime libraries')

    def _executable(self, release):
        return self._folder(release).joinpath(*archive_path(release['executable']).parts)

    def _owned_pid(self, release):
        folder = self._folder(release)
        with self.lock:
            process = self.processes.get(release['id'])
            if process:
                child, start = process
                if child.poll() is not None:
                    self.processes.pop(release['id'])
                    return None
                pid = child.pid
            else:
                try:
                    record = read_json(folder / 'process.json', {})
                except (OSError, ValueError):
                    return None
                if not isinstance(record, dict):
                    return None
                pid, start = record.get('pid'), record.get('start')
        return pid if owns_process(pid, start, self._executable(release), release['id']) else None

    def _discover_process(self, release):
        executable = self._executable(release)
        for folder in PROC.iterdir():
            if not folder.name.isdecimal():
                continue
            try:
                if os.readlink(folder / 'exe') != str(executable):
                    continue
                pid = int(folder.name)
                start = process_start(pid)
                if owns_process(pid, start, executable, release['id']):
                    write_json(self._folder(release) / 'process.json', {'pid': pid, 'start': start})
                    return
            except (OSError, IndexError):
                continue

    def _command(self, release):
        recipe = self._recipe(release['recipe_id'])
        folder = self._folder(release)
        return [str(self._executable(release)), '--host', LOOPBACK, '--port', str(release['port']),
                '--model', str(folder / 'model.gguf'), '--alias', release['model'],
                '--api-key-file', str(folder / 'api-key'), *recipe['args']]

    def _spawn(self, release):
        folder = self._folder(release)
        executable = self._executable(release)
        child = subprocess.Popen(self._command(release), cwd=folder, env=self._environment(executable, folder, release['gpu_id']),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
        try:
            start = process_start(child.pid)
        except (OSError, IndexError):
            # This direct child has not been shared with any other thread and only this call can reap it.
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            raise InferenceError('Could not read the managed runtime process identity') from None
        with self.lock:
            self.processes[release['id']] = child, start
        write_json(folder / 'process.json', {'pid': child.pid, 'start': start})

    def _stop_process(self, release):
        pid = self._owned_pid(release)
        if not pid:
            return
        try:
            fd = os.pidfd_open(pid)
        except ProcessLookupError:
            return
        try:
            if pid != self._owned_pid(release):
                return
            waiter = select.poll()
            waiter.register(fd, select.POLLIN)
            with contextlib.suppress(ProcessLookupError):
                signal.pidfd_send_signal(fd, signal.SIGTERM)
                if not waiter.poll(5000):
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
                    if not waiter.poll(5000):
                        raise InferenceError('The managed model process has not stopped')
        finally:
            os.close(fd)
            with self.lock:
                process = self.processes.get(release['id'])
                if process and process[0].poll() is not None:
                    self.processes.pop(release['id'])

    def _owns_listener(self, release, pid, connected=None):
        return owns_listener(pid, release['port'])

    def _request(self, release, path, body=None, timeout=4):
        pid = self._owned_pid(release)
        if not pid or not self._owns_listener(release, pid):
            raise InferenceError('The managed runtime does not own its loopback endpoint')
        key = (self._folder(release) / 'api-key').read_text().strip()
        return model_request(release['port'], path, key, body, timeout)

    _runtime_exit_error = 'The managed runtime exited while loading. Check available GPU memory and the NVIDIA driver'

    def _check_loading(self):
        """Check platform-specific resources during a new model start."""

    def _wait_model(self, release):
        deadline = time.monotonic() + LOAD_TIMEOUT
        while time.monotonic() < deadline:
            self._check_loading()
            pid = self._owned_pid(release)
            if not pid:
                raise InferenceError(self._runtime_exit_error)
            if self._owns_listener(release, pid):
                try:
                    response = self._request(release, '/v1/models')
                except (OSError, http.client.HTTPException):
                    pass
                except EndpointError as error:
                    if error.status != 503:
                        raise
                else:
                    if not has_model(response, release['model']):
                        raise InferenceError('The loopback endpoint did not list the expected model alias')
                    self._check_loading()
                    return
            time.sleep(1)
        raise InferenceError('The managed runtime did not start within eight minutes')

    def _launch(self, release, smoke=False):
        self._progress('start')
        if not self._owned_pid(release):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    probe.bind((LOOPBACK, release['port']))
                except OSError:
                    raise InferenceError('The managed model loopback port is already in use') from None
            self._spawn(release)
        self._wait_model(release)
        if smoke:
            self._progress('probe')

            def request(body):
                self._check_loading()
                result = self._request(release, '/v1/messages', body, 120)
                self._check_loading()
                return result

            probe_messages(request, release['model'])

    def _start(self, release):
        with self.lock:
            if self._available(release):
                return
        try:
            self._launch(release)
            with self.lock:
                self._save(wanted=True)
        except Exception:
            self._stop_process(release)
            raise

    def _stop(self, release):
        self._mark_transition(release)
        try:
            with self.lock:
                wanted = self.state['wanted']
                self._save(wanted=False)
            try:
                self._stop_process(release)
            except Exception:
                with self.lock:
                    self._save(wanted=wanted)
                raise
        finally:
            self._clear_transition()

    def _check_unused(self, outgoing):
        if outgoing and outgoing['profile_id'] and self.in_use(outgoing['profile_id']):
            raise InferenceError('A saved or running session uses the current managed model')

    def _mark_transition(self, outgoing):
        with self.switch_lock:
            self._check_unused(outgoing)
            with self.lock:
                self.transition = True

    def _clear_transition(self):
        with self.switch_lock, self.lock:
            self.transition = False

    def _release_key(self, release, launched):
        return (self._folder(release) / 'api-key').read_text().strip()

    def _switch(self, release):
        with self.lock:
            active = self.state['active']
            outgoing = self.state['releases'].get(active)
            wanted = self.state['wanted']
        self._mark_transition(outgoing)
        try:
            if outgoing:
                self._progress('stop')
                self._stop_process(outgoing)
            launched = self._launch(release, smoke=True)
            self._progress('register')
            self._check_loading()
            with self.switch_lock, self.lock:
                key = self._release_key(release, launched)
                context = self._recipe(release['recipe_id'])['parameters']['context']
                profile_id = self.register(release['id'], release['name'], release['url'], release['model'], key, context)
                if not isinstance(profile_id, str) or not profile_id:
                    raise InferenceError('Could not register a profile for the managed model')
                releases = dict(self.state['releases'], **{release['id']: dict(release, profile_id=profile_id)})
                self._save(active=release['id'], previous=active, wanted=True, releases=releases)
        except Exception:
            self._stop_process(release)
            if outgoing and wanted:
                try:
                    self._launch(outgoing)
                except Exception:
                    self._stop_process(outgoing)
                    raise InferenceError('The new managed model failed and the previous model could not restart') from None
            raise
        finally:
            self._clear_transition()

    def _restore(self):
        self._prepare_directories()
        for path in self.releases_dir.glob('.stage-*'):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
        with self.lock:
            active_id = self.state['active']
            wanted = self.state['wanted']
            releases = list(self.state['releases'].values())
        for release in releases:
            if 'retired_profile_id' in release:
                continue
            if self._folder(release).is_dir() and not self._owned_pid(release):
                self._discover_process(release)
            if release['id'] != active_id:
                self._stop_process(release)
                if not release['profile_id']:
                    self._discard(release)
        if active := self.state['releases'].get(active_id):
            if wanted:
                self._start(active)
            else:
                self._stop_process(active)
        self._resume_removals(releases)
