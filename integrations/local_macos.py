"""Managed Metal llama-server jobs in the current macOS user's launchd domain."""
from contextlib import contextmanager
import ctypes
import errno
from functools import lru_cache
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import time
from urllib.error import URLError

from . import model_inventory
from .local_inference import (
    InferenceError, LocalInference, LOOPBACK, TRANSFER_TIMEOUT, download, model_request, valid_state, verify_artifact,
)
from .local_recipes import get_recipe
from .private_files import write_private

DEVICE_ID = 'metal-default'
LAUNCHCTL = '/bin/launchctl'
LSOF = '/usr/sbin/lsof'
CURL = '/usr/bin/curl'
ENV = '/usr/bin/env'
SYSTEM_ENV = {'PATH': '/usr/bin:/bin:/usr/sbin', 'LC_ALL': 'C'}
PLATFORM_ERROR = 'Managed Metal models require native arm64 macOS 13.3 or later and at least 16 GiB of unified memory'
PRESSURE_ERROR = 'macOS reports high memory pressure. Close other apps and try again'
SESSION_ERROR = 'The managed Metal runtime could not start in the current macOS user session'
OWNERSHIP_ERROR = 'The managed Metal runtime does not own its launchd job'
ENDPOINT_ERROR = 'The managed runtime does not own its loopback endpoint'


def system_command(executable, *args, timeout=3):
    return subprocess.run([executable, *args], input=b'', stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, env=SYSTEM_ENV)


def check_pressure():
    # XNU's sysctl_memorystatus_vm_pressure_level emits the dispatch event values
    # (normal=1, warning=2, critical=4), which differ from its internal pressure enum.
    try:
        result = system_command('/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level')
    except (OSError, subprocess.SubprocessError):
        raise InferenceError('Could not read current macOS memory pressure. Try again') from None
    level = result.stdout.strip()
    if result.returncode or level not in (b'1', b'2', b'4'):
        raise InferenceError('Could not read current macOS memory pressure. Try again')
    if level != b'1':
        raise InferenceError(PRESSURE_ERROR)


class CurlStream:
    def __init__(self, child):
        self.child = child

    def read(self, size):
        data = self.child.stdout.read1(size)
        if not data and self.child.wait():
            raise URLError('The macOS artifact download was interrupted')
        return data


@contextmanager
def open_artifact(url):
    # System curl uses macOS trust even when the panel's Python has no TLS CA bundle.
    # Disable user curl config. Redirect URLs stay inside curl and every byte is verified by transfer().
    command = [CURL, '-q', '--proto', '=https', '--proto-redir', '=https', '--location',
               '--max-redirs', '8', '--fail', '--silent', '--connect-timeout', '25',
               '--speed-time', '25', '--speed-limit', '1', '--max-time', str(TRANSFER_TIMEOUT), '--', url]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=SYSTEM_ENV) as child:
        try:
            yield CurlStream(child)
        finally:
            if child.poll() is None:
                child.kill()


@lru_cache(maxsize=1)
def fclonefileat():
    clone = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True).fclonefileat
    clone.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
    clone.restype = ctypes.c_int
    return clone


def clone_cached_model(source, destination, artifact, progress):
    """Clone a cache file by descriptor, then verify the private snapshot's bytes."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags), 'rb') as cached:
        original = os.fstat(cached.fileno())
        if not stat.S_ISREG(original.st_mode):
            raise InferenceError('The selected cached model is no longer a regular file')
        if original.st_size != artifact['size']:
            raise InferenceError('The file does not match the pinned size and SHA-256')
        directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            # CLONE_NOFOLLOW | CLONE_NOOWNERCOPY, with no ACL copied into the private release.
            if fclonefileat()(cached.fileno(), directory, os.fsencode(destination.name), 0x0003):
                error = ctypes.get_errno()
                if error in (errno.EXDEV, errno.ENOTSUP, errno.ENOSYS):
                    return False
                raise OSError(error, 'The macOS cached-model clone failed')
            fd = os.open(destination.name, flags, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, 'rb') as snapshot:
            info = os.fstat(snapshot.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or (info.st_dev, info.st_ino) == (original.st_dev, original.st_ino)):
                raise InferenceError('The managed model clone must be an independent owner-private file')
            os.fchmod(snapshot.fileno(), 0o600)
            verify_artifact(snapshot, artifact, progress)
            os.fsync(snapshot.fileno())
        return True


class ProcessBSDInfo(ctypes.Structure):
    # Darwin's proc_bsdinfo (PROC_PIDTBSDINFO, bsd/sys/proc_info.h).
    _fields_ = [
        ('flags', ctypes.c_uint32), ('status', ctypes.c_uint32), ('xstatus', ctypes.c_uint32),
        ('pid', ctypes.c_uint32), ('ppid', ctypes.c_uint32), ('uid', ctypes.c_uint32),
        ('gid', ctypes.c_uint32), ('ruid', ctypes.c_uint32), ('rgid', ctypes.c_uint32),
        ('svuid', ctypes.c_uint32), ('svgid', ctypes.c_uint32), ('reserved', ctypes.c_uint32),
        ('comm', ctypes.c_char * 16), ('name', ctypes.c_char * 32), ('nfiles', ctypes.c_uint32),
        ('pgid', ctypes.c_uint32), ('jobc', ctypes.c_uint32), ('tdev', ctypes.c_uint32),
        ('tpgid', ctypes.c_uint32), ('nice', ctypes.c_int32),
        ('start_sec', ctypes.c_uint64), ('start_usec', ctypes.c_uint64),
    ]


@lru_cache(maxsize=1)
def libproc():
    library = ctypes.CDLL('/usr/lib/libproc.dylib')
    library.proc_pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
    library.proc_pidinfo.restype = ctypes.c_int
    library.proc_pidpath.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
    library.proc_pidpath.restype = ctypes.c_int
    return library


def process_identity(pid, executable):
    """Check the effective and real UID, canonical executable, and kernel start time."""
    if not isinstance(pid, int) or not 1 < pid < 2**31:
        return None
    library = libproc()
    info = ProcessBSDInfo()
    size = ctypes.sizeof(info)

    def start():
        if (library.proc_pidinfo(pid, 3, 0, ctypes.byref(info), size) != size
                or info.pid != pid or info.uid != os.getuid() or info.ruid != os.getuid()
                or not info.start_sec or info.status == 5):  # SZOMB
            return None
        return info.start_sec, info.start_usec

    identity = start()
    path = ctypes.create_string_buffer(4096)  # PROC_PIDPATHINFO_MAXSIZE
    if (identity and library.proc_pidpath(pid, path, len(path)) > 0
            and path.value == os.fsencode(executable) and start() == identity):
        return identity
    return None


def socket_records(output):
    """Read lsof's NUL-delimited PID/UID and numeric TCP endpoint records."""
    owner = None
    records = []
    for line in output.split(b'\n'):
        if not line:
            continue
        if not line.endswith(b'\0'):
            return []
        fields = {field[:1]: field[1:] for field in line[:-1].split(b'\0')}
        if line.startswith(b'p') and fields.get(b'p', b'').isdigit() and fields.get(b'u', b'').isdigit():
            owner = int(fields[b'p']), int(fields[b'u'])
        elif line.startswith(b'f') and owner and fields.get(b'f', b'').isdigit() and fields.get(b'n'):
            records.append((*owner, fields[b'n']))
        else:
            return []
    return records


def owns_sockets(pid, port, connected=None):
    endpoint = f'{LOOPBACK}:{port}'.encode()
    states = 'LISTEN'
    peer = None
    if connected is not None:
        local, remote = connected.getsockname(), connected.getpeername()
        if len(local) != 2 or local[0] != LOOPBACK or remote != (LOOPBACK, port):
            return False
        peer = endpoint + f'->{LOOPBACK}:{local[1]}'.encode()
        states = 'LISTEN,ESTABLISHED'
    result = system_command(LSOF, '-nP', '-w', '-a', f'-iTCP:{port}', f'-sTCP:{states}', '-F0pufn', timeout=2)
    if result.returncode:
        return False
    uid = os.getuid()
    records = socket_records(result.stdout)
    listeners = [record for record in records if b'->' not in record[2]]
    if listeners != [(pid, uid, endpoint)]:
        return False
    return peer is None or [record for record in records if record[2] == peer] == [(pid, uid, peer)]


class MacLocalInference(LocalInference):
    _runtime_exit_error = 'The managed Metal runtime exited while loading. Check available unified memory and Metal support'

    @staticmethod
    def _valid_state(state):
        return valid_state(state, lambda identifier: identifier == DEVICE_ID)

    def scan(self, roots=()):
        return model_inventory.inventory(roots=roots, platform='macos')

    def _recipe(self, identity):
        return get_recipe(identity, 'macos')

    @staticmethod
    def _select_device(cards, reason, recipe, gpu_id):
        if reason or not any(card['eligible'] and card['id'] == DEVICE_ID
                             and card['total_mib'] >= recipe['min_memory_mib'] for card in cards):
            raise InferenceError(PLATFORM_ERROR)
        if gpu_id and gpu_id != DEVICE_ID:
            raise InferenceError('Select the Apple Metal device')

    def _choose(self, recipe, gpu_id, candidate_id, roots):
        scanned = self.scan(roots)
        self._select_device(scanned['gpus'], scanned['reason'], recipe, gpu_id)
        candidate = next((item for item in scanned['candidates'] if item['id'] == candidate_id), None)
        if candidate_id and candidate is None:
            raise InferenceError('The cached model changed or disappeared. Scan again to select it')
        check_pressure()
        return DEVICE_ID, candidate

    def _check_platform(self):
        try:
            libproc()
        except (OSError, AttributeError):
            raise InferenceError(SESSION_ERROR) from None
        if not os.getuid() or not all(os.access(command, os.X_OK) for command in (LAUNCHCTL, LSOF, CURL, ENV)):
            raise InferenceError(SESSION_ERROR)

    def _download(self, destination, artifact, progress):
        download(destination, artifact, progress, open_artifact=open_artifact)

    def _stage_space(self, recipe, candidate):
        needed = super()._stage_space(recipe, candidate)
        return needed - recipe['model']['size'] if candidate else needed

    def _copy_model(self, source, destination, artifact, progress):
        if clone_cached_model(source, destination, artifact, progress):
            return
        if shutil.disk_usage(destination.parent).free < artifact['size']:
            raise InferenceError('The managed model directory does not have enough free disk space')
        super()._copy_model(source, destination, artifact, progress)

    def _environment(self, executable, folder, gpu):
        return {**SYSTEM_ENV, 'HOME': str(Path.home()),
                'DYLD_LIBRARY_PATH': str(executable.parent)}

    def _preflight(self, executable, folder, gpu):
        for timeout in (20, 40):
            try:
                result = subprocess.run([str(executable), '--list-devices'], input=b'', capture_output=True,
                                        timeout=timeout, cwd=folder, env=self._environment(executable, folder, gpu))
            except subprocess.TimeoutExpired:
                # A first Metal device probe can stall while the OS initializes the runtime.
                continue
            except (OSError, subprocess.SubprocessError):
                break
            if not result.returncode and re.search(rb'^ *MTL[0-9]+: ', result.stdout, re.M):
                return
            break
        raise InferenceError('The managed Metal runtime could not load. Check macOS and Metal compatibility')

    @property
    def _domain(self):
        return f'gui/{os.getuid()}'

    def _label(self, release):
        return 'com.agent-deck.inference.' + self._folder(release).name

    def _target(self, release):
        return f'{self._domain}/{self._label(release)}'

    def _job_pid(self, release):
        folder = self._private_release(release)
        target = self._target(release)
        result = system_command(LAUNCHCTL, 'print', target)
        if result.returncode:
            if result.returncode == 113 and b'Could not find service' in result.stderr:
                return None
            raise InferenceError(SESSION_ERROR)
        lines = os.fsdecode(result.stdout).splitlines()
        if folder is None or not lines or lines[0] != f'{target} = {{':
            raise InferenceError(OWNERSHIP_ERROR)
        # Read only job identity fields from the top-level launchctl output. Other fields can
        # include the user's inherited launchd environment and stay out of errors and logs.
        fields = {}
        for line in lines[1:]:
            if match := re.fullmatch(r'\t(path|program|pid) = (.+)', line):
                field, value = match.groups()
                if field in fields:
                    raise InferenceError(OWNERSHIP_ERROR)
                fields[field] = value
        plist = folder / 'launch.plist'
        executable = self._executable(release)
        if (fields.get('path') != str(plist) or fields.get('program') != ENV
                or executable.resolve() != executable):
            raise InferenceError(OWNERSHIP_ERROR)
        try:
            info = plist.lstat()
        except OSError:
            raise InferenceError(OWNERSHIP_ERROR) from None
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise InferenceError(OWNERSHIP_ERROR)
        pid = fields.get('pid')
        if pid is not None and not pid.isdecimal():
            raise InferenceError(OWNERSHIP_ERROR)
        return int(pid) if pid else 0

    def _owned_pid(self, release):
        try:
            pid = self._job_pid(release)
            if pid and process_identity(pid, self._executable(release)):
                return pid
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return None

    def _discover_process(self, release):
        """The exact per-release launchd job is already queried by _owned_pid."""

    def _spawn(self, release):
        self._check_platform()
        cards, reason = model_inventory.macos_hardware()
        self._select_device(cards, reason, self._recipe(release['recipe_id']), release['gpu_id'])
        self._stop_process(release)  # A stopped launchd job may remain loaded after a runtime exit.
        check_pressure()
        folder = self._private_release(release)
        if folder is None:
            raise InferenceError('The managed Metal release directory is missing')
        executable = self._executable(release)
        if executable.resolve() != executable or not executable.is_file():
            raise InferenceError('The managed Metal executable is missing or has moved')
        self._release_key(release, None)
        plist = folder / 'launch.plist'
        env = self._environment(executable, folder, DEVICE_ID)
        # launchd inherits its domain environment. llama-server can accept additional keys
        # from LLAMA_API_KEY, so exec with only these fixed, non-secret variables.
        arguments = [ENV, '-i', *(f'{key}={value}' for key, value in env.items()), *self._command(release)]
        write_private(plist, plistlib.dumps({
            'Label': self._label(release), 'Program': ENV, 'ProgramArguments': arguments,
            'WorkingDirectory': str(folder),
            'RunAtLoad': True, 'ExitTimeOut': 5, 'StandardOutPath': os.devnull, 'StandardErrorPath': os.devnull,
        }))
        if system_command(LAUNCHCTL, 'bootstrap', self._domain, str(plist), timeout=15).returncode:
            raise InferenceError(SESSION_ERROR)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if self._owned_pid(release):
                return
            time.sleep(0.15)
        raise InferenceError(self._runtime_exit_error)

    def _stop_process(self, release):
        pid = self._job_pid(release)
        if pid is None:
            return
        executable = self._executable(release)
        identity = process_identity(pid, executable) if pid else None
        if pid:
            current = self._job_pid(release)
            if current is None:
                return
            if current != 0 and (current != pid or not identity or process_identity(pid, executable) != identity):
                raise InferenceError(OWNERSHIP_ERROR)
        # launchd terminates the specific job. A numeric PID can be recycled during this operation.
        result = system_command(LAUNCHCTL, 'bootout', self._target(release), timeout=15)
        if result.returncode and self._job_pid(release) is not None:
            raise InferenceError('The managed Metal launchd job could not stop')
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if self._job_pid(release) is None and (not identity or process_identity(pid, executable) != identity):
                return
            time.sleep(0.15)
        raise InferenceError('The managed Metal launchd job has not stopped')

    def _check_removal_process(self, release):
        if self._job_pid(release) is not None:
            raise InferenceError('The managed Metal launchd job must stop before this release can be removed')

    def _discard(self, release):
        try:
            self._remove_files(release, delete=True)
        except (OSError, ValueError, subprocess.SubprocessError):
            # Preserve the record for recovery if the job or release could not be checked or removed.
            return
        with self.lock:
            self._unrecord(release)

    def _owns_listener(self, release, pid, connected=None):
        try:
            executable = self._executable(release)
            identity = process_identity(pid, executable)
            if not identity:
                return False
            # TCP connect can complete before the server calls accept. Wait briefly for the
            # exact connected peer to appear on our process and check that the PID is unchanged.
            deadline = time.monotonic() + 2
            while True:
                if owns_sockets(pid, release['port'], connected):
                    return self._job_pid(release) == pid and process_identity(pid, executable) == identity
                if connected is None or time.monotonic() >= deadline or process_identity(pid, executable) != identity:
                    return False
                time.sleep(0.08)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    def _release_key(self, release, launched):
        path = self._folder(release) / 'api-key'
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        error = 'The managed Metal API key must be a private regular file with a valid key'
        try:
            with os.fdopen(os.open(path, flags), 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise InferenceError(error)
                raw = stream.read(66)
        except OSError:
            raise InferenceError(error) from None
        if not re.fullmatch(rb'[0-9a-f]{64}\n', raw):
            raise InferenceError(error)
        return raw[:-1].decode('ascii')

    def _request(self, release, path, body=None, timeout=4):
        def verify(connected):
            pid = self._owned_pid(release)
            if not pid or not self._owns_listener(release, pid, connected):
                raise InferenceError(ENDPOINT_ERROR)

        key = self._release_key(release, None)
        return model_request(release['port'], path, key, body, timeout, verify=verify)

    def _check_loading(self):
        check_pressure()

    def _switch(self, release):
        check_pressure()  # Keep the current model intact when the host already reports pressure.
        super()._switch(release)
