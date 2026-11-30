"""Run from native-smoke.ps1 with the exact embedded Python, psmux and ttyd shipped by DeckAway."""
import base64
from contextlib import contextmanager
import http.client
import ipaddress
import json
from pathlib import Path
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode

from integrations import windows_native as native


ROOT = Path(sys.argv[1]).resolve(strict=True)
PREFIX = "deckaway-" + secrets.token_hex(8)
ADDRESS = sys.argv[2] if len(sys.argv) > 2 else native.ADDRESS
if ADDRESS != native.ADDRESS and ipaddress.ip_address(ADDRESS) not in native.TAILNET:
    raise ValueError("Use this computer's Tailscale IPv4 address")
PORT = native.free_port(ADDRESS)
PASSWORD = secrets.token_urlsafe(24)
PROJECT_NAME = "Project space Кириллица"
project = Path.home().resolve(strict=True) / PROJECT_NAME
project.mkdir()
CWD = project.resolve(strict=True)
ORIGIN = f"http://{ADDRESS}:{PORT}"
COOKIE = ""


def wait_for(read, test, seconds=20):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = read()
            if test(last):
                return last
        except (OSError, http.client.HTTPException) as error:
            last = type(error).__name__
        time.sleep(0.25)
    raise AssertionError(f"Timed out waiting for Windows fixture ({type(last).__name__})")


def mux(*args, input=b"", check=True):
    done = subprocess.run([str(ROOT / "bin" / "psmux.exe"), "-L", PREFIX, *args],
                          input=input, capture_output=True, timeout=20)
    if check and done.returncode:
        raise AssertionError(f"psmux {args[0]} failed: {done.stderr.decode('utf-8', 'replace')[:300]}")
    return done.stdout.decode("utf-8", "replace")


@contextmanager
def process(args, **options):
    child = subprocess.Popen(args, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, **options)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=15)


def call(path, body=None, form=None, cookie=None):
    method = "POST" if body is not None or form is not None else "GET"
    headers = {"Origin": ORIGIN, "Cookie": COOKIE if cookie is None else cookie}
    if body is not None:
        body = json.dumps(body)
        headers["Content-Type"] = "application/json"
    if form is not None:
        body = urlencode(form)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    connection = http.client.HTTPConnection(ADDRESS, PORT, timeout=30)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.getheader("Set-Cookie"), response.read()
    finally:
        connection.close()


def api(path, payload=None):
    status, _, body = call(path, body=payload)
    if status != 200:
        raise AssertionError(f"Unexpected HTTP status for {path}: {status}, {body[:240]!r}")
    return json.loads(body)


def capture(name, text):
    return wait_for(lambda: mux("capture-pane", "-p", "-e", "-J", "-S", "-1000",
                                "-t", f"=cc-{name}:", check=False), lambda screen: text in screen)


def ws_head(link, path, host, cookie="", origin=None):
    key = base64.b64encode(secrets.token_bytes(16)).decode()
    link.sendall((
        f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
        f"Origin: {origin or 'http://' + host}\r\nCookie: {cookie}\r\n"
        "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Protocol: tty\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    ).encode())
    data = bytearray()
    while not data.endswith(b"\r\n\r\n"):
        byte = link.recv(1)
        if not byte or len(data) > 8192:
            break
        data.extend(byte)
    return bytes(data).split(b"\r\n", 1)[0]


def ws_send(link, data, op=2):
    assert len(data) < 126
    mask = secrets.token_bytes(4)
    link.sendall(bytes((0x80 | op, 0x80 | len(data))) + mask
                 + bytes(value ^ mask[index % 4] for index, value in enumerate(data)))


def ws_output(link):
    with link.makefile("rb") as stream:
        while len(head := stream.read(2)) == 2:
            op, size = head[0] & 15, head[1] & 127
            if size == 126:
                size = struct.unpack(">H", stream.read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", stream.read(8))[0]
            if size > 1024 * 1024:
                raise AssertionError("Unexpected ttyd frame size")
            frame = stream.read(size)
            if op in (1, 2) and frame.startswith(b"0"):
                yield frame[1:]
            if op == 9:
                ws_send(link, frame, op=10)
            if op == 8:
                return


def drain_terminal(link, ready, output, marker):
    try:
        for frame in ws_output(link):
            if frame:
                output.extend(frame)
                if marker in output:
                    ready.set()
                del output[:-4096]
    except OSError as error:
        output.extend(type(error).__name__.encode("ascii"))


def terminal_authentication():
    # Use a second private ttyd listener to verify the TLS endpoint itself cannot bypass the panel.
    with tempfile.TemporaryDirectory(dir=native.CONFIG) as keys, tempfile.TemporaryDirectory(dir=native.CONFIG) as foreign:
        keys, foreign = Path(keys), Path(foreign)
        native.certificates(keys)
        native.certificates(foreign)
        port = native.free_port(native.ADDRESS)
        with (keys / "ttyd.log").open("w+b") as log, process(
                native.ttyd_args(ROOT, keys, port), cwd=ROOT / "bin", env=native.ttyd_environment(keys),
                stdout=log, stderr=subprocess.STDOUT) as ttyd:
            print(f"Testing private ttyd process {ttyd.pid}", flush=True)
            ctx = native.terminal_context(keys)
            try:
                native.wait_for_terminal(port, ctx, ttyd, keys)
            except RuntimeError:
                if ttyd.poll() is None:
                    ttyd.terminate()
                ttyd.wait(timeout=5)
                log.seek(0)
                print(log.read(8192).decode("utf-8", "replace"), flush=True)
                raise
            raw = http.client.HTTPConnection(native.ADDRESS, port, timeout=4)
            try:
                raw.request("GET", "/t/token")
                assert raw.getresponse().status != 200, "Plain HTTP reached the terminal"
            except (OSError, http.client.HTTPException):
                pass
            finally:
                raw.close()
            no_cert = ssl.create_default_context(cafile=str(keys / "ca.pem"))
            wrong = ssl.create_default_context(cafile=str(keys / "ca.pem"))
            wrong.load_cert_chain(foreign / "client.pem", foreign / "client.key")
            for rejected in (no_cert, wrong):
                try:
                    assert native.terminal_http(port, rejected) in (401, 403), "TLS client was not authenticated"
                except (OSError, http.client.HTTPException):
                    pass


def primary():
    global COOKIE
    native.mux_environment(ROOT, PREFIX)
    terminal_authentication()
    native.private_files.write_private(native.CONFIG / "native.env", (
        f"BIND_HOST={ADDRESS}\nBIND_PORT={PORT}\nPANEL_USER=fixture\n"
        f"PANEL_PASSWORD={PASSWORD}\nTMUX_SOCKET_NAME={PREFIX}\nUPDATE_REPO=\n"
    ))
    args = [sys.executable, "-m", "integrations.windows_native", "run"]
    with process(args, cwd=ROOT):
        wait_for(lambda: call("/api/hello")[0], lambda status: status == 200)
        if ADDRESS != native.ADDRESS:
            print(f"Temporary native Windows panel ready for 45 seconds at {ORIGIN}/api/hello", flush=True)
            time.sleep(45)
            return
        status, cookie, _ = call("/login", form={"username": "fixture", "password": PASSWORD})
        assert status == 303 and cookie
        COOKIE = cookie.split(";", 1)[0]
        assert call("/t/?arg=cc-one", cookie="")[0] == 401
        assert api("/api/sessions")["host"]["platform"] == "windows"
        assert api("/api/windows_status", {})["windows"]["native"]
        for name in ("one", "one-neighbor"):
            api("/api/new", {"name": name, "agent": "shell", "path": str(CWD)})
            assert mux("show-options", "-t", f"=cc-{name}:", "-qv", "@cc_runtime").strip() == "windows"
        api("/api/rename", {"name": "one", "title": "Отдельное имя"})
        listed = {item["name"]: item for item in api("/api/sessions")["sessions"]}
        assert set(listed) == {"one", "one-neighbor"}
        assert listed["one"]["title"] == "Отдельное имя"
        # Windows can spell the same parent directory with either its short or long name.
        for session in listed.values():
            reported = Path(session["path"])
            assert reported.is_absolute() and reported.name == PROJECT_NAME and reported.samefile(CWD), (
                f"{session['name']} reported {str(reported)!r}, expected {str(CWD)!r}"
            )
        # Opening the second pane first ensures the send to the first cannot use the last-active server's buffer.
        data = "-две  строки ; snowman ☃"
        command = ("$s='" + data + "'; [Console]::WriteLine([Convert]::ToBase64String("
                   "[Text.Encoding]::UTF8.GetBytes($s)))")
        api("/api/send", {"name": "one", "text": command})
        expected = base64.b64encode(data.encode()).decode()
        capture("one", expected)
        assert expected not in mux("capture-pane", "-p", "-t", "=cc-one-neighbor:")
        assert call("/t/?arg=cc-one")[0] == 200
        assert call("/t/?arg=cc-one&arg=cc-one-neighbor")[0] == 400
        host = f"{native.ADDRESS}:{PORT}"
        path = "/t/ws?arg=%3Dcc-one"
        with socket.create_connection((native.ADDRESS, PORT), timeout=8) as link:
            assert b"403" in ws_head(link, path, host, COOKIE, "http://elsewhere.example")
        with socket.create_connection((native.ADDRESS, PORT), timeout=10) as link:
            assert b"101" in ws_head(link, path, host, COOKIE)
            ws_send(link, b'{"AuthToken":"","columns":95,"rows":32}')
            ready, output = threading.Event(), bytearray()
            threading.Thread(target=drain_terminal, args=(link, ready, output, expected.encode()), daemon=True).start()
            try:
                # The first frames are xterm capability queries. The existing pane output confirms
                # the attachment finished initializing and keyboard data can reach its shell.
                assert ready.wait(12), "The terminal client did not render the requested pane"
                command = b"Write-Output ('NATIVE-WS-' + 'OK')"
                ws_send(link, b"0" + command)
                echo = "".join(command.decode("ascii").split())
                wait_for(lambda: mux("capture-pane", "-p", "-J", "-t", "=cc-one:"),
                         lambda text: echo in "".join(text.split()))
                ws_send(link, b"0\r")
                capture("one", "NATIVE-WS-OK")
            except AssertionError:
                print(f"Browser terminal bytes: {bytes(output)!r}", flush=True)
                for target in ("=cc-one:", "=cc-one-neighbor:"):
                    panel = mux("capture-pane", "-p", "-t", target, check=False)
                    state = mux("display-message", "-p", "-t", target,
                                "#{session_name} #{pane_current_command} #{session_attached}", check=False)
                    print(f"{state.strip()}: {panel[-2048:]!r}", flush=True)
                raise
            def layout():
                return mux("display-message", "-p", "-t", "=cc-one:",
                           "#{window_width}x#{window_height} #{pane_width}x#{pane_height} #{session_attached}").strip()
            before = layout()
            ws_send(link, b'1{"columns":111,"rows":35}')
            try:
                wait_for(layout, lambda dimensions: dimensions.startswith("111x"))
            except AssertionError:
                clients = mux("list-clients", "-t", "=cc-one:", "-F", "#{client_width}x#{client_height}", check=False)
                print(f"Terminal resize from {before} to {layout()}. Client viewport: {clients.strip()}", flush=True)
                raise
            ws_send(link, b"", op=8)
        first_pid = mux("display-message", "-p", "-t", "=cc-one:", "#{pane_pid}").strip()
        terminal_port = json.loads((native.CONFIG / "native-ready.json").read_bytes())["terminal_port"]

    def terminal_ended():
        with socket.socket() as probe:
            probe.settimeout(0.25)
            return probe.connect_ex((native.ADDRESS, terminal_port)) != 0

    wait_for(terminal_ended, bool, seconds=5)
    # Stopping the HTTP runtime must leave both independent psmux servers and their pane history alive.
    with process(args, cwd=ROOT):
        wait_for(lambda: call("/api/hello")[0], lambda status: status == 200)
        assert {item["name"] for item in api("/api/sessions")["sessions"]} == {"one", "one-neighbor"}
        capture("one", "NATIVE-WS-OK")
        assert mux("display-message", "-p", "-t", "=cc-one:", "#{pane_pid}").strip() == first_pid
        api("/api/restart", {"name": "one"})
        assert mux("display-message", "-p", "-t", "=cc-one:", "#{pane_pid}").strip() != first_pid
        api("/api/kill", {"name": "one-neigh"})
        assert {item["name"] for item in api("/api/sessions")["sessions"]} == {"one", "one-neighbor"}
        api("/api/kill", {"name": "one"})
        assert [item["name"] for item in api("/api/sessions")["sessions"]] == ["one-neighbor"]
    print("Native Windows API, mutual TLS, Unicode paste, WebSocket resize and persistent panes passed", flush=True)


try:
    primary()
finally:
    mux("kill-server", check=False)
