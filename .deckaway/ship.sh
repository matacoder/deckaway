#!/usr/bin/env bash
# The "Roll out" button of DeckAway's own project: the task's commit goes to main on GitHub, then this computer's
# panel is updated from the same files. The controller runs in that panel; this script lives in tmux and outlasts it.
set -euo pipefail
git fetch -q origin main
. .deckaway/python.sh
# The version and the built page collide whenever two tasks land one after the other, and need no judgment.
if ! git rebase -q origin/main; then
    if git diff --name-only --diff-filter=U | grep -qvxE 'panel/(VERSION|index\.html)'; then
        git rebase --abort
        echo "Main has changed the same lines meanwhile"
        exit 75  # The controller has the work fitted to main and checked again.
    fi
    { git show origin/main:panel/VERSION; git show REBASE_HEAD:panel/VERSION; } | sort -V | tail -1 > panel/VERSION
    python3 scripts/build-panel.py
    git add panel/VERSION panel/index.html
    GIT_EDITOR=true git rebase --continue
fi
python3 scripts/build-panel.py
git diff --quiet || git commit -q -am "Rebuild the page"
bash .deckaway/check.sh
git push -q origin HEAD:main
if [ "$(uname -s)" = Darwin ]; then
    # Everything from "Sign in with" on is the login and password: never into a log.
    bash ./install-macos.sh --no-open 2>&1 | sed '/Sign in with/,$d'
else
    bash ./deploy.sh
fi
