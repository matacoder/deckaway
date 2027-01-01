#!/usr/bin/env python3
"""Unprivileged, detached updater for an installed panel; never runs release scripts."""
import argparse
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
TAG_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
REQUIRED = {"panel.py", "index.html", "login.html", "VERSION", "updater.py", "session_hook.py"}
PACKAGES = {"integrations/" + name for name in ("__init__.py", "questions.py", "leftovers.py", "tray.py", "tray_macos.py", "tray_windows.py", "tray_linux.py", "decisions.py", "controller.py", "controller_additions.py", "controller_agents.py", "controller_briefs.py", "controller_files.py", "controller_folder.py", "controller_finds.py", "controller_finds_sources.py", "controller_finds_model.py", "controller_judge.py", "controller_limits.py", "controller_local.py", "controller_outbox.py", "controller_places.py", "controller_prepare.py", "controller_quality.py", "controller_queue.py", "controller_recovery.py", "controller_rollout.py", "controller_routing.py", "controller_rules.py", "controller_runs.py", "controller_windows.py", "controller_seen.py", "controller_shots.py", "controller_signin.py", "controller_store.py", "controller_view.py", "controller_watch.py", "controller_watch_access.py", "controller_watch_requests.py", "monitoring.py", "controller_watch_store.py", "controller_watch_model.py", "controller_sources.py", "telegram_groups.py", "public_web.py", "upkeep.py", "spend.py", "skills.py", "skill_bundle.py", "store.py", "telegram.py", "telegram_decisions.py", "telegram_projects.py", "telegram_talk.py","lmstudio.py", "relay.py", "remote_models.py", "local_recipes.py", "model_inventory.py", "local_inference.py", "local_search.py", "local_worker.py", "pi.py", "preferences.py", "names.py", "decks.py", "screen_stream.py", "gguf_patch.py", "local_strata.py", "local_basalt.py", "local_seppia.py", "local_basalt_recipes.py", "local_load.py", "basalt_gate.py", "deck_transport.py", "deck_discovery.py", "updates.py", "backups.py",
                                                              "dependencies.py", "dependency_lock.py", "macos_metrics.py", "sign_outs.py", "push.py", "webpush.py", "images.py", "gateway.py", "usage.py", "files.py", "pages.py", "local_open.py", "git.py", "feature_groups.py", "gallery.py", "session_info.py", "page_delivery.py", "sign_in_help.py", "scrollback.py", "limits.py", "schedule.py", "quick_prompts.py", "containers.py", "lan.py", "near.py", "here.py", "agents.py", "providers.py", "pictures.py", "direct.py", "private_files.py", "voice.py", "windows.py", "windows_native.py", "windows_harness.py", "windows_inventory.py", "local_windows.py", "local_macos.py", "board.py", "activity.py", "vault.py", "skill_share.py", "limits_plan.py", "network_share.py", "tunnel.py", "tunnel_client.py")}
LOCALES = {"locales/__init__.py", "locales/en.json", "locales/ru.json"}
REQUIRED |= PACKAGES | LOCALES
ALLOWED = REQUIRED | {"icon-180.png", "icon-192.png", "icon-512.png", "manifest.webmanifest", "make_icons.py"}
RUNNING = {"checking", "downloading", "installing", "restarting"}


def available(target, repo):
    target = Path(target)
    if not repo or not REPO_RE.fullmatch(repo):
        return False
    # The Windows installer switches complete, versioned application folders and validates
    # the new instance. An in-place Unix update must never mutate a Windows installation.
    if os.name == "nt":
        return False
    # A development checkout must be updated through git, never overwritten by a release. An empty .git is none:
    # the sandbox of Codex leaves one in /tmp.
    return (os.geteuid() != 0 and target.is_dir() and not target.is_symlink()
            and os.access(target, os.W_OK | os.X_OK)
            and all(not (p / ".git").is_file() and not (p / ".git/HEAD").exists() for p in [target, *target.parents]))


def write_state(path, phase, **fields):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="update-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"phase": phase, "at": time.time(), **fields}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def sync_directory(path):
    if os.name == "nt":
        return  # Directory handles cannot be flushed on Windows.
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def lock(path):
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except (BlockingIOError, PermissionError):
        os.close(fd)
        return None


def status(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {"phase": "idle"}
    if data.get("phase") in RUNNING:
        fd = lock(path)
        if fd is not None:
            os.close(fd)
            return {**data, "phase": "error", "message": "Обновление прервано. Можно повторить."}
    return data


def fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "Agent-Deck-Updater", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Релиз превышает допустимый размер")
    return data


def unpack(data, stage, version):
    found = set()
    total = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            parts = member.name.split("/")
            if len(parts) < 2 or parts[1] not in ("panel", "integrations", "locales"):
                continue
            if member.isdir() and len(parts) <= 3:
                continue
            name = '/'.join(parts[1:]) if parts[1] in ('integrations', 'locales') else '/'.join(parts[2:])
            package_module = parts[1] == 'integrations' and len(parts) == 3 and re.fullmatch(r'(?:[a-z][a-z0-9_]*|__init__)\.py', parts[2])
            locale_file = parts[1] == 'locales' and len(parts) == 3 and re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*\.json', parts[2])
            if len(parts) != 3 or (name not in ALLOWED and not package_module and not locale_file) or not member.isfile():
                raise ValueError("Недопустимый файл в релизе")
            if locale_file and member.size > 1024 * 1024:
                raise ValueError('Locale catalog exceeds the size limit')
            total += member.size
            if name in found or member.size > 16 * 1024 * 1024 or total > 64 * 1024 * 1024:
                raise ValueError("Недопустимый размер или повтор файла релиза")
            with archive.extractfile(member) as stream:
                (stage / name).parent.mkdir(parents=True, exist_ok=True)
                (stage / name).write_bytes(stream.read())
            (stage / name).chmod(0o644)
            found.add(name)
    if not REQUIRED <= found or (stage / "VERSION").read_text().strip() != version:
        raise ValueError("Релиз неполный или версия не совпадает")
    # Validate catalog structure and placeholders before replacing a running installation.
    for name in found:
        if name.startswith('locales/') and name.endswith('.json'):
            data = json.loads((stage / name).read_text())
            if (not isinstance(data, dict) or not isinstance(data.get('name'), str)
                    or not 1 <= len(data['name']) <= 80 or not isinstance(data.get('messages'), dict)
                    or len(data['messages']) > 3000):
                raise ValueError('Invalid locale catalog')
            for key, value in data['messages'].items():
                if (not isinstance(key, str) or not isinstance(value, str) or len(key) > 10000 or len(value) > 10000
                        or sorted(re.findall(r'\{\d+\}', key)) != sorted(re.findall(r'\{\d+\}', value))):
                    raise ValueError('Invalid locale translation')
    # Reject broken backend syntax before stopping the running service.
    for name in found:
        if not name.endswith('.py'):
            continue
        compile((stage / name).read_text(), name, "exec")
    check_imports(stage, found)
    return found


IMPORT_CHECK = "import importlib, sys\nsys.path.insert(0, sys.argv[1])\nfor name in sys.argv[2:]: importlib.import_module(name)"


def check_imports(stage, names, run=subprocess.run):
    """Integrations are imported lazily by the panel, so the health check after the restart would not
    load them; a release whose module fails to import is rejected while the old panel still runs."""
    modules = sorted("integrations." + Path(name).stem for name in names
                     if name.startswith("integrations/") and name.endswith(".py") and not name.endswith("__init__.py"))
    if not modules:
        return
    result = run([sys.executable, "-I", "-B", "-c", IMPORT_CHECK, str(stage), *modules],
                 input=b"", capture_output=True, timeout=60, cwd=str(stage))
    if result.returncode:
        detail = (result.stderr or b"").decode(errors="replace").strip().splitlines()[-1:] or ["no output"]
        raise ValueError("Модуль релиза не загружается: " + detail[0][:300])


def service(action):
    if sys.platform == "darwin":
        domain = f"gui/{os.getuid()}"
        label = "com.agent-deck.panel"
        plist = str(Path.home() / "Library/LaunchAgents" / (label + ".plist"))
        command = (["launchctl", "bootout", domain + "/" + label] if action == "stop"
                   else ["launchctl", "bootstrap", domain, plist])
        result = subprocess.run(command, timeout=30, capture_output=True, input=b"")
        if result.returncode:
            # Stopping a service already absent is harmless during rollback.
            if action == "stop" and subprocess.run(["launchctl", "print", domain + "/" + label],
                                                   capture_output=True, timeout=10, input=b"").returncode:
                return
            result.check_returncode()
        return
    subprocess.run(["systemctl", "--user", action, "cc-panel.service"],
                   check=True, timeout=30, capture_output=True, input=b"")


def healthy(url):
    deadline = time.monotonic() + 20
    last_error = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/login", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError as error:
            last_error = str(error)
        time.sleep(0.5)
    raise RuntimeError("Панель не ответила после перезапуска: " + last_error)


def local_requests_active(directory=None, clock=time.time):
    directory = Path(directory) if directory else Path.home()/'.config/cc-panel/integrations/live-requests'
    for path in directory.glob('*.json'):
        try:
            data = json.loads(path.read_text())
            if clock()-data.get('updated_at', 0)<660:return True
        except (OSError,ValueError,TypeError):return True
    return False


def wait_for_local_requests(directory=None, timeout=660):
    deadline=time.monotonic()+timeout
    while local_requests_active(directory):
        if time.monotonic()>=deadline:raise ValueError('Local model request is still active; retry the update after it finishes')
        time.sleep(1)


def backup_files(stage, target, names):
    backup = stage / "backup"
    backup.mkdir()
    existing = set()
    for name in names:
        destination = target / name
        if destination.is_symlink() or any(p.is_symlink() for p in destination.parents if p != target and target in p.parents):
            raise ValueError("Файл панели оказался символической ссылкой")
        if destination.exists():
            (backup / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup / name)
            with (backup / name).open('rb') as stream:
                os.fsync(stream.fileno())
            existing.add(name)
    for directory in sorted((p for p in backup.rglob('*') if p.is_dir()), reverse=True):
        sync_directory(directory)
    sync_directory(backup)
    # Persist the complete undo plan before stopping the panel or replacing the first file.
    journal = stage / 'transaction.json'
    write_state(journal, 'installing', names=sorted(names), existing=sorted(existing))
    sync_directory(target)
    return backup, existing


def install(stage, target, names, state, version, url):
    wait_for_local_requests(Path(state).parent/'integrations/live-requests')
    backup, existing = backup_files(stage, target, names)
    write_state(state, "installing", version=version, message="Устанавливаю файлы панели…")
    # VERSION goes last: a crash mid-swap must not leave mixed files reported as up to date.
    ordered = sorted(names - {"VERSION"}) + (["VERSION"] if "VERSION" in names else [])
    stopped = False
    try:
        service("stop")
        stopped = True
        for name in ordered:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / name, target / name)
            with (target / name).open('rb') as stream:
                os.fsync(stream.fileno())
            sync_directory((target / name).parent)
        write_state(state, "restarting", version=version, message="Перезапускаю панель…")
        service("start")
        healthy(url)
    except Exception:
        if stopped:
            try:
                rollback(backup, target, ordered, existing)
                finish_transaction(stage)
            except Exception:
                pass  # Report the update failure itself; it explains why the rollback ran.
        raise
    finish_transaction(stage)


def finish_transaction(stage):
    (stage / 'transaction.json').unlink()
    sync_directory(stage)


def restore_file(source, destination):
    # Keep the backup intact so recovery can restart after another interruption.
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent)
    os.close(fd)
    try:
        shutil.copy2(source, temporary)
        with open(temporary, 'rb') as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        sync_directory(destination.parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def rollback(backup, target, ordered, existing):
    try:
        # Stop a failed new version best-effort: a stop error must not prevent restoring files.
        try:
            service("stop")
        except Exception:
            pass
        # Old VERSION first, so an interrupted rollback is retried by the next update.
        for name in reversed(ordered):
            if name in existing:
                restore_file(backup / name, target / name)
            else:
                (target / name).unlink(missing_ok=True)
                if (target / name).parent.exists():
                    sync_directory((target / name).parent)
    finally:
        service("start")


def recover_stages(target):
    for stage in sorted(target.glob('.update-*')):
        if stage.is_symlink() or not stage.is_dir() or not (stage / 'transaction.json').exists():
            continue
        data = json.loads((stage / 'transaction.json').read_text())
        names, existing = set(data['names']), set(data['existing'])
        # A corrupt journal must leave its backup available for manual recovery.
        for name in names | existing:
            parts = Path(name).parts
            if not parts or Path(name).is_absolute() or '..' in parts or name.startswith('.update-'):
                raise ValueError('Invalid update recovery path')
        if not existing <= names:
            raise ValueError('Invalid update recovery journal')
        rollback(stage / 'backup', target, sorted(names - {'VERSION'}) + (['VERSION'] if 'VERSION' in names else []), existing)
        finish_transaction(stage)
        shutil.rmtree(stage)


def remove_stale_stages(target):
    # The flock makes this job the only writer, so any staging directory left here is from a crash.
    for entry in target.iterdir():
        if entry.name.startswith(".update-") and entry.is_dir() and not entry.is_symlink():
            if not (entry / 'transaction.json').exists() and not (entry / 'backup').exists():
                shutil.rmtree(entry, ignore_errors=True)


@contextmanager
def staging_directory(target):
    stage = Path(tempfile.mkdtemp(prefix='.update-', dir=target))
    try:
        yield stage
    finally:
        # A failed rollback must outlive this process, including ordinary exceptions.
        if not (stage / 'transaction.json').exists():
            shutil.rmtree(stage)


def run(repo, target, state, url):
    installing = None  # Set only once files are being replaced: a failed download must not block auto-updates.
    try:
        if not available(target, repo):
            raise ValueError("Обновление доступно только для установленной панели без root")
        target = Path(target)
        recover_stages(target)
        remove_stale_stages(target)
        write_state(state, "checking", message="Проверяю последний релиз…")
        release = json.loads(fetch(f"https://api.github.com/repos/{repo}/releases/latest", 1024 * 1024))
        tag = release.get("tag_name", "")
        match = TAG_RE.fullmatch(tag)
        if not match or release.get("draft") or release.get("prerelease"):
            raise ValueError("Нет подходящего стабильного релиза")
        version = tag.lstrip("v")
        current = TAG_RE.fullmatch((target / "VERSION").read_text().strip())
        new_version, old_version = tuple(map(int, match.groups())), tuple(map(int, current.groups())) if current else ()
        needs_repair = bool(current and new_version == old_version and any(not (target / name).is_file() for name in REQUIRED))
        if not current or (new_version <= old_version and not needs_repair):
            write_state(state, "done", version=(target / "VERSION").read_text().strip(), message="Уже установлена последняя версия")
            return
        write_state(state, "downloading", version=version, message=f"Скачиваю v{version}…")
        data = fetch(f"https://api.github.com/repos/{repo}/tarball/{tag}", 32 * 1024 * 1024)
        with staging_directory(target) as stage:
            names = unpack(data, stage, version)
            installing = version
            install(stage, target, names, state, version, url)
        write_state(state, "done", version=version, message=f"Панель обновлена до v{version}")
    except Exception as error:
        # The version lets automatic updates skip a release that already failed here.
        write_state(state, "error", message=str(error)[:300] or "Не удалось обновить панель",
                    **({"version": installing} if installing else {}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("repo", "target", "state", "url"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--lock-fd", type=int, required=True)
    args = parser.parse_args()
    # The inherited flock descriptor keeps the job exclusive across panel restarts.
    try:
        run(args.repo, args.target, args.state, args.url)
    finally:
        os.close(args.lock_fd)
