"""Native Windows application runtime. Windows handles the desktop and psmux owns the panes."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import http.client
import ipaddress
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from . import dependencies, private_files

ADDRESS = "127.0.0.1"
CONFIG = Path.home() / ".config" / "cc-panel"
TAILNET = ipaddress.ip_network("100.64.0.0/10")
UPDATE_COMMAND = "irm https://raw.githubusercontent.com/matacoder/deckaway/main/install-windows.ps1 | iex"
LANGUAGE = re.compile(r"[a-z]{2}(?:-[A-Z]{2})?\Z")
WINDOWS_SHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def read_settings():
    path = CONFIG / "native.env"
    if path.is_symlink():
        raise ValueError("The DeckAway settings file is a symbolic link")
    try:
        return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())
    except FileNotFoundError:
        return {}


def free_port(address, requested=None):
    with socket.socket() as probe:
        if os.name == "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((address, requested or 0))
        return probe.getsockname()[1]


def settings(address, port=None, language=None, probe=free_port):
    """Keep the current credentials and choose a free tailnet port on initial install."""
    if ipaddress.ip_address(address) not in TAILNET:
        raise ValueError("Connect Tailscale before installing DeckAway")
    if port is not None and not 1024 <= port <= 65535:
        raise ValueError("DeckAway port must be between 1024 and 65535")
    if language and not LANGUAGE.fullmatch(language):
        raise ValueError("Invalid DeckAway language")
    old = read_settings()
    if port is None and old.get("BIND_PORT"):
        port = int(old["BIND_PORT"])
    if port is None:
        for choice in range(8790, 8810):
            try:
                port = probe(address, choice)
                break
            except OSError:
                continue
        else:
            port = probe(address)
    return {
        "BIND_HOST": address, "BIND_PORT": str(port),
        "PANEL_LANGUAGE": language or old.get("PANEL_LANGUAGE") or "en",
        "PANEL_USER": old.get("PANEL_USER") or "deck",
        "PANEL_PASSWORD": old.get("PANEL_PASSWORD") or secrets.token_urlsafe(24),
        "TMUX_SOCKET_NAME": old.get("TMUX_SOCKET_NAME") or "deckaway-" + secrets.token_hex(8),
    }


def configure(address, port=None, language=None):
    data = settings(address, port, language)
    private_files.write_private(CONFIG / "native.env", "".join(f"{key}={value}\n" for key, value in data.items()))
    return data["BIND_PORT"]


def powershell_argv(script=None, stay=True):
    from .windows import encoded
    args = [str(WINDOWS_SHELL), "-NoLogo", "-NoProfile"]
    if stay:
        args.append("-NoExit")
    if script:
        args += ["-EncodedCommand", encoded(script)]
    return args


def mux_environment(root, identity):
    if not re.fullmatch(r"deckaway-[0-9a-f]{16}", identity):
        raise ValueError("Invalid DeckAway session namespace")
    data = CONFIG / "psmux"
    data.mkdir(exist_ok=True)
    config = CONFIG / "psmux.conf"
    if not config.exists():
        private_files.write_private(config, "set -g history-limit 10000\nset -g mouse off\n")
    for key in ("TMUX", "TMUX_PANE", "PSMUX_TARGET_SESSION", "PSMUX_TARGET_FULL", "PANEL_PASSWORD", "PANEL_USER"):
        os.environ.pop(key, None)
    for key in tuple(os.environ):
        if key.startswith("PSMUX_") and key.endswith(("_DEBUG", "_LOG", "_TRACE")):
            os.environ.pop(key)
    modules = str(WINDOWS_SHELL.parent / "Modules")
    os.environ["PSModulePath"] = modules + os.pathsep + os.environ.get("PSModulePath", "")
    os.environ.update({
        "PSMUX_DATA_DIR": str(data), "PSMUX_CONFIG_FILE": str(config), "PSMUX_AUTH_DEBUG": "0",
        "TMUX_SOCKET_NAME": identity, "AGENT_DECK_PSMUX": str(root / "bin" / "psmux.exe"),
        "AGENT_DECK_UPDATE_COMMAND": UPDATE_COMMAND,
    })


def certificates(directory):
    """Fresh private CA and separate client/server leaves, bound to the loopback TLS peer."""
    dependencies.require()
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    directory = Path(directory)
    now = datetime.now(timezone.utc)
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    authority = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DeckAway terminal CA")])

    def builder(subject, key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(authority)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(private.public_key()), critical=False))

    ca = (builder(authority, private).add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), critical=True)
          .sign(private, hashes.SHA256()))
    private_files.write_private(directory / "ca.pem", ca.public_bytes(serialization.Encoding.PEM))
    for role, use in (("server", ExtendedKeyUsageOID.SERVER_AUTH), ("client", ExtendedKeyUsageOID.CLIENT_AUTH)):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DeckAway terminal " + role)])
        leaf = (builder(name, key).add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, None, None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([use]), critical=False))
        if role == "server":
            leaf = leaf.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ADDRESS))]),
                                      critical=False)
        private_files.write_private(directory / (role + ".pem"),
                                    leaf.sign(private, hashes.SHA256()).public_bytes(serialization.Encoding.PEM))
        private_files.write_private(directory / (role + ".key"), key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption()))


def terminal_context(directory):
    directory = Path(directory)
    context = ssl.create_default_context(cafile=str(directory / "ca.pem"))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(directory / "client.pem", directory / "client.key")
    return context


def terminal_socket(port, context):
    peer = socket.create_connection((ADDRESS, port), timeout=8)
    try:
        return context.wrap_socket(peer, server_hostname=ADDRESS)
    except OSError:
        peer.close()
        raise


def ttyd_args(root, directory, port):
    return [str(root / "bin" / "ttyd.exe"), "-i", ADDRESS, "-p", str(port), "-S",
            "-C", str(directory / "server.pem"), "-K", str(directory / "server.key"),
            "-A", str(directory / "ca.pem"), "-b", "/t", "-W", "-a", "-O",
            # ttyd 1.7.7 leaves its ConPTY cwd pointer uninitialized without this option.
            "-w", str(root / "bin"),
            "-t", "fontSize=13", "-t", "fontFamily=Menlo, SF Mono, monospace",
            "-t", "disableLeaveAlert=true", "-t", "macOptionClickForcesSelection=true",
            "-t", "rightClickSelectsWord=true", "-t", "titleFixed=DeckAway",
            # ttyd 1.7.7 has a 256-byte Windows command line buffer. Its cwd is the private bin folder.
            "--", r".\psmux.exe", "-L", os.environ["TMUX_SOCKET_NAME"], "attach-session", "-t"]


def ttyd_environment(directory):
    # Load OpenSSL's built-in provider without any ambient module or configuration paths.
    config = directory / "openssl.cnf"
    private_files.write_private(config, "")
    # Browser terminals send ordinary VT input, not Windows Console INPUT_RECORDs.
    return {**os.environ, "OPENSSL_CONF": str(config), "OPENSSL_MODULES": str(directory), "PSMUX_VT_INPUT": "1"}


@contextmanager
def runtime_lock():
    import msvcrt
    with (CONFIG / "native-runtime.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("DeckAway is already running in this Windows profile") from None
        yield


@contextmanager
def panel_owned_terminal(process):
    """Give only ttyd and its attach clients the lifetime of this panel process."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("ProcessTime", ctypes.c_int64), ("JobTime", ctypes.c_int64),
                    ("Flags", wintypes.DWORD), ("MinimumWorkingSet", ctypes.c_size_t),
                    ("MaximumWorkingSet", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("Limits", BasicLimits), ("IoCounters", ctypes.c_uint64 * 6),
                    ("ProcessMemory", ctypes.c_size_t), ("JobMemory", ctypes.c_size_t),
                    ("PeakProcessMemory", ctypes.c_size_t), ("PeakJobMemory", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = ExtendedLimits()
        limits.Limits.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        # Popen retains this original Windows process handle, so PID reuse cannot retarget the job.
        if not kernel.AssignProcessToJobObject(job, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        yield
    finally:
        kernel.CloseHandle(job)


def terminal_http(port, context):
    connection = http.client.HTTPSConnection(ADDRESS, port, timeout=1, context=context)
    try:
        connection.request("GET", "/t/token")
        return connection.getresponse().status
    finally:
        connection.close()


def wait_for_terminal(port, context, process, directory, timeout=12):
    deadline = time.monotonic() + timeout
    failure = "timeout"
    while time.monotonic() < deadline and process.poll() is None:
        try:
            status = terminal_http(port, context)
            failure = f"HTTP {status}"
            if status == 200:
                unauthenticated = ssl.create_default_context(cafile=str(directory / "ca.pem"))
                try:
                    status = terminal_http(port, unauthenticated)
                except (OSError, http.client.HTTPException):
                    return
                if status in (401, 403):
                    return
                raise RuntimeError("ttyd accepted a connection without the DeckAway client certificate")
        except (OSError, http.client.HTTPException) as error:
            failure = type(error).__name__
            time.sleep(0.15)
    result = process.poll()
    if result is not None:
        failure = f"process exit 0x{result & 0xffffffff:08x}"
    raise RuntimeError(f"ttyd did not start a verified loopback TLS listener ({failure})")


def load_application(root, config, terminal, terminal_port):
    import importlib.util
    spec = importlib.util.spec_from_file_location("deckaway", root / "panel" / "panel.py")
    application = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = application
    os.environ.update(config)
    try:
        spec.loader.exec_module(application)
    finally:
        # The panel already holds the login in memory. Its child processes do not need it.
        os.environ.pop("PANEL_PASSWORD", None)
        os.environ.pop("PANEL_USER", None)
    application.native_terminal = terminal
    def ready():
        private_files.write_json(CONFIG / "native-ready.json",
                                 {"pid": os.getpid(), "root": str(root), "port": application.BIND_PORT,
                                  "terminal_port": terminal_port})
    application.main(on_ready=ready)


def watch_terminal(process):
    process.wait()
    print("DeckAway terminal process exited", file=sys.stderr, flush=True)
    os._exit(1)  # The signed-in user's task restarts the panel; psmux still owns its panes.


def run(root):
    data = read_settings()
    if not data.get("PANEL_PASSWORD"):
        raise RuntimeError("DeckAway has no native settings. Run the Windows installer")
    # Scheduled Task Manager uses this lock to keep the same instance from being started twice.
    with runtime_lock(), tempfile.TemporaryDirectory(prefix="native-tls-", dir=CONFIG) as temp:
        mux_environment(root, data["TMUX_SOCKET_NAME"])
        directory = Path(temp)
        certificates(directory)
        context = terminal_context(directory)
        port = free_port(ADDRESS)
        # Keep ttyd separate from psmux's background servers. A pane survives terminating this child.
        with subprocess.Popen(ttyd_args(root, directory, port), stdin=subprocess.DEVNULL, cwd=root / "bin",
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ttyd_environment(directory),
                              creationflags=subprocess.CREATE_NO_WINDOW) as ttyd:
            try:
                with panel_owned_terminal(ttyd):
                    wait_for_terminal(port, context, ttyd, directory)
                    threading.Thread(target=watch_terminal, args=(ttyd,), name="deckaway-terminal", daemon=True).start()
                    load_application(root, data, lambda: terminal_socket(port, context), port)
            finally:
                if ttyd.poll() is None:
                    ttyd.terminate()


def main():
    import argparse
    parser = argparse.ArgumentParser(description="DeckAway native Windows application")
    sub = parser.add_subparsers(dest="command", required=True)
    configure_command = sub.add_parser("configure")
    configure_command.add_argument("address")
    configure_command.add_argument("--port", type=int)
    configure_command.add_argument("--language")
    sub.add_parser("run")
    sub.add_parser("verify")
    command = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if command.command == "configure":
        print(configure(command.address, command.port, command.language))
    elif command.command == "verify":
        if not dependencies.ensure(background=False, prune_old=False):
            raise RuntimeError("Could not install the pinned Windows encryption components")
        for package in ("panel", "integrations", "locales"):
            for source in (root / package).glob("*.py"):
                compile(source.read_bytes(), str(source), "exec")
        for binary in ("psmux", "ttyd"):
            subprocess.run([str(root / "bin" / (binary + ".exe")), "--version"],
                           input=b"", capture_output=True, timeout=10, check=True)
    else:
        if sys.stdout is None:
            log = (CONFIG / "native.log").open("w", encoding="utf-8", errors="replace", buffering=1)
            sys.stdout = sys.stderr = log
        try:
            run(root)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"DeckAway Windows runtime: {type(error).__name__}", file=sys.stderr, flush=True)
            sys.exit(1)


if __name__ == "__main__":
    main()
