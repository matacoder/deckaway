"""Find complete credential pairs, never join an address and a key across files."""
import json
from pathlib import Path

from .monitoring import application, origin


def candidates(repos, kind):
    common = Path.home()/'.config'/kind/'env'
    for repo in repos:
        if repo['deck'] or not repo['path']:
            continue
        root = Path(repo['path']).resolve()
        try:
            profile = json.loads((root/'.deckaway/project.json').read_text())
            for source in profile.get('sources', []):
                if source.get('kind') == kind:
                    path = (root/Path(source.get('env') or '.env').expanduser()).resolve()
                    if path.is_relative_to(root) or path.is_relative_to(common.parent):
                        yield path, source if path != common else {}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        path = (root/'.env').resolve()
        if path.is_relative_to(root):
            yield path, {}
    yield common, {}


def discover(repos, kind):
    for path, source in candidates(repos, kind):
        try:
            if not path.is_file() or path.stat().st_size > 65536:
                continue
            env = {}
            for line in path.read_text().splitlines():
                name, _, value = line.strip().removeprefix('export ').partition('=')
                env[name.strip()] = value.strip().strip('"\'')
            url = origin(env[kind.upper()+'_URL'])
            if kind == 'bugsink':
                key = env['BUGSINK_API_TOKEN']
            elif kind == 'beszel':
                key = env['BESZEL_EMAIL']+':'+env['BESZEL_PASSWORD']
            else:
                user, password = env.get('VICTORIALOGS_USER'), env.get('VICTORIALOGS_PASSWORD')
                if bool(user) != bool(password):
                    continue
                key = user+':'+password if user else ''
            scope = source.get({'beszel':'systems','bugsink':'project','victorialogs':'containers'}[kind])
            if key or kind == 'victorialogs':
                names = [str(s) for s in (scope if isinstance(scope,list) else [scope]) if s]
                if kind == 'victorialogs':
                    names = list(dict.fromkeys(map(application, names)))
                return url, key, names
        except (OSError, ValueError, KeyError):
            continue
    return '', '', []
