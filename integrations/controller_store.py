"""What controllers keep: projects with their repositories, tasks, every run of every stage, and the conversation.

Everything a restart, an update or a change of model must not lose is here (`controllers.sqlite3`, 0600). The
history is the product: which agent did which stage of a task, what it said, how many times it was sent back.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from . import controller_windows as windows
from .controller_watch_store import SCHEMA as WATCH_SCHEMA

NEWS_SCHEMA = '''CREATE TABLE IF NOT EXISTS news (id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER NOT NULL REFERENCES projects(id),
    task INTEGER NOT NULL, text TEXT NOT NULL, can_stop INTEGER NOT NULL, pictures TEXT NOT NULL, at REAL NOT NULL);'''
SCHEMA = WATCH_SCHEMA + '''
CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, settings TEXT NOT NULL, created REAL NOT NULL,
    heard INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS repos (id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
    deck TEXT NOT NULL, path TEXT NOT NULL, note TEXT NOT NULL, settings TEXT NOT NULL, UNIQUE(project, deck, path));
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id),
    repo INTEGER NOT NULL REFERENCES repos(id), title TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL
    CHECK (state IN ('queued', 'running', 'asks', 'done', 'failed', 'cancelled')), stage TEXT NOT NULL, start_after REAL NOT NULL,
    created REAL NOT NULL, started REAL, finished REAL, notices TEXT NOT NULL DEFAULT '[]', data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS tasks_state ON tasks(project, state);
CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, task INTEGER NOT NULL REFERENCES tasks(id), stage TEXT NOT NULL,
    round INTEGER NOT NULL, agent TEXT NOT NULL, model TEXT NOT NULL, state TEXT NOT NULL
    CHECK (state IN ('running', 'ok', 'changes', 'failed', 'stopped', 'skipped')), started REAL NOT NULL, finished REAL, report TEXT NOT NULL,
    local TEXT NOT NULL DEFAULT '{}', outcome TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS runs_task ON runs(task);
CREATE INDEX IF NOT EXISTS runs_started ON runs(started);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id),
    who TEXT NOT NULL CHECK (who IN ('owner', 'controller', 'event')), text TEXT NOT NULL, task INTEGER, at REAL NOT NULL,
    files TEXT NOT NULL DEFAULT '[]', agent TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', asks TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS messages_project ON messages(project, id);
''' + NEWS_SCHEMA + '''
CREATE INDEX IF NOT EXISTS news_at ON news(at);
CREATE TABLE IF NOT EXISTS find_state (project INTEGER PRIMARY KEY REFERENCES projects(id), data TEXT NOT NULL, pending INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS finds (id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER REFERENCES projects(id), data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS finds_project ON finds(project);
CREATE TABLE IF NOT EXISTS facts (name TEXT PRIMARY KEY, value TEXT NOT NULL);
'''
# hours: local time, a task starts only inside them; together: assigned worktrees; per_hour: legacy only; hold: seconds
# between the notice "taking this" and the start, when the owner can still say no.
DEFAULTS = {'hours': [10, 23], 'per_hour': 1, 'together': 2, 'hold': 120, 'checks': '', 'paused': False, 'memory': ''}
NEWS_KEPT = 7 * 86400
JSON_FIELDS = ('settings', 'data', 'report', 'notices', 'files', 'local', 'pictures', 'outcome')
ADDED = (('repos', 'own', ''), ('messages', 'source', ''), ('repos', 'github', ''), ('messages', 'model_text', ''), ('tasks', 'origin', ''), ('messages', 'files', '[]'), ('messages', 'agent', ''), ('messages', 'model', ''), ('messages', 'asks', ''), ('runs', 'local', '{}'), ('runs', 'outcome', '{}'))


class Store:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if windows.linked(self.path):
            raise ValueError('The controllers database must not be a symlink')
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        self.path.chmod(0o600)
        with self.connect() as db:
            db.executescript(SCHEMA)
            if any(row['table'] == 'tasks' for row in db.execute('PRAGMA foreign_key_list(news)')):
                db.execute('BEGIN IMMEDIATE')
                seq = db.execute("SELECT COALESCE(MAX(seq),0) FROM sqlite_sequence WHERE name='news'").fetchone()[0]
                db.execute('ALTER TABLE news RENAME TO previous_news')
                db.execute(NEWS_SCHEMA)
                db.execute('INSERT INTO news SELECT * FROM previous_news')
                db.execute('DROP TABLE previous_news')
                db.execute("UPDATE sqlite_sequence SET seq=? WHERE name='news'", (seq,))
                db.execute('CREATE INDEX news_at ON news(at)')
                db.commit()
            # A database from an earlier version; an earlier panel, put back, goes on writing without these columns.
            for table, name, default in ADDED:
                if name not in {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS project_folder ON repos(project) WHERE own<>''")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS tasks_origin ON tasks(origin) WHERE origin<>''")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS messages_source ON messages(source) WHERE source<>''")
            # `heard`: the last message the conversation's model has dealt with; everything after it is new. Before the
            # column all that a word or a notice of the controller follows was dealt with. Both steps or neither: a
            # mark left at 0 would make tasks of the whole history again.
            if 'heard' not in {row['name'] for row in db.execute('PRAGMA table_info(projects)')}:
                db.execute('BEGIN IMMEDIATE')
                db.execute('ALTER TABLE projects ADD COLUMN heard INTEGER NOT NULL DEFAULT 0')
                db.execute("UPDATE projects SET heard=COALESCE((SELECT MAX(id) FROM messages WHERE project=projects.id AND who<>'owner'), 0)")
            # Tells this database from one made anew in its place, whose numbers begin again. Last: a write opens a
            # transaction, and the step above begins its own.
            db.execute("INSERT OR IGNORE INTO facts VALUES('mark', ?)", (secrets.token_hex(8),))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def rows(self, query, *values):
        with self.connect() as db:
            found = [dict(row) for row in db.execute(query, values)]
        for row in found:
            row.update({name: json.loads(row[name]) for name in JSON_FIELDS if name in row})
        return found

    def one(self, table, identity):
        found = self.rows(f'SELECT * FROM {table} WHERE id=?', identity)
        if not found:
            raise ValueError('Запись не найдена')
        return found[0]

    @staticmethod
    def written(values):
        return {name: json.dumps(value, ensure_ascii=False) if name in JSON_FIELDS else value for name, value in values.items()}

    def add(self, table, **values):
        if table == 'runs':
            values.setdefault('outcome', {'events': []})
        values = self.written(values)
        marks = ','.join('?' * len(values))
        with self.connect() as db:
            return db.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({marks})", tuple(values.values())).lastrowid

    def update(self, table, identity, **values):
        values = self.written(values)
        with self.connect() as db:
            db.execute(f"UPDATE {table} SET {','.join(f'{name}=?' for name in values)} WHERE id=?", (*values.values(), identity))

    def move(self, task, states, state, **values):
        """Changes a task's state only from one of `states`: a cancel and the engine never overwrite each other. What
        goes with the new state is in the same write: a stop in between leaves no task half moved."""
        values, marks = self.written(values), ','.join('?' * len(states))
        names = ''.join(f', {name}=?' for name in values)
        with self.connect() as db:
            return db.execute(f'UPDATE tasks SET state=?{names} WHERE id=? AND state IN ({marks})',
                              (state, *values.values(), task, *states)).rowcount == 1

    def settings(self, project):
        return {**DEFAULTS, **project['settings']}

    def say(self, project, who, text, task=None, files=(), agent='', model='', asks='', source=''):
        """`agent` and `model`: who gave this answer; empty for the owner and for the program's own words.
        `asks`: a question to the owner, as the number of the last message its author had read."""
        return self.add('messages', project=project, who=who, text=text, task=task, at=self.clock(), files=list(files), agent=agent, model=model, asks=asks, source=source)

    def answered(self, project, heard, text, agent='', model='', waits=False, watch=()):
        """A restart must see both the answer and its position, or neither."""
        with self.connect() as db:
            db.execute('UPDATE projects SET heard=? WHERE id=?', (heard, project))
            for position, action in enumerate(watch):
                db.execute("INSERT OR IGNORE INTO watch_requests(project,heard,position,data,state) VALUES(?,?,?,?,'pending')",
                           (project, heard, position, json.dumps(action)))
            if text:
                db.execute("""INSERT INTO messages(project,who,text,at,agent,model,asks)
                    VALUES(?,'controller',?,?,?,?,?)""", (project, text, self.clock(), agent, model, str(heard) if waits else ''))

    def report(self, project, task, text, can_stop, pictures):
        """News for the computer that has the bot; it comes for them itself (`controller_outbox.py`)."""
        with self.connect() as db:
            db.execute('DELETE FROM news WHERE at<?', (self.clock() - NEWS_KEPT,))
        return self.add('news', project=project, task=task, text=text, can_stop=int(can_stop), pictures=pictures, at=self.clock())

    def mark(self):
        return self.rows("SELECT value FROM facts WHERE name='mark'")[0]['value']
