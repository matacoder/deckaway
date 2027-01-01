"""Commit proposals, episode state and optional read-only investigations atomically."""
import json
import secrets

from .controller_folder import reserve

SCHEMA = """
CREATE TABLE IF NOT EXISTS watch_incidents(watcher INTEGER,incident TEXT,episode INTEGER,opened INTEGER,mark TEXT,
 PRIMARY KEY(watcher,incident,episode));
CREATE TABLE IF NOT EXISTS watch_requests(id INTEGER PRIMARY KEY,project INTEGER,heard INTEGER,position INTEGER,
 data TEXT,state TEXT,version INTEGER DEFAULT 1,UNIQUE(project,heard,position));
CREATE TABLE IF NOT EXISTS watch_notices(mark TEXT PRIMARY KEY,title TEXT);
CREATE TABLE IF NOT EXISTS watch_auto(mark TEXT PRIMARY KEY,project INTEGER,at REAL);
CREATE TABLE IF NOT EXISTS watchers(id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER REFERENCES projects(id),
 version INTEGER NOT NULL, due REAL NOT NULL, paused INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposals(id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER REFERENCES projects(id),
 watcher INTEGER, name TEXT, title TEXT, body TEXT, mark TEXT UNIQUE, created REAL);
CREATE TABLE IF NOT EXISTS watch_calls(project INTEGER, at REAL);
CREATE TABLE IF NOT EXISTS group_inbox(stream TEXT, seq INTEGER, text TEXT, received REAL NOT NULL, PRIMARY KEY(stream,seq));
CREATE INDEX IF NOT EXISTS inbox_age ON group_inbox(received);
CREATE TABLE IF NOT EXISTS gap_receipts(stream TEXT PRIMARY KEY, number INTEGER);
CREATE TABLE IF NOT EXISTS group_links(stream TEXT PRIMARY KEY, seen REAL, gap TEXT, last INTEGER, local_gap TEXT NOT NULL DEFAULT '');
"""


def decide(engine, d):
    with engine.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        p = db.execute('SELECT * FROM proposals WHERE project=? AND id=? AND mark=?',
                       (d['project'], d['id'], d['mark'])).fetchone()
        if not p:
            raise ValueError('Предложение изменилось. Обновите страницу.')
        if d['do'] == 'approve':
            enqueue(engine,db,p)
        db.execute('DELETE FROM proposals WHERE id=?', (p['id'],))


def enqueue(engine, db, p, automatic=False):
    repos = db.execute("SELECT id FROM repos WHERE project=? AND deck='' ORDER BY id", (p['project'],)).fetchall()
    repo = repos[0][0] if repos else reserve(db, p['project'])
    now = engine.clock()
    hold = json.loads(db.execute('SELECT settings FROM projects WHERE id=?', (p['project'],)).fetchone()[0]).get('hold', 120)
    data = {'watcher': {'id': p['watcher'], 'name': p['name']}}
    title, body = p['title'], p['body']
    if db.execute('SELECT 1 FROM watch_incidents WHERE mark=?',(p['mark'],)).fetchone():
        data.update(evidence=p['name']+'\n'+body)
        body = engine.tr('Разобрать причину сбоя')
    if automatic:
        data.update(needs_fix=True)
        db.execute('INSERT INTO watch_auto VALUES(?,?,?)',(p['mark'],p['project'],now))
    db.execute("""INSERT INTO tasks(project,repo,title,body,state,stage,start_after,created,data,origin)
                  VALUES(?,?,?,?,'queued',?,?,?,?,?)""",
               (p['project'], repo, title, body, 'place',
                now + hold, now, json.dumps(data), p['mark']))


def backlog(state):
    return bool(state.get('more') or state.get('buffer') or state.get('overflow'))


def retry_delay(state):
    failures = state.get('failures', 0)
    period = state['period']
    if state.get('outcome') == 'waiting':
        return period
    if failures:
        # Keep a broken minute watcher from exhausting the shared daily allowance.
        return max(period, min(14400, period * 2 ** min(failures, 8)))
    return 3 if backlog(state) else period


def finish(engine, row, state, offers):
    """Commit cursor, durable overflow and suggestions together, including after a retry."""
    now = engine.clock()
    with engine.lock, engine.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        project, wid = row['project'], row['id']
        if not db.execute('SELECT 1 FROM watchers WHERE id=? AND version=? AND paused=0', (wid,row['version'])).fetchone():
            return
        if json.loads(db.execute('SELECT settings FROM projects WHERE id=?',(project,)).fetchone()[0]).get('paused'):
            return
        save_offers(engine, db, project, wid, state, offers, now)
        if 'episodes' in state and not state.get('failures'):
            for incident, episode in state['episodes'].items():
                if episode < 0:
                    db.execute('UPDATE watch_incidents SET opened=0 WHERE watcher=? AND incident=? AND episode=? AND opened=1',
                               (wid,incident,-episode))
        if state.get('stream'):
            db.execute('DELETE FROM group_inbox WHERE stream=? AND seq<=?',(state['stream'],state.get('cursor') or 0))
        state['checked'] = now
        delay = retry_delay(state)
        db.execute('UPDATE watchers SET due=?,data=? WHERE id=?',(now+delay,json.dumps(state),wid))
    if state.get('failures') == 2:
        engine.notify(state['name']+' · '+engine.tr(state['error']), 'watch-'+str(wid))


def save_offers(engine, db, project, wid, state, offers, now):
    pending = db.execute('SELECT * FROM proposals WHERE watcher=?', (wid,)).fetchall()
    titles = {p['title']: p for p in pending}
    active = {p['title'] for p in db.execute("SELECT title,data FROM tasks WHERE project=? AND origin<>'' AND state IN ('queued','running','asks')", (project,))
              if json.loads(p['data']).get('watcher',{}).get('id') == wid}
    made = 0
    changed = False
    for i, item in enumerate(offers):
        title, body = item['title'], item['body']
        if title in active:
            continue
        old = titles.get(title)
        if old and body in old['body']:
            continue
        if old and len(old['body'])+len(body)<7998:
            db.execute('UPDATE proposals SET body=?,mark=? WHERE id=?',
                       (old['body']+'\n\n'+body,secrets.token_hex(16),old['id']))
        else:
            if made >= 3 or len(pending)+made>=20:
                state['overflow'] = offers[i:]
                break
            db.execute('INSERT INTO proposals(project,watcher,name,title,body,mark,created) VALUES(?,?,?,?,?,?,?)',
                       (project,wid,state['name'],title,body,secrets.token_hex(16),now))
            proposal = db.execute('SELECT * FROM proposals WHERE id=last_insert_rowid()').fetchone()
            for key in item.get('incidents', []):
                db.execute('INSERT OR REPLACE INTO watch_incidents VALUES(?,?,?,1,?)',
                           (wid,key,state['episodes'][key],proposal['mark']))
            if state.get('autorun') and db.execute('SELECT COUNT(*) FROM watch_auto WHERE project=? AND at>?',
                                                    (project,now-86400)).fetchone()[0] < 5:
                enqueue(engine,db,proposal,True)
                notice = engine.tr('В очереди')+' · '+title
                db.execute("INSERT INTO news(project,task,text,can_stop,pictures,at) VALUES(?,last_insert_rowid(),?,0,'[]',?)",
                           (project,notice,now))
                db.execute('INSERT INTO watch_notices VALUES(?,?)',(proposal['mark'],notice))
                db.execute('DELETE FROM proposals WHERE id=?',(proposal['id'],))
                changed = True
                made += 1
                continue
            db.execute('INSERT INTO watch_notices VALUES(?,?)',(proposal['mark'],title))
            made += 1
        changed = True
        titles[title] = db.execute('SELECT * FROM proposals WHERE watcher=? AND title=? ORDER BY id DESC',(wid,title)).fetchone()
    if changed:
        state['outcome'] = 'found'
    elif offers and not state.get('overflow'):
        state.update(outcome='repeat',answer='')
