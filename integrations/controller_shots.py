"""Pictures of a task: how the screen was, how it is going to look (a mockup), how it came out.

A mockup is a plain HTML page an agent wrote, drawn here by a browser the computer already has, at the width of a
phone and of a desktop. Its scripts do not run and nothing is asked from the network: it is only a picture.
"""
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from . import controller_windows as windows

PNG = b'\x89PNG\r\n\x1a\n'
SHOTS, MOCKUPS, SAMPLES = '.deckaway-shots', '.deckaway-mockup', '.deckaway-samples.json'
LIMIT, HIGHEST = 12, 6000
SIZES = {'phone': (390, 844), 'desktop': (1280, 800)}
NAMES = ('chromium', 'chromium-browser', 'google-chrome-stable', 'google-chrome', 'microsoft-edge-stable', 'brave-browser')
APPS = ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Chromium.app/Contents/MacOS/Chromium',
        '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge')
PLAYWRIGHT = ('.cache/ms-playwright', 'Library/Caches/ms-playwright')
# Frames keep the exact width: a browser's own window may refuse to be as narrow as a phone.
FRAME = '''<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;overflow:hidden}}iframe{{display:block;border:0;width:{width}px;height:{height}px}}</style>
<iframe sandbox="allow-same-origin" srcdoc="{page}"></iframe><script>addEventListener("load",()=>{{const f=document.querySelector("iframe"),d=f.contentDocument;
const h=Math.max({height},d.documentElement.scrollHeight,d.body?d.body.scrollHeight:0);f.style.height=h+"px";document.body.dataset.height=h}})</script>'''


def browser(home=None):
    """A Chromium on this computer, or None. Playwright's own copy counts: agents' projects often bring it."""
    if windows.native():
        return windows.browser()
    home = Path(home or Path.home())
    for folder in PLAYWRIGHT:
        for path in sorted((home / folder).glob('chromium_headless_shell-*/*/*headless*shell'), reverse=True):
            if os.access(path, os.X_OK):
                return str(path)
    return next((found for name in NAMES if (found := shutil.which(name))), None) or next((path for path in APPS if os.access(path, os.X_OK)), None)


def chrome(program, profile, *arguments):
    # Without the browser's own sandbox, which many Linux systems forbid: the page has no scripts and no network.
    line = [program, '--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--no-first-run', f'--user-data-dir={profile}',
            '--host-resolver-rules=MAP * ~NOTFOUND', '--proxy-server=127.0.0.1:9', *arguments]
    return subprocess.run(line, input='', capture_output=True, text=True, errors='replace', timeout=40, **windows.options()).stdout


def draw(page, folder, program):
    """One HTML file -> its phone and desktop pictures in `folder`; relative styles are found beside the file."""
    text, made = page.read_text(errors='replace', **windows.text_options()), []
    temporary = windows.scratch if windows.native() else tempfile.TemporaryDirectory
    with temporary(prefix='deckaway-mockup-') as profile:
        for size, (width, height) in SIZES.items():
            frame = page.with_name(f'.frame-{size}.html')
            frame.write_text(FRAME.format(width=width, height=height, page=html.escape(text)), **windows.text_options())
            found = re.search(r'data-height="(\d+)"', chrome(program, profile, '--dump-dom', frame.as_uri()))
            tall = min(int(found[1]) if found else height, HIGHEST)
            target = folder / f'{page.stem}-{size}.png'
            chrome(program, profile, f'--window-size={width},{tall}', f'--screenshot={target}', frame.as_uri())
            frame.unlink()
            made += [target] if target.is_file() else []
    return made


def take_mockups(tree, target):
    """Moves the mockup out of the tree -> (HTML files, pictures); no pictures where there is no browser."""
    source = Path(tree) / MOCKUPS
    if windows.linked(source) or not source.is_dir():
        return [], []
    pages = [path for path in sorted(source.glob('*.html')) if path.is_file() and not windows.linked(path)][:LIMIT // 4]
    fresh(target)
    program, pictures = browser(), []
    for page in pages:
        try:
            pictures += draw(page, target, program) if program else []
        except (OSError, subprocess.SubprocessError) as error:
            print(f'Controller mockup: {type(error).__name__}', flush=True)
        shutil.copyfile(page, target / page.name)
    (windows.remove if windows.native() else shutil.rmtree)(source)
    return [str(target / page.name) for page in pages], [str(path) for path in pictures]


def take_samples(tree, target):
    """Invented answers of the product's server, so that every picture shows the same made-up people. -> the file or None."""
    source = Path(tree) / SAMPLES
    try:
        answers = json.loads(source.read_text(**windows.text_options())) if source.is_file() and not windows.linked(source) else None
    except ValueError:
        return None
    if not isinstance(answers, dict) or not answers or not all(name.startswith('/') for name in answers):
        return None
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    target.write_text(json.dumps(answers, ensure_ascii=False, indent=1), **windows.text_options())
    return str(target)


def take_shots(tree, target):
    """Screenshots of the builder, the checks or the project's own command leave the tree: never part of the change."""
    source = Path(tree) / SHOTS
    if windows.linked(source) or not source.is_dir():
        return []
    found = [path for path in sorted(source.glob('*.png')) if path.is_file() and not windows.linked(path) and is_png(path)][:LIMIT]
    if found:
        fresh(target)
        for path in found:
            shutil.copyfile(path, target / path.name)
    (windows.remove if windows.native() else shutil.rmtree)(source)
    return [str(target / path.name) for path in found]


def sweep(tree):
    """What a stage cut off in the middle left for the pictures: it is no part of the work."""
    for name in (SHOTS, MOCKUPS, SAMPLES):
        path = Path(tree) / name
        if path.is_dir() and not windows.linked(path):
            (windows.remove if windows.native() else shutil.rmtree)(path)
        else:
            path.unlink(missing_ok=True)


def is_png(path):
    with open(path, 'rb') as stream:
        return stream.read(8) == PNG


def fresh(folder):
    (windows.remove if windows.native() else shutil.rmtree)(folder, ignore_errors=True)
    folder.mkdir(parents=True, mode=0o700)
