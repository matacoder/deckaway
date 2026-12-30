#!/usr/bin/env bash
# Once, when DeckAway becomes a project of a controller: what its checks and pictures need on this computer.
set -euo pipefail
. .deckaway/python.sh
for tool in node npm python3; do command -v "$tool" >/dev/null || { echo "$tool is not installed on this computer"; exit 78; }; done
python3 -m integrations.dependencies
npm ci --silent --no-audit --no-fund
npx playwright install chromium 2>/dev/null
. .deckaway/browser.sh
ready_browser
