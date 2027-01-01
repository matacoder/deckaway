"""Real native run, Git Bash, worktree, restart and descendant-stop contracts; no paid agents.

The only agent seam returns this Python fixture instead of a vendor executable.
Runs, supervisor, jobs, streams, Git, database and pipeline transitions stay real.
"""
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(os.environ.get('DECKAWAY_TEST_APP') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT))
from integrations import controller_agents as agents, controller_local as launcher  # noqa: E402
from integrations import controller_signin as signin, controller_windows as windows  # noqa: E402
from integrations import controller_folder, controller_places as places, controller_shots as shots  # noqa: E402
from integrations.controller import Controller  # noqa: E402
from integrations.controller_runs import Runs, git  # noqa: E402

FIXTURE = str(Path(__file__).resolve())
TEXT = 'Готово\n'


def wait_for(predicate, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        time.sleep(0.05)
    raise AssertionError('Native controller fixture timed out')


def agent(stage, vendor, root):
    prompt = sys.stdin.buffer.read().decode('utf-8')
    assert prompt and 'Пример' in prompt, 'The brief did not arrive intact on stdin'
    if stage == 'build':
        (Path.cwd() / 'result.txt').write_text(TEXT, encoding='utf-8', newline='')
        (root / 'building').touch()
        wait_for(lambda: (root / 'release').exists(), 120)
    report = {'summary': 'Пример', 'verdict': 'ok', 'notes': []}
    if stage == 'architecture':
        report.update(size='M', ui=False, plan=['write result'], acceptance=['check result'], question='')
    if vendor == 'claude':
        event = {'type': 'result', 'result': json.dumps(report, ensure_ascii=False)}
    else:
        event = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': json.dumps(report, ensure_ascii=False)}}
    # As the real agents do: UTF-8 whatever the console's code page (`-I` ignores PYTHONUTF8).
    sys.stdout.buffer.write((json.dumps(event, ensure_ascii=False) + '\n').encode('utf-8'))
    sys.stdout.buffer.flush()


def drive(root):
    config = root / 'configuration'
    control = Controller(config, lambda *a, **k: '', lambda: {}, 'en')
    with ExitStack() as stack:
        stack.enter_context(patch.object(agents, 'workers', return_value=['claude', 'codex']))
        stack.enter_context(patch.object(signin, 'entered', return_value=True))
        stack.enter_context(patch.object(agents, 'command', side_effect=lambda vendor, stage, *a, **k:
                                         [windows.python(), '-I', FIXTURE, 'agent', stage, vendor, str(root)]))
        if not (root / 'task.json').exists():
            project = control.save_project({'name': 'Пример проекта'})['id']
            repo = control.add_repo({'project': project, 'path': str(root / 'Рабочий репозиторий'),
                                     'settings': {'base': 'origin/main', 'auto': 'yes', 'each': 'yes',
                                                  'setup': 'test -f .gitattributes && printf prepared',
                                                  'checks': "test \"$(cat result.txt)\" = 'Готово'",
                                                  'ship': 'git push origin HEAD:main'}})['id']
            task = control.add_task(project, repo, 'Пример задачи', 'Пример: write result.txt', now=True)
            (root / 'task.json').write_text(json.dumps({'project': project, 'repo': repo, 'task': task}))
        task = json.loads((root / 'task.json').read_text())['task']
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            control.tick()
            row = control.store.one('tasks', task)
            if row['state'] == 'asks':
                runs = control.store.rows('SELECT id,stage,state FROM runs WHERE task=?', task)
                raise AssertionError((row['data']['question'], [(tuple(r.values()), control.runs.text(r['id'], 'out')[-700:],
                                                                  control.runs.text(r['id'], 'err')[-900:]) for r in runs[-2:]]))
            if row['state'] == 'done' and row['data'].get('shipped'):
                (root / 'done').touch()
                return
            time.sleep(0.05)
    raise AssertionError('The pipeline did not complete')


def fixture_process(*args, **kwargs):
    return subprocess.Popen([windows.python(), '-I', FIXTURE, *map(str, args)],
                            stdin=subprocess.DEVNULL, creationflags=0x08000000, **kwargs)


def configured(repo):
    # Git itself notes what a task's branch follows, on every system; the owner's own settings must stay.
    return [line for line in git(repo, 'config', '--local', '--list').splitlines() if not line.startswith('branch.deckaway/')]


def prepare(root):
    repo, remote = root / 'Рабочий репозиторий', root / 'Местный remote.git'
    repo.mkdir()
    git(root, 'init', '-q', '--bare', str(remote))
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.name', 'Fixture')
    git(repo, 'config', 'user.email', 'fixture@example.invalid')
    git(repo, 'config', 'core.autocrlf', 'true')
    (repo / '.gitattributes').write_bytes(b'result.txt text eol=crlf\n')
    (repo / 'result.txt').write_bytes(b'Before\r\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'Fixture')
    git(repo, 'remote', 'add', 'origin', str(remote))
    git(repo, 'push', '-qu', 'origin', 'main')
    return repo, remote, configured(repo)


def pipeline(root):
    repo, remote, config_before = prepare(root)
    processes = []
    try:
        first = fixture_process('drive', root)
        processes.append(first)
        wait_for(lambda: (root / 'building').exists() or first.poll() is not None, 60)
        assert first.poll() is None, 'Controller exited before build'
        control = Controller(root / 'configuration', lambda *a, **k: '', lambda: {}, 'en')
        ids = json.loads((root / 'task.json').read_text())
        task = control.store.one('tasks', ids['task'])
        run = task['data']['run']
        assert control.runs.alive(run)
        first.kill()  # Kill the panel/controller process, not its detached supervisor.
        first.wait(timeout=10)
        assert control.runs.alive(run), 'The run died with the panel'
        second = fixture_process('drive', root)
        processes.append(second)
        (root / 'release').touch()
        assert second.wait(timeout=120) == 0
        assert (root / 'done').exists()
        blob = subprocess.run(windows.git_argv('-C', str(remote), 'show', 'main:result.txt'),
                              input=b'', capture_output=True, check=True, creationflags=0x08000000).stdout
        assert blob == TEXT.encode('utf-8'), 'The committed blob has wrong encoding or line endings'
        assert configured(repo) == config_before, 'Repository config changed'
        rows = control.store.rows('SELECT stage,state FROM runs WHERE task=?', ids['task'])
        for stage in ('setup', 'build', 'checks', 'commit', 'ship'):
            assert any(row['stage'] == stage and row['state'] == 'ok' for row in rows), (stage, rows)
        assert len([r for r in rows if r['stage'] == 'build']) == 1, 'Restart duplicated the build'
        assert not control.runs.tree(ids['task']).exists(), 'Worktree was not released'
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
        store = Controller(root / 'configuration', lambda *a, **k: '', lambda: {}, 'en')
        for row in store.store.rows('SELECT id FROM runs'):
            store.runs.end(row['id'])


def pulse(root, depth):
    if depth:
        fixture_process('pulse', root, depth - 1)
    path = root / f'pulse-{depth}'
    while True:
        path.write_text(str(time.time_ns()))
        time.sleep(0.05)


def stop_tree(root):
    runs = Runs(root / 'stop test', lambda *a, **k: '')
    runs.start(1, [windows.python(), '-I', FIXTURE, 'pulse', str(root), '2'], root, 'stdin', ())
    try:
        wait_for(lambda: all((root / f'pulse-{n}').exists() for n in range(3)))
        folder = runs.folder(1)
        original = (folder / 'process.json').read_text()
        reused = json.loads(original)
        reused['created'] += 1
        (folder / 'process.json').write_text(json.dumps(reused))
        assert not runs.alive(1), 'A reused PID was accepted'
        runs.stop(1)  # Must not signal this mismatched process.
        (folder / 'process.json').write_text(original)
        assert runs.alive(1)
        # Reconstitute Runs as a new panel would, then stop and wait for every descendant.
        restarted = Runs(runs.directory, lambda *a, **k: '')
        restarted.end(1)
        assert not restarted.alive(1)
        assert restarted.code(1) is not None
        before = [(root / f'pulse-{n}').read_bytes() for n in range(3)]
        time.sleep(0.25)
        assert before == [(root / f'pulse-{n}').read_bytes() for n in range(3)]
        restarted.stop(1)  # Repeatable after completion.
    finally:
        runs.end(1)


def crash_supervisor(root):
    runs = Runs(root / 'crash test', lambda *a, **k: '')
    target = root / 'crash pulses'
    target.mkdir()
    runs.start(1, [windows.python(), '-I', FIXTURE, 'pulse', str(target), '1'], root, '', ())
    try:
        wait_for(lambda: (target / 'pulse-0').exists())
        data = json.loads((runs.folder(1) / 'process.json').read_text())
        os.kill(data['pid'], signal.SIGTERM)
        wait_for(lambda: not runs.alive(1))
        time.sleep(0.25)
        before = (target / 'pulse-0').read_bytes()
        time.sleep(0.25)
        assert (target / 'pulse-0').read_bytes() == before, 'Supervisor crash left a child running'
        assert runs.code(1) is None, 'A crashed supervisor claimed a result'
    finally:
        runs.end(1)


def local_launcher(root):
    class Lease:
        key, alias, context = 'fixture-key', 'fixture-model', 4096
        relay = type('Relay', (), {'token': 'fixture-relay', 'port': 1})()
        path = '/fixture'

        def held(self):
            return True

        def listed(self):
            return True

    out, err = io.BytesIO(), io.BytesIO()
    command = [windows.python(), '-c', 'import sys; print(sys.stdin.read()); print(\'{"type":"result","is_error":false}\')']
    assert launcher.work(Lease(), command, io.BytesIO('Пример'.encode()), out, err) == 0
    assert 'Пример' in out.getvalue().decode('utf-8')


def private_folder(root):
    control = Controller(root / 'private configuration', lambda *a, **k: '', lambda: {}, 'en')
    project = control.save_project({'name': 'Пример личных файлов'})['id']
    repo = control.folder(project)
    controller_folder.prepare(control.store, repo, root / 'Private projects')
    tree, base = places.take(repo, control.runs.tree(1), 'deckaway/task-1', (), ())
    (tree / 'note.txt').write_text(TEXT, encoding='utf-8')
    git(tree, 'add', '-A')
    git(tree, 'commit', '-qm', 'Пример')
    control.runs.start(1, windows.shell_argv('-c', repo['settings']['ship']), tree, '', ())
    try:
        wait_for(lambda: control.runs.code(1) is not None)
        assert control.runs.code(1) == 0, control.runs.text(1, 'err')
        assert git(repo['path'], 'show', 'main:note.txt') == TEXT
    finally:
        control.runs.end(1)
    places.give_back(repo, tree, base, 'deckaway/task-1')


def edge(root):
    source, target = root / 'edge tree', root / 'edge pictures'
    (source / shots.MOCKUPS).mkdir(parents=True)
    (source / shots.MOCKUPS / 'Пример.html').write_text('<meta charset="utf-8"><p>Пример</p>', encoding='utf-8')
    pages, pictures = shots.take_mockups(source, target)
    assert len(pages) == 1 and len(pictures) == 2, (pages, pictures)
    assert all(shots.is_png(path) for path in pictures)


def main():
    assert os.name == 'nt', 'This smoke test requires native Windows'
    windows.shell()
    with tempfile.TemporaryDirectory(prefix='DeckAway controller Пример ') as temporary:
        root = Path(temporary).resolve()
        pipeline(root)
        stop_tree(root)
        crash_supervisor(root)
        local_launcher(root)
        private_folder(root)
        edge(root)
    print('Native controller: build, checks, commit, ship, restart, child stop local launcher, private folder and Edge passed')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        main()
    elif sys.argv[1] == 'drive':
        drive(Path(sys.argv[2]))
    elif sys.argv[1] == 'agent':
        agent(sys.argv[2], sys.argv[3], Path(sys.argv[4]))
    else:
        pulse(Path(sys.argv[2]), int(sys.argv[3]))
