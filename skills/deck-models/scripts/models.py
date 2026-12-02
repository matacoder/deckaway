#!/usr/bin/env python3
"""The owner's local models: which exist, on which computer, whether they answer, and a direct question to one.

The catalog is `~/.deckaway/models.json` (the owner's, kept by hand or with `add`); models DeckAway manages
are added from the `deck-local` helper beside this skill when it is installed. Keys are never stored here:
an entry names the environment variable that holds its key.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

CATALOG = Path.home() / '.deckaway' / 'models.json'
ORDER = ('name', 'computer', 'url', 'model', 'context', 'server', 'key_env', 'start', 'stop', 'notes')
FIELDS = set(ORDER)
NAME = re.compile(r'[\w .:+-]{1,80}\Z')
ENV = re.compile(r'[A-Z_][A-Z0-9_]{0,63}\Z')
ANSWER_LIMIT = 4 * 1024 * 1024


class Failure(ValueError):
    pass


def load(path=None):
    path = path or CATALOG
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise Failure(f'{path} could not be read ({type(error).__name__}); fix or remove it') from None
    models = data.get('models') if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise Failure(f'{path} has no "models" list')
    return [entry for entry in models if isinstance(entry, dict) and entry.get('name')]


def save(models, path=None):
    path = path or CATALOG
    path.parent.mkdir(mode=0o700, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump({'models': models}, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    os.replace(temporary, path)


def check(entry):
    """The entry as stored, or Failure saying which field is wrong."""
    unknown = set(entry) - FIELDS
    if unknown:
        raise Failure('Unknown fields: ' + ', '.join(sorted(unknown)) + ' (a key goes in an environment '
                      'variable named by key_env, never in the catalog)')
    if not isinstance(entry.get('name'), str) or not NAME.fullmatch(entry['name']):
        raise Failure('name: letters, digits, spaces and . : + - only, up to 80')
    url = entry.get('url')
    if not isinstance(url, str) or not re.fullmatch(r'https?://[^\s/?#]+(/[^\s?#]*)?', url):
        raise Failure('url: the OpenAI-compatible base, e.g. http://100.64.0.5:1234/v1')
    if 'key_env' in entry and not (isinstance(entry['key_env'], str) and ENV.fullmatch(entry['key_env'])):
        raise Failure('key_env: the name of an environment variable, e.g. RED_MODEL_KEY')
    if 'context' in entry and not (type(entry['context']) is int and entry['context'] > 0):
        raise Failure('context: tokens, a positive integer')
    for field in FIELDS - {'context'}:
        if field in entry and not isinstance(entry[field], str):
            raise Failure(f'{field}: text')
    return {key: entry[key] for key in ORDER if key in entry}


def request(entry, path, body=None, timeout=4):
    headers = {'Content-Type': 'application/json'} if body is not None else {}
    if entry.get('key_env'):
        key = os.environ.get(entry['key_env'])
        if not key:
            raise Failure(f"{entry['key_env']} is not set in this environment")
        headers['Authorization'] = 'Bearer ' + key
    data = json.dumps(body).encode() if body is not None else None
    call = urllib.request.Request(entry['url'].rstrip('/') + path, data=data, headers=headers)
    with urllib.request.urlopen(call, timeout=timeout) as answer:  # noqa: S310 (the owner's own address)
        raw = answer.read(ANSWER_LIMIT + 1)
    if len(raw) > ANSWER_LIMIT:
        raise Failure('The answer is too large')
    return json.loads(raw)


def status(entry):
    try:
        served = [row.get('id') for row in request(entry, '/models').get('data', []) if isinstance(row, dict)]
    except Failure as error:
        return str(error)
    except urllib.error.HTTPError as error:
        return f'answers HTTP {error.code}' + (' (wrong or missing key)' if error.code in (401, 403) else '')
    except (OSError, ValueError) as error:
        return f'not answering ({type(error).__name__})'
    if entry.get('model') and entry['model'] not in served:
        return 'up, but serves ' + (', '.join(map(str, served[:5])) or 'no model') + ' instead'
    return 'up'


def managed():
    """Models DeckAway verified on this computer or a paired one, through the deck-local helper."""
    helper = Path(__file__).resolve().parents[2] / 'deck-local' / 'scripts' / 'local.py'
    if not helper.is_file():
        return None
    try:
        done = subprocess.run([sys.executable, '-I', str(helper), 'list', '--json'], input='',
                              capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout).get('models')
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def listing(as_json):
    owned = [dict(entry, status=status(entry)) for entry in load()]
    deck = managed()
    if as_json:
        print(json.dumps({'catalog': owned, 'deckaway': deck}, ensure_ascii=False))
        return
    for entry in owned:
        where = entry.get('computer', '?')
        print(f"{entry['name']} · {where} · {entry.get('model', '?')} · {entry['url']} · {entry['status']}")
        for field in ('context', 'server', 'start', 'stop', 'notes'):
            if entry.get(field):
                print(f'    {field}: {entry[field]}')
    if not owned:
        print(f'No models in {CATALOG} yet (add them with: models.py add)')
    if deck is None:
        print('DeckAway: not installed here, or not running')
    elif not deck:
        print('DeckAway: no verified local models on this computer or its paired ones')
    for row in deck or []:
        where = 'this computer' if row.get('source') == 'managed' else 'a paired computer'
        print(f"DeckAway: {row.get('name')} · {where} · {row.get('model')} · context {row.get('context_length')}"
              ' · use deck-local to hand it work')


def find(name):
    matches = [entry for entry in load() if entry['name'].lower() == name.lower()]
    if not matches:
        raise Failure(f'No model named {name} in {CATALOG}')
    return matches[0]


def ask(name, max_tokens, timeout):
    entry = find(name)
    prompt = sys.stdin.read()
    if not prompt.strip():
        raise Failure('Give the question on standard input')
    body = {'model': entry.get('model', ''), 'messages': [{'role': 'user', 'content': prompt}],
            'max_tokens': max_tokens, 'stream': False}
    try:
        answer = request(entry, '/chat/completions', body, timeout=timeout)
    except urllib.error.HTTPError as error:
        raise Failure(f'{name} answered HTTP {error.code}') from None
    except OSError as error:
        raise Failure(f'{name} did not answer ({type(error).__name__}); check it with: models.py list') from None
    choice = (answer.get('choices') or [{}])[0]
    print((choice.get('message') or {}).get('content') or '')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('list').add_argument('--json', action='store_true')
    question = commands.add_parser('ask')
    question.add_argument('name')
    question.add_argument('--max-tokens', type=int, default=4096)
    question.add_argument('--timeout', type=int, default=600)
    commands.add_parser('add')
    commands.add_parser('remove').add_argument('name')
    options = parser.parse_args(argv)
    try:
        if options.action == 'list':
            listing(options.json)
        elif options.action == 'ask':
            ask(options.name, options.max_tokens, options.timeout)
        elif options.action == 'add':
            entry = check(json.loads(sys.stdin.read()))
            models = [m for m in load() if m['name'].lower() != entry['name'].lower()] + [entry]
            save(models)
            print(f"Saved {entry['name']} in {CATALOG}")
        else:
            find(options.name)
            save([m for m in load() if m['name'].lower() != options.name.lower()])
            print(f'Removed {options.name}')
    except (Failure, ValueError) as error:
        print(f'models.py: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
