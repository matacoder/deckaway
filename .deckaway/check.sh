#!/usr/bin/env bash
# What the controller runs after every change of DeckAway; the browser tests and other systems are left to CI.
set -euo pipefail
. .deckaway/python.sh
[ -d node_modules/jest ] || npm ci --silent --no-audit --no-fund >/dev/null 2>&1 || { echo "npm ci failed"; exit 78; }
python3 scripts/build-panel.py --check
units=$(mktemp -d)
trap 'rm -rf "$units"' EXIT
parts=()
for part in 1 2 3; do
    python3 scripts/test-unit.py "$part/3" > "$units/$part" 2>&1 & parts+=($!)
done
failed=0
npx jest --silent --maxWorkers=50% 2>&1 | tail -60 || failed=1
for part in 1 2 3; do
    wait "${parts[part-1]}" || { failed=1; grep -E -A25 '^(ERROR|FAIL):' "$units/$part" | tail -60 || true; }
    grep -E "^(Ran |OK|FAILED)" "$units/$part"
done
exit "$failed"
