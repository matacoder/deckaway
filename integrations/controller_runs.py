"""One run of a stage: a headless command in a tmux session of its own, and its files.

The session's name has no `cc-` prefix, so it never shows among the owner's sessions; it outlives a restart of the
panel, and the exit code in a file says how it ended. A run's folder keeps the brief, everything the agent sent and
its errors: that is the log the history opens.
"""
import os
from pathlib import Path
import shlex
import signal
import subprocess
import time

from . import controller_windows as windows
from .private_files import write_private

LOG_LIMIT = 8 * 1024 * 1024
CLEAN = 'unset TMUX TMUX_PANE CLAUDECODE CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_SESSION_ID'


def git(folder, *arguments, check=True, timeout=60):
    for attempt in range(6 if windows.native() and arguments[:2] == ('worktree', 'remove') else 1):
        result = subprocess.run(windows.git_argv('-C', str(folder), *arguments), input='', capture_output=True, text=True, errors='replace', timeout=timeout, **windows.options())
        if not result.returncode:
            break
        if windows.native() and arguments[:2] == ('worktree', 'remove'):
            time.sleep(0.1 * (attempt + 1))
    if check and result.returncode:
        raise ValueError(f'git {arguments[0]}: ' + (result.stderr.strip().splitlines() or ['failed'])[-1][:300])
    return result.stdout


class Runs:
    def __init__(self, directory, tmux):
        self.directory, self.tmux = Path(directory), tmux

    def folder(self, run):
        return self.directory / 'runs' / str(int(run))

    def start(self, run, argv, tree, text, folders, given=None):
        folder = self.folder(run)
        folder.mkdir(parents=True, mode=0o700)
        write_private(folder / 'in', text)
        if windows.native():
            return windows.start(folder, argv, tree, given)
        quoted = {name: shlex.quote(str(folder / name)) for name in ('in', 'out', 'err', 'exit')}
        path = os.pathsep.join(os.path.expanduser(item) for item in folders)
        named = ''.join(f'export {name}={shlex.quote(value)}\n' for name, value in (given or {}).items())
        write_private(folder / 'run.sh', f"{CLEAN}\numask 077\n{named}export PATH={shlex.quote(path)}:\"$PATH\"\ncd {shlex.quote(str(tree))} || exit 1\n"
                      f"{shlex.join(argv)} < {quoted['in']} > {quoted['out']} 2> {quoted['err']}\n"
                      f"echo $? > {quoted['exit']}.new; mv {quoted['exit']}.new {quoted['exit']}\n")
        self.tmux('new-session', '-d', '-s', f'ctl-{run}', '-c', str(tree), shlex.join(['sh', str(folder / 'run.sh')]))

    def code(self, run):
        """The exit code, or None while there is none."""
        try:
            return int((self.folder(run) / 'exit').read_text(**windows.text_options()))
        except (OSError, ValueError):
            return None

    def heard(self, run):
        """When the run last wrote anything."""
        return max((path.stat().st_mtime for name in ('out', 'err') if (path := self.folder(run) / name).exists()), default=0)

    def alive(self, run):
        if windows.native():
            return windows.alive(self.folder(run))
        return f'ctl-{run}' in self.tmux('list-sessions', '-F', '#{session_name}', check=False).split()

    def stop(self, run):
        if windows.native():
            return windows.stop(self.folder(run))
        self.tmux('kill-session', '-t', f'=ctl-{run}', check=False)

    def end(self, run, patience=5):
        """Stops a run and comes back when nothing of it can write any more: its files are about to be put aside."""
        if windows.native():
            return windows.stop(self.folder(run), patience)
        listed = self.tmux('list-panes', '-a', '-F', '#{session_name} #{pane_pid}', check=False).splitlines()
        leader = next((int(pid) for name, _, pid in (line.partition(' ') for line in listed) if name == f'ctl-{run}' and pid.isdigit()), 0)
        self.stop(run)
        begun = time.monotonic()
        # The pane's shell leads the process group of everything it started; an agent may take its time after the hangup.
        while leader > 1 and time.monotonic() - begun < patience:
            try:
                os.killpg(leader, signal.SIGKILL if time.monotonic() - begun > patience / 2 else 0)
            except OSError:  # Nobody is left.
                return
            time.sleep(0.05)

    def text(self, run, name):
        try:
            with open(self.folder(run) / name, 'rb') as stream:
                size = stream.seek(0, os.SEEK_END)
                stream.seek(max(0, size - LOG_LIMIT))
                return stream.read().decode('utf-8', 'replace')
        except OSError:
            return ''

    def tree(self, task):
        return self.directory / 'trees' / str(int(task))

    def shots(self, task, kind):
        return self.directory / 'shots' / str(int(task)) / kind

    def terminals(self):
        """Folders of every open terminal: a tree somebody sits in is not taken."""
        return [path for path in self.tmux('list-panes', '-a', '-F', '#{pane_current_path}', check=False).splitlines() if path]
