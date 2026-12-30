# shellcheck shell=bash
# Sourced before a browser starts. A server without a desktop lacks some of Chromium's libraries, and installing them needs
# a password nobody is there to type: the system's own packages are unpacked into a private folder instead.
browser_libs="$HOME/.cache/deckaway/browser-libs"

browser_starts() {
    node -e 'require(process.cwd() + "/node_modules/playwright-core").chromium.launch().then(browser => browser.close()).catch(() => process.exit(1))' 2>/dev/null
}

use_browser_libs() {
    local folder
    for folder in "$browser_libs"/usr/lib/*-linux-gnu; do
        [ ! -d "$folder" ] || export LD_LIBRARY_PATH="$folder${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    done
}

fetch_browser_libs() {
    command -v apt-get >/dev/null && command -v dpkg-deb >/dev/null || return 1
    local wanted packages fresh
    wanted=$(npx playwright install-deps --dry-run chromium 2>/dev/null | grep -oE ' lib[a-z0-9.+-]+' | sort -u) || return 1
    [ -n "$wanted" ] || return 1
    # A simulated install names what is missing here, with everything it needs in turn; it asks for no rights.
    # shellcheck disable=SC2086
    packages=$(apt-get install -s --no-install-recommends $wanted 2>/dev/null | awk '/^Inst lib/ {print $2}')
    [ -n "$packages" ] || return 1
    mkdir -p "$(dirname "$browser_libs")"
    fresh=$(mktemp -d "$browser_libs.XXXXXX")
    # shellcheck disable=SC2086
    if (cd "$fresh" && apt-get download $packages >/dev/null 2>&1 && for package in *.deb; do dpkg-deb -x "$package" . || exit 1; rm -f "$package"; done) && [ ! -e "$browser_libs" ]; then
        mv "$fresh" "$browser_libs"
    else
        rm -rf "$fresh"
        [ -d "$browser_libs" ]  # Another task was quicker.
    fi
}

ready_browser() {
    use_browser_libs
    browser_starts && return
    [ "$(uname -s)" != Linux ] || { fetch_browser_libs && use_browser_libs; }
    browser_starts && return
    echo "The browser for pictures does not start on this computer. Run in a terminal: cd $PWD && sudo npx playwright install-deps chromium"
    return 78
}
