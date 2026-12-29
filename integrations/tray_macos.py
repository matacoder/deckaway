"""The macOS menu bar app: a small Swift program compiled on this Mac, so nothing needs notarization.

Homebrew already needs Apple's command-line tools, which bring the compiler. Without them the panel simply has
no icon. The app is rebuilt only when its source changes: a new build is a new program to macOS, which then
asks for the microphone again.
"""
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import subprocess
import tempfile

IDENTIFIER = 'com.agent-deck.tray'
MINIMUM = '12.0'
SOURCE = r'''
import AppKit
import CryptoKit
import WebKit

struct Settings: Decodable {
    let key: String
    let port: Int
    let labels: [String: String]
}
struct Status: Decodable, Equatable {
    let title: String
    let groups: [[String]]
    let waiting: Int
}
struct Link: Decodable { let token: String }

let config = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".config/cc-panel")
let offMarker = config.appendingPathComponent("tray-off")

// Read each time: a reinstallation can change the port.
func settings() -> Settings? {
    guard let data = try? Data(contentsOf: config.appendingPathComponent("tray.json")) else { return nil }
    return try? JSONDecoder().decode(Settings.self, from: data)
}
func label(_ name: String) -> String { settings()?.labels[name] ?? "DeckAway" }

func bytes(_ hex: String) -> Data {
    let digits = Array(hex)
    return Data(stride(from: 0, to: digits.count - 1, by: 2).compactMap { UInt8(String(digits[$0...$0 + 1]), radix: 16) })
}

final class Panel {
    private let session: URLSession = {
        let options = URLSessionConfiguration.ephemeral
        options.connectionProxyDictionary = [:]
        options.timeoutIntervalForRequest = 15
        return URLSession(configuration: options)
    }()

    // The key itself never leaves this process: a stranger on the port gets a proof good for a minute.
    func ask<Answer: Decodable>(_ path: String, _ type: Answer.Type, done: @escaping (Answer?) -> Void) {
        guard let current = settings(), let url = URL(string: "http://127.0.0.1:\(current.port)\(path)") else { return done(nil) }
        let stamp = String(Int(Date().timeIntervalSince1970))
        let proof = HMAC<SHA256>.authenticationCode(for: Data("\(stamp)|\(path)".utf8), using: SymmetricKey(data: bytes(current.key)))
        var request = URLRequest(url: url)
        request.setValue(stamp + "." + proof.map { String(format: "%02x", $0) }.joined(), forHTTPHeaderField: "X-DeckAway-Tray")
        session.dataTask(with: request) { data, response, _ in
            let good = (response as? HTTPURLResponse)?.statusCode == 200
            let answer = good ? data.flatMap { try? JSONDecoder().decode(type, from: $0) } : nil
            DispatchQueue.main.async { done(answer) }
        }.resume()
    }
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let panel = Panel()
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    var status: Status?
    var timer: Timer?
    var asking = false
    var window: NSWindow?
    var webView: WKWebView?
    var extras: [WKWebView: NSWindow] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        item.button?.image = NSImage(systemSymbolName: "terminal", accessibilityDescription: "DeckAway")
        item.button?.imagePosition = .imageLeading
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        NSApp.mainMenu = mainMenu()
        draw()
        refresh()
        if !CommandLine.arguments.contains("--auto") {
            try? FileManager.default.removeItem(at: offMarker)
            openPanel()
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openPanel()
        return false
    }

    // MARK: Menu bar

    func menuWillOpen(_ menu: NSMenu) { refresh() }

    @objc func refresh() {
        guard !asking else { return }
        asking = true
        panel.ask("/api/tray", Status.self) { answer in
            self.asking = false
            if answer != self.status || answer == nil {
                self.status = answer
                self.draw()
            }
            // A panel that restarts for an update is back within seconds.
            self.timer?.invalidate()
            self.timer = Timer.scheduledTimer(timeInterval: answer == nil ? 5 : 60, target: self, selector: #selector(self.refresh),
                                              userInfo: nil, repeats: false)
        }
    }

    func draw() {
        let waiting = status?.waiting ?? 0
        item.button?.title = waiting > 0 ? " \(waiting)" : ""
        item.button?.appearsDisabled = status == nil
        item.button?.toolTip = status?.title ?? label("offline")
        menu.removeAllItems()
        line(status?.title ?? label("offline"))
        for group in status?.groups ?? [] where !group.isEmpty {
            menu.addItem(.separator())
            group.forEach(line)
        }
        menu.addItem(.separator())
        action(menu, "open", #selector(openPanel), "")
        action(menu, "browser", #selector(openBrowser), "")
        menu.addItem(.separator())
        action(menu, "hide", #selector(hideIcon), "")
    }

    func line(_ text: String) {
        let entry = NSMenuItem(title: text, action: nil, keyEquivalent: "")
        entry.isEnabled = false
        menu.addItem(entry)
    }

    func action(_ menu: NSMenu, _ name: String, _ selector: Selector, _ key: String, target: AnyObject? = nil, toResponder: Bool = false) {
        let entry = NSMenuItem(title: label(name), action: selector, keyEquivalent: key)
        entry.target = toResponder ? nil : (target ?? self)
        menu.addItem(entry)
    }

    @objc func hideIcon() {
        try? Data().write(to: offMarker)
        NSApp.terminate(nil)
    }

    @objc func openBrowser() {
        signedIn { NSWorkspace.shared.open($0) }
    }

    func signedIn(_ use: @escaping (URL) -> Void) {
        panel.ask("/api/tray_link", Link.self) { answer in
            guard let token = answer?.token, let port = settings()?.port,
                  let url = URL(string: "http://127.0.0.1:\(port)/direct#\(token)") else { return self.offline() }
            use(url)
        }
    }

    func offline() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = label("offline")
        alert.runModal()
    }

    // MARK: Window

    // Copy, paste and the other keys of a text field come from this menu, even while it is not on the screen.
    func mainMenu() -> NSMenu {
        let bar = NSMenu()
        let first = NSMenu(title: "DeckAway")
        action(first, "reload", #selector(reload), "r")
        action(first, "close", #selector(closeWindow), "w")
        first.addItem(.separator())
        action(first, "hide", #selector(hideIcon), "")
        let edit = NSMenu(title: label("edit"))
        action(edit, "undo", Selector(("undo:")), "z", toResponder: true)
        action(edit, "redo", Selector(("redo:")), "Z", toResponder: true)
        edit.addItem(.separator())
        action(edit, "cut", #selector(NSText.cut(_:)), "x", toResponder: true)
        action(edit, "copy", #selector(NSText.copy(_:)), "c", toResponder: true)
        action(edit, "paste", #selector(NSText.paste(_:)), "v", toResponder: true)
        action(edit, "select_all", #selector(NSText.selectAll(_:)), "a", toResponder: true)
        for part in [first, edit] {
            let holder = NSMenuItem(title: part.title, action: nil, keyEquivalent: "")
            holder.submenu = part
            bar.addItem(holder)
        }
        return bar
    }

    @objc func reload() { webView?.reload() }
    @objc func closeWindow() { NSApp.keyWindow?.performClose(nil) }

    @objc func openPanel() {
        if let window = window, let shown = webView?.url, shown.path != "/login", shown.port == settings()?.port { return front(window) }
        signedIn { url in
            let view = self.webView ?? self.makeView(WKWebViewConfiguration())
            let window = self.window ?? self.makeWindow(view)
            self.webView = view
            self.window = window
            view.load(URLRequest(url: url))
            self.front(window)
        }
    }

    func front(_ window: NSWindow) {
        NSApp.setActivationPolicy(.regular)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func makeView(_ options: WKWebViewConfiguration) -> WKWebView {
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1280, height: 820), configuration: options)
        view.navigationDelegate = self
        view.uiDelegate = self
        return view
    }

    func makeWindow(_ view: WKWebView) -> NSWindow {
        let made = NSWindow(contentRect: view.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                            backing: .buffered, defer: false)
        made.title = "DeckAway"
        made.isReleasedWhenClosed = false
        made.contentView = view
        made.delegate = self
        made.center()
        if window == nil { made.setFrameAutosaveName("DeckAway") }
        return made
    }

    // The main window keeps its page: a draft or a dictation is still there when it opens again.
    func windowWillClose(_ notification: Notification) {
        guard let closed = notification.object as? NSWindow else { return }
        extras = extras.filter { $0.value !== closed }
        let left = ([window].compactMap { $0 } + Array(extras.values)).contains { $0 !== closed && ($0.isVisible || $0.isMiniaturized) }
        if !left { NSApp.setActivationPolicy(.accessory) }
    }

    // MARK: Page

    // The Objective-C names are written out: newer SDKs declare these handlers with other attributes, and a Swift
    // method that only nearly matches an optional requirement is never called.

    func isOwn(_ url: URL) -> Bool { url.host == "127.0.0.1" && url.port == settings()?.port }

    func openOutside(_ url: URL) {
        if ["http", "https", "mailto"].contains(url.scheme?.lowercased() ?? "") { NSWorkspace.shared.open(url) }
    }

    @objc(webView:decidePolicyForNavigationAction:decisionHandler:)
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if action.shouldPerformDownload { return decisionHandler(.download) }
        let main = action.targetFrame?.isMainFrame ?? false
        guard main, !isOwn(url), url.scheme != "about", url.scheme != "blob" else { return decisionHandler(.allow) }
        decisionHandler(.cancel)
        openOutside(url)
        // A tab the page opened empty and then sent to another computer's panel.
        if let extra = extras.removeValue(forKey: webView) { extra.close() }
    }

    @objc(webView:decidePolicyForNavigationResponse:decisionHandler:)
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(response.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let code = (error as NSError).code
        guard webView === self.webView, code == NSURLErrorCannotConnectToHost || code == NSURLErrorTimedOut else { return }
        window?.close()
        window = nil
        self.webView = nil
        offline()
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        let url = action.request.url
        let empty = url == nil || url!.absoluteString.isEmpty || url!.scheme == "about"
        if let url = url, !empty, !isOwn(url), url.scheme != "blob" {
            openOutside(url)
            return nil
        }
        let view = makeView(configuration)
        let extra = makeWindow(view)
        extras[view] = extra
        if !empty { front(extra) }
        return view
    }

    func webViewDidClose(_ webView: WKWebView) { extras.removeValue(forKey: webView)?.close() }

    @objc(webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:)
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let chooser = NSOpenPanel()
        chooser.allowsMultipleSelection = parameters.allowsMultipleSelection
        chooser.canChooseDirectories = parameters.allowsDirectories
        chooser.begin { completionHandler($0 == .OK ? chooser.urls : nil) }
    }

    // Only the panel itself: a page shown inside it has another origin. macOS asks its owner once besides.
    @objc(webView:requestMediaCapturePermissionForOrigin:initiatedByFrame:type:decisionHandler:)
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo,
                 type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        let own = origin.host == "127.0.0.1" && origin.port == settings()?.port
        decisionHandler(own && type == .microphone ? .grant : .deny)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let chooser = NSSavePanel()
        chooser.nameFieldStringValue = suggestedFilename
        chooser.begin { answer in
            guard answer == .OK, let url = chooser.url else { return completionHandler(nil) }
            try? FileManager.default.removeItem(at: url)  // The save panel has asked about replacing it.
            completionHandler(url)
        }
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
'''


def revision():
    return hashlib.sha256(SOURCE.encode()).hexdigest()


def run(*arguments, timeout=30):
    return subprocess.run(list(map(str, arguments)), input='', capture_output=True, text=True, timeout=timeout)


def compiler():
    """Asked through xcode-select first: calling swiftc without the tools opens Apple's install dialog."""
    if run('/usr/bin/xcode-select', '-p').returncode:
        return None
    found, sdk = run('/usr/bin/xcrun', '-f', 'swiftc'), run('/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path')
    if found.returncode or sdk.returncode:
        return None
    return [found.stdout.strip(), '-sdk', sdk.stdout.strip()]  # Called by its path, swiftc does not find the SDK itself.


def information(app):
    try:
        return plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def properties():
    loopback = {'NSExceptionAllowsInsecureHTTPLoads': True}
    return {'CFBundleIdentifier': IDENTIFIER, 'CFBundleName': 'DeckAway', 'CFBundleExecutable': 'DeckAway',
            'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': '1.0', 'CFBundleVersion': '1',
            'CFBundleIconFile': 'DeckAway', 'LSMinimumSystemVersion': MINIMUM, 'LSUIElement': True,
            'NSHighResolutionCapable': True, 'DeckAwaySource': revision(),
            'NSMicrophoneUsageDescription': 'DeckAway turns your dictation into text on your own computers.',
            'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True, 'NSExceptionDomains': {'127.0.0.1': loopback}}}


def build(app, panel, swiftc):
    """Compile next to the final place and swap by renaming; a running copy keeps its files until it quits."""
    app.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.deckaway-', dir=app.parent) as directory:
        fresh = Path(directory) / 'DeckAway.app'
        binary, resources = fresh / 'Contents/MacOS/DeckAway', fresh / 'Contents/Resources'
        binary.parent.mkdir(parents=True)
        resources.mkdir()
        source = Path(directory) / 'main.swift'
        source.write_text(SOURCE)
        (fresh / 'Contents/Info.plist').write_bytes(plistlib.dumps(properties()))
        run('/usr/bin/sips', '-s', 'format', 'icns', Path(panel) / 'icon-512.png', '--out', resources / 'DeckAway.icns')
        compiled = run(*swiftc, '-O', '-target', f'{platform.machine()}-apple-macos{MINIMUM}', source, '-o', binary, timeout=300)
        if compiled.returncode:
            # About the source above only, so it is safe to log.
            errors = [line.split('main.swift:')[-1] for line in compiled.stderr.splitlines() if ' error: ' in line]
            print('The DeckAway icon did not compile: ' + ' | '.join(errors[:8]), flush=True)
            raise RuntimeError('swiftc failed')
        # The microphone permission belongs to a signed bundle; an ad-hoc signature is enough on this Mac.
        if run('/usr/bin/codesign', '--force', '--sign', '-', fresh).returncode:
            raise RuntimeError('codesign failed')
        if app.exists():
            app.rename(Path(directory) / 'old.app')
        fresh.rename(app)


def launch(panel):
    app = Path.home() / 'Applications/DeckAway.app'
    if app.is_symlink() or (app.exists() and information(app).get('CFBundleIdentifier') != IDENTIFIER):
        print(f'The DeckAway icon was not installed: {app} belongs to another application', flush=True)
        return
    if information(app).get('DeckAwaySource') != revision():
        swiftc = compiler()
        if swiftc:
            build(app, panel, swiftc)
        elif not app.exists():
            print("The DeckAway icon needs Apple's command-line tools: run xcode-select --install, then restart DeckAway", flush=True)
            return
    # `open` on a running app means "show the window", which a restart of the panel must not do.
    if run('/usr/bin/pgrep', '-U', os.getuid(), '-f', app / 'Contents/MacOS/DeckAway').returncode:
        run('/usr/bin/open', '-g', app, '--args', '--auto')
