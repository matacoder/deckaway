"""Computer-wide sign-in failures. No probes: the next real request is the trial.

Memory only; credential stamps are refreshed outside the controller lock. A Keychain
sign-in is discovered by a real trial after fifteen minutes, without reading secrets.
"""
import os
from pathlib import Path
import re
import socket
import threading
import time

from . import controller_windows as windows

WAIT = 15 * 60
SIGNED_OUT = '{0} вышел из аккаунта на этом компьютере'
UNREACHABLE = '{0} не может связаться со службой входа на этом компьютере'
SILENT = '{0} не отвечает на этом компьютере'
HELP = 'Компьютер: {0}. Откройте Настройки → Агенты → Войти на этом компьютере.'
OFFLINE = 'Компьютер: {0}. Проверьте на нём интернет, VPN или прокси.'
QUESTION = 'Войдите в аккаунт на этом компьютере: {0}. После входа задача продолжится сама.'
RECOVERED = '{0} снова работает на этом компьютере'
_lock, _blocked, _stamps, _absent = threading.RLock(), {}, {}, set()


def entered():
    """Has Codex anything to sign in with here? Without it every request waits for ever instead of failing. A sign-in
    in Windows is not one for Linux on the same computer. Claude may keep its own in the Keychain and says so itself."""
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    if (home / 'auth.json').exists() or os.environ.get('OPENAI_API_KEY') or os.environ.get('CODEX_API_KEY'):
        return True
    try:
        return bool(re.search(r'^\s*(cli_auth_credentials_store|model_provider|profile)\s*=', (home / 'config.toml').read_text(errors='replace', **windows.text_options()), re.M))
    except OSError:
        return False


def refresh():
    """Stat only the files already used by the panel's sign-in check, before the engine lock."""
    for agent, name in (('claude', '.claude/.credentials.json'), ('codex', '.codex/auth.json')):
        try:
            stat = (Path.home() / name).stat()
            stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        except OSError:
            stamp = None
        with _lock:
            if agent in _blocked and agent in _stamps and stamp != _stamps[agent]:
                _blocked[agent]['next'] = 0
            _stamps[agent] = stamp
    here = entered()
    with _lock:
        (_absent.discard if here else _absent.add)('codex')


def known(agent):
    with _lock:
        return agent in _blocked


def ready(agent, now=None):
    with _lock:
        return agent not in _absent and (agent not in _blocked or _blocked[agent]['next'] <= (time.time() if now is None else now))


def claim(agent, now):
    """Only one trial across stages, projects, conversations and watchers per interval."""
    with _lock:
        if not ready(agent, now):
            return False
        if agent in _blocked:
            _blocked[agent]['next'] = now + WAIT
        return True


def failed(agent, now):
    with _lock:
        first = agent not in _blocked
        _blocked[agent] = {'next': now + WAIT}
        return first


def worked(agent):
    with _lock:
        return _blocked.pop(agent, None) is not None


class Signin:
    def signin_failed(self, project, agent, reason, task=None):
        from .controller_agents import TITLES
        summary = self.tr({'unreachable': UNREACHABLE, 'silent': SILENT}.get(reason, SIGNED_OUT)).replace('{0}', TITLES[agent])
        if failed(agent, self.clock()):
            text = summary + '. ' + self.tr(HELP if reason == 'signed_out' else OFFLINE).replace('{0}', socket.gethostname())
            if task:
                self.tell(task, text)
            else:
                self.store.say(project, 'event', text)
                self.store.report(project, 0, text, False, [])
                self.notice({'id': None}, text)
        return summary

    def signin_absent(self, project, stage, task):
        """Tell once about an agent that worked here before and has no sign-in now."""
        from . import controller_agents as agents
        for agent in sorted(_absent):
            if agent in agents.FIT[stage] and not known(agent) and agents.program(agent) and (Path.home() / f'.{agent}/sessions').is_dir():
                self.signin_failed(project['id'], agent, 'signed_out', task)

    def signin_worked(self, project, agent):
        from .controller_agents import TITLES
        if worked(agent):
            self.store.say(project, 'event', self.tr(RECOVERED).replace('{0}', TITLES[agent]))

    def signin_question(self, task):
        from . import controller_agents as agents
        names = [name for name in agents.FIT[task['stage']] if known(name)]
        if not names:
            return False
        self.ask(task, self.tr(QUESTION).replace('{0}', self.listing(names)), 'again', True, signin_wait=True)
        return True

    def signin_returned(self, project):
        for task in self.store.rows("SELECT * FROM tasks WHERE project=? AND state='asks' ORDER BY id", project['id']):
            if task['data'].get('signin') and task['data'].get('choice') == 'again' and any(self.limits().get(a) != 'blocked' for a in self.able(self.coming(task))):
                data = dict(task['data'])
                data.update(question='', choice='', run=None, tried=[], spent=[], fails=0)
                self.store.move(task['id'], ('asks',), 'running', data=data)
                return self.store.one('tasks', task['id'])
        return None
