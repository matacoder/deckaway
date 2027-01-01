"""Computer-wide sign-in failures. No probes: the next real request is the trial.

Memory only; credential stamps are refreshed outside the controller lock. A Keychain
sign-in is discovered by a real trial after fifteen minutes, without reading secrets.
"""
from pathlib import Path
import socket
import threading
import time

WAIT = 15 * 60
SIGNED_OUT = '{0} вышел из аккаунта на этом компьютере'
UNREACHABLE = '{0} не может связаться со службой входа на этом компьютере'
SILENT = '{0} не отвечает на этом компьютере'
HELP = 'Компьютер: {0}. Откройте Настройки → Агенты → Войти на этом компьютере.'
OFFLINE = 'Компьютер: {0}. Проверьте на нём интернет, VPN или прокси.'
QUESTION = 'Войдите в аккаунт на этом компьютере: {0}. После входа задача продолжится сама.'
RECOVERED = '{0} снова работает на этом компьютере'
_lock, _blocked, _stamps = threading.RLock(), {}, {}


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


def known(agent):
    with _lock:
        return agent in _blocked


def ready(agent, now=None):
    with _lock:
        return agent not in _blocked or _blocked[agent]['next'] <= (time.time() if now is None else now)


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
