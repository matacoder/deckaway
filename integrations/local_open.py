"""Open a folder (or reveal a file) in the computer's own file manager: Finder on macOS,
File Explorer from WSL on Windows, or xdg-open on a Linux desktop.

Files are only revealed, never executed. The panel's private roots remain unreachable
just as in the file browser.
"""
import os
import shutil
import subprocess
import sys

from . import files, windows

EXPLORER = '/mnt/c/Windows/explorer.exe'


def explorer_binary(which=shutil.which):
    return which('explorer.exe') or (EXPLORER if os.access(EXPLORER, os.X_OK) else None)


def wsl_windows_path(path, run=subprocess.run):
    """Translate a WSL path to a Windows path: /mnt/c/... directly, Linux paths via wslpath -w."""
    direct = windows.to_windows(path)
    if direct:
        return direct
    try:
        done = run(['wslpath', '-w', path], input='', capture_output=True, text=True,
                   encoding='utf-8', errors='replace', timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f'Не удалось открыть папку в Windows ({type(error).__name__})') from None
    result = (done.stdout or '').strip()
    if done.returncode != 0 or not result:
        raise ValueError('Не удалось перевести путь в формат Windows')
    return result


def supported(platform=None, wsl=None, which=shutil.which, environ=None):
    """Whether this computer has a desktop file manager the panel can open."""
    plat = sys.platform if platform is None else platform
    if plat == 'darwin':
        return bool(which('open'))
    is_wsl = windows.in_wsl() if wsl is None else wsl
    if plat == 'win32' or is_wsl:
        return bool(explorer_binary(which))
    env = os.environ if environ is None else environ
    if plat.startswith('linux'):
        return bool(which('xdg-open') and (env.get('DISPLAY') or env.get('WAYLAND_DISPLAY')))
    return False


def open_path(home, path, platform=None, wsl=None, which=shutil.which, environ=None,
              popen=subprocess.Popen, run=subprocess.run, *, private_roots=()):
    """Open a folder in the local file manager, or reveal a file in its parent folder."""
    _, real = files._resolve(home, path, private_roots=private_roots)
    if not real.exists():
        raise FileNotFoundError('Файл или папка не найдены')
    plat = sys.platform if platform is None else platform
    is_wsl = windows.in_wsl() if wsl is None else wsl
    env = dict(os.environ if environ is None else environ)
    is_file = real.is_file()
    if plat == 'darwin':
        opener = which('open')
        if not opener:
            raise ValueError('Открытие папок недоступно на этом компьютере')
        cmd = [opener, '-R', str(real)] if is_file else [opener, str(real)]
    elif plat == 'win32' or is_wsl:
        exe = explorer_binary(which)
        if not exe:
            raise ValueError('Проводник Windows недоступен с этого компьютера')
        win_path = str(real) if plat == 'win32' else wsl_windows_path(str(real), run=run)
        cmd = [exe, '/select,' + win_path] if is_file else [exe, win_path]
        if is_wsl:
            env.update(windows.interop(env))
    elif plat.startswith('linux'):
        opener = which('xdg-open')
        if not opener or not (env.get('DISPLAY') or env.get('WAYLAND_DISPLAY')):
            raise ValueError('Открытие папок доступно только на компьютере с графическим интерфейсом')
        target = str(real.parent) if is_file else str(real)
        cmd = [opener, target]
    else:
        raise ValueError('Открытие папок недоступно на этом компьютере')
    popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
          start_new_session=True, env=env)
    return {'path': str(real)}
