"""One inventory worker per computer. Only the owner can start preparation."""
import hashlib
import json
from pathlib import Path
import re
import threading
import time

from . import controller_windows as windows
from . import controller_finds_sources as source, controller_finds_model as model, controller_prepare as prep


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def matches(row, other):
    if row.get('github') and other.get('github'):
        return row['github'] == other['github']
    return bool(row.get('path') and row['path'] == other.get('path') or
                set(row.get('aliases', [])) & set(other.get('aliases', [])))


def active(row):
    return not row.get('hidden') and row['state'] != 'rejected' and not row['fork'] and not row['archived']


class Finds:
    def __init__(self, engine):
        self.engine, self.store = engine, engine.store
        self.lock = threading.RLock()
        self.running = set()
        self.queued = {}
        self.computer = lambda deck: self.engine.tr('Компьютер')
        self.root = self.gh = self.remote = None

    def state(self, project):
        rows = self.store.rows('SELECT data FROM find_state WHERE project=?', project)
        return rows[0]['data'] if rows else dict(settings={}, orgs=[], sources=[], known_orgs=[])

    def rows(self, project):
        return [dict(r['data'], id=r['id']) for r in self.store.rows('SELECT * FROM finds WHERE project=?', project)]

    def attached(self, project, sources=None):
        result = []
        for repo in self.engine.repos_of(project):
            if repo.get('own'):
                continue
            path, alias = repo['path'], ''
            if repo['deck']:
                if sources is not None:
                    try:
                        alias = self.remote(repo['deck'], path)
                        if alias is None:
                            sources.append(dict(name=self.computer(repo['deck']), action='', state='unavailable', count=0,
                                                note=self.engine.tr('Папка не найдена')))
                    except Exception:
                        sources.append(dict(name=self.computer(repo['deck']), state='temporary', count=0,
                                            note=self.engine.tr('Проверьте связь с компьютером проекта')))
                path = ''
            else:
                path = str(Path(path).resolve())
                alias = prep.origin(path)
            result.append(dict(id=repo['id'], name=repo['name'], about=repo['note'], path=path, github=repo['github'],
                               aliases=[alias] if alias else []))
        return result

    def connected(self, project, identity, deck, path):
        if not self.rows(project):
            return
        try:
            alias = self.remote(deck, path) if deck else prep.origin(path)
        except Exception:
            return  # The next scan retries an offline computer.
        repo = dict(path='' if deck else path, aliases=[alias] if alias else [])
        with self.lock:
            rows = self.rows(project)
            for row in rows:
                if matches(row, repo):
                    row['hidden'] = True
                    if row.get('github'):
                        self.store.update('repos', identity, github=row['github'])
            self.save(project, self.state(project), rows)

    def view(self, project):
        state = self.state(project)
        if not state.get('sources') and project not in self.running:
            return dict(state, running=False, finds=[], rejected=[])
        attached = self.attached(project)
        rows = [r for r in self.rows(project) if not any(matches(r, a) for a in attached)]
        fields = ('id', 'name', 'about', 'private', 'archived', 'fork', 'path', 'place', 'reason', 'sure', 'state')
        visible = [{k: r.get(k) for k in fields} for r in rows]
        return dict(state, running=project in self.running,
                    finds=[v for r, v in zip(rows, visible) if not r.get('hidden') and r['state'] != 'rejected'],
                    rejected=[v for v in visible if v['state'] == 'rejected'])

    def save(self, project, state, rows, message=None):
        pending = int(any(active(r) and r['state'] == 'new' for r in rows))
        now = self.engine.clock()
        with self.store.connect() as db:
            db.execute('INSERT OR REPLACE INTO find_state(project,data,pending) VALUES(?,?,?)', (project, json.dumps(state), pending))
            for row in rows:
                if row.get('id'):
                    db.execute('UPDATE finds SET data=? WHERE project=? AND id=?', (json.dumps(row), project, row['id']))
                else:
                    row['id'] = db.execute('INSERT INTO finds(project,data) VALUES(?,?)', (project, json.dumps(row))).lastrowid
            if message:
                db.execute('DELETE FROM news WHERE at<?', (now - 7*86400,))
                text, count = message
                db.execute("INSERT INTO messages(project,who,text,model_text,at) VALUES(?,'event',?,?,?)",
                           (project, text, f'Found repositories: {count}', now))
                db.execute("INSERT INTO news(project,task,text,can_stop,pictures,at) VALUES(?,0,?,0,'[]',?)", (project, text, now))

        if message:
            self.engine.notice({'id': f'find-{project}'}, text)

    def act(self, d):
        project = self.store.one('projects', d.get('project'))['id']
        action = d.get('do', 'scan')
        with self.lock:
            if project in self.running:
                if action != 'scan':
                    raise ValueError('Ищу репозитории…')
                self.queued[project] = dict(d)
                return self.view(project)
            state, rows = self.state(project), self.rows(project)
            if action == 'scan':
                state.update(manual=True, requested=str(d.get('org') or '')[:100], next=self.engine.clock(), attempts=0)
            elif action == 'settings':
                judge, private = d.get('judge'), d.get('private')
                if judge not in ('none', 'local', 'claude', 'codex') or type(private) is not bool:
                    raise ValueError('Проверьте настройки')
                orgs = [x.lower() for x in d.get('orgs', []) if isinstance(x, str) and re.fullmatch('[a-zA-Z0-9-]{1,39}', x)]
                state.update(settings=dict(judge=judge, private=private, daily=d.get('daily') is True),
                             orgs=sorted(set(orgs))[:30], next=self.engine.clock()+86400, manual=False, attempts=0)
            elif action in ('later', 'reject', 'restore', 'open'):
                for row in rows:
                    if action in ('later', 'open') and active(row):
                        row['state'] = 'later' if action == 'later' else 'new'
                    if action in ('reject', 'restore') and row['id'] == d.get('id'):
                        row['state'] = 'rejected' if action == 'reject' else 'new'
            else:
                raise ValueError('Проверьте настройки')
            self.save(project, state, rows)
            if action == 'scan':
                self.launch(project)
            return self.view(project)

    def launch(self, project):
        self.running.add(project)
        threading.Thread(target=self.worker, args=(project,), daemon=True).start()

    def loop(self):
        while True:
            try:
                for row in self.store.rows('SELECT * FROM find_state'):
                    state, project = row['data'], row['project']
                    if state.get('next', float('inf')) > self.engine.clock():
                        continue
                    if not state.get('manual') and not state.get('attempts') and not state['settings'].get('daily'):
                        continue
                    if not state.get('manual') and self.store.settings(self.store.one('projects', project))['paused']:
                        continue
                    with self.lock:
                        if project not in self.running and state == self.state(project):
                            self.launch(project)
            except Exception as error:
                print('Finds:', type(error).__name__, flush=True)
            time.sleep(30)

    serial = threading.Lock()

    def worker(self, project):
        with self.serial:
            try:
                self.scan(project)
            except Exception as error:
                print('Finds:', type(error).__name__, flush=True)
                state = self.state(project)
                note = self.engine.tr('Не удалось проверить, повторю позже')
                attempts = state.get('attempts', 0) + 1
                message = (note, 0) if state.get('manual') else None
                state.update(next=self.engine.clock()+900*2**min(4, attempts-1), manual=False, attempts=attempts,
                             sources=[dict(name='GitHub', action='github', count=0, state='temporary', note=note)])
                self.save(project, state, self.rows(project), message)
            finally:
                with self.lock:
                    self.running.discard(project)
                    if project in self.queued:
                        self.act(self.queued.pop(project))

    def scan(self, project):
        state, rows = self.state(project), self.rows(project)
        info = self.store.one('projects', project)
        tr, sources, inventory = self.engine.tr, [], {}
        attached = self.attached(project, sources)
        orgs = set(state['orgs'])
        known = set()
        state['sources'] = sources

        local, missed = [], set()
        roots = [self.root(), *(Path(a['path']).parent for a in attached if a['path'])]
        self.read(sources, 'folders', source.folders(roots, missed=missed), local.append, str(roots[0]))
        personal = {row['path'] for row in self.store.rows("SELECT path FROM repos WHERE own<>''")}
        paths = {str(p): prep.origin(p) for p in local if str(p) not in personal}
        add = self.inventory(sources, inventory, known, paths, attached)
        linked, refs = self.links(attached, inventory)
        requested = state.get('requested', '').lower()
        if requested and requested in known:
            orgs.add(requested)
            state['orgs'] = sorted(orgs)
        elif requested:
            sources.append(dict(name=requested, action='organization', state='unavailable', count=0, note=tr('Выберите организацию в настройках поиска')))
        for org in sorted(linked | orgs):
            self.read(sources, org, source.pages(self.gh, 'orgs/' + org + '/repos'), add)
        state['known_orgs'] = sorted(known)
        candidates = self.candidates(inventory, paths)
        context = fingerprint([state['settings'], sorted(orgs), attached, info['name']])
        todo = self.compare(rows, candidates, attached, linked, orgs, refs, context, sources, missed)
        self.evaluate(project, info, state, attached, todo)
        self.finish(project, state, rows, requested)

    def read(self, sources, name, iterator, consume, note=''):
        tr = self.engine.tr
        item = dict(name=name, state='checked', count=0, note=note)
        action = 'directory' if name == 'folders' and note else 'github'
        sources.append(item)
        try:
            for value in iterator:
                consume(value)
                item['count'] += 1
        except source.UnsafeRoot:
            item.update(action=action, state='unavailable', note=tr('Выберите папку проектов внутри домашней папки'))
        except PermissionError:
            item.update(action=action, state='unavailable', note=tr('Проверьте вход и доступ к организации в GitHub') if action == 'github' else tr('Проверьте права на папку'))
        except OverflowError:
            item.update(action=action, state='unavailable', note=tr('Достигнут предел обхода папок'))
        except Exception:
            item.update(action=action, state='temporary', note=tr('Не удалось проверить, повторю позже'))

    def inventory(self, sources, inventory, known, paths, attached):
        tr = self.engine.tr
        def add(value):
            r = source.metadata(value)
            inventory[r['name'].lower()] = r
            if r['organization']:
                known.add(r['name'].split('/')[0].lower())

        self.read(sources, 'github', source.pages(self.gh, 'user/repos'), add)
        if sources[-1]['state'] != 'unavailable':
            self.read(sources, 'GitHub · orgs', source.pages(self.gh, 'user/orgs'), lambda r: known.add(r['login'].lower()))
        aliases = {x for a in attached for x in a['aliases']} | (set(paths.values()) - {''})
        if any(s['name'] == 'github' and s['state'] == 'checked' for s in sources):
            for alias in aliases - inventory.keys():
                try:
                    value = source.api(self.gh, 'repos/' + prep.slug(alias))
                    add(value)
                    inventory[alias] = inventory[value['full_name'].lower()]
                except (PermissionError, ValueError):
                    continue
                except Exception:
                    sources.append(dict(name=alias, action='github', state='temporary', count=0, note=tr('Не удалось проверить, повторю позже')))
        return add

    def links(self, attached, inventory):
        linked, refs = set(), set()
        for a in attached:
            if a['path']:
                refs.update(source.references(a['path']))
            value = inventory.get(next(iter(a['aliases']), ''))
            if value:
                a.update(value)
                self.store.update('repos', a['id'], github=a['github'])
                if a['organization']:
                    linked.add(a['name'].split('/')[0].lower())
        return linked, refs

    @staticmethod
    def candidates(inventory, paths):
        candidates = {}
        for alias, item in inventory.items():
            r = candidates.setdefault(item['github'], dict(item, aliases=[], path='', place='github'))
            r['aliases'].append(alias)
        for path, alias in paths.items():
            item = inventory.get(alias, {})
            r = candidates.setdefault(item.get('github') or alias or path, dict(name=alias or Path(path).name, github='',
                about='', private=True, archived=False, fork=False, aliases=[alias] if alias else [], place='computer', path=''))
            if not r['path']:
                r.update(path=path, place='both' if item else 'computer')
        return candidates

    def compare(self, rows, candidates, attached, linked, orgs, refs, context, sources, missed):
        tr = self.engine.tr
        todo, seen = [], set()
        index = {}
        for previous in rows:
            for key in [previous.get('github'), previous.get('path'), *previous['aliases']]:
                if key:
                    index.setdefault(key, []).append(previous)
        for r in candidates.values():
            old = list({x['id']: x for key in [r['github'], r['path'], *r['aliases']]
                        for x in index.get(key, []) if matches(x, r)}.values())
            if any(matches(r, a) for a in attached):
                for x in old:
                    x['hidden'] = True
                continue
            org = r['name'].split('/')[0].lower()
            reasons = []
            if org in linked:
                reasons.append(tr('Та же организация, что у подключённых'))
            if org in orgs:
                reasons.append(tr('Организацию выбрал владелец'))
            if refs.intersection(r['aliases']):
                reasons.append(tr('Адрес упоминается в коде проекта'))
            r['signal'] = ' · '.join(reasons)
            # A temporary loss of GitHub access must not turn a fork into an ordinary offer.
            if old and not r['github']:
                for key in ('github', 'archived', 'fork', 'about'):
                    r[key] = old[0].get(key, r[key])
            stamp = fingerprint([context, r])
            if old:
                row = max(old, key=lambda x: x['state'] == 'rejected')
                for other in old:
                    if other is not row:
                        other.update(hidden=True, state='merged', aliases=[], github='', path='')
                r['aliases'] = sorted(set(row['aliases'] + r['aliases']))
                row.update(r)
            else:
                row = dict(r, state='new', notified=False)
                rows.append(row)
            seen.add(id(row))
            if row['state'] == 'rejected':
                continue
            if row.get('stamp') == stamp:
                row['hidden'] = not row.get('reason')
                continue
            row.update(reason=r['signal'], hidden=not reasons, sure='likely', stamp='', target=stamp)
            todo.append(row)
        checked = {s['name'] for s in sources if s['state'] == 'checked'}
        failed = {s['name'] for s in sources if s['state'] != 'checked'}
        for row in rows:
            if id(row) in seen or row['state'] == 'rejected':
                continue
            if row.get('path') and 'folders' not in checked:
                path = Path(row['path'])
                if not missed or any(folder == path or folder in path.parents for folder in missed):
                    continue
            if row.get('github'):
                owner = row['name'].partition('/')[0].lower()
                if owner in failed or owner not in checked and 'github' not in checked:
                    continue
            row['hidden'] = True
        return todo

    def evaluate(self, project, info, state, attached, todo):
        tr, sources = self.engine.tr, state['sources']
        for offset in range(0, len(todo), 40):
            batch = todo[offset:offset+40]
            try:
                answers = model.classify(self.engine, info, state['settings'], attached, batch)
            except Exception:
                sources.append(dict(name=state['settings'].get('judge'), state='temporary', count=offset, note=tr('Не удалось проверить, повторю позже')))
                break
            for i, row in enumerate(batch):
                yes, reason = answers.get(i, (True, ''))
                row.update(stamp=row['target'], sure='likely' if yes and row['signal'] else 'maybe',
                           reason=' · '.join(filter(None, [row['signal'], reason])), hidden=not (row['signal'] or reason))
            self.save(project, state, batch)

    def finish(self, project, state, rows, requested):
        tr, sources = self.engine.tr, state['sources']
        with self.lock:
            if project in self.queued and not self.queued[project].get('org'):
                self.queued.pop(project)
                state['manual'] = True
        retry = any(s['state'] == 'temporary' for s in sources)
        attempts = state.get('attempts', 0)+1 if retry else 0
        now = self.engine.clock()
        state.update(attempts=attempts, checked=now, next=now+(min(14400, 900*2**min(4, attempts-1)) if retry else 86400))
        new = [r for r in rows if active(r) and not r['notified']]
        message = None
        if state.get('manual') or (new and (not retry or attempts >= 3)):
            lines = [tr('Нашёл репозитории, которых нет в проекте') + f': {len(new)}' if new else tr('Новых репозиториев не нашёл')]
            lines.extend(f"{r['name']} — {r['about'] or tr('Описания нет')} · {r['reason']}" for r in new[:5])
            if len(new) > 5:
                lines.append('+' + str(len(new)-5))
            labels = {'folders': tr('На этом компьютере'), 'github': 'GitHub', 'GitHub · orgs': tr('Организации GitHub')}
            lines.extend(f"{labels.get(s['name'], s['name'])} · {s['count']} {s['note'] if s['state'] != 'checked' else ''}" for s in sources[:10])
            lines.append(tr('Видны только доступные программе репозитории GitHub. Список может быть неполным. Папки других компьютеров не просматриваются.'))
            lines.append(tr('Откройте проект в панели'))
            message = ('\n'.join(lines), len(new))
            for r in new:
                r['notified'] = True
        state.update(manual=False, requested=requested if retry else '')
        self.save(project, state, rows, message)

    def offer(self, project, identity):
        rows = [r for r in self.rows(project) if r['id'] == identity and active(r)]
        if rows and any(matches(rows[0], a) for a in self.attached(project)):
            raise ValueError('Этот репозиторий уже в проекте')
        if not rows:
            raise ValueError('Запись не найдена')
        row = rows[0]
        if row['path']:
            folder = Path(row['path'])
            if folder.resolve() != folder or not (folder / '.git').is_dir() or windows.linked(folder / '.git'):
                raise ValueError('Папка не найдена')
            alias = prep.origin(folder)
            if alias and alias not in row['aliases'] or not alias and row['aliases']:
                raise ValueError('Репозиторий изменился, повторите поиск')
            revision = prep.places.git(folder, 'rev-parse', '--verify', 'HEAD^{commit}').strip()
            raw = prep.places.git(folder, 'show', revision + ':.deckaway/project.json', check=False)
            texts, settings = prep.described(raw)
            settings['base'] = settings['base'] or prep.start(folder) or 'HEAD'
            name = ''
        else:
            remote = source.api(self.gh, 'repositories/' + row['github'])
            item = source.metadata(remote)
            if item['github'] != row['github'] or item['archived'] or item['fork']:
                raise ValueError('Репозиторий изменился, повторите поиск')
            name = item['name']
            folder, there = prep.place(self.root(), name)
            if there:
                raise ValueError('Репозиторий изменился, повторите поиск')
            commit = source.api(self.gh, 'repos/' + name + '/commits/HEAD')
            revision = commit['sha']
            if not re.fullmatch('[a-f0-9]{40}', revision):
                raise ValueError('GitHub не открыл этот репозиторий')
            file = self.gh('api', '-H', 'Accept: application/vnd.github.raw', f'repos/{name}/contents/.deckaway/project.json?ref={revision}')
            if file.returncode and '404' not in file.stderr:
                raise ValueError('GitHub не ответил, попробуйте ещё раз')
            texts, settings = prep.described('' if file.returncode else file.stdout)
            settings['base'] = settings['base'] or 'origin/' + remote['default_branch']
        result = dict(texts, repo=name, source=row['name'], folder=str(folder), path=row['path'], settings=settings, revision=revision, github=row['github'])
        return dict(result, fingerprint=fingerprint(result))
