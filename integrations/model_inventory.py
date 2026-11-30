"""Read-only discovery of local GGUF files and supported inference devices."""
from collections import deque
import csv
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess

from .local_recipes import MIN_MACOS_VERSION, MIN_UNIFIED_MEMORY_MIB, MIN_VRAM_MIB

MAX_CUSTOM_ROOTS = 8
MAX_ENTRIES = 4096  # Per root, including non-model entries.
MAX_DEPTH = 8
MAX_CANDIDATES = 256
MAX_MANIFEST_BYTES = 32768
_PRIVATE_DIRS = frozenset({'.aws', '.claude', '.codex', '.git', '.gnupg', '.ssh', 'cc-panel'})
_SYSTEM_DIRS = tuple(Path(directory) for directory in ('/dev', '/etc', '/proc', '/sys'))
_GPU_UUID = re.compile(r'GPU-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.IGNORECASE)
_GPU_NAME = re.compile(r'(?:NVIDIA )?GeForce RTX (?:3090(?: Ti)?|4090|5090)', re.IGNORECASE)
_OLLAMA_DIGEST = re.compile(r'sha256:[0-9a-f]{64}')


def parse_gpus(output):
    """Parse the per-card CSV fields without treating VRAM across cards as one pool."""
    cards = {}
    for line in output.splitlines():
        try:
            index, uuid, name, total, free = (part.strip() for part in next(csv.reader([line], strict=True)))
            index, total, free = int(index), int(total), int(free)
        except (ValueError, csv.Error):
            continue
        if index < 0 or not _GPU_UUID.fullmatch(uuid) or not name or not 0 <= free <= total:
            continue
        cards.setdefault(uuid.lower(), {
            'id': uuid,
            'index': index,
            'name': name,
            'total_mib': total,
            'free_mib': free,
            'eligible': total >= MIN_VRAM_MIB and bool(_GPU_NAME.fullmatch(name)),
        })
    return sorted(cards.values(), key=lambda card: card['index'])


def _hardware():
    if platform.system() != 'Linux' or platform.machine().lower() not in ('x86_64', 'amd64'):
        return [], 'unsupported_platform'
    executable = shutil.which('nvidia-smi')
    if not executable:
        # Services in WSL can start with a PATH that omits the driver tools.
        executable = shutil.which('/usr/lib/wsl/lib/nvidia-smi')
    if not executable:
        return [], 'nvidia_unavailable'
    try:
        result = subprocess.run(
            [executable, '--query-gpu=index,uuid,name,memory.total,memory.free', '--format=csv,noheader,nounits'],
            input='', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors='replace', timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return [], 'nvidia_unavailable'
    cards = parse_gpus(result.stdout) if result.returncode == 0 else []
    if not cards:
        return [], 'nvidia_unavailable'
    return cards, '' if any(card['eligible'] for card in cards) else 'unsupported_gpu'


def _macos_output(*command, timeout=2):
    try:
        result = subprocess.run(
            command, input='', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, errors='replace', timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def _metal_device():
    output = _macos_output('/usr/sbin/system_profiler', 'SPDisplaysDataType', '-json', '-detailLevel', 'mini', timeout=5)
    try:
        report = json.loads(output)
    except ValueError:
        return ''
    devices = report.get('SPDisplaysDataType') if isinstance(report, dict) else None
    if not isinstance(devices, list):
        return ''
    for device in devices:
        if not isinstance(device, dict):
            continue
        metal = device.get('spdisplays_mtlgpufamilysupport') or device.get('spdisplays_metal')
        if isinstance(metal, str) and re.fullmatch(r'(?:spdisplays_metal|Metal )[1-9]\d*', metal, flags=re.IGNORECASE):
            name = device.get('sppci_model') or device.get('_name')
            return name if isinstance(name, str) and name.strip() else 'Apple Silicon'
    return ''


def macos_hardware():
    """Report a native Metal device without implying a dedicated VRAM pool."""
    if platform.system() != 'Darwin':
        return [], 'unsupported_platform'
    if platform.machine().lower() != 'arm64':
        translated = _macos_output('/usr/sbin/sysctl', '-n', 'sysctl.proc_translated')
        apple_silicon = _macos_output('/usr/sbin/sysctl', '-n', 'hw.optional.arm64')
        return [], 'macos_rosetta' if '1' in (translated, apple_silicon) else 'macos_intel'
    version = re.fullmatch(r'(\d+)\.(\d+)(?:\.\d+)?', platform.mac_ver()[0])
    if not version or tuple(map(int, version.groups())) < MIN_MACOS_VERSION:
        return [], 'macos_version'
    name = _metal_device()
    if not name:
        return [], 'metal_unavailable'
    try:
        total_mib = int(_macos_output('/usr/sbin/sysctl', '-n', 'hw.memsize')) // (1024 * 1024)
    except ValueError:
        return [], 'macos_memory_unavailable'
    if total_mib <= 0:
        return [], 'macos_memory_unavailable'
    eligible = total_mib >= MIN_UNIFIED_MEMORY_MIB
    return [{
        'id': 'metal-default', 'index': 0, 'name': name,
        'total_mib': total_mib, 'free_mib': None, 'memory_kind': 'unified', 'eligible': eligible,
    }], '' if eligible else 'insufficient_unified_memory'


def _roots(home, custom):
    cache = Path(os.environ.get('XDG_CACHE_HOME') or home / '.cache')
    hf_home = Path(os.environ.get('HF_HOME') or cache / 'huggingface')
    hf_hub = os.environ.get('HF_HUB_CACHE') or os.environ.get('HUGGINGFACE_HUB_CACHE')
    roots = [
        (home / '.lmstudio/models', 'lmstudio'),
        (cache / 'lm-studio/models', 'lmstudio'),
        (Path(hf_hub) if hf_hub else hf_home / 'hub', 'huggingface'),
        (home / '.ollama/models', 'ollama'),
        (Path('/usr/share/ollama/.ollama/models'), 'ollama'),
        (home / 'models', 'models'),
    ]
    if os.environ.get('OLLAMA_MODELS'):
        roots.insert(3, (Path(os.environ['OLLAMA_MODELS']), 'ollama'))
    roots.extend((directory, 'custom') for directory in custom)
    seen = set()
    for path, source in roots:
        try:
            if isinstance(path, str) and path.startswith('~/'):
                path = home / path[2:]
            path = Path(path)
            if not path.is_absolute():
                continue
            resolved = path.resolve(strict=True)
            if (
                resolved in seen or resolved in (home, *home.parents)
                or _PRIVATE_DIRS.intersection(path.parts) or _PRIVATE_DIRS.intersection(resolved.parts)
                or any(resolved.is_relative_to(directory) for directory in _SYSTEM_DIRS)
                or not resolved.is_dir()
            ):
                continue
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
        seen.add(resolved)
        yield resolved, source


def _entries(root, source):
    """Visit ordinary directories only, with a cap on inspected entries."""
    pending = deque([(root, 0)])
    files = []
    remaining = MAX_ENTRIES
    truncated = False
    while pending:
        directory, depth = pending.popleft()
        try:
            if directory.resolve() != directory:
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    if not remaining:
                        return sorted(files), True
                    remaining -= 1
                    if entry.name.startswith('.') or entry.name in _PRIVATE_DIRS:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if source == 'huggingface' and (
                            (depth == 0 and not entry.name.startswith('models--'))
                            or (depth == 1 and entry.name != 'snapshots')
                        ):
                            continue
                        if depth == MAX_DEPTH:
                            truncated = True
                        else:
                            pending.append((Path(entry.path), depth + 1))
                    elif source == 'ollama' or entry.name.lower().endswith('.gguf'):
                        files.append(Path(entry.path))
        except (OSError, RuntimeError):
            continue
    return sorted(files), truncated


def _read_regular(path, limit):
    """Read a prefix without following a final symlink or waiting on a named pipe."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return b'', None
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, 'rb', buffering=0) as stream:
            info = os.fstat(stream.fileno())
            if stat.S_ISREG(info.st_mode):
                return stream.read(limit), info
    except OSError:
        pass
    return b'', None


def _gguf_path(path, root, source):
    try:
        target = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if source != 'huggingface':
        return path if target == path else None
    parts = path.relative_to(root).parts
    if len(parts) < 4 or not parts[0].startswith('models--') or parts[1] != 'snapshots':
        return None
    if target == path:
        return path
    if target.name.startswith('.') or not target.is_relative_to(root):
        return None
    if target.parent == root / parts[0] / 'blobs' or target.parent.parent == root / 'blobs':
        return target
    return None


def _ollama_layers(path, root):
    # Manifests name content-addressed blobs. Never accept a path from a manifest.
    try:
        if path != path.resolve():
            return
    except (OSError, RuntimeError):
        return
    raw, _ = _read_regular(path, MAX_MANIFEST_BYTES + 1)
    if not raw or len(raw) > MAX_MANIFEST_BYTES:
        return
    try:
        manifest = json.loads(raw)
    except (ValueError, RecursionError):
        return
    layers = manifest.get('layers') if isinstance(manifest, dict) else None
    if not isinstance(layers, list):
        return
    name = f'{path.parent.name}:{path.name}'
    for layer in layers:
        if not isinstance(layer, dict) or layer.get('mediaType') != 'application/vnd.ollama.image.model':
            continue
        digest = layer.get('digest')
        if isinstance(digest, str) and _OLLAMA_DIGEST.fullmatch(digest):
            target = root / 'blobs' / digest.replace(':', '-', 1)
            try:
                if target == target.resolve(strict=True):
                    yield target, name
            except (OSError, RuntimeError):
                continue


def _candidate(path, name, source, seen):
    magic, info = _read_regular(path, 4)
    if magic != b'GGUF':
        return None
    key = (info.st_dev, info.st_ino)
    if key in seen:
        return None
    seen.add(key)
    identity = repr((str(path), *key, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return {
        'id': hashlib.sha256(identity.encode('utf-8', errors='surrogateescape')).hexdigest(),
        'path': str(path),
        'name': name,
        'size': info.st_size,
        'source': source,
    }


def _models(roots):
    candidates, seen = [], set()
    truncated = False
    for root, source in roots:
        entries, incomplete = _entries(root / 'manifests' if source == 'ollama' else root, source)
        truncated |= incomplete
        for entry in entries:
            if source == 'ollama':
                files = _ollama_layers(entry, root)
            else:
                path = _gguf_path(entry, root, source)
                files = ((path, entry.name),) if path is not None else ()
            for path, name in files:
                candidate = _candidate(path, name, source, seen)
                if candidate is not None:
                    if len(candidates) >= MAX_CANDIDATES:
                        return candidates, True
                    candidates.append(candidate)
    return candidates, truncated


def inventory(roots=(), home=None, *, platform='linux'):
    """Propose reusable local files. The installer verifies full size and digest."""
    home = Path(home).resolve() if home is not None else Path.home().resolve()
    custom = list(islice(roots, MAX_CUSTOM_ROOTS + 1))
    directories = list(_roots(home, custom[:MAX_CUSTOM_ROOTS]))
    gpus, reason = macos_hardware() if platform == 'macos' else _hardware()
    candidates, truncated = _models(directories)
    try:
        free_disk = shutil.disk_usage(home).free
    except OSError:
        free_disk = None
    result = {
        'platform': platform,
        'supported': not reason,
        'reason': reason,
        'gpus': gpus,
        'candidates': candidates,
        'roots': [str(directory) for directory, _ in directories],
        'truncated': truncated or len(custom) > MAX_CUSTOM_ROOTS,
        'free_disk_bytes': free_disk,
    }
    if platform == 'macos':
        result['memory_kind'] = 'unified'
    return result
