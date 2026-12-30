"""Files the owner attaches to a project's conversation or to an answer; they live on the project's own computer.

Until they are sent they lie among the uploads and leave with them after seven days. A sent message keeps its files
for good in `controller/files/<message>`: a task may wait in the queue for longer than that. The model of the
conversation is told names only; the agents of a task get the paths.
"""
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from .controller_rules import clean

MOST = 10
STORED = re.compile(r'[0-9a-f]{32}(?:\.(?:png|jpg|webp|gif)|--[A-Za-z0-9_.-]{1,100})')  # As `attachment_name` in panel.py makes them.


def titled(name):
    """The owner's own name of a file on one line: it is quoted to agents and shown on the page."""
    name = ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', name).split()) if isinstance(name, str) else ''
    if not name or len(name) > 255 or '/' in name or '\\' in name:
        raise ValueError('неверное имя файла')
    return name


def worded(value, limit, name, files):
    """The text of a message, which may be empty only beside files."""
    empty = not value.strip() if isinstance(value, str) else value is None
    return '' if files and empty else clean(value, limit, name)


def numbered(messages):
    """The files of a conversation by the numbers its model knows them by."""
    kept = [{'name': file['name'], 'file': f"{message['id']}/{file['file']}"} for message in messages for file in message['files']]
    return dict(enumerate(kept, 1))


def asked(item, files):
    """The files a new task names, each once; a number that does not exist is nothing."""
    numbers = item.get('files') if isinstance(item.get('files'), list) else []
    found = [int(number) for value in numbers for number in re.findall(r'\d{1,6}', str(value))[:1]]
    return [files[number] for number in dict.fromkeys(found) if number in files]


def kept(data):
    """Every file of a task once: of the request, the answers and the additions. Each keeps its own list, so an
    addition taken out of a task takes its files along."""
    rows = [*data.get('files', []), *(file for added in data.get('added', []) for file in added['files'])]
    return list({file['file']: file for file in rows}.values())


class Files:
    def drafts(self, project):
        """Where files not yet sent lie. A session's name has no dot, so this is never a session's folder."""
        if not re.fullmatch(r'\d{1,12}', str(project)):
            raise ValueError('Запись не найдена')
        return self.runs.directory.parent / 'uploads' / f"project.{self.store.one('projects', int(project))['id']}"

    def received(self, project, attachments):
        """What a message brings, checked as a whole before anything is written: its files and where they lie."""
        attachments = [] if attachments is None else attachments
        if not isinstance(attachments, list) or len(attachments) > MOST:
            raise ValueError('можно приложить до 10 файлов')
        folder, files = self.drafts(project), []
        for item in attachments:
            stored = item.get('attachment') if isinstance(item, dict) else None
            if not isinstance(stored, str) or not STORED.fullmatch(stored) or stored in [file['file'] for file in files]:
                raise ValueError('неверное вложение')
            if folder.is_symlink() or (folder / stored).is_symlink() or not (folder / stored).is_file():
                raise ValueError('файл не найден; приложите его заново')
            files.append({'name': titled(item.get('name')), 'file': stored})
        return files

    def discard(self, d):
        for file in self.received(d.get('project'), d.get('attachments')):
            (self.drafts(d.get('project')) / file['file']).unlink()

    def say_with(self, project, text, files, task=None):
        """Writes the owner's message once its files are safe; the drafts stay, so a send cut off can be repeated."""
        def said():
            return self.store.say(project, 'owner', text, task, files)
        if not files:
            return said()
        kept, drafts = self.runs.directory / 'files', self.drafts(project)
        made = kept / f'.new-{uuid4().hex}'
        try:
            kept.mkdir(parents=True, mode=0o700, exist_ok=True)
            made.mkdir(mode=0o700)
            for file in files:
                try:
                    os.link(drafts / file['file'], made / file['file'])
                except OSError:  # Another disk, or one without links.
                    shutil.copyfile(drafts / file['file'], made / file['file'])
                    (made / file['file']).chmod(0o600)
            message = said()
        except OSError:
            shutil.rmtree(made, ignore_errors=True)
            raise ValueError('Не удалось сохранить файлы') from None
        except BaseException:
            shutil.rmtree(made, ignore_errors=True)
            raise
        made.rename(kept / str(message))
        return message

    def paths(self, data):
        """[(name, path)] of what a task was given."""
        return [(file['name'], self.runs.directory / 'files' / file['file']) for file in kept(data)]

    def begin_tasks(self, project, repos, messages, items):
        """Tasks out of a conversation. What the owner attached and no task has yet goes to every new one: an extra
        file is safer than a lost one. It is written with the task, before anything can start."""
        here, wanted = {repo['name']: repo['id'] for repo in repos if not repo['deck']}, []
        for item in items[:10]:
            if isinstance(item, dict) and str(item.get('title') or '').strip():
                repo = here.get(item.get('repo')) or (next(iter(here.values())) if len(here) == 1 else None)
                if repo is None:
                    self.store.say(project['id'], 'controller', self.tr('Не понял, в каком репозитории делать: {0}').replace('{0}', str(item['title'])[:200]))
                    continue
                wanted.append((repo, item))
        files = numbered(messages)
        named = [asked(item, files) for _, item in wanted]
        rows = self.store.rows('SELECT data FROM tasks WHERE project=?', project['id'])
        taken = {file['file'] for given in (*named, *(kept(row['data']) for row in rows)) for file in given}
        rest = [file for file in files.values() if file['file'] not in taken]
        for (repo, item), own in zip(wanted, named):
            self.add_task(project['id'], repo, str(item['title'])[:200], item.get('body') or '', ''.join(re.findall(r'\d', str(item.get('card') or '')))[:12],
                          now=item.get('queue') is not True, files=[*own, *rest], local=item.get('local') is True)


def folders(paths):
    return sorted({str(Path(path).parent) for _, path in paths})
