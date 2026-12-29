"""The icon on a Linux desktop: StatusNotifierItem over D-Bus, a Chromium-family browser in app mode as the window.

KDE, Xfce, Cinnamon, Budgie, Ubuntu's GNOME and most bars show such icons; plain GNOME needs its AppIndicator
extension. D-Bus comes from the desktop's own python3-gi, so nothing is downloaded. The process outlives a panel
restart and a logout: it waits for the next desktop and registers there.
"""
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zlib

from . import tray
from .private_files import read_json

CONFIG = Path.home() / '.config/cc-panel'
SESSIONS = ('/usr/share/wayland-sessions', '/usr/share/xsessions')
NAME, ITEM, MENU = 'ru.mtkv.DeckAway', '/StatusNotifierItem', '/MenuBar'
WATCHER = 'org.kde.StatusNotifierWatcher'
MARK = 'X-DeckAway=true'
BROWSERS = ('google-chrome-stable', 'google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge-stable', 'microsoft-edge',
            'brave-browser', 'vivaldi-stable', 'com.google.Chrome', 'org.chromium.Chromium', 'com.microsoft.Edge', 'com.brave.Browser')
FOLDERS = ('/usr/local/bin', '/usr/bin', '/bin', '/snap/bin', '/var/lib/flatpak/exports/bin', '~/.local/share/flatpak/exports/bin')
DESKTOP_ENV = re.compile(r'(DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|DESKTOP_SESSION|XDG_(?:CURRENT_DESKTOP|SESSION_TYPE|DATA_DIRS))=(.+)')
INTERFACES = '''<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/><property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/><property name="ItemIsMenu" type="b" access="read"/>
<property name="Menu" type="o" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<signal name="NewTitle"/><signal name="NewToolTip"/>
</interface><interface name="com.canonical.dbusmenu">
<property name="Version" type="u" access="read"/><property name="Status" type="s" access="read"/>
<property name="TextDirection" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
<signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
</interface></node>'''


def supported():
    """A desktop of this very machine: not a server, a container or WSL."""
    from . import windows
    if os.environ.get('AGENT_DECK_CONTAINER') or windows.in_wsl():
        return False
    if not any(any(Path(folder).glob('*.desktop')) for folder in SESSIONS):
        return False
    if importlib.util.find_spec('gi') is None:
        print('No DeckAway icon: the package python3-gi (python-gobject) is not installed', flush=True)
        return False
    return True


def pixmap(png):
    """(width, height, ARGB bytes) of the panel's own icon: 8-bit RGB, not interlaced."""
    at, packed = 8, b''
    while at < len(png):
        size, kind = struct.unpack('>I4s', png[at:at + 8])
        body = png[at + 8:at + 8 + size]
        if kind == b'IHDR':
            width, height, *form = struct.unpack('>IIBBBBB', body)
            if form != [8, 2, 0, 0, 0]:
                raise ValueError('unexpected icon format')
        elif kind == b'IDAT':
            packed += body
        at += size + 12
    raw, stride, before, out = zlib.decompress(packed), width * 3, bytearray(width * 3), bytearray()
    for row in range(height):
        start = row * (stride + 1)
        line = unfilter(raw[start], bytearray(raw[start + 1:start + 1 + stride]), before)
        for x in range(0, stride, 3):
            out += b'\xff' + line[x:x + 3]
        before = line
    return width, height, bytes(out)


def unfilter(kind, line, above):
    for i in range(len(line)):
        left, up, corner = (line[i - 3], above[i], above[i - 3]) if i >= 3 else (0, above[i], 0)
        if kind == 4:
            guess = left + up - corner
            add = min((left, up, corner), key=lambda value: abs(guess - value))
        else:
            add = (0, left, up, (left + up) // 2)[kind]
        line[i] = (line[i] + add) & 255
    return line


def ask(path):
    """The panel's answer, or None while it does not answer. Settings are read each time: the port can change."""
    try:
        settings, stamp = read_json(CONFIG / 'tray.json', {}), str(int(time.time()))
        request = urllib.request.Request(f"http://127.0.0.1:{int(settings['port'])}{path}",
                                         headers={tray.HEADER: f"{stamp}.{tray.proof(settings['key'], stamp, path)}"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=15) as answer:
            return json.load(answer)
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return None


def labels():
    try:
        return {**tray.LABELS, **read_json(CONFIG / 'tray.json', {}).get('labels', {})}
    except (OSError, ValueError):
        return tray.LABELS


def desktop_environment():
    """The panel starts before anyone signs in to the desktop, so its display is asked for at the click."""
    found = dict(os.environ)
    try:
        shown = subprocess.run(['systemctl', '--user', 'show-environment'], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return found
    found.update(match.groups() for match in map(DESKTOP_ENV.fullmatch, shown.stdout.splitlines()) if match)
    return found


def browser_command(url):
    folders = os.pathsep.join([*(os.path.expanduser(folder) for folder in FOLDERS), os.environ.get('PATH', '')])
    for name in BROWSERS:
        if program := shutil.which(name, path=folders):
            return [program, '--no-first-run', f'--app={url}']
    return ['xdg-open', url]  # Firefox gives 127.0.0.1 the microphone too, in an ordinary tab.


def open_window():
    answer = ask('/api/tray_link') or {}
    if not re.fullmatch(r'[0-9a-f]{64}', str(answer.get('token'))):
        return False
    url = f"http://127.0.0.1:{int(read_json(CONFIG / 'tray.json', {})['port'])}/direct#{answer['token']}"
    subprocess.Popen(browser_command(url), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=desktop_environment(), cwd=Path.home(), start_new_session=True)
    return True


def open_or_tell():
    try:
        if open_window():
            return
    except (OSError, ValueError, KeyError) as error:
        print(f'The DeckAway window could not open: {type(error).__name__}', flush=True)
    try:
        subprocess.run(['notify-send', '-a', 'DeckAway', 'DeckAway', labels()['offline']], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=desktop_environment(), timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass  # No notifications on this desktop.


def rows(menu, names):
    """(kind, text) of every menu entry; the kind of a plain line is empty."""
    shown = [('', menu['title'] if menu else names['offline'])]
    for group in (menu or {}).get('groups', []):
        if group:
            shown += [('separator', ''), *(('', line) for line in group)]
    return [*shown, ('separator', ''), ('open', names['open']), ('hide', names['hide'])]


class Icon:
    def __init__(self, panel):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.loop = GLib.MainLoop()
        self.picture = pixmap((Path(panel) / 'icon-192.png').read_bytes())
        self.menu, self.rows, self.revision = None, rows(None, labels()), 1
        self.asking, self.timer, self.bus = False, None, None

    def run(self):
        Gio = self.Gio
        # A newer version takes the name over, and the earlier process leaves.
        flags = Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE
        Gio.bus_own_name(Gio.BusType.SESSION, NAME, flags, self.connected, self.named, lambda *_: self.loop.quit())
        self.loop.run()

    def connected(self, bus, _name):
        self.bus = bus
        for path, interface in zip((ITEM, MENU), self.Gio.DBusNodeInfo.new_for_xml(INTERFACES).interfaces):
            bus.register_object(path, interface, self.call, self.property, None)

    def named(self, bus, _name):
        self.Gio.bus_watch_name_on_connection(bus, WATCHER, self.Gio.BusNameWatcherFlags.NONE, self.register, None)
        self.refresh()

    def register(self, bus, *_):
        bus.call(WATCHER, '/StatusNotifierWatcher', WATCHER, 'RegisterStatusNotifierItem', self.GLib.Variant('(s)', (NAME,)),
                 None, self.Gio.DBusCallFlags.NONE, -1, None, None)

    def due(self):
        self.timer = None
        self.refresh()
        return False

    def refresh(self):
        if not self.asking:
            self.asking = True
            threading.Thread(target=lambda: self.GLib.idle_add(self.show, ask('/api/tray')), daemon=True).start()

    def show(self, menu):
        self.asking, self.menu = False, menu
        shown = rows(menu, labels())
        if shown != self.rows:
            self.rows, self.revision = shown, self.revision + 1
            self.bus.emit_signal(None, MENU, 'com.canonical.dbusmenu', 'LayoutUpdated', self.GLib.Variant('(ui)', (self.revision, 0)))
            for signal in ('NewTitle', 'NewToolTip'):
                self.bus.emit_signal(None, ITEM, 'org.kde.StatusNotifierItem', signal, None)
        if self.timer:
            self.GLib.source_remove(self.timer)
        # A panel that restarts for an update is back within seconds.
        self.timer = self.GLib.timeout_add_seconds(60 if menu else 5, self.due)
        return False

    def property(self, _bus, _sender, _path, _interface, name):
        title = self.rows[0][1]
        waiting = self.menu['groups'][0][-1] if self.menu and self.menu.get('waiting') else ''
        kind, value = {
            'Category': ('s', 'ApplicationStatus'), 'Id': ('s', 'deckaway'), 'Title': ('s', title), 'IconName': ('s', ''),
            'Status': ('s', 'normal' if _interface == 'com.canonical.dbusmenu' else 'Active'),
            'IconPixmap': ('a(iiay)', [self.picture]), 'ToolTip': ('(sa(iiay)ss)', ('', [], title, waiting)),
            'ItemIsMenu': ('b', True), 'Menu': ('o', MENU), 'Version': ('u', 3), 'TextDirection': ('s', 'ltr'),
            'IconThemePath': ('as', [])}[name]
        return self.GLib.Variant(kind, value)

    def entry(self, number):
        text = lambda value: self.GLib.Variant('s', value)  # noqa: E731
        if number == 0:
            return {'children-display': text('submenu')}
        kind, line = self.rows[number - 1]
        if kind == 'separator':
            return {'type': text('separator')}
        return {'label': text(line.replace('_', '__')), 'enabled': self.GLib.Variant('b', bool(kind))}

    def layout(self, parent, depth):
        children = []
        if parent == 0 and depth != 0:
            children = [self.GLib.Variant('(ia{sv}av)', (n, self.entry(n), [])) for n in range(1, len(self.rows) + 1)]
        return parent, self.entry(parent), children

    def call(self, _bus, _sender, _path, _interface, method, arguments, answer):
        values, reply = arguments.unpack(), None
        known = range(len(self.rows) + 1)
        if method in ('GetLayout', 'GetProperty') and values[0] not in known:
            return answer.return_dbus_error('com.canonical.dbusmenu.Error', 'no such entry')
        if method == 'GetLayout':
            reply = ('(u(ia{sv}av))', (self.revision, self.layout(*values[:2])))
        elif method == 'GetGroupProperties':
            reply = ('(a(ia{sv}))', ([(n, self.entry(n)) for n in values[0] or known if n in known],))
        elif method == 'GetProperty':
            reply = ('(v)', (self.entry(values[0]).get(values[1]) or self.GLib.Variant('s', ''),))
        elif method == 'EventGroup':
            reply = ('(ai)', ([],))
        elif method == 'AboutToShow':
            reply = ('(b)', (False,))
        elif method == 'AboutToShowGroup':
            reply = ('(aiai)', ([], []))
        answer.return_value(self.GLib.Variant(*reply) if reply else None)
        if method.startswith('AboutToShow'):
            self.refresh()
        elif method == 'Activate':
            self.click('open')
        for number, event, *_ in {'Event': [values], 'EventGroup': values[0] if values else []}.get(method, []):
            if event == 'clicked' and 0 < number <= len(self.rows):
                self.click(self.rows[number - 1][0])

    def click(self, kind):
        if kind == 'open':
            threading.Thread(target=open_or_tell, daemon=True).start()
        elif kind == 'hide':
            (CONFIG / 'tray-off').touch(mode=0o600)
            self.loop.quit()


def save_entry(panel, root):
    """DeckAway among the desktop's applications; an entry of that name that is not ours stays."""
    path = Path.home() / '.local/share/applications/deckaway.desktop'
    text = '\n'.join(('[Desktop Entry]', 'Type=Application', 'Name=DeckAway', f'Exec="{sys.executable}" -m integrations.tray',
                      f'Path={root}', f"Icon={Path(panel) / 'icon-192.png'}", 'Categories=Development;', MARK, ''))
    before = path.read_text(encoding='utf-8') if path.is_file() else None
    if before == text or (before is not None and MARK not in before):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def running():
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner',
                         GLib.Variant('(s)', (NAME,)), None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]


def launch(panel, mode='auto'):
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, '-m', 'integrations.tray_linux', str(panel)]
    if mode == 'open':
        (CONFIG / 'tray-off').unlink(missing_ok=True)
        open_or_tell()
        if running():
            return
        if shutil.which('systemd-run'):  # Else the icon would end with this desktop session.
            command = ['systemd-run', '--user', '--quiet', '--collect', f'--working-directory={root}', *command]
    try:
        save_entry(panel, root)
    except OSError as error:  # The icon works without it.
        print(f'The DeckAway application entry was not saved: {type(error).__name__}', flush=True)
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=root, start_new_session=True)


if __name__ == '__main__':
    Icon(sys.argv[1]).run()
