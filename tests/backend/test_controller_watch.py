"""Durability and isolation of scheduled observations."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from integrations import controller_signin, controller_watch_model, telegram_groups, public_web
from integrations.controller import Controller
from integrations.telegram import Telegram


class WatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.engine = Controller(folder.name,None,lambda:{},'ru',clock=lambda:1000)
        entered = patch.object(controller_signin, 'entered', return_value=True)
        entered.start()
        self.addCleanup(entered.stop)
        self.watch = self.engine.watch
        self.project = self.engine.save_project({'name':'test'})['id']
        self.store = self.engine.store
        self.store.add('repos',project=self.project,deck='',name='repo',path=folder.name,note='',settings={'auto':True,'ship':'publish'})
        self.log = self.root/'log'
        self.log.write_text('earlier')
        self.spec = dict(project=self.project,kind='log',source={'path':str(self.log)},period=60,goal='errors',do='save')
        self.wid = self.watch.act(self.spec)['id']

    def run_check(self):
        self.watch.process(self.store.one('watchers',self.wid))

    def view(self):
        return self.watch.view(self.project,[])

    def test_wrapped_model_report(self):
        raw = 'Here is the result.\n```json\n{"answer":"ok","tasks":[{"title":"fix","body":"details"}]}\n```'
        w = self.store.one('watchers', self.wid)['data']
        with patch.object(self.engine, 'models', return_value=[{'name':'test'}]), \
                patch.object(controller_watch_model, 'local', return_value=raw):
            self.assertEqual(controller_watch_model.classify(self.engine, self.project, w, 'event', []),
                             ('ok', [{'title':'fix', 'body':'details'}]))

    def test_private_roots_apply_to_form_and_checks(self):
        self.watch.private_roots = lambda: (self.root,)
        for kind, path in [('folder', self.root), ('log', self.log)]:
            with self.assertRaises(ValueError):
                self.watch.act(dict(self.spec, kind=kind, source={'path':str(path)}))
        self.log.write_text('earlier secret')
        with patch.object(controller_watch_model, 'classify') as classify:
            self.run_check()
            classify.assert_not_called()
        self.assertEqual(self.view()['watchers'][0]['outcome'], 'failed')

    def test_retry_rechecks_access_before_sending_saved_text(self):
        self.log.write_text('earlier secret')
        with patch.object(controller_watch_model, 'classify', side_effect=LookupError):
            self.run_check()
        self.watch.private_roots = lambda: (self.root,)
        with patch.object(controller_watch_model, 'classify') as classify:
            self.run_check()
            classify.assert_not_called()

    def test_log_catches_up_then_resumes_period(self):
        self.log.write_text('earlier' + 'x'*12000 + 'end')
        with patch.object(controller_watch_model, 'classify', return_value=('ok', [])) as classify:
            self.run_check()
            item = self.view()['watchers'][0]
            self.assertTrue(item['backlog'])
            self.assertEqual(item['next'], 1003)
            self.run_check()
            self.assertEqual(classify.call_args.args[3], 'end')
            item = self.view()['watchers'][0]
            self.assertFalse(item['backlog'])
            self.assertEqual(item['next'], 1060)

    def test_cloud_backoff_preserves_snapshot_and_resets_after_success(self):
        self.wid = self.watch.act(dict(self.spec, agent='claude'))['id']
        self.log.write_text('earlier new')
        with patch.object(controller_watch_model, 'classify', side_effect=LookupError):
            for delay in (120, 240, 480, 960, 1920, 3840, 7680, 14400, 14400):
                self.run_check()
                self.assertEqual(self.view()['watchers'][-1]['next'], 1000+delay)
        with patch.object(controller_watch_model, 'classify', return_value=('ok', [])) as classify:
            self.run_check()
            self.assertEqual(classify.call_args.args[3], ' new')
            self.assertEqual(self.view()['watchers'][-1]['next'], 1060)

    def test_paused_inbox_limits_and_gap_ack(self):
        wid = self.watch.act(dict(self.spec, kind='telegram', source=dict(group='-1', bot='b')))['id']
        stream = self.store.one('watchers', wid)['data']['stream']
        self.watch.act(dict(project=self.project, id=wid, version=1, do='pause'))
        batch = dict(stream=stream, bot='b', gap='', rows=[dict(seq=i,text=str(i)) for i in range(1,6)])
        with patch.object(telegram_groups, 'MAX_INBOX', 2):
            telegram_groups.receive(self.engine, batch)
            telegram_groups.receive(self.engine, batch)
        self.assertEqual(self.view()['watchers'][-1]['gap']['count'], 3)
        self.assertEqual([r['seq'] for r in self.store.rows('SELECT seq FROM group_inbox ORDER BY seq')], [4,5])
        telegram_groups.expire(self.engine, 1001+telegram_groups.MAX_AGE)
        self.assertFalse(self.store.rows('SELECT * FROM group_inbox'))
        self.assertEqual(self.view()['watchers'][-1]['gap'], {'count':5,'from':1000,'to':1000})
        self.watch.act(dict(project=self.project, id=wid, version=2, do='ack'))
        self.assertNotIn('gap', self.view()['watchers'][-1])

    def test_group_delay_is_not_loss_and_drains_in_batches(self):
        self.wid = self.watch.act(dict(self.spec, kind='telegram', source=dict(group='-1', bot='b')))['id']
        stream = self.store.one('watchers', self.wid)['data']['stream']
        with self.store.connect() as db:
            db.execute("INSERT INTO group_links VALUES(?,800,'',9,'')", (stream,))
            db.executemany('INSERT INTO group_inbox VALUES(?,?,?,1000)', [(stream,n,str(n)) for n in range(1,10)])
        self.run_check()
        item = self.view()['watchers'][-1]
        self.assertEqual(item['outcome'], 'failed')
        self.assertNotIn('gap', item)
        with self.store.connect() as db:
            db.execute('UPDATE group_links SET seen=1000')
        with patch.object(controller_watch_model, 'classify', return_value=('ok', [])) as classify:
            self.run_check()
            item = self.view()['watchers'][-1]
            self.assertTrue(item['backlog'])
            self.assertEqual(item['next'], 1003)
            self.run_check()
            self.assertEqual(classify.call_args.args[3], '9')
            self.assertFalse(self.view()['watchers'][-1]['backlog'])

    def test_site_only_sends_changed_words(self):
        old = 'history '*20000 + 'old footer'
        new = 'history '*20000 + 'new footer'
        with patch.object(public_web, 'page', side_effect=[old,new,new]), \
                patch.object(controller_watch_model, 'classify', return_value=('ok', [])) as classify:
            self.wid = self.watch.act(dict(self.spec, kind='site', source={'url':'https://example.org'}))['id']
            self.run_check()
            self.run_check()
            classify.assert_called_once()
            self.assertEqual(classify.call_args.args[3], '+ new')

    def test_shortened_previous_reply_is_not_new(self):
        from integrations.session_info import reading_turns
        turns = [('user','old'), ('assistant','x'*18000)]
        self.watch.talk = lambda source: [dict(role=r,text=t) for r,t in reading_turns(turns)[0]]
        self.wid = self.watch.act(dict(self.spec, kind='talk', source={'session':'agent','created':1}))['id']
        turns.extend([('user','question'), ('assistant','reply')])
        with patch.object(controller_watch_model, 'classify', return_value=('ok', [])) as classify:
            self.run_check()
            self.assertEqual(classify.call_args.args[3], 'user question\nassistant reply')
            self.assertNotIn('gap', self.view()['watchers'][-1])

    def test_baseline_and_no_cloud_fallback(self):
        messages = []
        self.engine.notify = lambda *a:messages.append(a)
        with patch.object(controller_watch_model,'cloud') as cloud:
            self.run_check()
            self.assertEqual(self.view()['watchers'][0]['outcome'],'nothing')
            self.log.write_text('earlier plus error')
            for _ in range(3):
                self.run_check()
            self.assertFalse(cloud.called)
            self.assertEqual(len(messages),1)
            self.assertTrue(self.view()['watchers'][0]['help'])
            self.assertEqual(self.engine.questions()[0]['actions'],['again'])
            self.assertEqual(self.store.one('watchers',self.wid)['data']['buffer'],' plus error')

    def test_suggestions_do_not_exist_as_tasks_until_exact_approval(self):
        self.log.write_text('earlier1')
        with patch.object(controller_watch_model,'classify',return_value=('found',[dict(title='Fix',body='first')])):
            self.run_check()
        p = self.view()['proposals'][0]
        self.assertFalse(self.store.rows('SELECT * FROM tasks'))
        self.assertFalse(self.store.rows('SELECT * FROM messages'))
        self.log.write_text('earlier12')
        with patch.object(controller_watch_model,'classify',return_value=('found',[dict(title='Fix',body='second')])):
            self.run_check()
        with self.assertRaises(ValueError):
            self.watch.act(dict(p,do='approve'))
        new = self.view()['proposals'][0]
        self.assertIn('second',new['body'])
        self.watch.act(dict(new,do='approve'))
        with self.assertRaises(ValueError):
            self.watch.act(dict(new,do='approve'))
        task, = self.store.rows('SELECT * FROM tasks')
        self.assertEqual(task['state'],'queued')
        self.assertGreater(task['start_after'],1000)
        self.assertEqual(task['origin'],new['mark'])
        with patch.object(self.engine,'done') as done:
            self.engine.committed({},task)
            done.assert_called_once()
        self.assertEqual(self.engine.payload(self.project)['tasks'][0]['watcher']['id'],self.wid)

    def test_stale_result_and_overflow(self):
        self.log.write_text('earlier recent')
        def pause(*args):
            self.watch.act(dict(project=self.project,id=self.wid,version=1,do='pause'))
            return 'found',[dict(title='ignored',body='details')]
        with patch.object(controller_watch_model,'classify',side_effect=pause):
            self.run_check()
        self.assertFalse(self.view()['proposals'])
        self.watch.act(dict(project=self.project,id=self.wid,version=2,do='resume'))
        with patch.object(controller_watch_model,'classify',return_value=('found',[dict(title=str(i),body='details') for i in range(5)])):
            self.run_check()
        self.assertEqual(len(self.view()['proposals']),3)
        self.run_check()
        self.assertEqual(len(self.view()['proposals']),5)

    def test_group_delivery_retries_and_offset(self):
        bot = Telegram(self.root/'bot',None,None)
        bot.config = {'enabled':True,'token':'123:fake'}
        def post(n):
            telegram_groups.record(bot,dict(update_id=n,message=dict(message_id=n,text='line',chat=dict(type='group',id=-1,title='Team'))))
        post(1)
        group, = telegram_groups.groups(bot)
        self.wid = self.watch.act(dict(self.spec,kind='telegram',source=dict(group=group['id'],bot=group['bot'])))['id']
        data = self.engine.waiting()
        def send(deck,d):
            return telegram_groups.receive(self.engine,d)
        telegram_groups.deliver(bot,'A',data,send)
        self.assertFalse(self.store.rows('SELECT * FROM group_inbox'))
        post(2)
        self.assertEqual(bot.database().offset(),3)
        telegram_groups.deliver(bot,'A',data,lambda deck,d:send(deck,d) and {})
        telegram_groups.deliver(bot,'A',data,send)
        self.assertEqual(len(self.store.rows('SELECT * FROM group_inbox')),1)
        self.assertNotIn('line',str(self.view()))
        with bot.database().connect() as db:
            db.execute('UPDATE group_posts SET at=1')
        post(3)
        with bot.database().connect() as db:
            db.execute('UPDATE group_posts SET at=2 WHERE msg=3')
        telegram_groups.maintain(bot,700000)
        telegram_groups.deliver(bot,'A',data,send)
        item = next(w for w in self.view()['watchers'] if w['id']==self.wid)
        self.assertEqual(item['gap'],{'count':1,'from':2,'to':2})
        for n in (4,5,6):
            post(n)
        with bot.database().connect() as db:
            db.execute('UPDATE group_posts SET at=msg')
        telegram_groups.maintain(bot,700001)
        def lost(deck,d):
            send(deck,d)
            return {}
        telegram_groups.deliver(bot,'A',data,lost)
        telegram_groups.deliver(bot,'A',data,lost)
        self.assertEqual(self.view()['watchers'][-1]['gap'],{'count':4,'from':2,'to':6})
        self.watch.act(dict(project=self.project,id=self.wid,version=1,do='ack'))
        telegram_groups.deliver(bot,'A',data,send)
        self.assertNotIn('gap',self.view()['watchers'][-1])

    def test_private_redirect_is_refused(self):
        from integrations import pictures
        with patch.object(pictures,'public_addresses',side_effect=[['1.1.1.1'],ValueError()]), patch.object(pictures,'exchange',return_value=(302,'https://127.0.0.1',b'')) as ask:
            with self.assertRaises(ValueError):
                public_web.page('https://example.org')
            ask.assert_called_once()

    def test_missing_log_keeps_cursor_on_edit(self):
        before = self.store.one('watchers', self.wid)['data']['cursor']
        self.log.unlink()
        edit = dict(self.spec, id=self.wid, version=1, period=1800, goal='alerts')
        self.watch.act(edit)
        saved = self.store.one('watchers', self.wid)['data']
        self.assertEqual((saved['period'], saved['goal'], saved['cursor']), (1800, 'alerts', before))
        with self.assertRaises(ValueError):
            self.watch.act(dict(edit, version=2, source={'path':str(self.root/'missing')}))

    def test_closed_talk_keeps_cursor_on_edit(self):
        spec = dict(self.spec,kind='talk',source=dict(session='old',created=12))
        self.watch.talk = lambda source: []
        wid = self.watch.act(spec)['id']
        edit = dict(spec,id=wid,version=1,period=300,source=dict(spec['source'],title='Support'))
        cursor = self.store.one('watchers',wid)['data']['cursor']
        self.watch.talk = lambda source: None
        self.watch.act(edit)
        saved = self.store.one('watchers',wid)['data']
        self.assertEqual((saved['period'], saved['source']['title'], saved['cursor']), (300, 'Support', cursor))
        with self.assertRaisesRegex(ValueError,'наблюдателя'):
            self.watch.act(edit)
        with self.assertRaises(ValueError):
            self.watch.act(dict(edit,version=2,source=dict(session='old',created=13)))

    def test_only_real_changes_count_as_found(self):
        for i, (body, expected) in enumerate([('one','found'),('one','repeat'),('two','found'),('three','repeat')]):
            with self.log.open('a') as log:
                log.write(str(i))
            with patch.object(controller_watch_model,'classify',return_value=('new',[dict(title='Fix',body=body)])):
                self.run_check()
            watcher, = self.view()['watchers']
            self.assertEqual(watcher['outcome'],expected)
            if expected=='repeat':
                self.assertFalse(watcher['answer'])
            if i==2:
                self.watch.act(dict(self.view()['proposals'][0],do='approve'))
        self.assertFalse(self.view()['proposals'])

    def test_capacity_stops_source_and_keeps_remaining_offers(self):
        self.log.write_text('earlier batch')
        with patch.object(controller_watch_model,'classify',return_value=('batch',[dict(title=str(i),body='details') for i in range(22)])):
            for _ in range(7):
                self.run_check()
        self.assertEqual(len(self.view()['proposals']),20)
        with patch('integrations.controller_sources.read') as read:
            for _ in range(5):
                self.run_check()
                watcher, = self.view()['watchers']
                self.assertEqual(watcher['next'],1060)
                self.assertFalse(watcher['help'])
                self.assertEqual(watcher['outcome'],'waiting')
            read.assert_not_called()
        for p in self.view()['proposals'][:2]:
            self.watch.act(dict(p,do='reject'))
        self.run_check()
        self.assertEqual([p['title'] for p in self.view()['proposals']][-2:],['20','21'])

    def test_telegram_can_reject_only_when_truncated(self):
        self.log.write_text('earlier new')
        with patch.object(controller_watch_model,'classify',return_value=('found',[dict(title='Fix',body='issue'*400)])):
            self.run_check()
        q, = self.engine.questions()
        self.assertEqual(q['actions'],['reject'])
        with self.assertRaises(ValueError):
            self.engine.take_answer({'question':q['name'],'do':'approve'})
        self.engine.take_answer({'question':q['name'],'do':'reject'})
        self.assertFalse(self.view()['proposals'])
        self.assertFalse(self.store.rows('SELECT * FROM messages'))

    def test_approval_is_atomic_on_insert_failure(self):
        self.log.write_text('earlier new')
        with patch.object(controller_watch_model,'classify',return_value=('found',[dict(title='Fix',body='issue')])):
            self.run_check()
        p, = self.view()['proposals']
        with self.store.connect() as db:
            db.execute("CREATE TRIGGER broken BEFORE DELETE ON proposals BEGIN SELECT RAISE(ABORT,'interrupted'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.watch.act(dict(p,do='approve'))
        self.assertFalse(self.store.rows('SELECT * FROM tasks'))
        self.assertEqual(self.view()['proposals'],[p])

    def test_priority_and_single_flight(self):
        self.watch.act(dict(self.spec,agent='claude'))
        third = self.watch.act(self.spec)['id']
        with patch('integrations.controller_watch.threading.Thread') as thread:
            self.watch.schedule()
            self.watch.schedule()
            self.assertEqual(self.watch.running,{self.wid,third})
            self.assertEqual(thread.call_count,2)

    def test_switching_sources_resets_baseline(self):
        old = self.store.one('watchers',self.wid)
        (self.root/'files').mkdir()
        self.log.write_text('earlier new')
        self.watch.act(dict(self.spec,id=self.wid,version=1,kind='folder',source={'path':str(self.root/'files')}))
        with patch.object(controller_watch_model,'classify') as classify:
            self.watch.process(old)
            self.run_check()
            classify.assert_not_called()
        self.assertEqual(self.view()['watchers'][0]['kind'],'folder')
