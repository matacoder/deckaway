"""Native controller seams and an isolated, restart-independent Windows job supervisor.

The supervisor owns a kill-on-close Job Object, not a terminal: ConPTY is unnecessary
for headless agents and cannot provide an atomic assign-before-execute handshake.
Only this installed file is executed with -I; repository modules never enter sys.path.
"""
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import threading
import tempfile

MISSING_SH = 'Для контроллера установите Git for Windows с git-scm.com и снова добавьте репозиторий'
CLEAN = ('TMUX', 'TMUX_PANE', 'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'PANEL_PASSWORD', 'PANEL_USER')


def native():
    return os.name == 'nt'


def python():
    path = Path(sys.executable)
    return str(path.with_name('python.exe')) if path.name.lower() == 'pythonw.exe' else str(path)


def speak_utf8():
    """For our own programs started with `-I`, which ignores PYTHONUTF8: a Cyrillic path must not end them."""
    if native():
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding='utf-8', errors='replace')


def text_options():
    return {'encoding': 'utf-8'} if native() else {}


def options():
    return {'encoding': 'utf-8', 'creationflags': 0x08000000} if native() else {}


def application(name, folders=()):
    """Explicit applications only; PATH's empty/relative entries must not search a checkout."""
    directories = [*folders, *os.environ.get('PATH', '').split(';')]
    for folder in directories:
        folder = Path(folder.strip('"'))
        candidate = folder / (name + '.exe')
        if folder.is_absolute() and candidate.is_file() and candidate.resolve().suffix.lower() == '.exe':
            return str(candidate.resolve())
    return None


def program(agent):
    home = Path(os.environ.get('USERPROFILE') or Path.home())
    local = Path(os.environ.get('LOCALAPPDATA') or home / 'AppData/Local')
    return application({'claude': 'claude', 'codex': 'codex', 'antigravity': 'agy'}[agent],
                       [str(home / '.local/bin'), str(local / 'Programs/OpenAI/Codex/bin'), str(local / 'agy/bin')])


def git_program():
    roots = [os.environ.get('ProgramFiles', r'C:\Program Files'), os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'),
             str(Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'Programs')]
    found = application('git', [str(Path(root) / 'Git/cmd') for root in roots])
    if not found:
        raise ValueError(MISSING_SH)
    return found


def shell():
    # Derive sh from the actual Git application, never PATH's sh or System32/bash.
    executable = Path(git_program()).resolve()
    if any((parent / '.git').exists() for parent in list(executable.parents)[:3]):
        raise ValueError(MISSING_SH)
    for root in (executable.parent.parent, *executable.parents[1:3]):
        for name in ('bin/sh.exe', 'usr/bin/sh.exe'):
            candidate = root / name
            if candidate.is_file():
                return str(candidate.resolve())
    raise ValueError(MISSING_SH)


def shell_argv(*args):
    return [shell() if native() else 'sh', *args]


def git_argv(*args):
    return [git_program(), '-c', 'core.longpaths=true', *args] if native() else ['git', *args]


def probe(path):
    # The host sandbox probe needs a native program: cmd's ver is built in.
    command = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/cmd.exe')
    return [path, 'sandbox', '--', command, '/d', '/c', 'ver']


def claude_mode(checks, refused):
    # Native Claude has no OS sandbox. Keep acceptEdits, forbid other execution tools,
    # and allow only the same check command the program will run on this tree.
    permissions = {'disableAllHooks': True, 'permissions': {'allow': [f'Bash({checks})'] if checks else [], 'deny': ['Bash', 'PowerShell', 'Agent', 'Task']}}
    if checks:
        permissions['permissions']['deny'].remove('Bash')
    return ['--setting-sources=', '--tools', 'Read,Grep,Glob,Edit,Write,Bash',
            '--permission-mode', 'acceptEdits', '--settings', json.dumps(permissions),
            '--disallowedTools', ','.join((*refused, 'PowerShell', 'Agent', 'Task'))]


def browser():
    roots = [os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'),
             os.environ.get('ProgramFiles', r'C:\Program Files'), os.environ.get('LOCALAPPDATA', '')]
    return next((str(path) for root in roots if root for path in [Path(root) / 'Microsoft/Edge/Application/msedge.exe'] if path.is_file()), None)


def linked(path):
    if not native():
        return path.is_symlink()
    try:
        return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0) & 0x400)
    except FileNotFoundError:
        return False
    except OSError:
        return True  # An inaccessible reparse point must not open a private file by accident.


def admin_matches(record, destination):
    return Path(record).resolve() == destination if native() else record == str(destination)


def path_key(path):
    # Windows compares case-insensitively even when a missing path has no canonical case yet.
    return str(Path(path)).replace('\\', '/').lower()


def duplicate(store, project, path):
    return any(path_key(row['path']) == path_key(path) for row in
               store.rows("SELECT path FROM repos WHERE project=? AND deck=''", project))


def folder_name(name):
    import re
    name = re.sub(r'[<>:"|?*]', ' ', name).rstrip(' .')
    if re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name):
        name = 'project-' + name
    return name


def remove(path, ignore_errors=False):
    for attempt in range(6):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            if not ignore_errors:
                raise
            return
        except OSError:
            if attempt == 5:
                if not ignore_errors:
                    raise
                return
            time.sleep(0.1 * (attempt + 1))


@contextmanager
def scratch(prefix):
    folder = tempfile.mkdtemp(prefix=prefix)
    try:
        yield folder
    finally:
        remove(folder)


def atomic(path, value):
    temporary = path.with_suffix('.new')
    with temporary.open('wb') as stream:
        stream.write(value.encode('utf-8'))
        stream.flush()
        os.fsync(stream.fileno())
    for attempt in range(20):
        try:
            return os.replace(temporary, path)
        except PermissionError:  # Somebody reads the old file at this very moment: the panel, or an antivirus.
            if attempt == 19:
                raise
            time.sleep(0.05)


def kernel():
    from ctypes import wintypes as w
    dll = ctypes.WinDLL('kernel32', use_last_error=True)
    signatures = {
        'CreateJobObjectW': ([ctypes.c_void_p, w.LPCWSTR], w.HANDLE),
        'OpenJobObjectW': ([w.DWORD, w.BOOL, w.LPCWSTR], w.HANDLE),
        'OpenProcess': ([w.DWORD, w.BOOL, w.DWORD], w.HANDLE),
        'GetProcessTimes': ([w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p], w.BOOL),
        'WaitForSingleObject': ([w.HANDLE, w.DWORD], w.DWORD),
        'CloseHandle': ([w.HANDLE], w.BOOL),
        'AssignProcessToJobObject': ([w.HANDLE, w.HANDLE], w.BOOL),
        'TerminateJobObject': ([w.HANDLE, w.UINT], w.BOOL),
        'SetInformationJobObject': ([w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD], w.BOOL),
        'QueryInformationJobObject': ([w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p], w.BOOL),
    }
    for name, (arguments, result) in signatures.items():
        getattr(dll, name).argtypes, getattr(dll, name).restype = arguments, result
    return dll


def stamp(dll, handle):
    times = [ctypes.c_uint64() for _ in range(4)]
    if not dll.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
        raise ctypes.WinError(ctypes.get_last_error())
    return times[0].value


@contextmanager
def identity(folder):
    """Hold the original process handle throughout a decision; PID reuse cannot retarget it."""
    dll, handle, data, valid = kernel(), None, {}, False
    try:
        try:
            data = json.loads((folder / 'process.json').read_text(encoding='utf-8'))
            handle = dll.OpenProcess(0x100000 | 0x1000, False, data['pid'])
            if handle and stamp(dll, handle) != data['created']:
                data = {}  # Reused PID: neither that process nor its job is ours.
            valid = handle and data and dll.WaitForSingleObject(handle, 0) == 258
        except (OSError, ValueError, KeyError, TypeError):
            data = {}
        yield dll, handle if valid else None, data
    finally:
        if handle:
            dll.CloseHandle(handle)


def pending(folder):
    try:
        return not (folder / 'process.json').exists() and not (folder / 'exit').exists() and time.time() - (folder / 'command.json').stat().st_mtime < 30
    except OSError:
        return False


def alive(folder):
    with identity(folder) as (_, handle, __):
        return bool(handle) or pending(folder)


def drain(dll, job, patience):
    # Basic accounting has four LARGE_INTEGERs then four DWORDs; ActiveProcesses is the third DWORD.
    accounting = (ctypes.c_uint64 * 6)()
    deadline = time.monotonic() + patience
    while True:
        if not dll.QueryInformationJobObject(job, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None):
            raise ctypes.WinError(ctypes.get_last_error())
        active = (ctypes.c_uint32 * 12).from_buffer(accounting)[10]
        if not active:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError('Controller processes have not stopped')
        time.sleep(0.05)


def stop(folder, patience=5):
    # Cancellation is durable even if the panel restarted before the supervisor published its identity.
    if not folder.is_dir():
        return
    atomic(folder / 'cancel', '1')
    deadline = time.monotonic() + patience
    while pending(folder):
        if time.monotonic() >= deadline:
            raise TimeoutError('Controller supervisor is still starting')
        time.sleep(0.02)
    with identity(folder) as (dll, handle, data):
        if not data.get('job'):
            return
        # A crashed supervisor's job can still be draining; its random name is never reused.
        job = dll.OpenJobObjectW(0x8 | 0x4, False, data['job'])
        if job:
            try:
                if not dll.TerminateJobObject(job, 125):
                    raise ctypes.WinError(ctypes.get_last_error())
                drain(dll, job, patience)
            finally:
                dll.CloseHandle(job)
        if handle and dll.WaitForSingleObject(handle, int(patience * 1000)) == 258:
            raise TimeoutError('Controller supervisor has not stopped')


def environment(given):
    env = {key: value for key, value in os.environ.items() if key not in CLEAN}
    env.update(given or {})
    count = int(env.get('GIT_CONFIG_COUNT', '0'))
    env.update(GIT_CONFIG_COUNT=str(count + 1))
    env[f'GIT_CONFIG_KEY_{count}'], env[f'GIT_CONFIG_VALUE_{count}'] = 'core.longpaths', 'true'
    paths = [str(Path(shell()).parent), str(Path(git_program()).parent)]
    for agent in ('claude', 'codex', 'antigravity'):
        if found := program(agent):
            paths.append(str(Path(found).parent))
    env.update(PATH=';'.join([*paths, env.get('PATH', '')]), PYTHONIOENCODING='utf-8', PYTHONUTF8='1',
               CLAUDE_CODE_GIT_BASH_PATH=str(Path(shell()).with_name('bash.exe')))
    return env


def detached(argv, env):
    """Break away from the launcher's job too: stopping the panel's Scheduled Task must not end runs. Where the outer
    job forbids that, the run stays in it: it outlives the panel's process, and a run lost with the whole job is
    found dead and started again like any other."""
    for breakaway in (0x01000000, 0):
        try:
            return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    env=env, creationflags=0x08000000 | 0x00000200 | breakaway, close_fds=True)
        except PermissionError:
            if not breakaway:
                raise


def start(folder, argv, tree, given):
    atomic(folder / 'command.json', json.dumps({'argv': argv, 'tree': str(tree)}, ensure_ascii=False))
    try:
        process = detached([python(), '-I', str(Path(__file__).resolve()), 'supervise', str(folder)], environment(given))
    except (OSError, ValueError):
        atomic(folder / 'exit', '126')
        raise
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if (folder / 'process.json').exists() or (folder / 'exit').exists():
            threading.Thread(target=process.wait, daemon=True).start()
            return
        if process.poll() is not None:
            atomic(folder / 'exit', '126')
            raise RuntimeError('Controller supervisor did not start')
        time.sleep(0.02)
    process.terminate()
    process.wait(timeout=5)
    raise TimeoutError('Controller supervisor did not become ready')


def job_limits(dll, job):
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 2), ('flags', w.DWORD), ('minimum', ctypes.c_size_t),
                    ('maximum', ctypes.c_size_t), ('active', w.DWORD), ('affinity', ctypes.c_size_t),
                    ('priority', w.DWORD), ('scheduling', w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]

    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; children cannot break away.
    if not dll.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise ctypes.WinError(ctypes.get_last_error())


def supervise(folder):
    dll, name = kernel(), 'Local\\DeckAway-controller-' + secrets.token_hex(24)
    job = dll.CreateJobObjectW(None, name)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    code, child = 126, None
    try:
        job_limits(dll, job)
        if (folder / 'cancel').exists():
            code = 125
            return
        child = subprocess.Popen([python(), '-I', str(Path(__file__).resolve()), 'child', str(folder)],
                                 stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=0x08000000, close_fds=True)
        if not dll.AssignProcessToJobObject(job, int(child._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        own = dll.OpenProcess(0x1000, False, os.getpid())
        try:
            data = {'pid': os.getpid(), 'created': stamp(dll, own), 'job': name}
            atomic(folder / 'process.json', json.dumps(data))
        finally:
            dll.CloseHandle(own)
        if (folder / 'cancel').exists():
            code = 125
            return
        child.stdin.write(b'1')
        child.stdin.close()
        code = child.wait()
    except OSError as error:
        atomic(folder / 'err', f'Windows controller job failed (error {getattr(error, "winerror", 0)})\n')
    finally:
        if child and child.poll() is None:
            child.kill()
            child.wait()
        if child and not child.stdin.closed:
            child.stdin.close()
        dll.TerminateJobObject(job, 125)
        drain(dll, job, 5)
        dll.CloseHandle(job)
        atomic(folder / 'exit', str(code))


@contextmanager
def local_process(argv, env, source, scratch):
    folder = Path(scratch)
    atomic(folder / 'command.json', json.dumps({'argv': argv, 'tree': os.getcwd(), 'stream': True}, ensure_ascii=False))
    (folder / 'in').write_bytes(source.read())
    dll, name = kernel(), 'Local\\DeckAway-local-' + secrets.token_hex(24)
    job = dll.CreateJobObjectW(None, name)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    process = None
    try:
        job_limits(dll, job)
        process = subprocess.Popen([python(), '-I', str(Path(__file__).resolve()), 'child', str(folder)], env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   creationflags=0x08000000, close_fds=True)
        if not dll.AssignProcessToJobObject(job, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        process._deckaway_job = job
        process.stdin.write(b'1')
        process.stdin.close()
        yield process
    finally:
        dll.TerminateJobObject(job, 125)
        if process:
            if process.poll() is None:
                process.kill()
            process.wait()
        drain(dll, job, 5)
        dll.CloseHandle(job)
        if process:
            process.stdout.close()
            process.stderr.close()


def end_local(process):
    dll = kernel()
    dll.TerminateJobObject(process._deckaway_job, 125)
    drain(dll, process._deckaway_job, 5)
    process.wait()


def child(folder):
    # No agent can start until its gate process belongs to the job.
    if sys.stdin.buffer.read(1) != b'1':
        return 126
    data = json.loads((folder / 'command.json').read_text(encoding='utf-8'))
    from contextlib import ExitStack
    with ExitStack() as stack:
        source = stack.enter_context((folder / 'in').open('rb'))
        out = sys.stdout.buffer if data.get('stream') else stack.enter_context((folder / 'out').open('wb'))
        err = sys.stderr.buffer if data.get('stream') else stack.enter_context((folder / 'err').open('wb'))
        try:
            return subprocess.run(data['argv'], cwd=data['tree'], stdin=source, stdout=out, stderr=err,
                                  creationflags=0x08000000).returncode
        except OSError as error:
            err.write((type(error).__name__ + '\n').encode())
            return 126


if __name__ == '__main__':
    action, directory = sys.argv[1:]
    if action == 'supervise':
        supervise(Path(directory))
    else:
        sys.exit(child(Path(directory)))
