#!/usr/bin/env python3
"""Ask this computer's DeckAway for the day's plan over the owner's subscriptions and local models.

Reads the private model relay's address and token (`model-relay.json`, owner-only) and asks `GET /limits`.
Prints a readable report, or the JSON with `--json`. Never calls a provider itself: DeckAway answers from the
limits it already keeps, so asking often costs nothing.
"""
import http.client
import json
import os
from pathlib import Path
import stat
import sys


def relays():
    places = [Path.home() / '.config' / 'cc-panel' / 'integrations' / 'model-relay.json']
    if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
        places.append(Path(os.environ['LOCALAPPDATA']) / 'DeckAway' / 'worker' / 'model-relay.json')
    for path in places:
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or (os.name != 'nt' and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
                continue
            data = json.loads(path.read_bytes()[:4096])
            if isinstance(data, dict) and type(data.get('port')) is int and isinstance(data.get('token'), str):
                yield data['port'], data['token']
        except (OSError, ValueError):
            continue


def ask():
    problem = 'DeckAway is not running on this computer, or it is older than 2.3.19: update it.'
    for port, token in relays():
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=90)
        try:
            connection.request('GET', '/limits', headers={'Authorization': 'Bearer ' + token})
            response = connection.getresponse()
            body = response.read(1024 * 1024)
            if response.status == 200:
                return json.loads(body)
            problem = {404: 'This DeckAway is older than 2.3.19: update it.',
                       401: 'DeckAway refused the relay token: restart the panel.'}.get(
                response.status, f'DeckAway answered {response.status}.')
        except (OSError, ValueError, http.client.HTTPException):
            continue
        finally:
            connection.close()
    raise SystemExit(f'deck-limits: {problem}')


def report(data):
    lines = [f"Limits on {data.get('computer') or 'this computer'}: {data.get('summary', '')}", '']
    for agent in data.get('agents', []):
        stale = ' (last known values, the service did not answer)' if agent.get('stale') else ''
        lines.append(f"{agent['title']}: {agent['state']}: {agent.get('advice', '')}{stale}")
        lines += [f'  - {line}' for line in agent.get('explanation', [])]
    local = data.get('local_models') or []
    if local:
        lines += ['', 'Local models (no subscription; delegate with the deck-local skill):']
        lines += [f"  - {m.get('name')} ({m.get('model')}, {m.get('source')}, context {m.get('context_length')})"
                  for m in local]
    return '\n'.join(lines)


if __name__ == '__main__':
    result = ask()
    print(json.dumps(result, ensure_ascii=False, indent=1) if '--json' in sys.argv[1:] else report(result))
