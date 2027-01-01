"""Persistent Telegram links to conversation messages and ordered replies to project computers."""
import re
import time

TALK = 'project_talk'
HINT = 'Чтобы ответить, отправьте текст ответом на это сообщение.'


def parts(text, footer):
    budget = 4096 - len(footer.encode('utf-16-le')) // 2
    if budget < 2:
        raise ValueError('Telegram footer too long')
    start = used = 0
    for i, char in enumerate(text):
        width = 1 + (ord(char) > 65535)
        if used + width > budget:
            yield text[start:i] + footer
            start, used = i, 0
        used += width
    yield text[start:] + footer


class Talk:
    def migrate(self, db, row):
        match = re.fullmatch(r'(.+)\.m(\d+)', row['name'])
        if not match or row['status'] == 'answering':
            return False
        with db.connect() as conn:
            if row['status'] != 'pending':
                # Part -1 represents the entire old question, even when it would now be split.
                conn.execute("""INSERT OR IGNORE INTO project_talk(deck,mark,number,part,project,message_id,status,created)
                    VALUES(?,?,?,-1,?,?,?,?)""", (row['deck'], match[1], int(match[2]), row['project'],
                                                  row['message_id'], row['status'], row['created']))
            conn.execute('DELETE FROM project_questions WHERE id=?', (row['id'],))
        return True

    def conversation(self, c, db, deck, data):
        mark = data['mark']
        db.move_talk(deck, mark, data['talk_after'])
        for key in ('open_talk', 'talk'):
            for item in data.get(key, []):
                number = item['id']
                with db.connect() as conn:
                    old = conn.execute('SELECT 1 FROM project_talk WHERE deck=? AND mark=? AND number=? AND part=-1',
                                       (deck, mark, number)).fetchone()
                if not old:
                    footer = '\n\n' + self.where(item['project'], deck, talk=True) + '\n\n' + self.telegram.translate(HINT)
                    for index, text in enumerate(parts(item['text'], footer)):
                        row = db.claim_project(TALK, deck=deck, mark=mark, number=number, part=index, project=item['project'])
                        if row:
                            self.send(c, db, TALK, row, text, [])
                            db.talk_arrived()
                if key == 'talk':
                    db.move_talk(deck, mark, number)

    def queue_reply(self, c, message, text, row):
        mid = message['message_id']
        if not text.strip() or len(text) > 4000:
            return self.say(c, self.telegram.translate('Принимается только текст до 4000 символов.'), mid)
        source = f"{c['token'].split(':')[0]}:{c['chat_id']}:{mid}"
        target = 'm' + str(row['number']) if 'number' in row else 't' + str(row['task'])
        db = self.telegram.database()
        with self.telegram.lock:
            if self.telegram.config != c:
                return ''
            db.begin_projects(c.get('enabled_at', 0))
            with db.connect() as conn:
                if not conn.execute("""INSERT OR IGNORE INTO project_replies
                        VALUES(?,?,?,?,?,?,'new',?)""", (source, row['deck'], row['mark'] + '.' + target,
                                                         row['project'], mid, text, time.time())).rowcount:
                    return ''
        return self.flush(c, db)

    def flush(self, c, db):
        problem = ''
        with self.reply_lock:
            with db.connect() as conn:
                rows = conn.execute("SELECT * FROM project_replies WHERE status<>'done' ORDER BY rowid").fetchall()
            blocked = set()
            for row in rows:
                deck = row['deck']
                with self.telegram.lock:
                    if self.telegram.config != c:
                        break
                waiting = False
                if time.time() - row['created'] >= 86400:
                    said = self.telegram.translate('За сутки ответ не передан. Проверьте подключение и ответьте ещё раз.')
                else:
                    if deck not in blocked:
                        try:
                            self.send_reply(deck, {k: row[k] for k in ('address', 'source', 'text')})
                        except ValueError as error:
                            said = self.telegram.translate(str(error))
                        except Exception:
                            blocked.add(deck)
                        else:
                            said = self.telegram.translate('Ответ передан в переписку проекта.')
                    if deck in blocked:
                        waiting = True
                        if row['status'] == 'waiting':
                            continue
                        said = self.worded('Компьютер «{0}» сейчас недоступен. Ответ сохранён и будет передан, когда компьютер включится. Повторять не нужно.', self.names(deck))
                with db.connect() as conn:
                    changed = conn.execute("UPDATE project_replies SET status=?,text=? WHERE source=?",
                                           ('waiting' if waiting else 'done', row['text'] if waiting else '', row['source'])).rowcount
                if changed:
                    if row['project'] and not waiting:
                        said += '\n\n' + self.where(row['project'], deck)
                    problem = self.say(c, said, row['message_id']) or problem
        return problem
