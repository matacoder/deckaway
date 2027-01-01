"""Small durable outbox, separate from panel settings and agent session history."""
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
from contextlib import contextmanager


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if self.path.is_symlink():
            raise ValueError("Integration database must not be a symlink")
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS questions (
                    id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, session TEXT NOT NULL,
                    payload TEXT NOT NULL, message_id INTEGER, status TEXT NOT NULL,
                    created REAL NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS question_open ON questions(fingerprint)
                    WHERE status IN ('pending', 'sent', 'answering');
                CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS prompt_replies (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS notices (
                    message_id INTEGER PRIMARY KEY, deck TEXT NOT NULL, session TEXT NOT NULL,
                    session_created INTEGER NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS decision_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL UNIQUE, deck TEXT NOT NULL,
                    decision TEXT NOT NULL, options TEXT NOT NULL, shown TEXT NOT NULL, message_id INTEGER,
                    status TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS project_questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, deck TEXT NOT NULL, name TEXT NOT NULL,
                    project TEXT NOT NULL, task TEXT NOT NULL, actions TEXT NOT NULL, free INTEGER NOT NULL,
                    message_id INTEGER, status TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
                    UNIQUE(deck, name));
                CREATE INDEX IF NOT EXISTS project_questions_message ON project_questions(message_id);
                CREATE TABLE IF NOT EXISTS project_news (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, deck TEXT NOT NULL, mark TEXT NOT NULL, news INTEGER NOT NULL,
                    task INTEGER NOT NULL, pictured INTEGER NOT NULL DEFAULT 0,
                    message_id INTEGER, status TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
                    UNIQUE(deck, mark, news));
                CREATE TABLE IF NOT EXISTS project_talk (
                    id INTEGER PRIMARY KEY, deck TEXT NOT NULL, mark TEXT NOT NULL, number INTEGER NOT NULL,
                    part INTEGER NOT NULL, project TEXT NOT NULL, message_id INTEGER, status TEXT NOT NULL,
                    tries INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, UNIQUE(deck,mark,number,part));
                CREATE INDEX IF NOT EXISTS talk_message ON project_talk(message_id);
                CREATE INDEX IF NOT EXISTS news_message ON project_news(message_id);
                CREATE TABLE IF NOT EXISTS project_talk_cursors (deck TEXT PRIMARY KEY, mark TEXT, number INTEGER);
                CREATE TABLE IF NOT EXISTS project_replies (
                    source TEXT PRIMARY KEY, deck TEXT, address TEXT, project TEXT, message_id INTEGER,
                    text TEXT, status TEXT, created REAL);
                CREATE TABLE IF NOT EXISTS project_cursors (deck TEXT PRIMARY KEY, mark TEXT NOT NULL, news INTEGER NOT NULL);
            ''')
            if 'project' not in {r['name'] for r in db.execute('PRAGMA table_info(project_news)')}:
                db.execute("ALTER TABLE project_news ADD COLUMN project TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE project_talk SET status='uncertain' WHERE status='sending'")
            from .telegram_groups import SCHEMA
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO metadata VALUES('watch_id',?)",(secrets.token_hex(16),))
            # Never replay an answer after a crash between terminal input and acknowledgement.
            db.execute("UPDATE questions SET status='uncertain' WHERE status IN ('answering','sending')")
            db.execute("UPDATE prompt_replies SET status='uncertain' WHERE status='answering'")
            db.execute("UPDATE decision_messages SET status='uncertain' WHERE status IN ('answering','sending')")
            db.execute("UPDATE project_questions SET status='uncertain' WHERE status='sending'")
            db.execute("UPDATE project_news SET status='uncertain' WHERE status='sending'")
            # Unlike the ones above: the project's computer takes an answer to one question only once.
            db.execute("UPDATE project_questions SET status='sent' WHERE status='answering'")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def watch_id(self):
        with self.connect() as db:
            return db.execute("SELECT value FROM metadata WHERE key='watch_id'").fetchone()[0]

    def remember(self, question):
        with self.connect() as db:
            row = db.execute("SELECT * FROM questions WHERE fingerprint=? AND status!='retired' ORDER BY created DESC LIMIT 1",
                             (question.fingerprint,)).fetchone()
            if row:
                return dict(row)
            identity = secrets.token_hex(12)
            db.execute("INSERT INTO questions VALUES(?,?,?,?,NULL,'pending',?)",
                       (identity, question.fingerprint, question.session,
                        json.dumps(question.__dict__, ensure_ascii=False), time.time()))
            return dict(db.execute("SELECT * FROM questions WHERE id=?", (identity,)).fetchone())

    def get(self, identity):
        with self.connect() as db:
            row = db.execute("SELECT * FROM questions WHERE id=?", (identity,)).fetchone()
            return dict(row) if row else None

    def by_message(self, message_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM questions WHERE message_id=? ORDER BY created DESC LIMIT 1", (message_id,)).fetchone()
            return dict(row) if row else None

    def claim(self, identity):
        with self.connect() as db:
            return db.execute("UPDATE questions SET status='answering' WHERE id=? AND status='sent'",
                              (identity,)).rowcount == 1

    def claim_delivery(self, identity):
        with self.connect() as db:
            return db.execute("UPDATE questions SET status='sending' WHERE id=? AND status='pending'",
                              (identity,)).rowcount == 1

    def uncertain_delivery(self):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM questions WHERE status='uncertain' AND message_id IS NULL LIMIT 1").fetchone() is not None

    def claim_prompt(self, identity):
        with self.connect() as db:
            return db.execute("INSERT OR IGNORE INTO prompt_replies VALUES(?,'answering')", (identity,)).rowcount == 1

    def prompt_status(self, identity, status):
        with self.connect() as db:
            db.execute("UPDATE prompt_replies SET status=? WHERE id=?", (status, identity))

    def set_status(self, identity, status, message_id=None):
        with self.connect() as db:
            db.execute("UPDATE questions SET status=?, message_id=COALESCE(?,message_id) WHERE id=?",
                       (status, message_id, identity))

    def pending(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM questions WHERE status IN ('pending','sent')")]

    def expire(self, fingerprints, present=None):
        # An answered/closed row retires as soon as its prompt is absent from the current scan,
        # so an identical prompt that reappears later is delivered again.
        present = fingerprints if present is None else present
        stale = []
        with self.connect() as db:
            for row in db.execute("SELECT * FROM questions WHERE status IN ('pending','sent')"):
                if row['fingerprint'] not in fingerprints:
                    stale.append(dict(row))
            db.executemany("UPDATE questions SET status='expired' WHERE id=?", [(r['id'],) for r in stale])
            rows = db.execute("SELECT id,fingerprint FROM questions WHERE status IN ('answered','expired','uncertain')").fetchall()
            db.executemany("UPDATE questions SET status='retired' WHERE id=?",
                           [(r['id'],) for r in rows if r['fingerprint'] not in present])
            db.execute("DELETE FROM questions WHERE created < ? AND status NOT IN ('pending','sent','sending','uncertain')",
                       (time.time() - 7 * 86400,))
        return stale

    def notice(self, message_id, deck, session, session_created):
        """Remembers which session a "finished" message is about, so a reply to it reaches that session."""
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO notices VALUES(?,?,?,?,?)",
                       (message_id, deck, session, session_created, time.time()))
            db.execute("DELETE FROM notices WHERE created < ?", (time.time() - 7 * 86400,))

    def notice_by_message(self, message_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM notices WHERE message_id=?", (message_id,)).fetchone()
            return dict(row) if row else None

    def offset(self, value=None):
        with self.connect() as db:
            if value is not None:
                db.execute("INSERT OR REPLACE INTO metadata VALUES('telegram_offset',?)", (str(value),))
            row = db.execute("SELECT value FROM metadata WHERE key='telegram_offset'").fetchone()
            return int(row[0]) if row else 0

    def decision_rows(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM decision_messages")]

    def decision_row(self, key, value):
        """A filed decision's message by `id`, `ref` (computer/decision) or `message_id`."""
        assert key in ('id', 'ref', 'message_id')
        with self.connect() as db:
            row = db.execute(f"SELECT * FROM decision_messages WHERE {key}=?", (value,)).fetchone()
            return dict(row) if row else None

    def claim_decision(self, ref, deck, decision, options, shown):
        """A row in 'sending' before the message goes, so a crash never sends it twice."""
        with self.connect() as db:
            return db.execute("INSERT OR IGNORE INTO decision_messages(ref,deck,decision,options,shown,status,created) "
                              "VALUES(?,?,?,?,?,'sending',?)",
                              (ref, deck, decision, json.dumps(options, ensure_ascii=False), shown, time.time())).rowcount == 1

    def decision_status(self, ref, status, before=None, **fields):
        """Moves a row to status (only from `before` when given) -> whether it moved."""
        sets = ''.join(f', {name}=?' for name in fields if name in ('message_id', 'shown', 'options'))
        args = [status, *(fields[name] for name in fields if name in ('message_id', 'shown', 'options')), ref]
        where = 'ref=?' + (' AND status=?' if before else '')
        with self.connect() as db:
            return db.execute(f"UPDATE decision_messages SET status=?{sets} WHERE {where}",
                              args + ([before] if before else [])).rowcount == 1

    def forget_decision(self, ref):
        with self.connect() as db:
            db.execute("DELETE FROM decision_messages WHERE ref=?", (ref,))

    # Questions and news of projects (telegram_projects.py).
    def project_questions(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM project_questions ORDER BY id")]

    def project_row(self, table, key, value):
        assert table in ('project_questions', 'project_news', 'project_talk') and key in ('id', 'message_id')
        with self.connect() as db:
            row = db.execute(f"SELECT * FROM {table} WHERE {key}=?", (value,)).fetchone()
            return dict(row) if row else None

    def claim_project(self, table, **values):
        """The row in 'sending' before its message goes, when it is new or was clearly refused; None otherwise."""
        known = {'project_talk': ('deck', 'mark', 'number', 'part'), 'project_questions': ('deck', 'name'), 'project_news': ('deck', 'mark', 'news')}[table]
        assert set(values) <= {'deck', 'name', 'project', 'task', 'actions', 'free', 'mark', 'news', 'number', 'part'}
        where = ' AND '.join(f'{name}=?' for name in known)
        with self.connect() as db:
            claimed = db.execute(f"INSERT INTO {table}({','.join(values)},status,created) VALUES({','.join('?' * len(values))},'sending',?) "
                                 f"ON CONFLICT({','.join(known)}) DO UPDATE SET status='sending' WHERE status='pending'",
                                 (*values.values(), time.time())).rowcount == 1
            row = db.execute(f"SELECT * FROM {table} WHERE {where}", [values[name] for name in known]).fetchone()
            return dict(row) if claimed else None

    def project_status(self, table, identity, status, before=None, **fields):
        """Moves a row to status (only from `before` when given) -> whether it moved."""
        assert table in ('project_questions', 'project_news', 'project_talk') and set(fields) <= {'message_id', 'tries', 'pictured'}
        sets = ''.join(f', {name}=?' for name in fields)
        with self.connect() as db:
            return db.execute(f"UPDATE {table} SET status=?{sets} WHERE id=?" + (' AND status=?' if before else ''),
                              (status, *fields.values(), identity, *([before] if before else []))).rowcount == 1

    def forget_project_question(self, identity):
        with self.connect() as db:
            db.execute("DELETE FROM project_questions WHERE id=?", (identity,))

    def talk_arrived(self):
        with self.connect() as db:
            db.execute("UPDATE project_talk SET status='settled' WHERE status IN ('uncertain','refused')")

    def news_arrived(self):
        """One went through: what is not known of earlier ones, or was refused, is no longer a warning."""
        with self.connect() as db:
            db.execute("UPDATE project_news SET status='settled' WHERE status IN ('uncertain','refused')")
            db.execute("DELETE FROM project_news WHERE created<? AND status='settled'", (time.time() - 7 * 86400,))

    def project_troubles(self):
        """Which of 'uncertain' and 'refused' messages of projects there are."""
        with self.connect() as db:
            return {row[0] for table in ('project_questions', 'project_news', 'project_talk')
                    for row in db.execute(f"SELECT DISTINCT status FROM {table} WHERE status IN ('uncertain','refused')")}

    def project_cursors(self):
        """{computer: (mark of its database, number of the last news dealt with)}"""
        with self.connect() as db:
            return {row['deck']: (row['mark'], row['news']) for row in db.execute("SELECT * FROM project_cursors")}

    def scan_cursors(self):
        with self.connect() as db:
            return {r['deck']: (r['mark'], r['news'], r['number']) for r in db.execute("""
                SELECT c.*, COALESCE(t.number,-1) AS number FROM project_cursors c
                LEFT JOIN project_talk_cursors t ON t.deck=c.deck AND t.mark=c.mark""")}

    def move_talk(self, deck, mark, number):
        with self.connect() as db:
            db.execute("""INSERT INTO project_talk_cursors VALUES(?,?,?) ON CONFLICT(deck)
                DO UPDATE SET mark=excluded.mark,number=excluded.number
                WHERE mark<>excluded.mark OR number<excluded.number""", (deck, mark, number))

    def move_project_cursor(self, deck, mark, news):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO project_cursors VALUES(?,?,?)", (deck, mark, news))

    def begin_projects(self, since):
        """Forgets the cursors kept before Telegram was last switched on, at `since`: every computer is asked as for the first time."""
        with self.connect() as db:
            row = db.execute("SELECT value FROM metadata WHERE key='projects_since'").fetchone()
            if (row['value'] if row else '0') != str(since):
                db.execute("DELETE FROM project_cursors")
                db.execute("DELETE FROM project_talk_cursors")
                db.execute("DELETE FROM project_replies")
                db.execute("INSERT OR REPLACE INTO metadata VALUES('projects_since',?)", (str(since),))

    def forget_project_cursors(self, decks):
        with self.connect() as db:
            for table in ('project_cursors', 'project_talk_cursors', 'project_talk', 'project_replies', 'project_news'):
                db.executemany(f"DELETE FROM {table} WHERE deck=?", [(deck,) for deck in decks])

    def reset(self):
        with self.connect() as db:
            for table in ('project_questions', 'project_news', 'project_cursors', 'project_talk', 'project_talk_cursors', 'project_replies'):
                db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM decision_messages")
            db.execute("UPDATE questions SET status='retired'")
            db.execute("DELETE FROM notices")
            db.execute("DELETE FROM metadata WHERE key='telegram_offset'")
