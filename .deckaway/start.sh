#!/usr/bin/env bash
# Puts this checkout's DeckAway on this computer and adds DeckAway itself as the controller's first project.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$(uname -s)" = Darwin ]; then
    bash ./install-macos.sh --no-open 2>&1 | sed '/Sign in with/,$d'
    "$HOME/.local/share/agent-deck/venv/bin/python3" .deckaway/project.py "$HOME/.local/share/agent-deck/panel"
else
    bash ./deploy.sh
    python3 .deckaway/project.py /opt/cc-panel
fi
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
npm ci --silent --no-audit --no-fund
npx playwright install chromium
echo "Checking a clean copy, about a minute or two..."
bash .deckaway/check.sh && echo "The checks pass here: the controller can be given work." || echo "The checks fail on a clean copy: tell the agent before giving the controller work."
