#!/usr/bin/env bash
# The "Roll out" button of DeckAway's own project: the task's commit goes to main on GitHub, then this computer's
# panel is updated from the same files. The controller runs in that panel; this script lives in tmux and outlasts it.
set -euo pipefail
git fetch -q origin main
git rebase -q origin/main || { git rebase --abort; echo "The work no longer fits main: it needs a rebase by hand."; exit 1; }
bash .deckaway/check.sh
git push -q origin HEAD:main
if [ "$(uname -s)" = Darwin ]; then
    # Everything from "Sign in with" on is the login and password: never into a log.
    bash ./install-macos.sh --no-open 2>&1 | sed '/Sign in with/,$d'
else
    bash ./deploy.sh
fi
