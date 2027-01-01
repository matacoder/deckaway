const { test: base, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');
const {observeFrontendMetrics}=require('./audit-metrics');
const {controlSelector}=require('./audit-controls');

const panelDir = path.resolve(__dirname, '../../panel');
const html = fs.readFileSync(path.join(panelDir, 'index.html'), 'utf8');
const loginHtml = fs.readFileSync(path.join(panelDir, 'login.html'), 'utf8').replace('{{USER}}', '').replace('{{ERROR}}', '');
const localeDir=path.resolve(panelDir,'../locales');
const languages=fs.readdirSync(localeDir).filter(x=>x.endsWith('.json')).sort().map(file=>{const data=JSON.parse(fs.readFileSync(path.join(localeDir,file),'utf8'));return {code:file.slice(0,-5),name:data.name,messages:data.messages}});
const catalogs=Object.fromEntries(languages.map(({code,messages})=>[code,messages]));
function renderLocalized(html,language,messages){
  const start=html.indexOf('<script>');const end=start<0?html.length:start;
  const escape=x=>x.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
  const head=html.slice(0,end).replace(/>([^<>]+)<|(title|placeholder|aria-label)="([^"]*)"/g,(all,text,attr,value)=>{
    const key=text??value;if(!(key in messages))return all;
    const translated=escape(messages[key].replaceAll('&gt;','>'));
    return text!==undefined?'>'+translated+'<':attr+'="'+translated+'"';
  }).replace(/<html lang="[^"]*"/,'<html lang="'+language+'"');
  return (head+html.slice(end)).replace('__PANEL_I18N__',JSON.stringify({language,messages}).replaceAll('<','\\u003c'));
}
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a1X8AAAAASUVORK5CYII=', 'base64');

function session(name, overrides = {}) {
  return {
    name, agent: 'codex', group: 'demo', path: '/home/test/projects/demo',
    command: 'codex', running: true, activity: 1, created: 1, attached: 0,
    preview: `Output from ${name}`, ...overrides,
  };
}

const test = base.extend({
  app: async ({ page, browserName }, use, testInfo) => {
    await page.addInitScript(observeFrontendMetrics);
    await page.addInitScript({content:'window.__auditSelector='+controlSelector.toString()});
    const actions=[];
    await page.exposeFunction('recordAuditAction',action=>actions.push(action));
    await page.addInitScript(()=>{
      const record=event=>{
        const node=event.target.closest?.('button,a,summary,input,select,textarea,[role="tab"],[role="option"]');
        if(!node)return;
        window.recordAuditAction({id:node.id,selector:window.__auditSelector(node),tag:node.tagName,event:event.type,handler:node.getAttribute('on'+event.type)||'',tab:node.dataset.tab||node.dataset.section||''});
      };
      for(const type of ['click','input','change'])document.addEventListener(type,record,true);
    });
    const coverage=process.env.UI_COVERAGE==='1'&&browserName==='chromium';
    if(coverage)await page.coverage.startJSCoverage({resetOnNavigation:false});
    const errors = [];
    // WebKit reports a fetch that a reload or redirect cancels as a page error ("... due to access
    // control checks." or "Context is stopped"), although the page's own code catches it; only those right after
    // leaving a page are ignored.
    let documents = 0, leftAt = -Infinity;
    page.on('request', request => {
      if (request.isNavigationRequest() && request.frame() === page.mainFrame() && ++documents > 1) leftAt = Date.now();
    });
    page.on('pageerror', error => {
      // A browser's notice that a resize observer will run again next frame, not an error of the page.
      if (error.message === 'ResizeObserver loop completed with undelivered notifications.') return;
      if (/due to access control checks\.$|^Context is stopped$/.test(error.message) && Date.now() - leftAt < 3000) return;
      errors.push(error.message); console.error(error.stack);
    });
    const app = {
      page, language:'ru', catalogs, sessions: [session('tmux'), session('other', { activity: 2 }), session('shell', { agent: 'shell', command: 'bash' })],
      metrics: { cpu_percent: 24, memory_used: 3221225472, memory_total: 8589934592 }, metricsError: false,
      revision: 'fixture-version', sends: [], uploads: [], sendError: null,
      uploadError: null, sendGate: null, navigations: 0, usage: {},
      version: { version: '0.1.0', update: false, can_update: true, job: { phase: 'idle' } },
      localInference:{recipes:[],state:{active:null,previous:null,running:false,releases:[],job:null},harnesses:{}},
      localInventory:{supported:false,reason:'nvidia_unavailable',gpus:[],candidates:[]},localActions:[],
      lmstudio:{available:true,profiles:[],discovery:{phase:"idle",results:[]}},lmActions:[],newSessions:[],updates: [], updateError: null, kimiConfig: {configured: false, model: "k3"}, kimiSaves: [],
      telegramConfig:{available:true,configured:false,paired:false,enabled:true},telegramSaves:[],
      localNow: { checked: true, model: null }, localNowRequests: 0,
      controllers: [], controllerActions: [], controllerRepos: [],
      board: {}, boardRequests: [], quiets: [],
      sessionRequests: [], screenStream: null, streamRequests: [], sessionGate: null, sessionCaptured: false, authExpired: false,
      async open({ active = 'tmux', mode = 'screen', width, height } = {}) {
        if (width) await page.setViewportSize({ width, height: height || 844 });
        await page.addInitScript(({ active, mode }) => {
          if (window !== top) return;  // A sandboxed page inside the panel has no storage.
          if (active !== null && localStorage.getItem('cc.active') === null) localStorage.setItem('cc.active', active);
          for (const key of ['cc.mode.m', 'cc.mode.d']) {
            if (localStorage.getItem(key) === null) localStorage.setItem(key, mode);
          }
        }, { active, mode });
        await page.goto('https://panel.test/');
        await expect(page.locator('#title b')).toBeVisible();
      },
      holdSend() {
        let release;
        const promise = new Promise(resolve => { release = resolve; });
        app.sendGate = { promise, release };
        return { release };
      },
      holdSessions() {
        let release;
        const promise = new Promise(resolve => { release = resolve; });
        app.sessionCaptured = false;app.sessionGate = { promise };
        return { release };
      },
    };
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.hostname !== 'panel.test') return route.abort();
      const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
      if (url.pathname.startsWith('/api/') && app.authExpired) return json({ error: 'login required' }, 401);
      switch (url.pathname) {
        case '/login':
          if (route.request().method() === 'POST') {
            app.authExpired = false;
            // WebKit routing cannot synthesize redirects; backend tests cover the real 303.
            return route.fulfill({ contentType: 'text/html', body: '<script>location.replace("/")</script>' });
          }
          return route.fulfill({ contentType: 'text/html', body: renderLocalized(loginHtml,app.language,app.catalogs[app.language]) });
        case '/':
        case '/index.html':
          app.navigations++;
          const language=(await page.context().cookies(url.toString())).find(x=>x.name==='cc_lang')?.value||app.language;
          return route.fulfill({ contentType: 'text/html', body: renderLocalized(html.replace('__PANEL_REVISION__', app.revision),language,app.catalogs[language]) });
        case '/api/local_inference': return json(app.localInference);
        case '/api/local_now': app.localNowRequests++;return json(app.localNow);
        case '/api/remote_models': return json({computers:[]});
        case '/api/local_inventory': return json({inventory:app.localInventory});
        case '/api/local_install': case '/api/local_start': case '/api/local_stop': case '/api/local_rollback': case '/api/local_switch':
        case '/api/local_remove':
        case '/api/local_harnesses': {
          app.localActions.push({path:url.pathname,data:route.request().postDataJSON()});
          return json({ok:true,state:app.localInference.state,harnesses:app.localInference.harnesses});
        }
        case '/api/lmstudio': return json(app.lmstudio);
        case '/api/lm_save': case '/api/lm_probe': case '/api/lm_test': case '/api/lm_benchmark': case '/api/lm_remove': case '/api/lm_discover': { const data=route.request().postDataJSON();app.lmActions.push({path:url.pathname,data});return json({profile:app.lmstudio.profiles[0],result:{ok:true},discovery:app.lmstudio.discovery}); }
        case '/api/locales': return json({languages:languages.map(({code,name})=>({code,name}))});
        case '/api/decks': return json({decks:[],discovery:{phase:'idle',results:[]}});
        case '/api/network': return json({name:'test-server',bind_host:'100.64.0.1',bind_port:8790,public_url:''});
        case '/api/project_directory': return json({directory:'/home/test/projects'});
        case '/api/windows_status': return json({windows:{available:false,ready:false}});
        case '/api/containers': return json({machines:[],use:''});
        case '/api/lan': return json({lan:false,lan_found:'192.168.1.2',port:8790});
        case '/api/upkeep': return json({daily_restart:true,sleep_days:3});
        case '/api/schedule': return json({prompts:[],auto_resume:false});
        case '/api/quick_prompts': return json({prompts:[]});
        case '/api/ui-version': return json({ revision: app.revision });
        case '/api/sessions': {
          app.sessionRequests.push(url.searchParams.get('preview'));
          const snapshot = app.sessions.map(s => {
          if (s.name === url.searchParams.get('preview')) return s;
          const { preview, preview_ansi, ...metadata } = s;
          return metadata;
          });
          const gate = app.sessionGate;app.sessionGate = null;
          if (gate) { app.sessionCaptured = true;await gate.promise; }
          return json({ sessions: snapshot });
        }
        case '/api/discard_upload': return json({ ok: true });
        case '/api/kill':
          app.sessions = app.sessions.filter(s => s.name !== route.request().postDataJSON().name);
          return json({ ok: true });
        case '/api/kimi_config': {
          const data=route.request().postDataJSON();app.kimiSaves.push(data);
          app.kimiConfig={configured: data.clear?false:!!data.key||app.kimiConfig.configured, model:data.model};
          return json({ok:true,kimi:app.kimiConfig});
        }
        case '/api/integrations': return json({telegram:app.telegramConfig});
        case '/api/telegram_config': {
          const data=route.request().postDataJSON();app.telegramSaves.push(data);
          app.telegramConfig={...app.telegramConfig,configured:!data.clear,bot:'deck_test_bot',enabled:!data.clear&&data.enabled};
          return json({ok:true,telegram:app.telegramConfig});
        }
        case '/api/telegram_pair': {
          app.telegramConfig={...app.telegramConfig,pair_url:'https://t.me/deck_test_bot?start=deck_test_pair_code'};
          return json({ok:true,telegram:app.telegramConfig});
        }
        case '/api/agents': return json({ kimi_config:app.kimiConfig, kimi:{installed:true,logged_in:app.kimiConfig.configured,version:'2.1.1'}, codex: { installed: true, logged_in: true, version: 'test' }, claude: { installed: true, logged_in: true, version: 'test' } });
        case '/api/github/status': return json({ connected: false });
        case '/api/usage': return json(app.usage);
        case '/api/version': return json(app.version);
        case '/api/update':
          app.updates.push(route.request().postDataJSON());
          if (app.updateError) return json({ error: app.updateError }, 400);
          app.version.job = { phase: 'checking', message: 'Проверяю последний релиз…' };
          return json({ ok: true, job: app.version.job });
        case '/api/server-metrics': return app.metricsError ? json({}, 503) : json(app.metrics);
        case '/api/server': return json({ hostname: 'test-server', ip: '192.0.2.1', tailscale_ip: '100.64.0.1', country: 'GB' });
        case '/api/new': {const data=route.request().postDataJSON();app.newSessions.push(data);app.sessions.push(session(data.name,{agent:data.agent,source:data.source}));return json({ok:true});}
        case '/api/projects': {
          const now = Math.floor(Date.now() / 1000);
          return json({ projects: ['demo', 'teyes-cable', 'padel-bot'], root: '/home/dev/dev',
            folders: [{ name: 'teyes-cable', changed: now - 3600 }, { name: 'padel-bot', changed: now - 86400 * 2 }, { name: 'demo', changed: now - 86400 * 30 }] });
        }
        case '/api/upload': {
          app.uploads.push(route.request().postDataJSON());
          if (app.uploadError) return json({ error: app.uploadError }, 400);
          const uploaded = app.uploads.at(-1), image = uploaded.data.startsWith(PNG.toString('base64').slice(0, 12));
          const suffix = image ? '.png' : '--' + uploaded.filename.replace(/[^A-Za-z0-9_.-]/g, '_').slice(-100);
          return json({ ok: true, attachment: String(app.uploads.length).padStart(32, '0') + suffix, kind: image ? 'image' : 'file' });
        }
        case '/api/send': {
          app.sends.push(route.request().postDataJSON());
          const gate = app.sendGate;
          app.sendGate = null;
          if (gate) await gate.promise;
          if (app.sendError) return json({ error: app.sendError }, 400);
          return json({ ok: true });
        }
        case '/t/': return route.fulfill({ contentType: 'text/html', body: '<p>Isolated terminal frame</p>' });
        case '/manifest.webmanifest': return route.fulfill({ contentType: 'application/manifest+json', body: fs.readFileSync(path.join(panelDir, 'manifest.webmanifest')) });
        // Features a test does not exercise answer like a fresh install instead of a 404 page.
        case '/api/push': return json({ available: true, error: '', public_key: null, devices: [], events: { questions: true, finished: true } });
        case '/api/backups': return json({ configured: false, key_id: null, instance: 'c'.repeat(24), name: 'demo-server', last: null, stored: [], report: null });
        case '/api/inbox': return json({ questions: [] });
        case '/api/leftovers': return json({ processes: app.leftovers || [] });
        case '/api/leftovers_stop': {
          const body = route.request().postDataJSON();
          app.leftoverStops = [...(app.leftoverStops || []), body];
          app.leftovers = (app.leftovers || []).filter(p => !body.pids.includes(p.pid));
          return json({ ok: true, stopped: body.pids.length });
        }
        case '/api/vault': return json({ names: (app.vault || []).map(name => ({ name, updated: 1800000000 })) });
        case '/api/vault_set': case '/api/vault_remove': case '/api/vault_grant': {
          const body = route.request().postDataJSON();
          app.vaultActions = [...(app.vaultActions || []), { path: url.pathname, body }];
          if (url.pathname === '/api/vault_set') app.vault = [...new Set([...(app.vault || []), body.name])].sort();
          if (url.pathname === '/api/vault_remove') app.vault = (app.vault || []).filter(name => name !== body.name);
          return json({ names: (app.vault || []).map(name => ({ name, updated: 1800000000 })) });
        }
        case '/api/decisions': return json({ decisions: app.decisions || [] });
        case '/api/decisions_answer': return json({ ok: true });
        case '/api/decisions_send': {
          const body = route.request().postDataJSON();
          app.decisionSends = [...(app.decisionSends || []), body.ids];
          app.decisions = (app.decisions || []).map(d => body.ids.includes(d.id) ? { ...d, status: 'sent' } : d);
          return json({ sent: body.ids.length });
        }
        case '/api/quiet': {
          const { name } = route.request().postDataJSON(), quiet = Math.floor(Date.now() / 1000);
          app.quiets.push(name);app.board[name] = { ...(app.board[name] || {}), quiet };
          return json({ ok: true, name, quiet });
        }
        case '/api/screen_stream':
          app.streamRequests.push(url.searchParams.get('name'));
          if (app.screenStream === null) return json({ error: 'session not found' }, 404);
          return route.fulfill({ contentType: 'text/event-stream', body: app.screenStream });
        case '/api/controllers': {
          // A task told to wait for the limits is counted apart and asks nothing.
          const state = t => t.state === 'asks' && t.limit?.quiet ? 'limits' : t.state;
          return json({ projects: app.controllers.map(c => {
            const shown = ['asks', 'running', 'limits'].map(kind => c.tasks.find(t => state(t) === kind)).find(Boolean);
            return { id: c.id, name: c.name, now: shown ? { title: shown.title, stage: shown.stage, question: state(shown) === 'limits' ? '' : shown.question } : null,
              counts: c.tasks.reduce((n, t) => ({ ...n, [state(t)]: (n[state(t)] || 0) + 1 }), {}) };
          }) });
        }
        case '/api/controller': return json(app.controllers.find(c => String(c.id) === url.searchParams.get('id')) || { error: 'Запись не найдена' }, app.controllers.length ? 200 : 400);
        case '/api/github/repos': return json({ repos: [{ full_name: 'me/site', private: true, pushed_at: '2026-12-01T00:00:00Z', description: 'Site' }] });
        case '/api/controller_repos': return json({ repos: app.controllerRepos });
        case '/api/controller_offer': return json(app.controllerOffer);
        case '/api/controller_log': return json({ id: 1, steps: ['Read: app.js', 'node test.js'], brief: 'You are the engineer.', errors: '' });
        case '/api/controller_file':
        case '/api/controller_shot': return route.fulfill({ contentType: 'image/png', body: PNG });
        case '/api/upload_raw': {
          // Only a project's files: a session's go on through the JSON upload, as with a DeckAway before 1.9.
          if (!url.searchParams.has('project')) return json({ error: 'not found' }, 404);
          const filename = url.searchParams.get('filename');
          app.uploads.push({ project: url.searchParams.get('project'), filename });
          if (app.uploadError) return json({ error: app.uploadError }, 400);
          const image = filename.endsWith('.png'), number = String(app.uploads.length).padStart(32, '0');
          return json({ ok: true, attachment: number + (image ? '.png' : '--file.txt'), kind: image ? 'image' : 'file' });
        }
        case "/api/watch_groups": return json({groups:app.watchGroups||[]});
        case "/api/controller_watch": case "/api/controller_discard": case '/api/controller_say': case '/api/controller_act': case '/api/controller_project': case '/api/controller_repo': case '/api/controller_prepare':
          app.controllerActions.push([url.pathname.slice(16), route.request().postDataJSON()]);return json({ ok: true, id: 1 });
        case '/api/board': app.boardRequests.push(url.search);return json({ sessions: app.sessions.map(({ preview, preview_ansi, ...s }) => ({ ...s, ...(app.board[s.name] || {}) })), digests: false });
        default: return route.fulfill({ status: 404, body: 'Not found' });
      }
    });
    await use(app);
    if(!page.isClosed()){
      const metrics=await page.evaluate(()=>window.__frontendMetrics?.()).catch(()=>null);
      await testInfo.attach('frontend-metrics',{body:JSON.stringify(metrics),contentType:'application/json'});
      await testInfo.attach('ui-actions',{body:JSON.stringify(actions),contentType:'application/json'});
      if(coverage)await testInfo.attach('javascript-coverage',{body:JSON.stringify(await page.coverage.stopJSCoverage()),contentType:'application/json'});
    }
    expect(errors, 'No uncaught errors while exercising the real panel script').toEqual([]);
  },
});

function reviewedCode(at) {
  const local = {name: 'Local 27B', computer: 'Studio'};
  const outcome = {grade: 'returned', events: [{kind: 'sent_back', by: 'checks', run: 2, reason: 'checks', at}]};
  const common = {task: 1, started: at - 5, finished: at, state: 'ok', stage: 'build', round: 1, report: {}, local: {}, model: ''};
  const runs = [
    {...common, id: 1, agent: 'local', model: 'local-27b', local, outcome},
    {...common, id: 2, agent: 'code', stage: 'checks', state: 'changes', outcome: {events: []}},
    {...common, id: 3, agent: 'codex', round: 2, outcome: {grade: 'accepted', events: []}},
  ];
  const rows = [runs[0], runs[2]].map(r => ({
    stage: r.stage, agent: r.agent, model: r.model, ...r.local, notes: 0, void: 0, unfinished: 0,
    returned: Number(r.outcome.grade === 'returned'), accepted: Number(r.outcome.grade === 'accepted'),
  }));
  return {runs, compare: {since: at - 5, tasks: 1, rows}};
}

module.exports = { test, expect, session, PNG, reviewedCode };
