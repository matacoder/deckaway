# Icon in the menu bar (macOS), the notification area (Windows) and the tray (Linux)

Why: see at a glance that DeckAway runs, its version, agents and limits; open the panel as an app window. Safari gives a page no microphone on a plain-http address, so dictation needs a secure one.

Decisions:
- The window opens `http://127.0.0.1:<port>`: loopback is a secure context without a certificate or Tailscale. For this the panel itself listens on loopback on macOS, native Windows and Linux with a desktop (other systems keep the one-question answerer of `here.py`). Its clients are never treated as the proxy.
- The icon is a thin shell. The panel composes and translates the menu (`GET /api/tray`), so new lines need no new native code.
- Trust: `~/.config/cc-panel/tray.json` (0600) holds a key; every request carries a minute-long HMAC over its path, so a stranger on the port never sees the key. The window signs in with the one-time secret of `direct.py`.
- macOS: a small Swift app (menu bar + WKWebView) compiled on the Mac by the command-line tools Homebrew already needs, into `~/Applications/DeckAway.app`. No notarization, no binary in the repository; without the tools the panel works as before.
- Windows: PowerShell + WinForms for the icon, Edge in app mode for the window. Nothing to compile or download.
- The source travels inside `integrations/*.py`, so an in-panel update brings it to existing installations.
- "Remove the icon" keeps it away until the owner opens DeckAway from Applications, the Start menu or the application list.
- Linux: StatusNotifierItem and dbusmenu over the desktop's own `python3-gi`, no AppIndicator or WebKitGTK (distributions build it without a microphone). The process waits for a desktop, because the panel starts at boot, before anyone signs in. Browser in app mode as on Windows; the one-time secret is briefly in its command line, valid for one use within a minute.
- Not yet: Windows with DeckAway in WSL.
