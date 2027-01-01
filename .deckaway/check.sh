#!/usr/bin/env bash
# What the controller runs after every change of DeckAway; the browser tests and other systems are left to CI.
set -euo pipefail
. .deckaway/python.sh
[ -d node_modules/jest ] || npm ci --silent --no-audit --no-fund >/dev/null 2>&1 || { echo "npm ci failed"; exit 78; }
python3 scripts/build-panel.py --check
guard=()
if [ "$(uname -s)" = Darwin ]; then
    # The temporary folder is behind a link there, and tests compare paths.
    TMPDIR=$(cd /tmp && pwd -P); export TMPDIR
    # A test that escapes its stand-ins must fail, not reach this Mac's Keychain, services, Homebrew or settings.
    rules="(version 1)(allow default)(deny process-exec (literal \"/usr/bin/security\") (literal \"/bin/launchctl\") (literal \"/opt/homebrew/bin/brew\") (literal \"/usr/local/bin/brew\"))"
    rules+="(deny file-write* (subpath \"$HOME/.config/cc-panel\") (subpath \"$HOME/.claude\") (subpath \"$HOME/.codex\") (subpath \"$HOME/Library/LaunchAgents\") (subpath \"$HOME/.local/share/agent-deck\"))"
    rules+="(allow file-write* (subpath \"$(pwd -P)\"))"  # The task's own tree lies among those settings; the last rule wins.
    # Inside an agent's own sandbox another one cannot be started.
    ! sandbox-exec -p "$rules" /usr/bin/true 2>/dev/null || guard=(sandbox-exec -p "$rules")
fi
units=$(mktemp -d)
trap 'rm -rf "$units"' EXIT
echo "Python tests in three parts and the page tests, about three minutes"
parts=()
for part in 1 2 3; do
    ${guard[@]+"${guard[@]}"} python3 scripts/test-unit.py "$part/3" > "$units/$part" 2>&1 & parts+=($!)
done
# The real HTTP server: GitHub runs this too, and a release waits for it.
${guard[@]+"${guard[@]}"} python3 -m unittest discover -s tests/backend -p test_http.py > "$units/4" 2>&1 & parts+=($!)
failed=0
# A busy computer is slow, not wrong: twenty seconds a test instead of five.
npx jest --silent --maxWorkers=50% --testTimeout=20000 2>&1 | tail -200 || failed=1
echo "Page tests are over, waiting for Python"
for part in 1 2 3 4; do
    wait "${parts[part-1]}" || { failed=1; grep -E -A25 '^(ERROR|FAIL):' "$units/$part" | tail -200 || true; }
    grep -E "^(Ran |OK|FAILED)" "$units/$part"
done
exit "$failed"
