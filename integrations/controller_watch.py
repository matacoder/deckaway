"""Periodic project watchers. Slow reads and model calls never hold the controller lock."""
import json
import secrets
import threading
import time

from . import telegram_groups, monitoring, controller_watch_requests as requests
from .vault import Vault
from . import controller_sources as sources, controller_watch_model as model, controller_watch_store as storage

FIELDS = {'telegram':'group','log':'path','talk':'session','folder':'path','site':'url'}
SOURCE_ERROR = 'Проверьте адрес и доступ к источнику'
LOCAL_ERROR = 'Локальная модель занята или недоступна'
CLOUD_ERROR = 'Проверьте доступ к облачной модели и лимиты'
INVALID = 'Модель не смогла разобрать данные'
FULL = 'Разберите предложения в очереди'


def same_source(a, b):
    def identity(w):
        return w['kind'], {k:v for k,v in w['source'].items() if k != 'title'}
    return identity(a) == identity(b)


class Watch:
    def __init__(self, engine, vault=None):
        self.engine, self.store = engine, engine.store
        self.vault = vault or Vault(str(self.store.path.parent / 'vault.json'))
        self.running = set()
        self.sweep = 0
        self.talk = lambda source: None
        self.private_roots = lambda: ()

    def start(self):
        threading.Thread(target=self.loop,daemon=True,name='controller-watch').start()

    def loop(self):
        while True:
            try:
                self.schedule()
            except Exception as error:
                print('Watch:',type(error).__name__,flush=True)
            time.sleep(3)

    def schedule(self):
        for notice in self.store.rows('SELECT * FROM watch_notices LIMIT 10'):
            try:
                self.engine.notify(notice['title'], 'proposal-'+notice['mark'])
            except Exception:
                continue  # Keep the notice for retry without delaying unrelated checks.
            with self.store.connect() as db:
                db.execute('DELETE FROM watch_notices WHERE mark=?',(notice['mark'],))
        for request in self.store.rows("SELECT * FROM watch_requests WHERE state='pending' ORDER BY id LIMIT 1"):
            try:
                requests.perform(self,request)
            except Exception:
                with self.store.connect() as db:
                    db.execute("UPDATE watch_requests SET state='failed',version=version+1 WHERE id=? AND state='pending'",
                               (request['id'],))
        now = self.engine.clock()
        if now >= self.sweep:
            telegram_groups.expire(self.engine, now, startup=self.sweep == 0)
            self.sweep = now + 60
        rows = self.store.rows('SELECT * FROM watchers WHERE paused=0 AND due<=? ORDER BY due,id',self.engine.clock())
        for row in sorted(rows,key=lambda r:r['data']['model']['where']!='local'):
            with self.engine.lock:
                if len(self.running)>=2:
                    return
                current = self.store.rows('SELECT version,due,paused FROM watchers WHERE id=?',row['id'])
                if not current or current[0]['version']!=row['version'] or current[0]['paused'] or current[0]['due']>self.engine.clock():
                    continue
                if row['id'] in self.running or self.store.one('projects',row['project'])['settings'].get('paused'):
                    continue
                self.running.add(row['id'])
                threading.Thread(target=self.check,args=(row,),daemon=True).start()

    def check(self,row):
        try:
            self.process(row)
        finally:
            with self.engine.lock:
                self.running.discard(row['id'])

    def read(self, w):
        roots = self.private_roots() if w['kind'] in ('log', 'folder') else ()
        return sources.read(w, self.talk, self.store, self.engine.clock(), roots)

    def process(self,row):
        w, project = row['data'],row['project']
        error = SOURCE_ERROR
        try:
            pending = self.store.rows('SELECT title FROM proposals WHERE watcher=?',row['id'])
            if len(pending)>=20:
                w.update(failures=0,error=FULL,outcome='waiting')
                storage.finish(self.engine,row,w,[])
                return w
            if w['kind'] in monitoring.KINDS:
                error = 'Возможен пропуск данных' if w['kind']=='victorialogs' else requests.ACCESS
                if w.get('discovered'):
                    url, _, _ = requests.discover(self.engine.repos_of(project),w['kind'])
                    if url != w['source']['url']:
                        error = requests.ACCESS
                        raise ValueError
                offers = w.pop('overflow') if 'overflow' in w else monitoring.observe(w,self.vault,self.engine.clock())
                for offer in offers:
                    if 'first' not in offer:
                        continue
                    offer['title'] = self.engine.tr('Уже идут сбои' if offer.pop('first',False) else requests.GOAL)+' · '+offer['title']
            elif w.get('overflow'):
                offers = w.pop('overflow')
            else:
                if 'buffer' not in w:
                    cursor, text = self.read(w)
                    w.update(buffer=text,target=cursor)
                    # Keep the exact snapshot even when the file is replaced during inference.
                    with self.store.connect() as db:
                        if not db.execute('UPDATE watchers SET data=? WHERE id=? AND version=?',(json.dumps(w),row['id'],row['version'])).rowcount:
                            return
                elif w['kind'] in ('log', 'folder'):
                    # The saved snapshot may predate a change to the protected folders.
                    sources.file_path(w, self.private_roots())
                text = w['buffer'][:12000]
                offers, answer = [], ''
                if text:
                    error = LOCAL_ERROR if w['model']['where']=='local' else CLOUD_ERROR
                    active = self.store.rows("SELECT title,data FROM tasks WHERE project=? AND origin<>'' AND state IN ('queued','running','asks')",project)
                    titles = [p['title'] for p in pending]+[t['title'] for t in active if t['data'].get('watcher',{}).get('id')==row['id']]
                    try:
                        answer, offers = model.classify(self.engine,project,w,text,titles[:40])
                    except (ValueError,TypeError,KeyError):
                        error = INVALID
                        raise
                w['answer'] = answer
                if len(w['buffer'])>12000:
                    w['buffer'] = w['buffer'][12000:]
                else:
                    w.pop('buffer')
                    w['cursor'] = w.pop('target')
            w.update(failures=0,error='',outcome='nothing')
        except Exception as failure:
            error = monitoring.reason(failure,error)
            offers = []
            w.update(error=error,failures=w.get('failures',0)+1,outcome='failed')
            if w['failures']==2:
                w['incident'] = secrets.token_hex(8)
        storage.finish(self.engine,row,w,offers)

    def subscriptions(self):
        return [dict(stream=w['stream'],bot=w['source']['bot'],group=w['source']['group'])
                for row in self.store.rows('SELECT data FROM watchers') if (w:=row['data']).get('stream')]

    def questions(self,names):
        for p in self.store.rows('SELECT * FROM proposals ORDER BY id'):
            text = self.engine.tr('Ждёт вашего разрешения')+'\n'+p['title']+'\n'+p['body']
            if len(text)>1500:
                text = self.engine.tr('Откройте вкладку «Работа», чтобы прочитать всё и разрешить задачу.')+'\n'+text
            yield dict(name='proposal.'+p['mark'],project=names[p['project']],project_id=p['project'],
                       task=p['name'],task_id=None,proposal=p['id'],mark=p['mark'],
                       text=text,actions=['approve','reject'] if len(text)<=1500 else ['reject'],free=False)
        for row in self.store.rows('SELECT * FROM watchers WHERE paused=0'):
            w = row['data']
            if w.get('failures',0)>=2:
                yield dict(name='watch.'+w['incident'],project=names[row['project']],project_id=row['project'],
                           task=w['name'],task_id=None,watch=row['id'],text=self.engine.tr(w['error']),actions=['again'],free=False)

    def view(self,project,tasks):
        view = []
        for r in self.store.rows('SELECT * FROM watchers WHERE project=? ORDER BY id',project):
            w = r['data']
            item = {k:w[k] for k in ('kind','name','source','goal','period','model','checked','outcome','answer','error','autorun','complete','count') if k in w}
            item.update(id=r['id'],version=r['version'],paused=bool(r['paused']),next=r['due'],checking=r['id'] in self.running,
                        help=w.get('failures',0)>=2,backlog=storage.backlog(w),
                        tasks=[{k:t[k] for k in ('id','title','state')} for t in tasks if (t.get('watcher') or {}).get('id')==r['id']][:5])
            if w.get('lost'):
                item['gap'] = {'count':None}
            if w.get('stream'):
                links = self.store.rows('SELECT gap,local_gap FROM group_links WHERE stream=?',w['stream'])
                if links and (links[0]['gap'] or links[0]['local_gap']):
                    item['gap'] = telegram_groups.combined_gap(links[0]['gap'], links[0]['local_gap'])
            view.append(item)
        proposals = self.store.rows('SELECT * FROM proposals WHERE project=? ORDER BY id',project)
        for p in proposals:
            p['watcher'] = dict(id=p['watcher'],name=p.pop('name'))
        return dict(watchers=view,proposals=proposals,requests=requests.shown(self.store,project))

    def configure(self,d):
        kind, src, agent = d.get('kind'),d.get('source'),d.get('agent','local')
        if kind not in FIELDS or not isinstance(src,dict) or agent not in ('local','claude','codex') or d.get('period') not in (60,300,1800,3600,86400):
            raise ValueError(SOURCE_ERROR)
        key = FIELDS[kind]
        if not isinstance(src.get(key),str) or not 0<len(src[key])<=4096:
            raise ValueError(SOURCE_ERROR)
        source = {key:src[key]}
        if kind=='telegram':
            if not isinstance(src.get('bot'),str) or not src['bot'] or not src[key].startswith('-'):
                raise ValueError(SOURCE_ERROR)
            source.update(bot=src['bot'],title=str(src.get('title',''))[:200])
        if kind=='talk':
            source['title'] = str(src.get('title') or '')[:200]
            source['created'] = int(src.get('created') or 0)
        w = dict(kind=kind,source=source,period=d['period'],name=str(d.get('name') or source.get('title') or src[key])[:200],
                 goal=str(d.get('goal') or '').strip()[:2000],model=dict(where='local' if agent=='local' else 'cloud',agent=agent,name=agent))
        if kind=='telegram':
            w['stream'] = secrets.token_hex(20)
        elif d.get('id') and d.get('do')=='save':
            row = self.store.one('watchers',d['id'])
            if row['project']==d['project'] and same_source(row['data'], w):
                return w  # Keep the existing cursor even if the source is unavailable.
        if kind!='telegram':
            try:
                w['cursor'],_ = self.read(w)
            except Exception:
                raise ValueError(SOURCE_ERROR) from None
        return w

    def act(self,d):
        action, project = d.get('do'),d.get('project')
        self.store.one('projects',project)
        if action in ('request','access','dismiss'):
            return requests.act(self,d)
        if action in ('save','test'):
            fresh = self.configure(d)
            if action=='test':
                return {'ok':True}
            if not fresh['goal']:
                raise ValueError(SOURCE_ERROR)
        with self.engine.lock:
            if action in ('approve','reject'):
                storage.decide(self.engine,d)
                return {'ok':True}
            now = self.engine.clock()
            if action=='save' and not d.get('id'):
                # Allow the bot one relay round. Its first receipt wakes the watcher immediately.
                due = now+60 if fresh.get('stream') else now
                return {'id':self.store.add('watchers',project=project,version=1,due=due,paused=0,data=fresh)}
            row = self.store.one('watchers',d.get('id'))
            if row['project']!=project or row['version']!=d.get('version'):
                raise ValueError('Настройки наблюдателя изменились. Обновите страницу.')
            w, identity = row['data'],row['id']
            if action=='reconnect' and w['kind'] in monitoring.KINDS:
                data = dict(kind=w['kind'],period=w['period'],url=w['source']['url'],
                            replace=identity,revision=row['version'],title=w['name'],
                            original_credential=w['credential'])
                return {'id':self.store.add('watch_requests',project=project,heard=-secrets.randbits(62),
                                            position=0,data=data,state='needs_access')}
            if action=='now':
                self.store.update('watchers',identity,due=now)
                return {'ok':True}
            if action=='settings' and w['kind'] in monitoring.KINDS:
                name = d.get('name')
                if not isinstance(name,str) or not name.strip() or len(name)>200 or d.get('period') not in requests.PERIODS:
                    raise ValueError(SOURCE_ERROR)
                w.update(name=name.strip(),period=d['period'],custom_name=True)
            elif action=='autorun' and w['kind'] in monitoring.KINDS and type(d.get('enabled')) is bool:
                w['autorun'] = d['enabled']
            elif action not in ('save','pause','resume','delete','ack'):
                raise ValueError(SOURCE_ERROR)
            with self.store.connect() as db:
                if action=='ack':
                    w.pop('lost',None)
                    db.execute("UPDATE group_links SET gap='',local_gap='' WHERE stream=?",(w.get('stream'),))
                if action=='delete' or action=='save' and not same_source(fresh, w):
                    db.execute('DELETE FROM group_links WHERE stream=?',(w.get('stream'),))
                    db.execute('DELETE FROM group_inbox WHERE stream=?',(w.get('stream'),))
                    if w.get('credential'):
                        self.vault.remove(w['credential'])
                    if action=='delete':
                        db.execute('DELETE FROM watchers WHERE id=?',(identity,))
                        db.execute('DELETE FROM watch_incidents WHERE watcher=? AND mark NOT IN (SELECT mark FROM proposals)',(identity,))
                        return {'ok':True}
                    w = fresh
                elif action=='save':
                    for key in ('goal','period','name','model','source'):
                        w[key] = fresh[key]
                paused = action=='pause' or action!='resume' and row['paused']
                db.execute('UPDATE watchers SET version=version+1,paused=?,due=?,data=? WHERE id=?',
                           (paused,now,json.dumps(w),identity))
            return {'id':identity}
