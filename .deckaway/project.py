"""Adds the project "DeckAway" to the panel whose files are in the given folder; one that is there already is left alone."""
from pathlib import Path
import shutil
import sys

sys.path.insert(0, sys.argv[1])
from integrations import controller_agents as agents  # noqa: E402
from integrations.controller import Controller  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MEMORY = '''The page is one address: "/" in "pages". Shapes of the server's answers: tests/frontend/fixtures.js and tests/frontend/controller.spec.js.
In the sample file "/_storage" is the browser's memory ({"cc.board.controller": 1} opens project 1) and "/_clicks" the selectors to press before the picture.
panel/index.html is built: python3 scripts/build-panel.py. New strings go into all 16 locales. Commit messages are plain English, one author, no trailers.'''

control = Controller(Path.home() / '.config/cc-panel', lambda *a, **k: '', lambda: {}, 'ru')
if control.store.rows('SELECT id FROM projects WHERE name=?', 'DeckAway'):
    print('The project DeckAway is already there; its settings are unchanged.')
else:
    project = control.save_project({'name': 'DeckAway', 'settings': {'checks': 'bash .deckaway/check.sh', 'memory': MEMORY}})['id']
    control.add_repo({'project': project, 'path': str(ROOT), 'note': 'The panel itself and its controller', 'settings': {
        'base': 'origin/main', 'show': 'bash .deckaway/show.sh', 'ship': 'bash .deckaway/ship.sh'}})
    print('Project added: DeckAway,', ROOT)
print('Agents that can work here:', ', '.join(agents.workers()) or 'NONE')
for tool in ('node', 'npm', 'gh', 'git'):
    if not shutil.which(tool):
        print('Not found:', tool)
