"""Durable conversation actions and owner-only access choices."""
import json
import secrets

from . import monitoring
from .controller_watch_access import discover

ACCESS = 'Проверьте адрес HTTPS, ключ и доступ к источнику'
FOUND = 'Доступ найден. Подтвердите адрес кнопкой «Проверить».'
GOAL = 'Разобрать причину сбоя'
CHOICE = 'Выберите область наблюдения'
READY = 'Подключено'
PERIODS = (60, 300, 1800, 3600, 86400)


def actions(report, messages, heard):
    items = report.get('watch')
    if not isinstance(items, list):
        return
    words = [m['text'] for m in messages if m['id'] > heard and m['who']=='owner' and not m.get('task')]
    if not words:
        return
    for item in items[:30]:
        if not isinstance(item, dict):
            continue
        kind, op = item.get('kind'), item.get('do','create')
        if not isinstance(kind, (str, type(None))):
            continue
        if op in ('pause','resume','edit') and type(item.get('id')) is int:
            yield dict(do=op, watcher=item['id'], period=item.get('period'))
        elif kind in (*monitoring.KINDS, 'site','folder','log') and op=='create':
            d = dict(kind=kind, period=item.get('period') if item.get('period') in PERIODS else 300)
            if kind not in monitoring.KINDS:
                value = item.get('address')
                if not isinstance(value, str) or not value or not any(value in word for word in words):
                    d['invalid'] = True
                else:
                    d.update(address=value, goal=str(item.get('goal') or GOAL)[:2000])
            yield d


def shown(store, project):
    return [dict(id=r['id'], version=r['version'], state=r['state'], **{k:v for k,v in r['data'].items()
            if k in ('kind','title','options','url','error','saved','period')})
            for r in store.rows("SELECT * FROM watch_requests WHERE project=? AND state!='ready' ORDER BY id",project)]


def summary(watch, project):
    states = [dict(id=r['id'], kind=r['data']['kind'], paused=bool(r['paused']),
                   **{k:r['data'].get(k) for k in ('name','period','outcome','checked','count','error','autorun')})
              for r in watch.store.rows('SELECT * FROM watchers WHERE project=?',project)]
    pending = [dict(kind=r.get('kind'), state=r['state'], error=r.get('error')) for r in shown(watch.store,project)]
    return json.dumps(dict(watchers=states, connections=pending, proposals=watch.store.rows(
        'SELECT watcher,COUNT(*) AS total FROM proposals WHERE project=? GROUP BY watcher',project)))


def save_key(watch, kind, url, key, scope):
    ref = 'WATCH_'+secrets.token_hex(16)
    watch.vault.set(ref, json.dumps(dict(kind=kind,url=url,key=key,scope=scope)))
    return ref


def connect(watch, d, owner):
    kind = d['kind']
    if 'credential' in d:
        ref = d['credential']
        saved = json.loads(watch.vault.values([ref], watcher=True)[ref])
        if saved['scope'] and 'scope' not in owner:
            owner = dict(scope=saved['scope'])
        if (saved['kind'] != kind or saved['url'] != d['url']
                or saved['scope'] and saved['scope'] != owner.get('scope')):
            raise ValueError
        key = saved['key']
    else:
        key = owner.get('key','')
        d['url'] = monitoring.origin(owner.get('url',''))
    client = monitoring.Client(kind,d['url'],key)
    options = client.options()
    secrets_used = [v for v in (key,client.auth,key.partition(':')[2]) if v]
    if not options or len(options)>2000 or any(not isinstance(n,str) or not n or len(n)>200 for n in options.values()):
        raise ValueError
    # Keep real IDs for the pinned reader, including log containers named like a password.
    def masked(value):
        for secret in secrets_used:
            value = value.replace(secret,'***')
        return value

    names = {k:masked(v) for k,v in options.items()}
    if not owner.get('scope'):
        aliases = {secrets.token_hex(16):k for k in options if masked(k)!=k}
        public = {v:k for k,v in aliases.items()}
        d.update(aliases=aliases,options=[dict(id=public.get(k,k),name=v) for k,v in names.items()],
                 credential=save_key(watch,kind,d['url'],key,[]))
        return None
    return check_scope(watch,d,owner,options,key,names)


def check_scope(watch,d,owner,options,key,names):
    kind = d['kind']
    ids = sorted(set(owner['scope']))
    if 'options' in d:
        before = {o['id']:o['name'] for o in d['options']}
        aliases = d.get('aliases',{})
        if any(before[i]!=names[aliases.get(i,i)] for i in ids):
            raise ValueError
        ids = sorted(aliases.get(i,i) for i in ids)
    else:
        ids = sorted(i for i,n in options.items() if i in ids or n in ids)
        if len(ids)!=len(set(owner['scope'])):
            raise ValueError
    if not ids or len(ids)>50 or kind=='bugsink' and len(ids)!=1:
        raise ValueError
    title = ', '.join(names[i] for i in ids)
    w = dict(kind=kind, name=monitoring.KINDS[kind]+' · '+title, source=dict(url=d['url'],title=title),
             goal=GOAL, period=d['period'], model=dict(where='none',agent='',name=''), scope=ids,
             credential=save_key(watch,kind,d['url'],key,ids), autorun=False)
    try:
        w['overflow'] = monitoring.observe(w,watch.vault,watch.engine.clock())
    except Exception:
        watch.vault.remove(w['credential'])
        raise
    w.update(checked=w['complete'],outcome='found' if w['overflow'] else 'nothing')
    return w


def find_access(watch, project, d):
    kind = d['kind']
    url, key, scope = discover(watch.engine.repos_of(project),kind)
    d.update(url=url,saved=bool(url),discovered=bool(url))
    if not url:
        return None
    # A changed profile must not send a credential to a new host without consent.
    previous = [r for r in watch.store.rows('SELECT * FROM watchers WHERE project=?', project)
                if r['data']['kind']==kind and r['data'].get('discovered')
                and r['data']['source']['url']!=url]
    if previous:
        scope = []
    d['credential'] = save_key(watch,kind,url,key,scope)
    return dict(scope=scope) if scope else None


def perform(watch, row, owner=None):
    project, d = row['project'], row['data']
    kind = d.get('kind')
    state, w, note = 'ready', None, READY
    initial = d.get('credential')
    transient = {initial}
    d.pop('error',None)
    try:
        if d.get('do'):
            note = 'Настройки сохранены'
        elif kind in monitoring.KINDS:
            d['title'] = monitoring.KINDS[kind]
            if owner is None:
                owner = find_access(watch,project,d)
                transient.add(d.get('credential'))
            if owner is None:
                state, note = 'needs_access', FOUND if d['saved'] else 'Нужен доступ'
            else:
                w = connect(watch,d,owner)
                if w and d.get('discovered', d.get('saved')):
                    w['discovered'] = True
                if not w:
                    state, note = 'needs_scope', CHOICE
        else:
            d['title'] = watch.engine.tr({'site':'Сайт','log':'Лог ошибок','folder':'Папка'}[kind])
            field = 'url' if kind=='site' else 'path'
            w = watch.configure(dict(kind=kind,period=d['period'],source={field:d['address']},goal=d['goal']))
    except Exception as error:
        state, note = 'needs_access' if kind in monitoring.KINDS else 'failed', ACCESS if kind in monitoring.KINDS else 'Проверьте адрес и доступ к источнику'
        note = monitoring.reason(error,note)
        d['error'] = note
        d.pop('options',None)
        if d.get('credential'):
            d['saved'] = True
    # A rejected revision must release only keys created by this attempt.
    created = {d.get('credential'), w.get('credential') if w else None} - {None, initial}
    try:
        commit_request(watch, row, state, note, w, transient)
    except Exception:
        for ref in created:
            watch.vault.remove(ref)
        raise
    for ref in transient - {None,d.get('credential')}:
        watch.vault.remove(ref)
    return {'ok':True}


def install(db, rows, project, d, w, now, transient):
    kind = w['kind']
    targets = []
    for row in rows:
        old = json.loads(row['data'])
        if old['kind'] != kind:
            continue
        same = old['source'] == w['source']
        if kind in monitoring.KINDS:
            same = old['scope'] == w['scope'] and old['source']['url'] == w['source']['url']
            if d.get('replace') == row['id']:
                if row['version'] != d['revision'] and old['credential'] != d.get('original_credential'):
                    raise ValueError(ACCESS)
                w['period'] = old['period']
                same = True
        if same:
            targets.append((row, old))
    if d.get('replace') and (len(targets)!=1 or targets[0][0]['id']!=d['replace']):
        raise ValueError(ACCESS)
    if not targets and kind in monitoring.KINDS and not d.get('replace'):
        # A repeated request can repair one failed connection to the same scope.
        # Never overwrite a healthy source or guess between multiple matches.
        failed = [(r, json.loads(r['data'])) for r in rows]
        failed = [(r, old) for r, old in failed if old['kind']==kind and old.get('outcome')=='failed'
                  and old['scope']==w['scope'] and old['source']['title']==w['source']['title']]
        if len(failed)==1:
            targets = failed
    if not targets:
        db.execute('INSERT INTO watchers(project,version,due,paused,data) VALUES(?,1,?,0,?)',
                   (project,now,json.dumps(w)))
        return w, READY
    row, old = targets[0]
    if kind in monitoring.KINDS:
        if old.get('custom_name'):
            w.update(name=old['name'],custom_name=True)
        transient.add(old['credential'])
        if old['scope']==w['scope'] and old['source']['url']==w['source']['url']:
            old.update(credential=w['credential'],source=w['source'],name=w['name'],
                       discovered=w.get('discovered',False))
        else:
            w['batch'] = old.get('batch',0)+w.get('batch',0)
            for offer in w.get('overflow', []):
                offer['title'] = offer['title'].replace('#1.', '#'+str(w['batch'])+'.', 1)
            old = w
        db.execute('UPDATE watchers SET version=version+1,due=?,data=? WHERE id=?',
                   (now,json.dumps(old),row['id']))
    return old, 'На паузе' if row['paused'] else 'Уже подключено'


def period_text(tr, seconds):
    if seconds == 3600:
        return tr('1 час')
    if seconds == 86400:
        return tr('1 день')
    return tr('{0} мин').replace('{0}', str(seconds // 60))


def commit_request(watch, row, state, note, w, transient):
    project, d = row['project'], row['data']
    kind = d.get('kind')
    now = watch.engine.clock()
    with watch.engine.lock, watch.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM watch_requests WHERE id=? AND version=?',(row['id'],row['version'])).fetchone():
            raise ValueError('Настройки наблюдателя изменились. Обновите страницу.')
        rows = db.execute('SELECT * FROM watchers WHERE project=?',(project,)).fetchall()
        if d.get('do'):
            d['title'] = watch.engine.tr('Наблюдатель: {0}').replace('{0}',str(d['watcher']))
            target = next((r for r in rows if r['id']==d['watcher']),None)
            if not target or d['do']=='edit' and d['period'] not in PERIODS:
                state, note = 'failed','Настройки наблюдателя изменились. Обновите страницу.'
            else:
                old = json.loads(target['data'])
                if d['do']=='edit':
                    old['period'] = d['period']
                db.execute('UPDATE watchers SET version=version+1,paused=?,due=?,data=? WHERE id=?',
                           (target['paused'] if d['do']=='edit' else d['do']=='pause',now,json.dumps(old),target['id']))
                d['title'] = monitoring.KINDS.get(old['kind'],d['title'])
        elif w:
            try:
                w, note = install(db, rows, project, d, w, now, transient)
            except ValueError:
                if not d.get('replace'):
                    raise
                transient.add(w['credential'])
                d.pop('credential', None)
                d.pop('options', None)
                state, w = 'failed', None
                note = d['error'] = 'Настройки наблюдателя изменились. Обновите страницу.'
        if state!='needs_scope':
            d.pop('aliases',None)
        if state=='ready':
            d.pop('options',None)
            d.pop('credential',None)
        db.execute('UPDATE watch_requests SET data=?,state=?,version=version+1 WHERE id=?',
                   (json.dumps(d),state,row['id']))
        text = ('✓ ' if state=='ready' else '! ') + str(d.get('title') or kind or d.get('watcher'))+' · '+watch.engine.tr(note)
        if w:
            text += ' · '+period_text(watch.engine.tr, w['period'])+' · '+watch.engine.tr(
                'Без модели · бесплатно' if kind in monitoring.KINDS else 'Локальная модель')
            if not w.get('autorun'):
                text += '\n'+watch.engine.tr('Чтобы начать работу, нажмите «Разрешить».')
        # The bot relays controller messages. It never needs a URL or scope to direct the owner to the page.
        who = 'event' if state=='ready' else 'controller'
        if state!='ready':
            text += '\n'+watch.engine.tr('Откройте вкладку «Наблюдатели» в проекте.')
        db.execute("INSERT INTO messages(project,who,text,at,model_text) VALUES(?,?,?,?,?)",
                   (project,who,text,now,'Watcher: '+text))


def act(watch,d):
    project = d['project']
    if d['do']=='request':
        if d.get('kind') not in monitoring.KINDS:
            raise ValueError(ACCESS)
        return {'id':watch.store.add('watch_requests',project=project,heard=-secrets.randbits(62),position=0,
                                     data=dict(kind=d['kind'],period=300),state='pending')}
    row = watch.store.one('watch_requests',d['id'])
    if row['project']!=project or row['state'] not in ('needs_access','needs_scope','failed') or row['version']!=d['version']:
        raise ValueError(ACCESS)
    if d['do']=='dismiss':
        with watch.store.connect() as db:
            db.execute("UPDATE watch_requests SET state='ready',version=version+1 WHERE id=? AND version=?",(row['id'],row['version']))
        if row['data'].get('credential'):
            watch.vault.remove(row['data']['credential'])
        return {'ok':True}
    if row['state']=='needs_access':
        if d.get('key') or not row['data'].get('saved'):
            previous = row['data'].pop('credential',None)
            if previous:
                watch.vault.remove(previous)
            row['data'].update(saved=False,discovered=False)
        elif d.get('url')!=row['data']['url']:
            raise ValueError(ACCESS)
        d = dict(url=d.get('url'),key=d.get('key',''))
    elif row['state']=='needs_scope' and isinstance(d.get('scope'),list) and d['scope']:
        d = dict(scope=d['scope'])
    else:
        raise ValueError(ACCESS)
    return perform(watch,row,d)
