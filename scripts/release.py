#!/usr/bin/env python3
"""The version and the release notes, both from CHANGELOG.md.

`settle <version on main>`: what stands under "Unreleased" gets a version, or other computers would never receive it.
`notes <latest release>`: the sections published since that release; exit code 3 when there is nothing newer.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
NOTHING = 3
HEADING = re.compile(r'^## (.+)$', re.M)


def number(version):
    found = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', version.strip())
    if not found:
        raise ValueError(f'Not a version: {version!r}')
    return tuple(map(int, found.groups()))


def sections(text):
    """-> (what stands above the first heading, [[heading, body], ...])"""
    head, *rest = HEADING.split(text)
    return head, [[title.strip(), body.strip()] for title, body in zip(rest[::2], rest[1::2])]


def settle(text, version, main):
    """-> (changelog, version). A version above the one on main is the task's own; otherwise the next patch is taken."""
    head, parts = sections(text)
    waiting = next((body for title, body in parts if title == 'Unreleased'), '')
    if not waiting:
        return text, version
    if number(version) <= number(main):
        major, minor, patch = number(main)
        version = f'{major}.{minor}.{patch + 1}'
    parts = [part for part in parts if part[0] != 'Unreleased']
    own = next((part for part in parts if part[0] == version), None)
    if own:
        own[1] = f'{waiting}\n{own[1]}'
    else:
        parts.insert(0, [version, waiting])
    return head + '\n\n'.join(f'## {title}\n\n{body}' for title, body in parts) + '\n', version


def notes(text, version, latest):
    """-> the notes, '' when this version is not newer than the latest release."""
    if number(version) <= number(latest):
        return ''
    found = [(title, body) for title, body in sections(text)[1]
             if re.fullmatch(r'\d+\.\d+\.\d+', title) and number(latest) < number(title) <= number(version)]
    if version not in dict(found):
        raise ValueError(f'CHANGELOG.md has no section {version}')
    return '\n\n'.join(f'## {title}\n\n{body}' for title, body in found) + '\n'


def main(action, other):
    changelog, versioned = ROOT / 'CHANGELOG.md', ROOT / 'panel/VERSION'
    text, version = changelog.read_text(encoding='utf-8'), versioned.read_text().strip()
    if action == 'notes':
        found = notes(text, version, other)
        print(found, end='')
        return 0 if found else NOTHING
    if action != 'settle':
        raise ValueError(f'Unknown action: {action}')
    changed, settled = settle(text, version, other)
    if (changed, settled) != (text, version):
        changelog.write_text(changed, encoding='utf-8')
        versioned.write_text(settled + '\n')
    return 0


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        sys.exit(main(*sys.argv[1:]))
    except ValueError as error:
        sys.exit(str(error))
