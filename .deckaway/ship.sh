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
# GitHub publishes a release for a new version only (tests.yml): a change without one would never reach other computers.
python3 scripts/release.py settle "$(git show origin/main:panel/VERSION)"
python3 scripts/build-panel.py
git diff --quiet || { git commit -q -am "Set the version and rebuild the page"; }
# The controller names the content its checks have passed on; anything else is checked here.
if [ "$(git rev-parse 'HEAD^{tree}')" != "${DECKAWAY_CHECKED:-}" ]; then
    result=0
    bash .deckaway/check.sh || result=$?
    [ "$result" != 78 ] || exit 78
    [ "$result" = 0 ] || exit 65  # The controller gives the work back to its builder.
fi
if ! git push -q origin HEAD:main; then
    git fetch -q origin main
    git merge-base --is-ancestor origin/main HEAD && exit 1
    echo "Main has moved during the checks"
    exit 75
fi
if [ "$(uname -s)" = Darwin ]; then
    # Everything from "Sign in with" on is the login and password: never into a log.
    bash ./install-macos.sh --no-open 2>&1 | sed '/Sign in with/,$d'
else
    bash ./deploy.sh
fi
