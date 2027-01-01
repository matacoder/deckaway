"""Where a wish goes: the repository of a new task, a move to another one, and the card "an addition or a new task".

The model of the conversation never names a repository: it sees their names, not what is in them. With several of them a
task begins at the stage `place`, where a light agent looks into the repositories and the program checks its answer;
when it is not clear, the owner chooses on the task's card. While a task stands at `place` its `repo` in the database
is only a stand-in (the column must have one) and is shown nowhere. What is added to a task later is `controller_additions.py`.
"""
from pathlib import Path
import re
import subprocess

from . import controller_folder
from . import controller_briefs as briefs, controller_places as places
from .controller_additions import titled
from .controller_files import asked, folders, kept, numbered, request_messages
from .controller_rules import OPEN, branch, takes

# What belongs to the work done in one repository: a task sent to another begins without it.
LEFT_BEHIND = ('setup_after_fix', 'leaving', 'placement_reason', 'resume_stage', 'replan_after_place', 'checked', 'tree', 'base', 'stand', 'run', 'reports', 'author', 'size', 'ui', 'pages', 'shots', 'notes', 'round', 'plans', 'again', 'redo', 'reviewed',
               'size_of_change', 'card', 'refits', 'tried', 'fails', 'spent', 'limit', 'question', 'choice', 'candidates', 'like', 'worded',
               'fresh', 'aside', 'kept_notes', 'earlier_plan', 'removed',
               'sent', 'left', 'refitted', 'fitting', 'resolving', 'emptied', 'replan', 'stuck', 'writing', 'behind', 'newer', 'stumbles', 'until')
GONE = 'Состояние задачи уже изменилось'


def number(value):
    """The number of a repository as a model writes it; 0 for anything else, also for words with a digit in them."""
    found = None if isinstance(value, bool) else re.fullmatch(r'#?(\d{1,9})', str(value).strip())
    return int(found[1]) if found else 0


COMPUTER = 'Контроллер пока не обслуживает компьютер. Ничего не запускалось и не удалялось. Откройте обычного агента через «+». Сначала попросите список с размерами и последствиями удаления.'


def readable(repo):
    if not repo['own']:
        return True
    try:
        return bool(repo['settings']['ship'] and controller_folder.owned(Path(repo['path']), repo['own']))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


class Routing:
    def folder(self, project):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            identity = controller_folder.reserve(db, project)
        return self.store.one('repos', identity)

    def destination(self, project, data):
        repos = self.repos_of(project)
        real = [r for r in repos if not r['own']]
        here = next((r for r in real if not r['deck']), None)
        kind = data.get('kind')
        if kind == 'code' and here and len(real) == 1:
            return here, 'journey'
        repo = here or self.folder(project)
        if not real and kind == 'files':
            return repo, 'journey'
        if not real and kind == 'code' and not repo['settings']['ship']:
            return repo, 'ask'
        return repo, 'place'

    def repos_of(self, project):
        return self.store.rows('SELECT * FROM repos WHERE project=? ORDER BY id', project)

    # New tasks.
    def begin_tasks(self, project, repos, messages, items, unsure=(), heard=0):
        """Tasks out of a conversation. A clarification continues the same request. It is written with the task, before anything can start."""
        with self.lock:
            wishes = [(item, None) for item in items] + [(item, self.named(project, item)) for item in unsure]
            wishes = [(item, goal) for item, goal in wishes if isinstance(item, dict) and str(item.get('title') or item.get('body') or '').strip()][:10]
            files = numbered(messages)
            named = [asked(item, files) for item, _ in wishes]
            rows = self.store.rows('SELECT data FROM tasks WHERE project=?', project['id'])
            taken = {file['file'] for given in (*named, *(kept(row['data']) for row in rows)) for file in given}
            fresh = request_messages(messages, heard)
            rest = [file for file in files.values() if file['file'].split('/')[0] in fresh and file['file'] not in taken]
            words = [message['text'] for message in messages if message['who'] == 'owner' and message['task'] is None and message['id'] > heard and message['text']]
            explained = False
            for (item, goal), own in zip(wishes, named):
                if item.get('kind') == 'computer':
                    if explained:
                        continue
                    explained = True
                self.take_wish(project, repos, item, [*own, *rest], words, goal if goal and takes(goal) else None)

    def take_wish(self, project, repos, item, files, words, like=None):
        """`like`: the open task it may belong to; the card then only asks, and nothing begins."""
        if item.get('kind') == 'computer':
            self.store.say(project['id'], 'controller', self.tr(COMPUTER))
            return
        after = self.named(project, {'task': number(item.get('after'))})  # Only a task that is there already: two can never wait for each other.
        more = {'kind': item.get('kind') if item.get('kind') in ('files', 'code') else '', **({'said': words} if words else {}), **({'after': after['id']} if after and after['state'] in OPEN else {}), **({'like': like['id']} if like else {})}
        task = self.new_task(project['id'], str(item.get('title') or item['body']).strip()[:200], item.get('body') or '', repos, more,
                             card=''.join(re.findall(r'\d', str(item.get('card') or '')))[:12], now=item.get('queue') is not True, files=files, local=item.get('local') is True)
        if like:
            self.ask(self.store.one('tasks', task), self.tr('Это дополнение к задаче «{0}» или новая задача?').replace('{0}', like['title']), 'merge')

    def new_task(self, project, title, body='', repos=None, more=None, **given):
        """Unknown requests are classified at place, even with one repository."""
        more = more or {}
        here, stage = self.destination(project, more)
        task = self.add_task(project, here['id'], title, body, place=stage != 'journey' or bool(more.get('like')), more=more, **given)
        if stage == 'ask' and not more.get('like'):
            self.ask(self.store.one('tasks', task), self.tr('Добавьте репозитории'), 'place')
        return task

    # The stage `place`.
    def scout(self, project, task):
        """(an empty folder to work in, folders it may read, its brief)."""
        empty, data, repos = self.runs.directory / 'empty', task['data'], self.repos_of(project['id'])
        empty.mkdir(parents=True, mode=0o700, exist_ok=True)
        repos = [r for r in repos if readable(r)]
        seen = [repo['path'] for repo in repos if not repo['deck'] and repo['path'] and Path(repo['path']).is_dir()]
        return empty, [*seen, *folders(self.paths(data))], briefs.place(task, repos, self.store.settings(project)['memory'], self.language, self.paths(data))

    def placed(self, project, task, report):
        data, repos = task['data'], {repo['id']: repo for repo in self.repos_of(project['id'])}
        chosen = repos.get(number(report.get('repo')))
        kind = report.get('kind') or data.get('kind')
        if kind == 'computer':
            if data.get('resume_stage') or data.get('tree'):
                return self.ask(task, self.tr(COMPUTER), 'place')
            if self.store.move(task['id'], ('running',), 'cancelled', finished=self.clock(), data={**data, 'kind': kind, 'run': None}):
                self.store.say(project['id'], 'controller', self.tr(COMPUTER), task['id'])
            return
        if kind in ('files', 'code'):
            data['kind'] = kind
        if chosen and chosen['own'] and not chosen['settings']['ship']:
            chosen = None
        if kind == 'files' and (not chosen or chosen['deck']):
            chosen = self.folder(project['id'])
        if chosen and not chosen['deck']:
            if data.get('resume_stage'):
                if data.pop('worded', False):
                    data['fixed'] = True
                if chosen['id'] == task['repo'] and self.can_resume(task):
                    return self.resume_here(task, data)
                return self.move_to(task, chosen, report['summary'])
            return self.settle(task, chosen, bool(data.get('worded')))
        fits = report.get('fits') if isinstance(report.get('fits'), list) else []
        data['candidates'] = [one for one in dict.fromkeys(map(number, fits)) if one in repos and not repos[one]['deck']]
        question = report.get('question') if isinstance(report.get('question'), str) else ''
        return self.ask(task, self.away(chosen) if chosen else question.strip()[:1000] or self.tr('Не понял, в каком репозитории делать эту задачу. Куда её направить?'), 'place')

    def away(self, repo):
        return self.tr('Это в {0}, а он на другом компьютере: там я пока не работаю. Где делать задачу?').replace('{0}', repo['name'])

    def settle(self, task, repo, fixed=False):
        """The repository is known: from here on it is an ordinary task in the queue."""
        data = {**task['data'], **({'fixed': True} if fixed else {})}
        if self.reroute(task, data, repo['id'], 'journey') and data.get('force'):
            self.tell(task, self.tr('В очереди: {0}' if self.crowd(task['project'], task['id']) else 'Беру в работу: {0}').replace('{0}', f"{repo['name']} · {task['title']}"), can_stop=True)

    def reroute(self, task, data, repo, stage, **more):
        """Back to the queue in one write, without what belongs to the earlier repository."""
        left = {name: value for name, value in data.items() if name not in LEFT_BEHIND}
        return self.store.move(task['id'], ('running', 'asks'), 'queued', repo=repo, stage=stage, started=None, data={**left, **more})

    def release(self, task):
        data = task['data']
        if data.get('tree'):
            self.abandon(task)  # Code put aside for a new plan is kept with the rest.
            places.release(self.store.one('repos', task['repo']), data['tree'], data['base'], self.runs.tree(task['id']), branch(task['id']), task['id'])

    # An agent at work found that the task belongs elsewhere.
    def neighbours(self, task):
        """The repositories an agent may send the task to; none once the owner has chosen."""
        repos = [] if task['data'].get('fixed') else self.repos_of(task['project'])
        repos = [r for r in repos if not r['own'] or r['settings']['ship']]
        return repos if len(repos) > 1 else []

    def can_resume(self, task):
        data = task['data']
        return not data.get('leaving') and data.get('tree') and Path(data['tree']).is_dir()

    def resume_here(self, task, data):
        stage = data.pop('resume_stage', task['stage'])
        data.pop('placement_reason', None)
        if data.get('replan_after_place'):
            data['fresh'] = data.pop('replan_after_place')
        data.update(question='', choice='', candidates=[], tried=[], fails=0, run=None)
        self.store.move(task['id'], (task['state'],), 'running', stage=stage, data=data)

    def move_to(self, task, goal, why):
        data = task['data']
        data.update(leaving=goal['id'], run=None)
        self.store.update('tasks', task['id'], data=data)
        self.finish_move(task, why)

    def finish_move(self, task, why=''):
        goal = self.store.one('repos', task['data']['leaving'])
        self.release(task)
        if goal['id'] == task['repo']:
            return self.settle(task, goal)
        if self.reroute(task, {**task['data'], 'moved': True}, goal['id'], 'journey'):
            self.tell(task, self.tr('Перенёс в {0}: {1}').replace('{0}', goal['name']).replace('{1}', why or task['title']), can_stop=True)

    def misplaced(self, task, report):
        """Moves the task by itself once; a second time, or where it cannot go, the owner decides. -> whether it was so."""
        data, repos = task['data'], {repo['id']: repo for repo in self.neighbours(task)}
        said = str(report.get('elsewhere') or '').strip().lower()
        goal = repos.get(number(said))
        if not repos or not goal and said != 'none' or goal and goal['id'] == task['repo']:
            return False
        why = str(report.get('elsewhere_why') or report['summary']).strip()[:500]
        written = task['stage'] in ('code_review', 'journey_review') or data.get('size_of_change') or data.get('aside')  # Code there is, in the tree or put aside, never moves by itself.
        if goal and not goal['deck'] and not data.get('moved') and not written:
            self.move_to(task, goal, why)
            return True
        data['candidates'] = [goal['id']] if goal and not goal['deck'] else []
        doubt = self.tr('Похоже, эта задача не для репозитория {0}. Куда её направить?').replace('{0}', repos[task['repo']]['name'])
        self.ask(task, self.away(goal) if goal and goal['deck'] else f'{why}\n{doubt}', 'place')
        return True

    # What the owner does on the card.
    def route(self, task, what, d):
        """place: into this repository; merge: these words belong to the earlier task; new: they do not;
        split: what was added becomes a task of its own."""
        choice = task['data'].get('choice') if task['state'] == 'asks' else ''
        if what == 'split':
            self.split(task, d.get('added'))
        elif what == 'place' and choice == 'place':
            self.place_in(task, d.get('repo'))
        elif what == 'merge' and choice == 'merge':
            self.merge(task)
        elif what == 'new' and choice == 'merge':
            self.apart(task, task['data'])
        else:
            raise ValueError(GONE)

    def place_in(self, task, identity):
        repo = next((repo for repo in self.repos_of(task['project']) if repo['id'] == identity and not repo['deck']), None)
        if repo is None or (repo['own'] and not repo['settings']['ship']):
            raise ValueError('Выберите репозиторий этого проекта на этом компьютере')
        old = task['data']
        stays = (task['stage'] != 'place' or old.get('resume_stage')) and repo['id'] == task['repo'] and self.can_resume(task)
        data = {**old, 'answers': [*old.get('answers', []), {'question': old.get('question', ''), 'answer': repo['name']}], 'fixed': True}
        if stays:  # It is already at work there: the same step again, without a way elsewhere.
            self.resume_here(task, data)
        else:
            if old.get('tree'):
                old['leaving'] = repo['id']
                self.store.update('tasks', task['id'], data=old)
            self.release(task)
            self.settle({**task, 'data': data}, repo)
        self.store.say(task['project'], 'owner', repo['name'], task['id'])

    def answered_where(self, task, data):
        """Words instead of a button: the place is looked for again with them, and what is found then is not doubted."""
        if task['data'].get('choice') == 'merge':
            return self.apart(task, data)
        if data.get('tree') and not data.get('leaving'):
            data.setdefault('resume_stage', task['stage'])
            data['replan_after_place'] = 'Пришло дополнение'
            return self.store.move(task['id'], ('asks',), 'running', stage='place', data={**data, 'worded': True})
        self.release(task)
        return self.reroute(task, data, task['repo'], 'place', worded=True)

    def merge(self, task):
        goal = self.store.one('tasks', task['data']['like'])
        if not takes(goal):
            raise ValueError('Задача уже закончена, дополнить её нельзя')
        self.add(goal, task['body'].strip() or task['title'], kept(task['data']), local=bool(task['data'].get('local')))
        # The card was only a question: it is kept for its number and shown nowhere.
        self.store.move(task['id'], ('asks',), 'cancelled', stage='merged', finished=self.clock())

    def apart(self, task, data):
        repo, stage = self.destination(task['project'], data)
        if stage == 'journey':
            return self.settle({**task, 'data': data}, repo)
        self.reroute(task, data, repo['id'], 'place')
        if stage == 'ask':
            self.ask(self.store.one('tasks', task['id']), self.tr('Добавьте репозитории'), 'place')

    def split(self, task, identity):
        """The button beside an addition. An open task is planned again without it; one being saved or over keeps its
        work as it is, and only remembers that this part has a task of its own."""
        data = task['data']
        found = next((one for one in data.get('added', []) if one['n'] == identity and not one.get('split')), None)
        if found is None:
            raise ValueError(GONE)
        title, local = titled({}, found['text']), bool(data.get('local'))
        if takes(task):
            return self.take_out(task, found, title, local=local)
        self.new_task(task['project'], title, found['text'], now=True, files=found['files'], local=local)
        self.store.update('tasks', task['id'], data={**data, 'added': [{**one, 'split': True} if one is found else one for one in data['added']]})
        return None
