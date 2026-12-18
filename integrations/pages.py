"""HTML pages agents make, shown in the panel's own page window with their pictures, styles and scripts.

The page is served under a signed path with `CSP: sandbox`: its scripts run in an opaque origin, without the panel's
cookie or API. Requests from such a page carry no cookie, so the path itself is the credential. The file's absolute
path follows the signature, so `../img/a.png` resolves in the browser as it does on the disk.

A page's script knows its own address and so what that address opens. Beside the page (its repository, or its folder
outside one) any web file is served except hidden ones; anywhere else only what is shown and not read: pictures checked
by content, styles, fonts, video and sound.
"""
import base64
import binascii
import os
from pathlib import Path
import re
from urllib.parse import quote, unquote

from . import files
from .images import image_type

SHOWN = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp',
         '.css': 'text/css', '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.otf': 'font/otf',
         '.mp4': 'video/mp4', '.webm': 'video/webm', '.mp3': 'audio/mpeg', '.wav': 'audio/wav'}
BESIDE = {**SHOWN, '.html': 'text/html', '.htm': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript',
          '.svg': 'image/svg+xml', '.avif': 'image/avif', '.ico': 'image/x-icon', '.json': 'application/json',
          '.txt': 'text/plain', '.csv': 'text/csv', '.wasm': 'application/wasm', '.pdf': 'application/pdf'}
TYPES = frozenset(BESIDE.values())
# Module scripts, styles with `crossorigin` and every font are asked for with CORS, which an opaque origin needs allowed.
SHARED = ('text/javascript', 'text/css', 'font/')
SANDBOX = ('sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads; '
           "frame-ancestors 'self'")
ROUTE = re.compile(r'^/h/(here|[0-9a-f]{24})/([0-9a-f]{1,12}\.[0-9a-f]{64})/([A-Za-z0-9_-]{1,6000})(/[^?#]*)(?:\?.*)?$')
IN_LOG = re.compile(r'/h/[^/\s]+/[^/\s]+/\S*')
# Addresses from the root of the disk or of the site, also written as file://; never `//host/...`.
ROOTED = re.compile(rb'''((?:\s(?:src|href|poster|srcset|data)\s*=\s*["']?|url\(\s*["']?)\s*)(?:file://)?(?=/(?!/))''', re.I)


def url_path(path):
    """A path of this or another computer as the path of an address; a Windows one gets its slashes turned."""
    if re.match(r'[A-Za-z]:[\\/]', path):
        path = '/' + path.replace('\\', '/')
    return quote(path, safe='/:@!$&()*+,;=~')


def disk_path(path):
    path = unquote(path, errors='strict')
    return path[1:] if re.match(r'/[A-Za-z]:/', path) else path


def pack(site):
    return base64.urlsafe_b64encode(site.encode()).decode().rstrip('=')


def unpack(text):
    try:
        return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError):
        raise ValueError('Неверный путь') from None


def place(home, path, *, private_roots=()):
    """The page as it lies on the disk and the folder it belongs to."""
    _, real = files._resolve(home, path, private_roots=private_roots)
    if real.suffix.lower() not in ('.html', '.htm'):
        raise ValueError('Это не HTML-страница')
    if not real.is_file():
        raise FileNotFoundError('Файл не найден')
    return {'path': str(real), 'site': str(real.parent)}


def _beside(real, site, home):
    root = site if site in real.parents else next((p for p in (site, *site.parents) if (p / '.git').exists()), site)
    if root not in real.parents or any(part.startswith('.') for part in real.relative_to(root).parts):
        return False
    # A page lying in the home folder itself (or above it) does not open everything under it.
    return real.parent == root or not (root == home or root in home.parents)


def _load(home, site, path, private_roots):
    primary, real = files._resolve(home, path, private_roots=private_roots)
    if real.is_dir():
        primary, real = files._resolve(home, str(real / 'index.html'), private_roots=private_roots)
    if not real.is_file():
        raise FileNotFoundError('Файл не найден')
    beside = _beside(real, site, primary)
    kind = (BESIDE if beside else SHOWN).get(real.suffix.lower())
    if not kind:
        raise ValueError('Страница не может открыть этот файл')
    if real.stat().st_size > files.MAX_DOWNLOAD:
        raise ValueError('Файл больше 40 МБ; скачайте его другим способом')
    data = real.read_bytes()
    if not beside and kind.startswith('image/'):
        kind = image_type(data)
        if not kind:
            raise ValueError('Страница не может открыть этот файл')
    return kind, data


def read(home, site, path, *, private_roots=()):
    """(type, bytes) of a page's file. `/assets/a.js` is looked up on the disk first, then in the page's own folder,
    which is what such an address means in a built site."""
    _, folder = files._resolve(home, site, private_roots=private_roots)
    try:
        return _load(home, folder, path, private_roots)
    except (OSError, ValueError) as error:
        inner = Path(os.path.normpath(str(folder / path.lstrip('/'))))
        if re.match(r'[A-Za-z]:', path) or (inner != folder and folder not in inner.parents):
            raise
        try:
            return _load(home, folder, str(inner), private_roots)
        except (OSError, ValueError):
            raise error from None


def ready(kind, data, prefix):
    """What the browser gets: rooted addresses lead back under the signed path, and text names its encoding."""
    if kind in ('text/html', 'text/css'):
        data = ROOTED.sub(lambda match: match.group(1) + prefix.encode(), data)
    headers = {'Content-Security-Policy': SANDBOX, 'Referrer-Policy': 'no-referrer'}
    if kind.startswith(SHARED):
        headers['Access-Control-Allow-Origin'] = '*'
    if kind.startswith('text/'):
        try:
            data.decode('utf-8')
            kind += '; charset=utf-8'
        except UnicodeDecodeError:
            pass  # The page's own <meta charset> decides.
    return kind, data, headers
