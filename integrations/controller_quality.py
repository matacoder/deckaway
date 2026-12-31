"""Decisions about a particular attempt, committed together with the task's next step."""
import json


class Quality:
    def decide(self, task, stage, kind, reason=''):
        task.setdefault('decisions', []).append((stage, kind, reason or task['stage'], task['stage']))

    def transition(self, task, stage, data, asking=False):
        with self.store.connect() as db:
            changed = db.execute("UPDATE tasks SET stage=?, data=?, state=CASE WHEN ? THEN 'asks' ELSE state END "
                                 "WHERE id=? AND (state IN ('queued','running') OR (? AND state='asks'))",
                                 (stage, json.dumps(data, ensure_ascii=False), asking, task['id'], asking)).rowcount
            if changed:
                for decision in task.get('decisions', []):
                    self.record(db, task, *decision)
        task.pop('decisions', None)
        return changed

    def record(self, db, task, stage, kind, reason, by):
        row = db.execute("SELECT id,outcome,agent,local FROM runs WHERE task=? AND stage=? AND state IN ('ok','changes') ORDER BY id DESC LIMIT 1",
                         (task['id'], stage)).fetchone()
        if not row:
            return
        outcome = json.loads(row['outcome'])
        if not outcome:
            if kind == 'sent_back' and row['agent'] == 'local':
                self.mark_return(db, row, by)
            return
        source = db.execute('SELECT max(id) FROM runs WHERE task=? AND stage=?', (task['id'], by)).fetchone()[0]
        events = outcome['events']
        grade = outcome.get('grade')
        if any(e['run'] == source and e['kind'] == kind for e in events):
            return
        if kind in ('accepted', 'void') and grade:
            return
        if grade not in ('accepted', 'void', 'returned') and kind != 'refit':
            outcome.update(grade='returned' if kind == 'sent_back' else kind, reason=reason)
        if kind == 'sent_back' and outcome.get('grade') == 'returned' and row['agent'] == 'local':
            self.mark_return(db, row, by)
        events.append(dict(kind=kind, by=by, run=source, reason=reason, at=self.clock()))
        db.execute('UPDATE runs SET outcome=? WHERE id=?', (json.dumps(outcome), row['id']))

    def mark_return(self, db, row, by):
        local = self.blame(by, json.loads(row['local']))
        db.execute('UPDATE runs SET local=? WHERE id=?', (json.dumps(local), row['id']))

    def comparison(self, project):
        since = int(self.clock() // 86400 - 29) * 86400
        rows, tasks = {}, set()
        for run in self.store.rows("SELECT task,r.stage,agent,model,local,outcome,r.state,t.state AS task_state FROM runs r JOIN tasks t ON t.id=r.task "
                                   "WHERE t.project=? AND r.started>=? AND r.stage IN ('architecture','samples','build') "
                                   "AND outcome<>'{}' AND agent<>'code' ORDER BY r.id", project, since):
            tasks.add(run['task'])
            local = run['local']
            key = (run['stage'], run['agent'], run['model'], local.get('name', ''), local.get('computer', ''))
            row = rows.setdefault(key, dict(stage=key[0], agent=key[1], model=key[2], name=key[3], computer=key[4],
                                            accepted=0, notes=0, returned=0, void=0, unfinished=0))
            closed = run['task_state'] in ('done', 'failed', 'cancelled')
            ungraded = closed and run['state'] in ('ok', 'changes')
            row[run['outcome'].get('grade') or ('void' if ungraded else 'unfinished')] += 1
        return dict(since=since, tasks=len(tasks), rows=list(rows.values()))
