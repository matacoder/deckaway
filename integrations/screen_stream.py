"""Live screen of one session for the page: server-sent events carrying only the lines that changed.

tmux stays the terminal emulator. A control client that ignores its own size is only the signal that the pane
was written (it never resizes the agent's window, and this process never sends it a command); each frame is one
`capture-pane`. Not `read-only`: tmux 3.5+ sends `send-keys` without `-c` through the session's latest client and
refuses it when that client is read-only, so a watched session could not be typed into.
The page holds the whole text and applies "drop the last n lines, append these" patches to it.
"""
import json
import os
import select
import socket
import subprocess
import time

COALESCE = 0.04  # output arriving closer together than this becomes one frame
DEADLINE = 0.12  # a pane that never goes quiet still shows a frame this often
POLL = 0.4       # where there is no control mode (psmux)
HEARTBEAT = 15   # a dead page is noticed by the next write
LIFETIME = 600   # the page reconnects by itself, so its sign-in is checked again
TAIL = 250
FULL = 2000


def patch(old, new):
    """(drop, ins) turning `old` into `new` when `new` continues `old` (the screen scrolled or its tail
    changed); None when nothing changed; False when the two do not overlap (a full frame is needed)."""
    if old == new:
        return None
    first = new[0] if new else None
    best_start, best_match = len(old), 0
    for start, line in enumerate(old):
        if best_match >= len(old) - start:
            break  # no later start can overlap more
        if line != first:
            continue
        match, limit = 0, min(len(old) - start, len(new))
        while match < limit and old[start + match] == new[match]:
            match += 1
        if match > best_match:
            best_start, best_match = start, match
    if not best_match:
        return False
    return len(old) - best_start - best_match, new[best_match:]


class Watch:
    """Tells when tmux wrote to the session, waiting on a control client's notifications."""

    def __init__(self, command, target, process=None, control=True):
        self.proc = None
        if control:
            try:
                self.proc = subprocess.Popen([*command, "-C", "attach", "-t", target, "-f", "ignore-size"],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, **(process or {}))
            except OSError:
                self.proc = None

    def wait(self, timeout):
        """True when the pane may have changed within `timeout` seconds."""
        if self.proc is None:
            time.sleep(min(timeout, POLL))
            return True
        readable, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not readable:
            return False
        if not os.read(self.proc.stdout.fileno(), 65536):
            self.close()  # tmux without control mode, or the session ended: capture decides which
        return True

    def close(self):
        if self.proc is not None:
            proc, self.proc = self.proc, None
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
            proc.stdout.close()


def capture_command(command, target, process=None, join=("-J",)):
    """A capture of the last `lines` lines with colours, or None once the session is gone.
    join: `join_rows` in panel.py (no -J for an agent in Windows)."""
    def capture(lines):
        result = subprocess.run([*command, "capture-pane", "-p", "-e", *join, "-t", target, "-S", f"-{lines}"],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=10, input="",
                                **(process or {}))
        return None if result.returncode else result.stdout
    return capture


def event(name, data=None):
    body = ": ping" if name is None else f"event: {name}\ndata: {json.dumps(data or {}, ensure_ascii=False)}"
    return (body + "\n\n").encode()


def run(write, capture, watch, clock=time.monotonic, lifetime=LIFETIME):
    """Frames for one page until the session ends, the page goes away or the lifetime is over."""
    text = capture(FULL)
    if text is None:
        return write(event("gone"))
    write(event("full", {"text": text}))
    old, began, sent = text.split("\n"), clock(), clock()
    while clock() - began < lifetime:
        if watch.wait(HEARTBEAT):
            first = clock()
            while clock() - first < DEADLINE and watch.wait(COALESCE):
                pass
            text = capture(TAIL)
            if text is None:
                return write(event("gone"))
            new = text.split("\n")
            change = patch(old, new)
            if change is False:
                text = capture(FULL)
                if text is None:
                    return write(event("gone"))
                new = text.split("\n")
                write(event("full", {"text": text}))
                sent = clock()
            elif change:
                write(event("patch", {"drop": change[0], "ins": change[1]}))
                sent = clock()
            old = new
        if clock() - sent >= HEARTBEAT:
            write(event(None))
            sent = clock()
    write(event("again"))


def serve(handler, command, target, process=None, control=True, join=("-J",)):
    """Answer the request on `handler` (a BaseHTTPRequestHandler) with the live screen of `target`."""
    handler.close_connection = True
    handler.send_response(200)
    for key, value in (("Content-Type", "text/event-stream; charset=utf-8"), ("Cache-Control", "no-store"),
                       ("X-Accel-Buffering", "no"), ("X-Content-Type-Options", "nosniff"),
                       ("Connection", "close")):
        handler.send_header(key, value)
    handler.end_headers()
    watch = Watch(command, target, process, control)
    try:
        run(handler.wfile.write, capture_command(command, target, process, join), watch)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # the page went away, or tmux did: the stream simply ends
    finally:
        watch.close()


def relay(client, backend, request):
    """Pass a computer's stream to the page as it comes. Returns (status, body) when it was refused."""
    backend.sendall(request)
    incoming = b""
    while b"\r\n\r\n" not in incoming:
        chunk = backend.recv(4096)
        if not chunk or len(incoming) > 65536:
            raise ValueError("Invalid screen stream from the computer")
        incoming += chunk
    head, pending = incoming.split(b"\r\n\r\n", 1)
    rows = head.decode("latin-1").split("\r\n")
    status = rows[0].split()
    headers = {row.split(":", 1)[0].strip().lower(): row.split(":", 1)[1].strip() for row in rows[1:] if ":" in row}
    if len(status) < 2 or status[1] != "200" or not headers.get("content-type", "").startswith("text/event-stream"):
        # A computer on an earlier version has no stream: the page goes on asking for the list.
        return (int(status[1]) if len(status) > 1 and status[1].isdigit() and status[1] != "200" else 502), pending
    client.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\nCache-Control: no-store\r\n"
                   b"X-Accel-Buffering: no\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n" + pending)
    backend.settimeout(None)
    try:
        while True:
            readable, _, _ = select.select([client, backend], [], [], HEARTBEAT * 3)
            if not readable:
                return None  # the computer stopped sending even its heartbeat
            if client in readable and not client.recv(4096):
                return None
            if backend in readable:
                chunk = backend.recv(65536)
                if not chunk:
                    return None
                client.sendall(chunk)
    except (OSError, socket.timeout):
        return None
