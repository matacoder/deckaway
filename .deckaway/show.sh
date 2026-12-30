#!/usr/bin/env bash
# The controller's pictures of DeckAway's own page: see show.cjs.
set -euo pipefail
. .deckaway/python.sh
[ -d node_modules/@playwright/test ] || npm ci --silent --no-audit --no-fund >/dev/null 2>&1 || { echo "npm ci failed"; exit 78; }
. .deckaway/browser.sh
ready_browser
python3 scripts/build-panel.py >/dev/null
page=$(mktemp)
trap 'rm -f "$page"' EXIT
python3 - "$page" <<'PYTHON'
from pathlib import Path
import sys
sys.path.insert(0, '.')
import locales
Path(sys.argv[1]).write_text(locales.render_html(Path('panel/index.html').read_text(), 'ru').replace('__PANEL_REVISION__', 'picture'))
PYTHON
DECKAWAY_PAGE_FILE=$page node .deckaway/show.cjs
