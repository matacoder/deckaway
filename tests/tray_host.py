"""A stand-in for a Linux desktop's tray: takes the icon's registration, reads its menu and clicks in it."""
import threading
import time

from gi.repository import Gio, GLib

WATCHER = 'org.kde.StatusNotifierWatcher'
INTERFACE = f'''<node><interface name="{WATCHER}">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method></interface></node>'''


class Host:
    def __init__(self):
        self.registered, self.name = threading.Event(), None
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.register_object('/StatusNotifierWatcher', Gio.DBusNodeInfo.new_for_xml(INTERFACE).interfaces[0], self.register, None, None)
        Gio.bus_own_name_on_connection(self.bus, WATCHER, Gio.BusNameOwnerFlags.NONE, None, None)
        threading.Thread(target=GLib.MainLoop().run, daemon=True).start()

    def register(self, _bus, _sender, _path, _interface, _method, arguments, answer):
        self.name = arguments.unpack()[0]
        answer.return_value(None)
        self.registered.set()

    def ask(self, path, interface, method, arguments):
        return self.bus.call_sync(self.name, path, interface, method, arguments, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()

    def lines(self):
        """{label: number} as a tray would draw them, after checking the item itself."""
        assert self.registered.wait(30), 'The icon never registered with the tray'
        shown = self.ask('/StatusNotifierItem', 'org.freedesktop.DBus.Properties', 'GetAll', GLib.Variant('(s)', ('org.kde.StatusNotifierItem',)))[0]
        width, height, pixels = shown['IconPixmap'][0]
        assert (shown['Status'], shown['Menu'], len(pixels)) == ('Active', '/MenuBar', width * height * 4), shown['Status']
        layout = self.ask('/MenuBar', 'com.canonical.dbusmenu', 'GetLayout', GLib.Variant('(iias)', (0, -1, [])))[1]
        return {values['label']: number for number, values, _ in layout[2] if 'label' in values}

    def check(self, expected):
        deadline = time.monotonic() + 30
        while list(self.lines())[:len(expected)] != expected:
            assert time.monotonic() < deadline, self.lines()
            time.sleep(.2)

    def click(self, label):
        self.ask('/MenuBar', 'com.canonical.dbusmenu', 'Event', GLib.Variant('(isvu)', (self.lines()[label], 'clicked', GLib.Variant('s', ''), 0)))

    def gone(self):
        deadline = time.monotonic() + 10
        while self.bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner',
                                 GLib.Variant('(s)', (self.name,)), None, Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]:
            assert time.monotonic() < deadline, 'The removed icon is still there'
            time.sleep(.2)
