"""Agents that run in Windows PowerShell, from the native app or through WSL interop.

Such a session's pane still belongs to tmux in WSL, so the screen, keys, permission questions and reconnecting
work as for any other; what runs in it is powershell.exe through WSL interop, and in it the Windows build of
the agent, in a folder on a Windows drive. Windows programs started this way run as the signed-in Windows
user, with the rights of the WSL instance that started them: unelevated by default, as administrator when
the installer was run with AGENT_DECK_WINDOWS_ADMIN=1 (its keep-alive task then runs with the highest rights).
"""
import base64
import calendar
import glob
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import threading
import time

POWERSHELL = '/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe'
# What Windows sessions may run: (program, flag that skips the agent's own permission questions).
AGENTS = {'claude': ('claude', '--dangerously-skip-permissions'),
          'codex': ('codex', '--dangerously-bypass-approvals-and-sandbox'),
          'antigravity': ('agy', '--dangerously-skip-permissions'),
          'pi': ('pi', ''),
          'shell': (None, '')}
# Official PowerShell installers and sign-in commands for Windows agents.
INSTALLERS = {
    'claude': ('irm https://claude.ai/install.ps1 | iex', 'Claude'),
    'codex': ("$env:CODEX_NON_INTERACTIVE = '1'; irm https://chatgpt.com/codex/install.ps1 | iex", 'Codex'),
    'pi': ("$npm = (Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue).Source; "
           "if (-not $npm) { throw 'Install Node.js with npm for Windows, then run the Pi installer again' }; "
           "& $npm install --global --engine-strict @earendil-works/pi-coding-agent@1.0.2 --no-audit --no-fund; "
           "if ($LASTEXITCODE -ne 0) { throw 'Pi installation failed' }", 'Pi'),
    'antigravity': ("irm https://antigravity.google/cli/install.ps1 | iex; "
                    "$agy = Join-Path $env:LOCALAPPDATA 'agy\\bin\\agy.exe'; "
                    "if (Test-Path $agy) { & $agy update }", 'Antigravity CLI'),
}
LOGINS = {
    'claude': ('claude', ()),
    'codex': ('codex', ('login', '--device-auth')),
    'antigravity': ('agy', ()),
}
DRIVE = re.compile(r'/mnt/([a-z])(/[^\x00-\x1f]*)?\Z')
WINDOWS_CHILD = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
WINDOWS = re.compile(r'([A-Za-z]):([\\/][^\x00-\x1f<>"|?*]*)?\Z')
SID = re.compile(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z')
LOOK_AGAIN = 60
# The PATH of a process started through WSL is the one Windows had when WSL started: an agent installed
# since then would not be found. Read again from the registry, as a new PowerShell window would, with
# PowerShell's and System32's own folders: Codex updates itself by calling powershell.exe by name. Claude Code's
# own installer puts claude.exe in ~\.local\bin; Antigravity CLI puts agy.exe in %LOCALAPPDATA%\agy\bin.
FRESH_PATH = ("$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + "
              "[Environment]::GetEnvironmentVariable('Path','User') + ';' + $PSHOME + ';' + [Environment]::SystemDirectory"
              " + ';' + $env:USERPROFILE + '\\.local\\bin' + ';' + $env:LOCALAPPDATA + '\\agy\\bin' + ';' + $env:APPDATA + '\\npm'")
# Programs Windows can start by themselves: npm also leaves a .ps1, which the default execution policy refuses,
# and an extensionless shell script, which PowerShell lists as an application but Windows only offers to open.
RUNNABLE = "Where-Object { $_.Extension -in '.exe','.cmd','.bat' }"
PROBE = ("$ProgressPreference = 'SilentlyContinue'; " + FRESH_PATH +
         "; $map = [ordered]@{claude='claude'; codex='codex'; antigravity='agy'; pi='pi'}; "
         "$found = @(foreach ($k in $map.Keys) { "
         "if (Get-Command $map[$k] -CommandType Application -ErrorAction SilentlyContinue | " + RUNNABLE + ") { $k } }); "
         "try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch {}; "
         "$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole("
         "[Security.Principal.WindowsBuiltInRole]::Administrator); "
         "$json = @{version = $PSVersionTable.PSVersion.ToString(); home = $env:USERPROFILE; local_app_data = $env:LOCALAPPDATA; "
         "codex_home = $env:CODEX_HOME; agents = $found; admin = $admin} | "
         "ConvertTo-Json -Compress; "
         "'DECKAWAY_B64:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))")

USAGE_ANTIGRAVITY = (
    "$ProgressPreference = 'SilentlyContinue'; "
    "$env:AGY_CLI_DISABLE_AUTO_UPDATE = 'true'; "
    + FRESH_PATH + "; "
    "try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch {}; "
    "$agent = (Get-Command agy -CommandType Application -ErrorAction Stop | " + RUNNABLE + " | Select-Object -First 1).Source; "
    "if (-not $agent) { exit 2 }; "
    "$out = (& $agent -p '/usage' --output-format json) -join \"`n\"; "
    "'DECKAWAY_B64:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($out))"
)


def parse_raw_output(stdout):
    """Extract UTF-8 text from DECKAWAY_B64:<base64> or return plain stdout (BOM-stripped)."""
    if isinstance(stdout, bytes):
        stdout = stdout.decode('utf-8', 'replace')
    for line in reversed((stdout or '').splitlines()):
        text = line.strip().lstrip('\ufeff')
        if 'DECKAWAY_B64:' in text:
            payload = text.split('DECKAWAY_B64:', 1)[1].strip()
            return base64.b64decode(payload).decode('utf-8', 'replace')
    return (stdout or '').lstrip('\ufeff')


def parse_probe_output(stdout):
    """Parse PROBE stdout: supports ASCII-safe DECKAWAY_B64:<base64> and plain JSON lines (BOM-safe)."""
    if isinstance(stdout, bytes):
        stdout = stdout.decode('utf-8', 'replace')
    for line in reversed((stdout or '').splitlines()):
        text = line.strip().lstrip('\ufeff')
        if not text:
            continue
        if 'DECKAWAY_B64:' in text:
            payload = text.split('DECKAWAY_B64:', 1)[1].strip()
            data = json.loads(base64.b64decode(payload).decode('utf-8'))
            if isinstance(data, dict):
                return data
        if text.startswith('{'):
            data = json.loads(text)
            if isinstance(data, dict):
                return data
    return None


def in_wsl():
    if os.name == 'nt':
        return False
    try:
        return 'microsoft' in Path('/proc/version').read_text(errors='replace').lower()
    except OSError:
        return False


def powershell():
    if os.name == 'nt':
        from .windows_native import WINDOWS_SHELL
        return str(WINDOWS_SHELL) if WINDOWS_SHELL.is_file() else None
    return shutil.which('powershell.exe') or (POWERSHELL if os.access(POWERSHELL, os.X_OK) else None)


def interop(environ=None, sockets=None):
    """The variable that lets a process reach Windows. A service started by systemd has none, and then every
    Windows program fails with "UtilBindVsockAnyPort: socket failed"; WSL's own socket is named instead."""
    environ = os.environ if environ is None else environ
    current = environ.get('WSL_INTEROP', '')
    if current and os.path.exists(current):
        return {}
    found = candidates(environ, sockets)
    return {'WSL_INTEROP': found[0]} if found else {}


def candidates(environ=None, sockets=None):
    """Interop sockets, newest first: one per running wsl.exe, each starting Windows programs with its rights."""
    environ = os.environ if environ is None else environ
    found = sorted(glob.glob('/run/WSL/*_interop') if sockets is None else sockets, key=socket_age)
    current = environ.get('WSL_INTEROP', '')
    return ([current] if current and os.path.exists(current) else []) + [s for s in found if s != current][:3]


def socket_age(path):
    try:
        return -os.stat(path).st_mtime
    except OSError:
        return 0


def to_windows(path):
    """/mnt/c/Users/me -> C:\\Users\\me; None for a folder that is not on a Windows drive."""
    if os.name == 'nt':
        try:
            return to_linux(path)
        except ValueError:
            return None
    match = DRIVE.match(os.path.normpath(path)) if isinstance(path, str) else None
    if not match:
        return None
    return match.group(1).upper() + ':' + (match.group(2) or '\\').replace('/', '\\')


def to_linux(text):
    """C:\\Users\\me -> /mnt/c/Users/me, refusing anything but a plain absolute path."""
    match = WINDOWS.match(text.strip()) if isinstance(text, str) else None
    if not match:
        raise ValueError('Укажите папку Windows целиком, например C:\\Users\\me\\project')
    parts = [p for p in re.split(r'[\\/]', match.group(2) or '') if p]
    if any(p in ('.', '..') or p.endswith((' ', '.')) for p in parts):
        raise ValueError('В пути к папке Windows не может быть . и ..')
    if os.name == 'nt':
        reserved = r'(?i)(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)'
        if any(':' in part or re.match(reserved, part) for part in parts):
            raise ValueError('Invalid Windows drive path')
        return match.group(1).upper() + ':\\' + '\\'.join(parts)
    return '/'.join(['/mnt', match.group(1).lower(), *parts])


# Attachments a Windows agent is sent: the panel's own copies live in WSL, which Windows programs cannot
# open by a Linux path, so they are copied into the Windows user's own folder and named by a Windows path.
UPLOADS = ('AppData', 'Local', 'DeckAway', 'uploads')


def uploads_root(home):
    return os.path.join(home, *UPLOADS)


def share(paths, home, name):
    """Windows paths to copies of the attachments in paths, kept per session under the Windows home."""
    root = uploads_root(home)
    if os.path.islink(root):
        raise ValueError('папка вложений Windows не должна быть символической ссылкой')
    os.makedirs(root, exist_ok=True)
    folder = os.path.join(root, name)
    if os.path.islink(folder):
        raise ValueError('папка вложений Windows не должна быть символической ссылкой')
    os.makedirs(folder, exist_ok=True)
    shared = []
    for path in paths:
        target = os.path.join(folder, os.path.basename(path))
        if not os.path.isfile(target):
            # Under a name the cleanup knows, so a copy cut short is removed like a cut-short upload.
            partial = os.path.join(folder, '.incoming-' + os.urandom(16).hex())
            try:
                shutil.copyfile(path, partial)
                os.replace(partial, target)
            finally:
                if os.path.exists(partial):
                    os.unlink(partial)
        shared.append(to_windows(target))
    return shared


def quote(text):
    return "'" + text.replace("'", "''") + "'"


# A Windows program started through WSL gets the environment of whatever started WSL. When that was an agent's
# own shell (a Windows Claude Code installing or restarting DeckAway), every session would inherit its markers:
# Claude Code then keeps no conversation (no summary, no context) and nested-agent and no-colour settings
# leave the screen plain. Only those are removed; the owner's own settings stay.
CLEAN_ENV = ("foreach ($name in 'CLAUDECODE','CLAUDE_CODE_ENTRYPOINT','CLAUDE_CODE_CHILD_SESSION','NO_COLOR') "
             "{ Remove-Item -LiteralPath \"Env:$name\" -ErrorAction SilentlyContinue }; "
             "if ($env:FORCE_COLOR -in '0','false') { Remove-Item Env:FORCE_COLOR }; "
             "if ($env:TERM -eq 'dumb') { Remove-Item Env:TERM }; "
             # Node's hyperlink check says no on Windows outside Windows Terminal; tmux and the page show OSC 8.
             "$env:FORCE_HYPERLINK = '1'; $env:COLORTERM = 'truecolor'")


def script(agent, folder, sid=None, resume=False, skip=False):
    """What PowerShell runs: the agent in the folder, or PowerShell itself for a terminal."""
    if agent not in AGENTS:
        raise ValueError('В Windows запускаются Claude, Codex, Antigravity, Pi и терминал')
    if agent == 'pi':
        raise ValueError('Select a local model for Pi')
    program, flag = AGENTS[agent]
    lines = [FRESH_PATH, CLEAN_ENV, 'Set-Location -LiteralPath ' + quote(folder)]
    if program is None:
        return '; '.join(lines)
    if sid is not None and not SID.match(str(sid)):
        raise ValueError('Invalid conversation ID')
    if agent == 'claude':
        # The classic renderer, as in WSL: tmux keeps no scrollback of the fullscreen one.
        lines.append("$env:CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN = '1'")
        args = ['--resume' if resume else '--session-id', sid] if sid else []
    elif agent == 'codex':
        if resume and not sid:
            raise ValueError('Windows Codex conversation is unknown; start a new conversation to continue safely')
        # As in WSL, without the background server: an elevated Codex refuses to start one.
        args = ['--no-daemon', '--no-alt-screen', *(['resume', sid] if resume else [])]
    else:
        # Antigravity CLI keeps its own conversation ids and continues the last one in this folder.
        args = ['--continue'] if resume else []
    args += [flag] if skip else []
    call = '& $agent' + (' ' + ' '.join(quote(a) for a in args) if args else '')
    lines += [f'$agent = (Get-Command {program} -CommandType Application -ErrorAction Stop | {RUNNABLE} | Select-Object -First 1).Source',
              f"if (-not $agent) {{ throw '{program} is not installed in Windows as a program (.exe or .cmd)' }}",
              call]
    return '; '.join(lines)


def install_script(agent, folder):
    """PowerShell script that installs or updates a Windows agent."""
    if agent not in INSTALLERS:
        raise ValueError('В Windows устанавливаются Claude, Codex, Antigravity и Pi')
    body, label = INSTALLERS[agent]
    done = f"Write-Host ''; Write-Host '✅ {label} установлен/обновлён в Windows. Сессию можно закрыть.'"
    return '; '.join([
        # PowerShell 5.1 draws download progress so slowly that a download takes minutes, and in tmux the bar
        # is not even seen: the pane would show nothing but the typed command.
        "$ProgressPreference = 'SilentlyContinue'",
        f"Write-Host 'Устанавливаю {label} в Windows, это может занять пару минут…'",
        FRESH_PATH,
        'Set-Location -LiteralPath ' + quote(folder),
        "$ErrorActionPreference = 'Stop'",
        '[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12',
        body,
        done,
    ])


def login_script(agent, folder):
    """PowerShell script that opens interactive sign-in for a Windows agent."""
    if agent not in LOGINS:
        raise ValueError('В Windows вход поддерживается только для Claude, Codex и Antigravity')
    program, args = LOGINS[agent]
    call = '& $agent' + (' ' + ' '.join(quote(a) for a in args) if args else '')
    return '; '.join([
        FRESH_PATH,
        'Set-Location -LiteralPath ' + quote(folder),
        f'$agent = (Get-Command {program} -CommandType Application -ErrorAction Stop | {RUNNABLE} | Select-Object -First 1).Source',
        f"if (-not $agent) {{ throw '{program} is not installed in Windows as a program (.exe or .cmd)' }}",
        call,
    ])


def agent_signed_in(agent, home):
    """Whether a Windows agent shows local sign-in state inside the Windows user's folder."""
    if not home:
        return False
    root = Path(home)
    if agent == 'claude':
        return (root / '.claude' / '.credentials.json').is_file()
    if agent == 'codex':
        return (root / '.codex' / 'auth.json').is_file()
    if agent == 'antigravity':
        from . import agents as cli_agents
        return cli_agents.signed_in('antigravity', root)
    return False


def valid_folder(path):
    """Validate that a Linux path is a valid folder on a Windows drive (any drive, not only C:\\Users)."""
    if not isinstance(path, str) or not (WINDOWS if os.name == 'nt' else DRIVE).match(path):
        raise ValueError('Папка сессии не на диске Windows')
    if os.name == 'nt':
        from .files import _resolve
        _, real = _resolve(str(Path.home()), path)
        path = str(real)
    if os.path.islink(path) or (os.path.exists(path) and not os.path.isdir(path)):
        raise ValueError('Это не папка')
    return path


def inside_home(path, home, label):
    """Validate that a Linux path stays inside the Windows user's folder, never escaping through symlinks."""
    if not home or not (path == home or path.startswith(home + '/')):
        raise ValueError('Папка должна быть внутри ' + (label or 'C:\\Users'))
    real_home = os.path.realpath(home)
    probe = path
    while not os.path.lexists(probe) and probe != home and probe.startswith(home + '/'):
        probe = os.path.dirname(probe)
    real_probe = os.path.realpath(probe)
    if not (real_probe == real_home or real_probe.startswith(real_home + '/')):
        raise ValueError('Папка должна быть внутри ' + (label or 'C:\\Users'))
    if os.path.islink(path) or (os.path.exists(path) and not os.path.isdir(path)):
        raise ValueError('Это не папка')
    return path


def projects_root(home, windows_home, saved=None, create=True):
    """The default Windows projects folder (C:\\Users\\<user>\\dev, or any saved folder on a Windows drive).
    Returns (linux_path, windows_path), creating the default dev folder when the Windows home exists."""
    if isinstance(saved, str) and saved.strip():
        try:
            linux_path = valid_folder(to_linux(saved))
            return linux_path, to_windows(linux_path)
        except ValueError:
            pass
    if not home or not windows_home:
        return None, None
    linux_path = os.path.join(home, 'dev')
    if create and os.path.isdir(home) and not os.path.lexists(linux_path):
        try:
            os.makedirs(linux_path, exist_ok=True)
        except OSError:
            pass
    return linux_path, windows_home.rstrip('\\') + '\\dev'


CODEX_META = re.compile(r'"timestamp":\s*"([^"]+)".*?"type":\s*"session_meta".*?"id":\s*"([0-9a-f-]{36})"'
                        r'.*?"cwd":\s*"((?:[^"\\]|\\.)*)"')


def codex_shared_folder(sessions, name, folder):
    # A rollout can appear before either agent reports its id, so even one matching file is unsafe here.
    for line in sessions.splitlines():
        other, agent, runtime, path = (line.split('\t') + [''] * 4)[:4]
        if other.startswith('cc-') and other != name and agent == 'codex' and runtime == 'windows':
            if (to_windows(path) or '').rstrip('\\').lower() == folder.rstrip('\\').lower():
                return True
    return False


def codex_conversation(home, folder, since, days=3):
    """The id of the newest Codex conversation started in a Windows folder since a moment (epoch seconds).
    Codex in Windows runs no DeckAway hook, so its conversation is found by the file it writes."""
    if not home or not folder:
        return None
    want, found = folder.rstrip('\\').lower(), []
    for day in sorted(glob.glob(os.path.join(home, '.codex', 'sessions', '*', '*', '*')))[-days:]:
        for path in glob.glob(os.path.join(day, 'rollout-*.jsonl')):
            meta = codex_meta(path)
            if meta and meta[2].rstrip('\\').lower() == want and meta[0] >= since:
                found.append(meta)
    return max(found)[1] if found else None


def codex_meta(path):
    """(started, id, cwd) from the first record of a conversation file; that record can be long."""
    try:
        with open(path, encoding='utf-8', errors='replace') as stream:
            head = stream.read(65536)
        match = CODEX_META.search(head.split('\n', 1)[0])
        if not match or not SID.match(match.group(2)):
            return None
        started = calendar.timegm(time.strptime(match.group(1)[:19], '%Y-%m-%dT%H:%M:%S'))
        return started, match.group(2), json.loads('"' + match.group(3) + '"')
    except (OSError, ValueError):
        return None


def encoded(text):
    """-EncodedCommand: WSL passes it to Windows untouched, where quotes in a plain argument would be mangled."""
    return base64.b64encode(text.encode('utf-16-le')).decode('ascii')


class Windows:
    def __init__(self, run=subprocess.run, clock=time.monotonic, wsl=in_wsl, find=powershell):
        self.run, self.clock, self.wsl, self.find = run, clock, wsl, find
        self.lock = threading.Lock()
        self.found = None  # (when, status)
        self.socket = None  # The interop socket agents are started through: an elevated one when there is one.

    def program(self):
        return self.find() if os.name == 'nt' or self.wsl() else None

    def invalidate(self):
        with self.lock:
            self.found = None

    def status(self, again=False, saved_projects=None):
        """Whether Windows programs can be started from here, PowerShell's version, the Windows home folder,
        the agents installed there and whether they run as administrator; looked up at most once a minute."""
        with self.lock:
            cached = dict(self.found[1]) if self.found and not again and self.clock() - self.found[0] < LOOK_AGAIN else None
        if cached is None:
            status, socket = self.probe()
            with self.lock:
                self.found, self.socket = (self.clock(), status), socket
            cached = dict(status)
        if cached.get('ready') and cached.get('home'):
            _, win_projects = projects_root(cached['home'], cached.get('windows_home'), saved_projects, create=True)
            cached['projects_dir'] = win_projects
            cached['signed_in'] = {a: agent_signed_in(a, cached['home']) for a in cached.get('agents') or ()}
        if os.name == 'nt':
            cached['native'] = True
        return cached

    def probe(self):
        program = self.program()
        if not program:
            return {'available': False}, None
        if os.name == 'nt':
            return self.ask(program, None), None
        first = None
        for socket in candidates() or [None]:
            status = self.ask(program, socket)
            if status.get('admin'):
                return status, socket
            if first is None or (status.get('ready') and not first[0].get('ready')):
                first = (status, socket)
        return first

    def ask(self, program, socket):
        env = {**os.environ, **({'WSL_INTEROP': socket} if socket else {})}
        try:
            done = self.run([program, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded(PROBE)],
                            input='', capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30, env=env, **WINDOWS_CHILD)
            data = parse_probe_output(done.stdout) if done.returncode == 0 else None
        except (OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
            return {'available': True, 'ready': False, 'error': f'{type(error).__name__} while starting PowerShell'}
        if not isinstance(data, dict):
            stderr = done.stderr.decode('utf-8', 'replace') if isinstance(done.stderr, bytes) else (done.stderr or '')
            vsock = 'UtilBindVsock' in stderr
            return {'available': True, 'ready': False, 'error': 'WSL could not start Windows programs (WSL interop)'
                    if vsock else f'PowerShell exited with code {done.returncode}'}
        agents = data.get('agents') or []
        home = to_linux(data['home']) if isinstance(data.get('home'), str) and WINDOWS.match(data['home']) else None
        local_app_data = data.get('local_app_data')
        codex_home = data.get('codex_home')
        try:
            local_app_data = to_linux(local_app_data) if local_app_data else None
        except ValueError:
            local_app_data = None
        try:
            codex_home = to_linux(codex_home) if codex_home else None
        except ValueError:
            codex_home = None
        return {'available': True, 'ready': True, 'version': str(data.get('version') or ''), 'home': home,
                'windows_home': data.get('home') if home else None, 'admin': data.get('admin') is True,
                **({'local_app_data': local_app_data} if local_app_data else {}),
                **({'codex_home': codex_home} if codex_home else {}),
                'agents': [a for a in (agents if isinstance(agents, list) else [agents]) if a in AGENTS]}

    def home(self):
        """The Windows user's folder as WSL sees it, if known: where the Windows agents keep conversations."""
        with self.lock:
            return self.found[1].get('home') if self.found else None

    def publish_worker_locator(self, locator):
        """Write WSL's relay locator for its Windows agents using an owner-private NTFS file."""
        from .local_windows import _SCRIPT, invoke
        response = invoke(_SCRIPT, {'action': 'worker-locator', 'port': locator.get('port'),
                                    'token': locator.get('token')}, windows=self)
        if response.get('ready') is not True:
            raise ValueError('The Windows local worker relay locator could not be stored')

    def folder(self, text, create=True):
        """A folder for a new session on any mounted Windows drive, made if missing."""
        status = self.status()
        if not status.get('ready'):
            raise ValueError(f"PowerShell is unavailable: {status.get('error') or 'Windows is unavailable'}")
        path = valid_folder(to_linux(text))
        if create:
            os.makedirs(path, exist_ok=True)
        return path

    def projects_dir(self, saved=None, create=True):
        """(linux_path, windows_path) of the Windows projects folder, or (None, None) when unavailable."""
        status = self.status(saved_projects=saved)
        if not status.get('ready'):
            return None, None
        return projects_root(status.get('home'), status.get('windows_home'), saved, create=create)

    def _powershell_line(self, ps, keep=False):
        program = self.program()
        if not program:
            raise ValueError('Windows недоступен с этого компьютера')
        if os.name == 'nt':
            return f'& {quote(program)} -NoLogo -NoProfile -EncodedCommand {encoded(ps)}'
        with self.lock:
            socket = self.socket if self.socket and os.path.exists(self.socket) else None
        env = ''.join(f'{key}={shlex.quote(value)} ' for key, value in ({'WSL_INTEROP': socket} if socket else interop()).items())
        stay = ' -NoExit' if keep else ''
        return f'{env}{shlex.quote(program)} -NoLogo{stay} -EncodedCommand {encoded(ps)}'

    def command(self, agent, folder, sid=None, resume=False, skip=False):
        """The line typed into the pane's shell in WSL."""
        if not self.program():
            raise ValueError('Windows недоступен с этого компьютера')
        windows = to_windows(folder)
        if not windows:
            raise ValueError('Папка сессии не на диске Windows')
        return self._powershell_line(script(agent, windows, sid, resume, skip), keep=agent == 'shell')

    def install_command(self, agent):
        """The pane command that installs or updates an agent in Windows (PowerShell)."""
        status = self.status()
        if not status.get('ready') or not status.get('windows_home'):
            raise ValueError(f"Windows недоступен с этого компьютера: {status.get('error') or 'not WSL'}")
        return self._powershell_line(install_script(agent, status['windows_home']))

    def login_command(self, agent):
        """The pane command that opens sign-in for an agent in Windows (PowerShell)."""
        status = self.status()
        if not status.get('ready') or not status.get('windows_home'):
            raise ValueError(f"Windows недоступен с этого компьютера: {status.get('error') or 'not WSL'}")
        return self._powershell_line(login_script(agent, status['windows_home']))

    def antigravity_usage(self):
        """Run Windows `agy -p /usage --output-format json` through PowerShell without letting it update."""
        program = self.program()
        if not program:
            return ''
        with self.lock:
            socket = self.socket if self.socket and os.path.exists(self.socket) else None
        env = {**os.environ, **({'WSL_INTEROP': socket} if socket else interop())}
        try:
            done = self.run([program, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand',
                             encoded(USAGE_ANTIGRAVITY)],
                            input='', capture_output=True, text=True, encoding='utf-8', errors='replace',
                            timeout=60, env=env, **WINDOWS_CHILD)
        except (OSError, subprocess.SubprocessError):
            return ''
        if done.returncode != 0:
            return ''
        try:
            return parse_raw_output(done.stdout)
        except ValueError:
            return ''
