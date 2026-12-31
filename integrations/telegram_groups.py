"""One durable subscription per watcher. An unanswered computer keeps its subscriptions."""
import json
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS watch_groups(bot TEXT, chat TEXT, title TEXT, PRIMARY KEY(bot,chat));
CREATE TABLE IF NOT EXISTS subscriptions(stream TEXT PRIMARY KEY, deck TEXT, bot TEXT, chat TEXT, gap TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS group_posts(seq INTEGER PRIMARY KEY AUTOINCREMENT, bot TEXT, chat TEXT, msg INTEGER,
 at REAL, text TEXT, UNIQUE(bot,chat,msg));
CREATE INDEX IF NOT EXISTS group_posts_chat ON group_posts(bot,chat,seq);
CREATE TABLE IF NOT EXISTS outgoing_gaps(number INTEGER PRIMARY KEY AUTOINCREMENT, stream TEXT UNIQUE, gap TEXT);
CREATE TABLE IF NOT EXISTS receipts(stream TEXT PRIMARY KEY, seq INTEGER);
"""


def identity(bot):
    number, _, _ = bot.config.get('token','').partition(':')
    return bot.database().watch_id() + '.' + (number if number.isdecimal() else '')


def groups(bot):
    if not bot.config.get('enabled'):
        return []
    key = identity(bot)
    with bot.database().connect() as db:
        return [dict(id=r['chat'],title=r['title'],bot=key,reads_all=bot.config.get('reads_all',False))
                for r in db.execute('SELECT * FROM watch_groups WHERE bot=? ORDER BY title',(key,))]


def record(bot, update):
    message = update.get('message') or {}
    chat = message.get('chat') or {}
    if chat.get('type') not in ('group','supergroup'):
        bot.database().offset(update['update_id']+1)
        return
    key, group = identity(bot), str(chat['id'])
    with bot.database().connect() as db:
        db.execute('INSERT OR REPLACE INTO watch_groups VALUES(?,?,?)',(key,group,chat.get('title') or group))
        if message.get('migrate_to_chat_id') or message.get('migrate_from_chat_id'):
            old, new = str(message.get('migrate_from_chat_id',group)),str(message.get('migrate_to_chat_id',group))
            db.execute('UPDATE subscriptions SET chat=? WHERE bot=? AND chat=?',(new,key,old))
            db.execute('UPDATE OR IGNORE group_posts SET chat=? WHERE bot=? AND chat=?',(new,key,old))
        if message.get('text') and db.execute('SELECT 1 FROM subscriptions WHERE bot=? AND chat=?',(key,group)).fetchone():
            db.execute('INSERT OR IGNORE INTO group_posts(bot,chat,msg,at,text) VALUES(?,?,?,?,?)',
                       (key,group,message['message_id'],message.get('date',time.time()),message['text'][:4096]))
        db.execute("INSERT OR REPLACE INTO metadata VALUES('telegram_offset',?)",(str(update['update_id']+1),))


def maintain(bot, now):
    key = identity(bot)
    with bot.database().connect() as db:
        before = db.execute("SELECT value FROM metadata WHERE key='group_poll'").fetchone()
        if before and now-float(before[0])>86400:
            db.execute('UPDATE subscriptions SET gap=? WHERE bot=?',(json.dumps({'from':float(before[0]),'to':now,'count':None}),key))
        db.execute("INSERT OR REPLACE INTO metadata VALUES('group_poll',?)",(str(now),))
        for group in db.execute('SELECT DISTINCT bot,chat FROM group_posts').fetchall():
            args = tuple(group)
            cut = db.execute('''SELECT MAX(seq) FROM group_posts WHERE bot=? AND chat=? AND (at<? OR seq<=
                (SELECT seq FROM group_posts WHERE bot=? AND chat=? ORDER BY seq DESC LIMIT 1 OFFSET 20000))''',
                (*args,now-604800,*args)).fetchone()[0]
            if cut is None:
                continue
            for sub in db.execute('SELECT * FROM subscriptions JOIN receipts USING(stream) WHERE bot=? AND chat=? AND seq<?',(*args,cut)).fetchall():
                n,a,b = db.execute('SELECT count(*),min(at),max(at) FROM group_posts WHERE bot=? AND chat=? AND seq>? AND seq<=?',(*args,sub['seq'],cut)).fetchone()
                if n:
                    prior = json.loads(sub['gap'] or '{}')
                    count = prior.get('count',0)
                    db.execute('UPDATE subscriptions SET gap=? WHERE stream=?',
                               (json.dumps({'count':None if count is None else count+n,'from':prior.get('from',a),'to':b}),sub['stream']))
            db.execute('DELETE FROM group_posts WHERE bot=? AND chat=? AND seq<=?',(*args,cut))


def deliver(bot, deck, data, send):
    key = identity(bot)
    wanted = {r['stream']:r for r in data['subscriptions'] if r['bot']==key}
    store = bot.database()
    with store.connect() as db:
        for row in db.execute('SELECT stream FROM subscriptions WHERE deck=?',(deck,)).fetchall():
            if row[0] not in wanted:
                db.execute('DELETE FROM subscriptions WHERE stream=?',(row[0],))
                db.execute('DELETE FROM outgoing_gaps WHERE stream=?',(row[0],))
                db.execute('DELETE FROM receipts WHERE stream=?',(row[0],))
    for stream,r in wanted.items():
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM watch_groups WHERE bot=? AND chat=?',(key,r['group'])).fetchone():
                continue
            db.execute('INSERT OR IGNORE INTO subscriptions(stream,deck,bot,chat) VALUES(?,?,?,?)',(stream,deck,key,r['group']))
            db.execute("INSERT OR IGNORE INTO receipts SELECT ?,COALESCE((SELECT seq FROM sqlite_sequence WHERE name='group_posts'),0)",(stream,))
            sub = db.execute('SELECT * FROM subscriptions JOIN receipts USING(stream) WHERE stream=? AND deck=? AND bot=?',(stream,deck,key)).fetchone()
            if not sub:
                continue
            rows = [dict(x) for x in db.execute('SELECT seq,text FROM group_posts WHERE bot=? AND chat=? AND seq>? ORDER BY seq LIMIT 10',(key,sub['chat'],sub['seq']))]
            # Freeze the report across retries. Further expiry accumulates separately.
            report = db.execute('SELECT number,gap FROM outgoing_gaps WHERE stream=?',(stream,)).fetchone()
            if not report and sub['gap']:
                number = db.execute('INSERT INTO outgoing_gaps(stream,gap) VALUES(?,?)',(stream,sub['gap'])).lastrowid
                report = (number,sub['gap'])
                db.execute("UPDATE subscriptions SET gap='' WHERE stream=?",(stream,))
            number, gap = report or (0,'')
        if send(deck,dict(stream=stream,bot=key,rows=rows,gap=gap,gap_number=number)).get('received')==stream:
            with store.connect() as db:
                if rows:
                    db.execute('UPDATE receipts SET seq=MAX(seq,?) WHERE stream=?',(rows[-1]['seq'],stream))
                if number:
                    db.execute('DELETE FROM outgoing_gaps WHERE stream=? AND number=?',(stream,number))


MAX_INBOX = 20000
MAX_AGE = 7 * 86400


def combined_gap(first, second):
    a, b = json.loads(first or '{}'), json.loads(second or '{}')
    if not a or not b:
        return a or b
    count = None if None in (a['count'], b['count']) else a['count'] + b['count']
    return {'count':count, 'from':min(a['from'], b['from']), 'to':max(a['to'], b['to'])}


def trim(db, stream, now, check_size=True):
    cutoff = now - MAX_AGE
    seq = -1
    if check_size:
        excess = db.execute('SELECT seq FROM group_inbox WHERE stream=? ORDER BY seq DESC LIMIT 1 OFFSET ?',
                            (stream, MAX_INBOX)).fetchone()
        if excess:
            seq = excess[0]
    where = ' WHERE stream=? AND (received<? OR seq<=?)'
    args = (stream, cutoff, seq)
    n, start, end = db.execute('SELECT count(*),min(received),max(received) FROM group_inbox'+where,args).fetchone()
    if n:
        old = db.execute('SELECT local_gap FROM group_links WHERE stream=?',(stream,)).fetchone()[0]
        gap = combined_gap(old, json.dumps({'count':n,'from':start,'to':end}))
        db.execute('UPDATE group_links SET local_gap=? WHERE stream=?',(json.dumps(gap),stream))
        db.execute('DELETE FROM group_inbox'+where,args)


def expire(engine, now, startup=False):
    # Also run while the bot is disconnected or the entire project is paused.
    with engine.lock, engine.store.connect() as db:
        if startup:
            streams = db.execute('SELECT DISTINCT stream FROM group_inbox').fetchall()
        else:
            streams = db.execute('SELECT DISTINCT stream FROM group_inbox WHERE received<?',(now-MAX_AGE,)).fetchall()
        for row in streams:
            trim(db, row[0], now, startup)


def receive(engine,d):
    stream = d['stream']
    with engine.lock, engine.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = next((r for r in engine.store.rows('SELECT id,data FROM watchers')
                    if r['data'].get('stream')==stream and r['data']['source'].get('bot')==d['bot']),None)
        if not row:
            raise ValueError('Telegram')
        first = db.execute("INSERT OR IGNORE INTO group_links(stream,seen,gap,last) VALUES(?,0,'',0)",(stream,)).rowcount
        if first:
            db.execute('UPDATE watchers SET due=? WHERE id=?',(engine.clock(),row['id']))
        now = engine.clock()
        for post in d['rows']:
            if db.execute('UPDATE group_links SET last=? WHERE stream=? AND last<?',(post['seq'],stream,post['seq'])).rowcount:
                db.execute('INSERT INTO group_inbox VALUES(?,?,?,?)',(stream,post['seq'],post['text'],now))
        if d['rows']:
            trim(db, stream, now)
        db.execute('UPDATE group_links SET seen=? WHERE stream=?',(now,stream))
        if d['gap']:
            # Acknowledging the card clears its text, never the delivery receipt.
            number = d['gap_number']
            prior = db.execute('SELECT number FROM gap_receipts WHERE stream=?',(stream,)).fetchone()
            if not prior or number > prior[0]:
                old = db.execute('SELECT gap FROM group_links WHERE stream=?',(stream,)).fetchone()[0]
                gap = combined_gap(old,d['gap'])
                db.execute('UPDATE group_links SET gap=? WHERE stream=?',(json.dumps(gap),stream))
                db.execute('INSERT OR REPLACE INTO gap_receipts VALUES(?,?)',(stream,number))
    return {'received':stream}
