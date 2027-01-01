/**
 * @jest-environment node
 *
 * Runs the real bundled panel (panel/index.html) in jsdom with a fake network to cover switching
 * between connected computers without a page reload.
 */
const fs=require('fs');
const path=require('path');
const {DECK,boot,session,settle,routesFor}=require('./harness');

test('the bar follows the Docker of the open session when the list is refreshed, not only when it is opened',async()=>{
  let docker='';
  const state={local:()=>({sessions:[session('alpha',{agent:'claude',docker})]})};
  const machines=[{id:DECK,name:'Mac Studio',address:'100.64.0.2',host:true,state:'ok',docker:{version:'28',cpus:8,memory:2**34}}];
  const window=boot({...routesFor(state),'/api/containers':()=>({host:false,docker:null,can_start:false,use:DECK,machines})});
  try{
  await settle();await settle();
  const name=()=>window.document.getElementById('session_containers_name').textContent;
  // Started before a computer was chosen: the default is not what this agent has.
  expect(name()).toBe('gateway');
  docker=DECK;  // Restarted: the agent now has the other computer's Docker.
  await window.load();await settle();
  expect(name()).toBe('Mac Studio');
  }finally{window.close()}
});

test('switching computers keeps each draft on its own machine without reloading',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  const message=window.document.getElementById('msg');
  message.value='draft for alpha';message.dispatchEvent(new window.Event('input'));

  window.openDeckSession(DECK,'beta');
  await settle();await settle();
  expect(window.problems.filter(p=>p.includes('navigation'))).toEqual([]);
  expect(window.document.querySelector('#title b').textContent).toBe('beta');
  expect(message.value).toBe('');
  expect(window.document.querySelector('.tab.remote .n').textContent).toBe('alpha');

  window.openDeckSession('','alpha');
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  expect(message.value).toBe('draft for alpha');
  expect(window.problems.filter(p=>!p.includes('window.focus'))).toEqual([]);
  }finally{window.close()}
});

test('a message keeps going after a switch to another computer and its draft does not come back',async()=>{
  let release;const sent=[];
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  routes['/api/send']=(url,options)=>new Promise(resolve=>{sent.push(JSON.parse(options.body).text);release=()=>resolve({ok:true})});
  const window=boot(routes);
  try{
  await settle();await settle();
  const message=window.document.getElementById('msg');
  message.value='ship it';message.dispatchEvent(new window.Event('input'));
  window.send();await settle();
  // No "wait until sending finishes": the switch happens while the message is in flight.
  window.openDeckSession(DECK,'beta');await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('beta');
  expect(window.document.getElementById('toast').textContent).not.toContain('Дождитесь');
  release();await settle();
  expect(sent).toEqual(['ship it']);
  window.openDeckSession('','alpha');await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  expect(message.value).toBe('');
  }finally{window.close()}
});

test('a response from the previous computer that arrives after the switch is rejected',async()=>{
  let release;
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  routes['/api/usage']=()=>new Promise(resolve=>{release=()=>resolve({claude:{windows:[]}})});
  const window=boot(routes);
  try{
  await settle();await settle();
  // A request issued for the gateway, still in flight while the user switches computers.
  const inFlight=window.eval('api("/api/usage")');
  await settle();
  window.openDeckSession(DECK,'beta');
  await settle();
  release();
  await expect(inFlight).rejects.toThrow('stale DeckAway response');
  expect(window.document.querySelector('#title b').textContent).toBe('beta');
  }finally{window.close()}
});

test('an unchanged sidebar keeps its nodes, so focus and screen-reader position survive polls',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const row=window.document.querySelector('#tabs [data-session="alpha"]');
  window.eval('renderTabs()');
  expect(window.document.querySelector('#tabs [data-session="alpha"]')).toBe(row);
  state.local=()=>({sessions:[session('alpha',{title:'Renamed'})]});
  await window.eval('load()');await settle();
  expect(window.document.querySelector('#tabs [data-session="alpha"] .n').textContent).toBe('Renamed');
  }finally{window.close()}
});

test('gateway answers survive a switch: the sidebar keeps other computers reachable',async()=>{
  let release;
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  routes['/api/inbox']=()=>new Promise(resolve=>{release=()=>resolve({questions:[]})});
  const window=boot(routes);
  try{
  await settle();await settle();
  // Inbox, update-all and other computers' lists go to the gateway whatever computer is selected.
  const inFlight=window.eval('api("/api/inbox",null,true)');
  await settle();
  window.openDeckSession(DECK,'beta');
  await settle();
  release();
  await expect(inFlight).resolves.toEqual({questions:[]});
  await window.eval('loadOtherDecks()');await settle();
  expect(window.document.querySelector('.tab.remote .n').textContent).toBe('alpha');
  expect([...window.document.querySelectorAll('.deck-count')].map(n=>n.textContent)).not.toContain('unavailable');
  }finally{window.close()}
});

test('a read that iOS parked in the background gives up instead of blocking every later poll',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  const window=boot(routes);
  try{
  await settle();await settle();
  routes.__parked='/api/usage';
  await expect(window.eval('api("/api/usage")')).rejects.toMatchObject({offline:true});
  }finally{window.close()}
});

test('project files: browse, open .env, paste a secret and save it with the version that was opened',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),saved=[];
  routes['/api/files']=url=>url.searchParams.get('path')?{path:'/home/demo/projects/alpha/config',home:'/home/demo',parent:'/home/demo/projects/alpha',entries:[{name:'.env',dir:false,size:9,mtime:1}]}
    :{path:'/home/demo/projects/alpha',home:'/home/demo',parent:'/home/demo/projects',entries:[{name:'config',dir:true,size:0,mtime:1}]};
  routes['/api/file']=()=>({path:'/home/demo/projects/alpha/config/.env',content:'TOKEN=\n',hash:'h1',size:7});
  routes['/api/file_save']=(url,options)=>{saved.push(JSON.parse(options.body));return {ok:true,hash:'h2'}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  await window.eval('openFiles()');await settle();
  expect(doc.querySelector('.files-crumbs').textContent).toBe('~/projects/alpha');
  expect(doc.querySelector('.files-crumbs .here').textContent).toBe('alpha');
  doc.querySelector('.files-row.dir').click();await settle();
  doc.querySelector('.files-row').click();await settle();
  // Reading first: wrapped numbered lines and no editable field, so the keyboard stays down.
  expect(doc.querySelector('.files-text')).toBeNull();
  expect([...doc.querySelectorAll('.files-view .code')].map(n=>n.textContent)).toEqual(['TOKEN=']);
  [...doc.querySelectorAll('#files_body button')].find(b=>b.textContent==='Изменить'||b.textContent==='Edit').click();await settle();
  const area=doc.querySelector('.files-text');
  expect(area.value).toBe('TOKEN=\n');
  area.value='TOKEN=pasted-secret\n';area.dispatchEvent(new window.Event('input'));
  [...doc.querySelectorAll('#files_body button')].find(b=>b.textContent==='Сохранить'||b.textContent==='Save').click();await settle();
  expect(saved).toEqual([{path:'/home/demo/projects/alpha/config/.env',content:'TOKEN=pasted-secret\n',hash:'h1'}]);
  // A saved file closes without asking; an edited one asks first.
  area.value='TOKEN=changed\n';area.dispatchEvent(new window.Event('input'));
  const leaving=window.eval('leaveFile()');await settle();
  expect(doc.getElementById('confirm_dlg').open).toBe(true);
  doc.getElementById('confirm_dlg').close();await settle();
  await expect(leaving).resolves.toBe(false);
  expect(doc.querySelector('.files-text').value).toBe('TOKEN=changed\n');
  }finally{window.close()}
});

test('the code font size changes in steps, stays within limits and is remembered',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();
  window.eval('codeFont(1);codeFont(1)');
  expect(window.localStorage.getItem('cc.code-font')).toBe('14');
  expect(window.document.documentElement.style.getPropertyValue('--code-font')).toBe('14px');
  window.eval('for(let i=0;i<30;i++)codeFont(-1)');
  expect(window.localStorage.getItem('cc.code-font')).toBe('9');
  }finally{window.close()}
});

test('switching sessions never shows the previous screen: a skeleton waits for the new one',async()=>{
  let release;
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  routes['/api/sessions']=url=>{
    const wanted=url.searchParams.get('preview');
    const list=()=>({sessions:[session('alpha',{preview:wanted==='alpha'?'ALPHA SCREEN':undefined}),session('beta',{preview:wanted==='beta'?'BETA SCREEN':undefined})]});
    return wanted==='beta'?new Promise(resolve=>{release=()=>resolve(list())}):list();
  };
  const window=boot(routes);
  try{
  const pre=window.document.getElementById('pre');
  await settle();window.eval('setMode("screen")');
  for(let i=0;i<20&&!pre.textContent.includes('ALPHA SCREEN');i++)await settle();
  expect(pre.textContent).toContain('ALPHA SCREEN');
  window.eval('select("beta")');await settle();
  expect(pre.textContent).not.toContain('ALPHA SCREEN');
  expect(pre.querySelector('.screen-skeleton')).not.toBeNull();
  release();
  for(let i=0;i<20&&!pre.textContent.includes('BETA SCREEN');i++)await settle();
  expect(pre.textContent).toContain('BETA SCREEN');
  expect(pre.querySelector('.screen-skeleton')).toBeNull();
  }finally{window.close()}
});

test('history drops an answer for a branch that is no longer selected and never loads a page twice',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),pending={},calls=[];
  const page=(ref,subject,more)=>({repo:'/r',name:'r',branch:ref||'feature',ref:ref||'HEAD',branches:['feature','origin/main'],remote:'origin/main',ahead:0,behind:0,
    commits:[{sha:subject.padEnd(40,'0'),short:subject,author:'a',time:1,subject,files:1,added:1,removed:0}],more});
  routes['/api/git/log']=url=>{calls.push(url.searchParams.get('ref')+':'+url.searchParams.get('skip'));
    if(url.searchParams.get('ref')==='')return new Promise(resolve=>{pending.feature=()=>resolve(page('','old-branch',true))});
    return url.searchParams.get('skip')==='0'?page('origin/main','prod',true):new Promise(resolve=>{pending.more=()=>resolve(page('origin/main','prod-older',false))})};
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'feature',files:[],skipped:0});
  const window=boot(routes);
  try{
  await settle();await settle();
  window.eval('openHistory()');await settle();
  window.eval('historyTab("commits")');
  window.eval('chooseBranch("origin/main")');await settle();
  pending.feature();await settle();
  const subjects=()=>[...window.document.querySelectorAll('.git-subject')].map(n=>n.textContent);
  expect(subjects()).toEqual(['prod']);  // The feature branch answered late and was dropped.
  window.eval('loadHistoryPage();loadHistoryPage()');await settle();
  pending.more();await settle();await settle();
  expect(subjects()).toEqual(['prod','prod-older']);
  expect(calls.filter(c=>c==='origin/main:1')).toHaveLength(1);
  }finally{window.close()}
});

test('a tapped line of an uncommitted change becomes a comment in the session draft',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'main',skipped:0,files:[{path:'app.py',old_path:'app.py',status:'modified',added:1,removed:1,binary:false,truncated:false,
    patch:'diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 3\n'}]});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,message=doc.getElementById('msg');
  message.value='Please check:';message.dispatchEvent(new window.Event('input'));
  window.eval('openHistory()');await settle();await settle();
  const added=doc.querySelector('#git_body .dl.add');
  // Both numbers are there; a phone shows one of them in a column sized for the longest number.
  expect([...added.querySelectorAll('.ln')].map(n=>n.className+'='+n.textContent)).toEqual(['ln o=','ln n=2']);
  expect(doc.querySelector('#git_body .diff').style.getPropertyValue('--ln')).toBe('2');
  added.click();
  doc.querySelector('.diff-comment textarea').value='use a constant';
  doc.querySelector('.diff-comment').requestSubmit();
  expect(message.value).toBe('Please check:\napp.py:2 `b = 3` — use a constant');
  expect(doc.querySelector('.diff-comment')).toBeNull();
  // The commits page answered meanwhile; the open Changes tab was not redrawn under the user.
  expect(doc.querySelector('#project_tabs .on').dataset.tab).toBe('changes');
  }finally{window.close()}
});

test('the session strip shows a quiet summary under the bar and the context with restarts at the bottom',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const routes=routesFor(state),asked=[];
  routes['/api/session_info']=url=>{const name=url.searchParams.get('name');asked.push(name);
    return name==='alpha'?{supported:true,context:{tokens:171390,window:258400,level:'full'},summary:{line:'Payments webhook',text:'Moving payments to Stripe. Tests are next.',at:Math.floor(Date.now()/1000)-120,model:'Claude Haiku',updating:false},started:Math.floor(Date.now()/1000)-3*3600-12*60}:{supported:false}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,$=id=>doc.getElementById(id);
  expect(asked).toContain('alpha');
  expect([$('session_hint').hidden,$('session_meta').hidden]).toEqual([false,false]);
  expect($('hint_line').textContent).toBe('Payments webhook');
  expect($('hint_more').hidden).toBe(true);
  // Restarts and compact on the left, then how long the conversation has run and the context.
  expect([...$('session_meta').children].map(node=>node.id||node.tagName)).toEqual(['BUTTON','BUTTON','b_talk','b_compact','ctx','session_where']);
  // Another computer is connected: the line names this one; nobody is marked for containers, so no second name.
  expect([$('session_where').hidden,$('session_computer').textContent,$('session_containers_box').hidden]).toEqual([false,'gateway',true]);
  expect([$('ctx_age_box').hidden,$('ctx_age').textContent]).toEqual([false,'3ч 12м']);
  expect($('ctx').getAttribute('aria-label')).toContain('Разговор идёт 3ч 12м');
  expect($('ctx_text').textContent).toBe('Контекст 171k / 258k');
  expect($('ctx').dataset.level).toBe('full');
  expect($('ctx_fill').style.width).toBe('66%');
  $('hint_toggle').click();
  expect([$('hint_more').hidden,$('hint_text').textContent,$('hint_toggle').getAttribute('aria-expanded')]).toEqual([false,'Moving payments to Stripe. Tests are next.','true']);
  // The whole note toggles, the open text too; there is no arrow.
  // Selecting its text with the mouse ends in a click too: that is not a request to fold it.
  doc.getSelection=()=>'Tests are next';
  $('hint_more').click();
  expect($('hint_more').hidden).toBe(false);
  delete doc.getSelection;
  $('hint_more').click();
  expect([$('hint_more').hidden,$('session_hint').querySelector('svg')]).toEqual([true,null]);
  $('hint_toggle').click();
  expect($('hint_meta').textContent).toMatch(/^Пересказ: Claude Haiku · /);
  // Limits from Settings colour the bar in this browser.
  $('context_heavy').value='100';$('context_full').value='200';$('context_full').dispatchEvent(new window.Event('change'));
  expect($('ctx').dataset.level).toBe('heavy');
  // Red below yellow is not saved, but the typed number stays: the other field may be the one to change next.
  $('context_full').value='50';$('context_full').dispatchEvent(new window.Event('change'));
  expect([$('ctx').dataset.level,$('context_full').value,$('toast').textContent]).toEqual(['heavy','50','Красный порог должен быть больше жёлтого']);
  expect(JSON.parse(window.localStorage.getItem('cc.context-limits'))).toEqual({heavy:100000,full:200000});
  // Either order works: yellow first above the old red, then red.
  $('context_full').value='200';$('context_full').dispatchEvent(new window.Event('change'));
  $('context_heavy').value='250';$('context_heavy').dispatchEvent(new window.Event('change'));
  expect([$('context_heavy').value,JSON.parse(window.localStorage.getItem('cc.context-limits')).heavy]).toEqual(['250',100000]);
  $('context_full').value='300';$('context_full').dispatchEvent(new window.Event('change'));
  expect(JSON.parse(window.localStorage.getItem('cc.context-limits'))).toEqual({heavy:250000,full:300000});
  expect($('ctx').dataset.level).toBe('fine');
  // A pair left half-typed is replaced by the saved one when Settings open again.
  $('context_full').value='10';$('context_full').dispatchEvent(new window.Event('change'));
  await window.eval('openSettings("look")');
  expect($('context_full').value).toBe('300');
  $('settings_dlg').close();
  window.eval('select("beta")');await settle();await settle();
  // A shell, another agent or an older computer: nothing to show.
  expect([$('session_hint').hidden,$('session_meta').hidden]).toEqual([true,true]);
  }finally{window.close()}
});

test('the code font size is chosen in Settings and shared with the panel buttons',async()=>{
  const window=boot(routesFor({local:()=>({sessions:[session('alpha')]})}));
  try{
  await settle();
  const doc=window.document,pick=doc.getElementById('code_font');
  expect(pick.value).toBe('12');
  pick.value='16';pick.dispatchEvent(new window.Event('change'));
  expect(doc.documentElement.style.getPropertyValue('--code-font')).toBe('16px');
  window.eval('codeFont(1)');
  expect(pick.value).toBe('17');
  }finally{window.close()}
});

test('on a phone the project drawer is not modal: it stays laid out when closed and the scrim closes it',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'main',skipped:0,files:[]});
  const window=boot(routes,null,w=>{w.matchMedia=query=>({matches:/max-width/.test(query),addEventListener(){},removeEventListener(){}})});
  try{
  await settle();await settle();
  const doc=window.document,box=doc.getElementById('project_dlg');
  // Before the first opening it already waits past the edge: not for screen readers, and Tab passes it by.
  expect(box.getAttribute('aria-hidden')).toBe('true');
  box.querySelector('[data-tab]').focus();
  expect(box.contains(doc.activeElement)).toBe(false);
  let modal=0;box.showModal=()=>{modal++};
  doc.getElementById('b_project').click();await settle();
  expect([box.open,modal,doc.body.classList.contains('project-drawer'),box.hasAttribute('aria-hidden')]).toEqual([true,0,true,false]);
  doc.getElementById('scrim').click();
  await new Promise(resolve=>setTimeout(resolve,350));  // The slide out (no transitionend in jsdom).
  expect([box.open,doc.body.classList.contains('project-drawer'),box.getAttribute('aria-hidden')]).toEqual([false,false,'true']);
  box.querySelector('.project-close').focus();
  expect(box.contains(doc.activeElement)).toBe(false);
  }finally{window.close()}
});

test('reopening the project panel on the same tab keeps what it showed while it checks quietly',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);let asked=0,answer;
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/git/changes']=()=>{asked++;return answer};
  answer={repo:'/r',name:'r',branch:'main',skipped:0,files:[{path:'app.py',old_path:'app.py',status:'modified',added:1,removed:0,binary:false,truncated:false,patch:'@@ -1 +1,2 @@\n a\n+b\n'}]};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openHistory()');await settle();await settle();
  const first=doc.querySelector('#git_body .dl.add');
  expect(first).not.toBeNull();
  await window.eval('closeProject()');
  answer={...answer,files:[{...answer.files[0],added:2,patch:'@@ -1 +1,3 @@\n a\n+b\n+c\n'}]};
  window.eval('openProject("changes")');
  // Same nodes right away: no "Loading…" while the drawer slides in.
  expect(doc.querySelector('#git_body .dl.add')).toBe(first);
  await settle();await settle();
  expect(asked).toBe(2);
  expect(doc.querySelectorAll('#git_body .dl.add').length).toBe(2);
  }finally{window.close()}
});

test('on a wide screen the project panel docks on the right, follows the session and is remembered',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const routes=routesFor(state),asked=[];
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/files']=()=>({path:'/home/demo/p',home:'/home/demo',parent:'/home/demo',entries:[]});
  routes['/api/git/changes']=url=>{asked.push(url.searchParams.get('name'));return {repo:'/r',name:url.searchParams.get('name'),branch:'main',head:'',skipped:0,files:[]}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,panel=doc.getElementById('project_dlg');
  expect(panel.hasAttribute('aria-hidden')).toBe(false);
  window.eval('openHistory()');await settle();
  expect(panel.open).toBe(true);
  expect(panel.classList.contains('docked')).toBe(true);
  expect(doc.getElementById('b_project').getAttribute('aria-pressed')).toBe('true');
  expect(window.localStorage.getItem('cc.project')).toBe('changes');
  // The terminal stays usable: a docked panel does not count as an open dialog.
  expect(doc.querySelector('dialog[open]:not(.docked)')).toBeNull();
  window.eval('select("beta")');await settle();await settle();
  expect(asked.slice(-1)).toEqual(['beta']);
  expect(doc.querySelector('#git_body .git-head code').textContent).toBe('beta');
  doc.querySelector('#project_tabs [data-tab="files"]').click();
  expect(doc.getElementById('git_body').hidden).toBe(true);
  expect(doc.getElementById('files_body').hidden).toBe(false);
  expect(window.localStorage.getItem('cc.project')).toBe('files');
  doc.getElementById('b_project').click();await settle();
  expect(panel.open).toBe(false);
  expect(window.localStorage.getItem('cc.project')).toBe('');
  // The sidebar button reopens the last tab and hides the panel again.
  doc.getElementById('b_project').click();await settle();
  expect(panel.open).toBe(true);
  expect(doc.querySelector('#project_tabs .on').dataset.tab).toBe('files');
  expect(doc.getElementById('b_project').getAttribute('aria-pressed')).toBe('true');
  doc.getElementById('b_project').click();await settle();
  expect(panel.open).toBe(false);
  }finally{window.close()}
});

test('sidebar widths change from their edge, are remembered and reset with a double click',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();
  const doc=window.document,root=doc.documentElement.style,handle=doc.getElementById('side_resizer');
  doc.querySelector('aside').getBoundingClientRect=()=>({width:parseInt(root.getPropertyValue("--side-w"))||300});
  handle.dispatchEvent(new window.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
  expect(root.getPropertyValue('--side-w')).toBe('316px');
  expect(window.localStorage.getItem('cc.side-w')).toBe('316');
  // The right sidebar grows when its edge moves left, and never below its minimum.
  doc.getElementById('right_pane').getBoundingClientRect=()=>({width:Math.min(500,parseInt(root.getPropertyValue('--project-w'))||330)});
  doc.getElementById('project_resizer').dispatchEvent(new window.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
  expect(root.getPropertyValue('--project-w')).toBe('320px');
  const right=doc.getElementById('project_resizer');
  right.setPointerCapture=()=>{};
  root.setProperty('--project-w','1100px');
  window.localStorage.setItem('cc.project-w','1100');
  function drag(points,end='pointerup'){
    for(const [type,clientX] of [['pointerdown',100],...points.map(x=>['pointermove',x]),[end,100]])
      right.dispatchEvent(new window.MouseEvent(type,{clientX}));
    expect(root.getPropertyValue('--project-w')).toBe('1100px');
    expect(window.localStorage.getItem('cc.project-w')).toBe('1100');
  }
  drag([]);drag([50]);drag([150,50]);drag([150],'pointercancel');
  right.dispatchEvent(new window.KeyboardEvent('keydown',{key:'ArrowLeft'}));
  drag([]);
  right.dispatchEvent(new window.KeyboardEvent('keydown',{key:'ArrowRight'}));
  expect(window.localStorage.getItem('cc.project-w')).toBe('484');
  handle.dispatchEvent(new window.MouseEvent('dblclick',{bubbles:true}));
  expect(root.getPropertyValue('--side-w')).toBe('');
  expect(window.localStorage.getItem('cc.side-w')).toBeNull();
  }finally{window.close()}
});

test('Changes follows the worktree the agent works in and a picked tree wins',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),asked=[];
  const trees=[{path:'/r',name:'r',branch:'HEAD'},{path:'/r/.claude/worktrees/w2',name:'w2',branch:'worktree-w2'},{path:'/r/.claude/worktrees/w3',name:'w3',branch:'worktree-w3'}];
  const pick=url=>url.searchParams.get('tree')||'/r/.claude/worktrees/w2';
  routes['/api/git/log']=url=>{asked.push('log:'+url.searchParams.get('tree'));return {repo:pick(url),name:'w',branch:'b',ref:'HEAD',branches:['b'],remote:'',ahead:0,behind:0,commits:[],more:false,trees,tree:pick(url),auto:!url.searchParams.get('tree')}};
  routes['/api/git/changes']=url=>{asked.push('changes:'+url.searchParams.get('tree'));return {repo:pick(url),name:'w',branch:'b',head:'',skipped:0,files:[],trees,tree:pick(url),auto:!url.searchParams.get('tree')}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openHistory()');await settle();await settle();
  const select=()=>doc.querySelector('#git_body .git-tree');
  expect(doc.querySelector('#git_body .git-head code').textContent).toBe('r');
  expect(select().value).toBe('');
  expect(select().options[0].textContent).toMatch(/^w2 · worktree-w2 · /);
  // The agent moves on to w3: a quiet check picks it up without a tap.
  routes['/api/git/changes']=url=>({repo:'/r/.claude/worktrees/w3',name:'w3',branch:'worktree-w3',head:'',skipped:0,files:[],trees,tree:url.searchParams.get('tree')||'/r/.claude/worktrees/w3',auto:!url.searchParams.get('tree')});
  await window.eval('pollChanges()');await settle();
  expect(select().options[0].textContent).toMatch(/^w3 · worktree-w3 · /);
  select().value='/r/.claude/worktrees/w3';select().dispatchEvent(new window.Event('change'));await settle();await settle();
  expect(asked.slice(-1)).toEqual(['log:/r/.claude/worktrees/w3']);
  expect(select().value).toBe('/r/.claude/worktrees/w3');
  }finally{window.close()}
});

test('the actions menu keeps restarts, duplicate, rename and close; duplicate keeps agent, folder and model',async()=>{
  const state={local:()=>({sessions:[session('alpha',{agent:'claude-kimi',skip:true,source:{kind:'kimi',model:'k2',label:'Kimi · k2'}})]})};
  const routes=routesFor(state),created=[];
  routes['/api/new']=(url,options)=>{created.push(JSON.parse(options.body));return {name:'alpha-2'}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('sheet(true)');
  const labels=[...doc.querySelectorAll('#sheet .panel button')].filter(b=>b.style.display!=='none'&&!b.closest('[hidden]')&&!b.classList.contains('sheet-cancel')).map(b=>b.textContent);
  expect(labels).toEqual(['Перезапустить — новый разговор','Перезапустить — продолжить разговор','Разговор','Вставить с картинками','Отправить позже','Настроить быстрые сообщения','Дублировать сессию — новый разговор','Переименовать сессию','Закрыть сессию']);
  // Nothing waits: the button by the field stays out of the way, Settings is a gear in the top row on any screen.
  expect(doc.getElementById('b_later').hidden).toBe(true);
  expect(doc.getElementById('b_settings').classList.contains('d-only')).toBe(false);
  expect(doc.getElementById('b_link')).toBeNull();
  window.eval('duplicateSession()');await settle();
  expect(created).toEqual([{name:'alpha',path:'/home/demo/projects/alpha',agent:'claude',skip:true,source:{kind:'kimi',model:'k2'}}]);
  }finally{window.close()}
});

test('output search runs from the bar field and shows results under it without a dialog',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const routes=routesFor(state),asked=[];
  routes['/api/scrollback']=url=>{asked.push(url.searchParams.get('name')+':'+url.searchParams.get('q'));return {query:'boom',total:1,lines:10,matches:[{line:4,text:'boom here',before:[],after:[]}]}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,pop=doc.getElementById('search_pop');
  doc.getElementById('search_q').value='boom';
  doc.getElementById('search_form').requestSubmit();await settle();
  expect(asked).toEqual(['alpha:boom']);
  expect(pop.hidden).toBe(false);
  expect(doc.querySelector('#search_body mark').textContent).toBe('boom');
  expect(doc.querySelector('dialog[open]')).toBeNull();
  doc.getElementById('search_q').dispatchEvent(new window.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  expect(pop.hidden).toBe(true);
  // Another session starts with an empty field.
  window.eval('select("beta")');await settle();
  expect(doc.getElementById('search_q').value).toBe('');
  }finally{window.close()}
});

test('every subscription is under the message field with the one in use standing out; the sidebar has none',async()=>{
  const at=Date.now()/1000;
  const routes=routesFor({local:()=>({sessions:[session('alpha',{agent:'claude'}),session('term',{agent:'shell'})]})});
  routes['/api/usage']=()=>({claude:{windows:[{label:'Week',percent:5,secs:604800,resets_at:at+6*86400+16*3600}]},
    codex:{windows:[{label:'Week',percent:0,secs:604800,resets_at:at+5*3600+600}]},kimi:{error:'not signed in'}});
  const window=boot(routes,null,w=>w.localStorage.setItem('cc.active','alpha'));
  try{
  await settle();await settle();await settle();
  const doc=window.document,items=()=>[...doc.querySelectorAll('#send_state .quota-item')];
  expect(doc.getElementById('integ')).toBeNull();
  expect(items().map(item=>item.querySelector('.ag').className)).toEqual(['ag claude','ag codex']);
  expect(items().map(item=>item.classList.contains('on'))).toEqual([true,false]);
  expect(items()[0].querySelector('.quota-percent').textContent).toBe('95%');
  expect(items()[0].querySelector('.quota-plan').textContent).toMatch(/^\d+%$/);
  // Days while days are left, hours after that.
  expect(items().map(item=>item.querySelector('.quota-reset').textContent)).toEqual(['↻ 7д','↻ 5ч']);
  // A terminal spends none of them, but they are still there to look at.
  window.select('term');await settle();
  expect(items().map(item=>item.classList.contains('on'))).toEqual([false,false]);
  }finally{window.close()}
});

test('the same Telegram bot on another computer can be turned off there from here',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),cleared=[];
  routes['/api/integrations']=()=>({telegram:{available:true,configured:true,paired:true,enabled:true,bot:'deck_bot',duplicates:[{id:DECK,name:'Mac Studio'}]}});
  routes['/deck/'+DECK+'/api/telegram_config']=(url,options)=>{cleared.push(JSON.parse(options.body).clear);return {telegram:{}}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,box=doc.getElementById('telegram_duplicates');
  expect(box.hidden).toBe(false);
  [...box.querySelectorAll('button')].find(b=>/Mac Studio/.test(b.textContent)).click();await settle();
  const confirm=doc.getElementById('confirm_dlg');confirm.returnValue='ok';confirm.close();await settle();
  expect(cleared).toEqual([true]);
  expect(box.hidden).toBe(true);  // Gone at once, without waiting for the server's one-minute memory.
  }finally{window.close()}
});

test('the Telegram card names a computer whose version cannot send its projects and leads to its update',async()=>{
  const routes=routesFor({local:()=>({sessions:[session('alpha')]})});
  let outdated=[{id:DECK,name:'Mac <b>Studio</b>'}];
  routes['/api/integrations']=()=>({telegram:{available:true,configured:true,paired:true,enabled:true,bot:'deck_bot',duplicates:[],outdated,talkless:outdated.length?[{id:"old",name:"Laptop"}]:[]}});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,rows=()=>[...doc.querySelectorAll('#telegram_cards .card-outdated')];
  window.eval('openSettings("notifications")');await settle();
  expect(rows().map(row=>row.querySelector('strong').textContent)).toEqual(['Mac <b>Studio</b>','Laptop']);
  expect(rows()[1].querySelector('p').textContent).not.toBe(rows()[0].querySelector('p').textContent);
  rows()[0].querySelector('button').click();await settle();
  expect(doc.getElementById('hub_computers').hidden).toBe(false);
  expect(doc.getElementById('hub_notifications').hidden).toBe(true);
  outdated=[];
  await window.eval('loadIntegrations()');
  expect(rows()).toEqual([]);
  }finally{window.close()}
});

test('the + of a project heading opens the new session form for that folder',async()=>{
  const state={local:()=>({sessions:[session('alpha',{group:'alpha',path:'/home/demo/projects/alpha/.claude/worktrees/w1'})]})};
  const routes=routesFor(state),created=[];
  routes['/api/projects']=()=>({projects:['alpha']});
  routes['/api/new']=(url,options)=>{created.push(JSON.parse(options.body));return {name:'alpha-2'}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  doc.querySelector('#tabs .grp-row .row-add').click();await settle();
  expect(doc.getElementById('dlg').open).toBe(true);
  expect(doc.getElementById('n_proj').value).toBe('alpha');
  window.eval('createSession()');await settle();
  expect(created[0]).toMatchObject({name:'alpha',project:'alpha',path:'/home/demo/projects/alpha'});
  // Every computer heading offers one too.
  expect(doc.querySelector('#tabs .head-row .deck-head + .row-add')).not.toBeNull();
  }finally{window.close()}
});

test('the ? next to search explains how the panel works',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const doc=window.document;
  doc.getElementById('b_help').click();
  expect(doc.getElementById('help_dlg').open).toBe(true);
  expect(doc.querySelectorAll('#help_dlg .arch-map .a-box').length).toBe(5);
  }finally{window.close()}
});

test('on the focused text screen the keyboard drives the agent menu and Tab keeps browser navigation',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),sent=[];
  routes['/api/send']=(url,options)=>{sent.push(JSON.parse(options.body).key);return {ok:true}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('setMode("screen")');await settle();
  const output=doc.getElementById('pre');output.focus();
  const press=(code,key,extra={})=>output.dispatchEvent(new window.KeyboardEvent('keydown',{code,key,bubbles:true,cancelable:true,...extra}));
  press('Digit2','2');press('ArrowDown','ArrowDown');press('Enter','Enter');press('Tab','Tab',{shiftKey:true});await settle();
  expect(sent).toEqual(['2','Down','Enter']);
  doc.getElementById('msg').focus();
  doc.getElementById('msg').dispatchEvent(new window.KeyboardEvent('keydown',{code:'Digit1',key:'1',bubbles:true,cancelable:true}));await settle();
  expect(sent).toHaveLength(3);  // Typing a message stays typing.
  }finally{window.close()}
});

test('a clean working tree shows the last commit in Changes',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),head='c'.repeat(40);
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'main',head,skipped:0,files:[]});
  routes['/api/git/commit']=url=>({sha:url.searchParams.get('sha'),short:'ccccccc',author:'a',email:'',time:1,parents:[],message:'Ship it',
    files:[{path:'app.py',old_path:'app.py',status:'modified',added:1,removed:0,binary:false,truncated:false,patch:'@@ -1 +1,2 @@\n a\n+b\n'}]});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openHistory()');await settle();await settle();
  expect(doc.querySelector('#git_body .git-title').textContent).toBe('Ship it');
  expect(doc.querySelector('#git_body .diff-path').textContent).toBe('app.py');
  // Lines of a committed change are not comments for the agent.
  expect(doc.querySelector('#git_body .dl.commentable')).toBeNull();
  }finally{window.close()}
});

test('feature groups have their own tab: who works on what, commits not sorted yet and groups, read without waiting',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),now=Date.now()/1000,refreshed=[];
  const commit=(sha,author,subject,time)=>({sha:sha.repeat(40),short:sha.repeat(7),author,time,subject,files:1,added:1,removed:0});
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'main',head:'',skipped:0,files:[]});
  let groups={phase:'ready',model:'Claude Haiku',at:now-120,error:'',
    now:[{author:'Denis',time:now-600,subject:'Fix login',group:'g1',title:'Login'},{author:'Pasha',time:now-60,subject:'Draft docs',group:'',title:''}],
    pending:[commit('d','Pasha','Draft docs',now-60)],
    groups:[{id:'g1',title:'Login',summary:'Sign in with a code',commits:['a'.repeat(40)],authors:['Denis'],last:now-600}],
    commits:{['a'.repeat(40)]:commit('a','Denis','Fix login',now-600)}};
  routes['/api/git/groups']=()=>groups;
  routes['/api/git_group']=(url,options)=>{refreshed.push(JSON.parse(options.body).name);return {ok:true}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openProject("commits")');await settle();await settle();
  // The groups button left Commits for its own tab.
  expect([...doc.querySelectorAll('#git_body button')].map(b=>b.textContent)).not.toContain('Группы фич');
  doc.querySelector('#project_tabs [data-tab="groups"]').click();await settle();await settle();
  expect([...doc.querySelectorAll('.git-now-row')].map(r=>r.textContent)).toEqual([expect.stringContaining('DenisLogin'),expect.stringContaining('PashaDraft docs')]);
  expect(doc.querySelector('.git-now-row:last-child').disabled).toBe(true);
  expect([...doc.querySelectorAll('#git_body .git-section')].map(h=>h.textContent)).toEqual(['Сейчас','Ещё не разобрано','Группы фич']);
  expect(doc.querySelector('#git_body .git-group .git-subject').textContent).toBe('Login');
  expect(doc.querySelector('#git_body .git-group .git-meta').textContent).toContain('Denis');
  // A commit not sorted yet opens from here and its back button says where it leads.
  doc.querySelector('#git_body .git-list .git-row').click();
  expect(doc.querySelector('#git_body .files-up').textContent).toBe('К группам');
  doc.querySelector('#git_body .files-up').click();await settle();
  expect(doc.querySelector('#git_body .git-group .git-subject').textContent).toBe('Login');
  doc.querySelector('#git_body .git-foot button').click();await settle();
  expect(refreshed).toEqual(['alpha']);
  // The server sorts in the background; the open tab picks it up on the quiet poll.
  groups={...groups,phase:'ready',now:[{...groups.now[0]},{...groups.now[1],group:'g2',title:'Docs'}],pending:[],
    groups:[{id:'g2',title:'Docs',summary:'',commits:['d'.repeat(40)],authors:['Pasha'],last:now-60},...groups.groups]};
  await window.eval('pollChanges()');await settle();
  expect([...doc.querySelectorAll('#git_body .git-group .git-subject')].map(n=>n.textContent)).toEqual(['Docs','Login']);
  expect(doc.querySelector('.git-now-row:last-child').textContent).toContain('Docs');
  }finally{window.close()}
});

test('Alt+K opens the switcher, words filter it and Enter opens the session',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const doc=window.document;
  doc.body.dispatchEvent(new window.KeyboardEvent('keydown',{code:'KeyK',key:'k',altKey:true,bubbles:true}));
  expect(doc.getElementById('palette_dlg').open).toBe(true);
  const input=doc.getElementById('palette_q');
  input.value='bet';input.dispatchEvent(new window.Event('input'));
  // This computer's session first, then the same name on the connected Mac.
  expect([...doc.querySelectorAll('.palette-row .palette-label')].map(n=>n.textContent)).toEqual(['beta','beta']);
  expect(doc.querySelectorAll('.palette-row .palette-hint')[1].textContent).toMatch(/^Mac Studio/);
  input.dispatchEvent(new window.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await settle();
  expect(doc.getElementById('palette_dlg').open).toBe(false);
  expect(doc.querySelector('#title b').textContent).toBe('beta');
  }finally{window.close()}
});

test('Markdown opens rendered with a switch to text, and images preview from checked content',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),previews=[];
  routes['/api/files']=()=>({path:'/home/demo/p',home:'/home/demo',parent:'/home/demo',entries:[{name:'README.md',dir:false,size:9},{name:'shot.png',dir:false,size:4}]});
  routes['/api/file']=()=>({path:'/home/demo/p/README.md',content:'# Title\n',hash:'h',size:9});
  routes['/api/file_preview']=url=>{previews.push(url.searchParams.get('path'));return {path:'/home/demo/p/shot.png',type:'image/png',size:4,data:'iVBORw=='}};
  const window=boot(routes);
  window.URL.createObjectURL=()=>'blob:https://panel.test/1';window.URL.revokeObjectURL=()=>{};
  try{
  await settle();await settle();
  const doc=window.document,rows=()=>[...doc.querySelectorAll('.files-row')];
  await window.eval('openFiles()');await settle();
  rows()[0].click();await settle();
  expect(doc.querySelector('#files_body .md h1').textContent).toBe('Title');
  [...doc.querySelectorAll('#files_body button')].find(b=>/Текст|Text/.test(b.textContent)).click();
  expect(doc.querySelector('#files_body .md')).toBeNull();
  expect(doc.querySelector('#files_body .files-view .code').textContent).toBe('# Title');
  [...doc.querySelectorAll('#files_body button')].find(b=>/К папке|folder/i.test(b.textContent)).click();await settle();
  rows()[1].click();await settle();
  expect(previews).toEqual(['/home/demo/p/shot.png']);
  expect(doc.querySelector('#files_body img.files-image').getAttribute('src')).toBe('blob:https://panel.test/1');
  }finally{window.close()}
});

test('a file path on the screen downloads the file; a missing one says why',async()=>{
  const state={local:()=>({sessions:[session('alpha',{preview:'Отправил PDF: /home/demo/suzdal/plan.pdf. Код в src/app.py:12, сайт https://x.test/a.pdf'})]})};
  const routes=routesFor(state),asked=[];
  routes['/api/download']=url=>{asked.push([url.searchParams.get('name'),url.searchParams.get('path')]);
    return url.searchParams.get('path')==='src/app.py'?{__status:400,error:'Файл не найден'}:{__blob:'%PDF'}};
  const window=boot(routes),saved=[];
  window.URL.createObjectURL=()=>'blob:https://panel.test/f';window.URL.revokeObjectURL=()=>{};
  window.HTMLAnchorElement.prototype.click=function(){saved.push([this.download,this.href])};
  try{
  const pre=window.document.getElementById('pre');
  await settle();window.eval('setMode("screen")');
  for(let i=0;i<20&&!pre.querySelector('a.file-link');i++)await settle();
  const links=[...pre.querySelectorAll('a.file-link')];
  expect(links.map(a=>a.textContent)).toEqual(['/home/demo/suzdal/plan.pdf','src/app.py']);
  const tap=a=>a.dispatchEvent(new window.MouseEvent('click',{bubbles:true,cancelable:true}));
  tap(links[0]);await settle();
  expect(saved).toEqual([['plan.pdf','blob:https://panel.test/f']]);
  tap(links[1]);await settle();
  expect(asked).toEqual([['alpha','/home/demo/suzdal/plan.pdf'],['alpha','src/app.py']]);
  expect(saved.length).toBe(1);
  expect(window.document.body.textContent).toContain('Файл не найден');
  // An iOS Home Screen app has no downloads: the share sheet saves the file; a tap that got too old asks for another.
  const shared=[];let refuse=true;
  Object.defineProperty(window.navigator,'userAgent',{value:'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)',configurable:true});
  window.navigator.standalone=true;window.navigator.canShare=data=>data.files.length===1;
  window.navigator.share=async data=>{if(refuse){refuse=false;throw Object.assign(new Error('gesture'),{name:'NotAllowedError'})}shared.push(data.files[0].name)};
  tap(links[0]);await settle();
  expect([saved.length,shared]).toEqual([1,[]]);
  const again=[...window.document.querySelectorAll('#toast button')].find(b=>b.textContent==='Сохранить');
  expect(window.document.getElementById('toast').textContent).toContain('Файл plan.pdf загружен');
  again.click();await settle();
  tap(links[0]);await settle();
  expect([saved.length,shared]).toEqual([1,['plan.pdf','plan.pdf']]);
  }finally{window.close()}
});

test('a file that cannot be shown still offers a download in the file browser',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),asked=[];
  routes['/api/files']=()=>({path:'/home/demo/p',home:'/home/demo',parent:'/home/demo',entries:[{name:'data.zip',dir:false,size:9}]});
  routes['/api/file']=()=>({__status:400,error:'Это не текстовый файл'});
  routes['/api/download']=url=>{asked.push([url.searchParams.get('name'),url.searchParams.get('path')]);return {__blob:'PK'}};
  const window=boot(routes),saved=[];
  window.URL.createObjectURL=()=>'blob:https://panel.test/z';window.URL.revokeObjectURL=()=>{};
  window.HTMLAnchorElement.prototype.click=function(){saved.push(this.download)};
  try{
  await settle();await settle();
  const doc=window.document;
  await window.eval('openFiles()');await settle();
  // Straight from the list, without opening the file.
  doc.querySelector('.files-download').click();await settle();
  expect([asked.pop(),saved.pop()]).toEqual([[null,'/home/demo/p/data.zip'],'data.zip']);
  doc.querySelector('.files-row').click();await settle();
  expect(doc.querySelector('#files_body').textContent).toContain('Это не текстовый файл');
  [...doc.querySelectorAll('#files_body button')].find(b=>/Скачать|Download/.test(b.textContent)).click();await settle();
  expect(asked).toEqual([[null,'/home/demo/p/data.zip']]);
  expect(saved).toEqual(['data.zip']);
  }finally{window.close()}
});

function decision(id,extra={}){
  return {id,session:'alpha',key:'k-'+id,question:'Add the index?',context:'Queries take 4 s.',options:['Yes','Later'],status:'open',
    answer:'',asked:1800000000,sent:null,folder:'/home/demo/p',live:true,title:'alpha',...extra};
}

test('the decisions tab lists what agents wait for, keeps the answer as a draft and sends it',async()=>{
  const state={local:()=>({sessions:[session('alpha',{decisions:2})]})};
  const routes=routesFor(state),asked=[],answers=[],sent=[];
  routes['/api/decisions']=url=>{asked.push(url.searchParams.get('name'));return {decisions:[
    decision('a',{question:'<b>Ship</b> tonight?'}),decision('b',{options:[]})]}};
  routes['/api/decisions_answer']=(url,options)=>{answers.push(JSON.parse(options.body));return {ok:true}};
  routes['/api/decisions_send']=(url,options)=>{sent.push(JSON.parse(options.body).ids);return {sent:1}};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  // The count is on the session, on the sidebar's tab and on the bar button before the tab is opened.
  expect(doc.querySelector('#tabs .dec-count').textContent).toBe('2');
  expect(doc.querySelector('#project_tabs [data-tab="decisions"]').dataset.count).toBe('2');
  window.eval('openProject("decisions")');await settle();
  expect(asked).toEqual(['']);
  expect(doc.getElementById('git_body').hidden).toBe(true);
  const cards=[...doc.querySelectorAll('#decisions_body .dec-card')];
  expect(cards).toHaveLength(2);
  // The agent's text is data: shown as it is, never as markup.
  expect(cards[0].querySelector('.dec-q').textContent).toBe('<b>Ship</b> tonight?');
  expect(cards[0].querySelector('.dec-q b')).toBeNull();
  const send=cards[0].querySelector('.dec-send');
  expect(send.disabled).toBe(true);
  cards[0].querySelector('.dec-option').click();
  expect(cards[0].querySelector('textarea').value).toBe('Yes');
  expect(cards[0].querySelector('.dec-option').getAttribute('aria-pressed')).toBe('true');
  expect(send.disabled).toBe(false);
  await new Promise(resolve=>setTimeout(resolve,800));
  expect(answers).toEqual([{id:'a',answer:'Yes'}]);
  const field=cards[1].querySelector('textarea');
  // Dictation started from a card's microphone lands in that card's field, not in the message draft.
  window.eval('deliverDictation({text:"Not",session:"alpha",target:{decision:"/b"}})');
  expect(field.value).toBe('Not');
  expect(doc.getElementById('msg').value).toBe('');
  field.value='Not now';field.dispatchEvent(new window.Event('input'));
  // Two answers ready: one button sends them all; a draft not saved yet is saved first.
  const footer=doc.querySelector('#decisions_body .dec-footer');
  expect(footer.hidden).toBe(false);
  footer.querySelector('button').click();await settle();await settle();
  expect(answers.at(-1)).toEqual({id:'b',answer:'Not now'});
  expect(sent).toEqual([['a','b']]);
  }finally{window.close()}
});

test('a decision answered elsewhere closes its card even while its field has the cursor, and Send explains',async()=>{
  const state={local:()=>({sessions:[session('alpha',{decisions:1})]})};
  const routes=routesFor(state);
  let status='open';
  routes['/api/decisions']=()=>({decisions:[decision('a',{status,answer:status==='sent'?'Yes':''})]});
  routes['/api/decisions_answer']=()=>{throw new Error('Этот вопрос уже закрыт')};
  routes['/api/decisions_send']=()=>{throw new Error('Нет ответов для отправки')};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openProject("decisions")');await settle();
  let card=doc.querySelector('#decisions_body .dec-card');
  card.querySelector('.dec-option').click();
  card.querySelector('textarea').focus();
  // Answered from Telegram meanwhile: the next poll closes this very card, cursor or not.
  status='sent';
  window.eval('decisions.raw="";loadDecisions()');await settle();await settle();
  card=doc.querySelector('#decisions_body .dec-card');
  expect(card.classList.contains('sent')).toBe(true);
  expect(card.querySelector('.dec-send')).toBeNull();
  // A Send that still reaches a closed question says what happened instead of "nothing to send".
  doc.activeElement.blur();status='open';window.eval('decisions.raw="";loadDecisions()');await settle();await settle();
  doc.querySelector('#decisions_body .dec-card .dec-option').click();
  status='sent';
  doc.querySelector('#decisions_body .dec-card .dec-send').click();await settle();await settle();await settle();
  expect(doc.body.textContent).toContain('На этот вопрос уже ответили');
  expect(doc.body.textContent).not.toContain('Нет ответов для отправки');
  }finally{window.close()}
});

test('one stream: questions on screens above filed decisions, no scope switch; a closed session cannot be answered',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),asked=[];let items=[decision('a',{session:'beta',title:'Duty beta',live:false})];
  routes['/api/decisions']=url=>{asked.push(url.searchParams.get('name'));return {decisions:items}};
  routes['/api/inbox']=()=>({questions:[{session:'alpha',id:'q1',title:'Choose',question:'Pick one',options:[{label:'Yes'}]}]});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openProject("decisions")');await settle();await settle();
  expect(doc.getElementById('b_project').dataset.count).toBe('1');
  expect(doc.getElementById('project_dlg').open).toBe(true);
  expect(doc.querySelector('#decisions_body .dec-scope')).toBeNull();
  expect(asked).toEqual(['']);
  expect(doc.querySelector('#decisions_live .inbox-item')).not.toBeNull();
  expect(doc.querySelector('#project_tabs [data-tab="decisions"]').dataset.count).toBe('1');
  const card=doc.querySelector('#decisions_list .dec-card');
  expect(card.querySelector('.dec-session').textContent).toBe('Duty beta');
  card.querySelector('textarea').value='ok';card.querySelector('textarea').dispatchEvent(new window.Event('input'));
  expect(card.querySelector('.dec-send').disabled).toBe(true);
  expect(card.querySelector('.dec-closed')).not.toBeNull();
  expect(doc.querySelector('#decisions_list .dec-empty').hidden).toBe(true);
  items=[];window.eval('decisions.raw="x";loadDecisions()');await settle();
  // The question on the screen still waits: the list is not "empty".
  expect(doc.querySelector('#decisions_list .dec-empty').hidden).toBe(true);
  }finally{window.close()}
});

function settingsRoutes(state,agents){
  const routes=routesFor(state);
  routes['/api/agents']=()=>agents;
  routes['/api/push']=()=>({available:true,error:'',public_key:'x',devices:[],events:{questions:true,finished:true}});
  routes['/api/backups']=()=>({configured:false,stored:[],report:null});
  routes['/api/lmstudio']=()=>({profiles:[{id:'p1',name:'Studio',url:'http://100.64.0.2:1234',status:'offline',models:[]}],discovery:{}});
  routes['/api/agent_login']=()=>({ok:true});
  return routes;
}

test('settings open on new sections, accept old names and mark what needs attention',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(settingsRoutes(state,{claude:{installed:true,logged_in:false,version:'2.1'},codex:{installed:false}}));
  try{
  await settle();await settle();
  const doc=window.document;
  await window.eval('openSettings("connections")');await settle();
  expect(doc.getElementById('hub_notifications').hidden).toBe(false);
  expect(doc.getElementById('tab_notifications').getAttribute('aria-selected')).toBe('true');
  await window.eval('openSettings("agents")');await settle();
  const claude=doc.querySelector('#agent_cards [data-card="claude"]');
  expect(claude.querySelector('.card-status').textContent).toBe('Вход не выполнен');
  expect(claude.querySelector('.card-status').classList.contains('warn')).toBe(true);
  expect([...doc.querySelectorAll('.hub-nav .attn')].map(b=>b.dataset.section).sort()).toEqual(['agents','backups','models']);  // No push support here, so notifications cannot be asked for.
  expect(doc.querySelector('#setup_card').textContent).toContain('Войдите в Claude или Codex');
  // Signing in runs in its own session: Settings closes so that session is visible.
  claude.querySelector('.card-tools .pri').click();await settle();await settle();
  expect(doc.getElementById('settings_dlg').open).toBe(false);
  }finally{window.close()}
});

test('Escape closes an open settings editor first and asks before dropping a typed key',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(settingsRoutes(state,{claude:{installed:true,logged_in:true},kimi:{installed:true},kimi_config:{configured:false}}));
  try{
  await settle();await settle();
  const doc=window.document,dialog=doc.getElementById('settings_dlg');
  await window.eval('openSettings("agents")');await settle();
  window.eval('openKimi()');
  expect(doc.getElementById('kimi_dlg').hidden).toBe(false);
  expect(doc.querySelector('#agent_cards [data-card="kimi"]').hidden).toBe(true);  // The editor takes the card's place.
  dialog.dispatchEvent(new window.Event('cancel',{cancelable:true}));await settle();
  expect(dialog.open).toBe(true);
  expect(doc.getElementById('kimi_dlg').hidden).toBe(true);
  window.eval('openKimi()');doc.getElementById('kimi_key').value='sk-typed';
  dialog.dispatchEvent(new window.Event('cancel',{cancelable:true}));await settle();
  expect(doc.getElementById('confirm_dlg').open).toBe(true);
  expect(doc.getElementById('kimi_dlg').hidden).toBe(false);
  }finally{window.close()}
});

test('a typed service key asks before Escape drops it and never outlives the settings dialog',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(settingsRoutes(state,{claude:{installed:true,logged_in:true}}));
  try{
  await settle();await settle();
  const doc=window.document,dialog=doc.getElementById('settings_dlg');
  await window.eval('openSettings("agents")');await settle();
  window.eval('openProvider(null,PROVIDER_PRESETS.glm)');doc.getElementById('provider_key').value='sk-typed';
  dialog.dispatchEvent(new window.Event('cancel',{cancelable:true}));await settle();
  expect(doc.getElementById('confirm_dlg').open).toBe(true);
  expect(doc.getElementById('provider_dlg').hidden).toBe(false);
  // Closed by a computer switch or any other way: the key is not left in a hidden field for the next computer.
  doc.getElementById('confirm_dlg').close();dialog.close();dialog.dispatchEvent(new window.Event('close'));await settle();
  expect(doc.getElementById('provider_dlg').hidden).toBe(true);
  expect(doc.getElementById('provider_key').value).toBe('');
  }finally{window.close()}
});

test('files dropped on the window are uploaded to the open session',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state)),uploads=[];
  try{
  await settle();await settle();
  // The upload itself (XHR with progress) is covered by the paperclip; here the drop must reach it.
  window.uploadImages=files=>uploads.push(...files.map(f=>f.name));
  const drag=type=>{const e=new window.Event(type,{bubbles:true,cancelable:true});
    Object.defineProperty(e,'dataTransfer',{value:{types:['Files'],files:[new window.File(['png'],'shot.png',{type:'image/png'})],dropEffect:''}});return e};
  window.document.body.dispatchEvent(drag('dragover'));
  expect(window.document.getElementById('drop_zone').hidden).toBe(false);
  expect(window.document.getElementById('drop_title').textContent).toBe('Отпустите, чтобы приложить к «alpha»');
  const drop=drag('drop');window.document.body.dispatchEvent(drop);
  expect(drop.defaultPrevented).toBe(true);
  expect(window.document.getElementById('drop_zone').hidden).toBe(true);
  await settle();await settle();
  expect(uploads).toEqual(['shot.png']);
  }finally{window.close()}
});

test('switching computers keeps the computers in one order in the sidebar',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const heads=()=>[...window.document.querySelectorAll('#tabs .deck-head .deck-name')].map(n=>n.textContent);
  const before=heads();
  // The selected computer is named in the row above the list, the other one by its heading.
  const named=()=>window.document.getElementById('srv_name').textContent;
  expect([named(),...before]).toEqual(['gateway','Mac Studio']);
  const srv=window.document.getElementById('srv');
  window.localStorage.setItem('deck.'+DECK+'.cc.server',JSON.stringify({ip:'203.0.113.7',hostname:'mac'}));
  window.openDeckSession(DECK,'beta');
  // Right after the switch, before the new computer answers, its last known address is already there.
  expect(srv.title).toContain('203.0.113.7');
  await settle();await settle();
  expect(named()).toBe('Mac Studio');
  expect(heads()).toEqual(['gateway','Mac Studio']);
  // The computer we left keeps its project headings in its section.
  expect([...window.document.querySelectorAll('#tabs .grp')].map(n=>n.textContent)).toEqual(['demo','demo']);
  window.openDeckSession('','alpha');await settle();await settle();
  expect(heads()).toEqual(before);
  }finally{window.close()}
});

test('returning to the app with a stale keyboard height and nothing focused fills the screen again',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const viewport={height:400,scale:1,offsetTop:0,listeners:{},addEventListener(type,fn){this.listeners[type]=fn}};
  const window=boot(routesFor(state),null,w=>{
    w.matchMedia=query=>({matches:/pointer:coarse|max-width/.test(query),addEventListener(){},removeEventListener(){}});
    Object.defineProperty(w,'visualViewport',{value:viewport});
    Object.defineProperty(w.HTMLHtmlElement.prototype,'clientHeight',{get:()=>844});
  });
  try{
  await settle();await settle();
  const doc=window.document,height=()=>doc.documentElement.style.getPropertyValue('--app-h');
  doc.getElementById('msg').focus();viewport.listeners.resize();
  expect(height()).toBe('400px');  // A real keyboard: the field is focused.
  Object.defineProperty(doc,'hidden',{configurable:true,get:()=>true});doc.dispatchEvent(new window.Event('visibilitychange'));
  expect(doc.activeElement).not.toBe(doc.getElementById('msg'));
  Object.defineProperty(doc,'hidden',{configurable:true,get:()=>false});doc.dispatchEvent(new window.Event('visibilitychange'));
  await new Promise(resolve=>setTimeout(resolve,750));
  expect(height()).toBe('844px');  // iOS still reports 400 px, but no keyboard can be up.
  }finally{window.close()}
});

test('a connected computer with no sessions offers to start one there',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);routes['/deck/'+DECK+'/api/sessions']=()=>({sessions:[]});
  const window=boot(routes);
  try{
  await settle();await settle();
  const start=window.document.querySelector('#tabs .deck-new');
  expect(start.getAttribute('aria-label')).toBe('Создать на «Mac Studio»');
  start.click();await settle();
  expect(window.eval('selectedDeck')).toBe(DECK);
  expect(window.document.getElementById('dlg').open).toBe(true);
  }finally{window.close()}
});

test('a found computer that is already connected says so instead of offering to connect',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=settingsRoutes(state,{claude:{installed:true,logged_in:true}});
  routes['/api/decks']=()=>({decks:[{id:DECK,name:'Mac Studio',url:'http://100.64.0.2:8790',username:'demo'}],
    discovery:{phase:'done',results:[{name:'MacBook Pro',url:'http://100.64.0.2:8790'},{name:'RED',url:'http://100.64.0.9:8790'}]}});
  const window=boot(routes);
  try{
  await settle();await settle();
  await window.eval('openSettings("computers")');await settle();
  const rows=[...window.document.querySelectorAll('#deck_discovery_results .hub-row')];
  expect(rows[0].querySelector('.card-status').textContent).toBe('Подключено как «Mac Studio»');
  expect(rows[0].querySelector('button').getAttribute('aria-label')).toBe('Открыть: Mac Studio');
  expect(rows[1].querySelector('button').getAttribute('aria-label')).toBe('Подключить: RED');
  }finally{window.close()}
});

test('background refreshes never move an editor being typed in or overwrite unsaved fields',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=settingsRoutes(state,{claude:{installed:true,logged_in:true},kimi:{installed:true},kimi_config:{configured:false}});
  routes['/api/project_directory']=()=>({directory:'/home/demo/projects'});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  await window.eval('openSettings("general")');await settle();
  const folder=doc.getElementById('project_directory');
  expect(folder.value).toBe('/home/demo/projects');
  folder.value='/home/demo/typed-but-not-saved';
  window.eval('openKimi()');await settle();
  expect(folder.value).toBe('/home/demo/typed-but-not-saved');  // Opening the Kimi editor did not reload the form.
  const key=doc.getElementById('kimi_key');key.focus();key.value='sk-half';
  window.eval('renderHub()');
  expect(doc.activeElement).toBe(key);
  expect(key.value).toBe('sk-half');
  }finally{window.close()}
});

test('a computer switch does not carry backups or a recovery code to the next computer',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=settingsRoutes(state,{claude:{installed:true,logged_in:true}});
  routes['/api/backups']=()=>({configured:true,key_id:'abcd1234',last:1,stored:[],report:null});
  routes['/deck/'+DECK+'/api/backups']=()=>({__status:404,error:'not found'});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  await window.eval('openSettings("backups")');await settle();
  expect(doc.getElementById('backup_status').textContent).toBe('Включены');
  doc.getElementById('backup_code').textContent='AD1-SECRET';doc.getElementById('backup_code_card').hidden=false;
  window.openDeckSession(DECK,'beta');await settle();
  expect(window.eval('backupStatus')).toBeNull();
  expect(doc.getElementById('backup_status').textContent).toBe('');
  expect(doc.getElementById('backup_code').textContent).toBe('');
  expect(doc.getElementById('backup_code_card').hidden).toBe(true);
  }finally{window.close()}
});

test('desktop keeps the typing focus across a tab switch, and Option+K on a Mac still types',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state),null,w=>Object.defineProperty(w.navigator,'platform',{value:'MacIntel'}));
  try{
  await settle();await settle();
  const doc=window.document,msg=doc.getElementById('msg');
  msg.focus();
  Object.defineProperty(doc,'hidden',{configurable:true,get:()=>true});doc.dispatchEvent(new window.Event('visibilitychange'));
  expect(doc.activeElement).toBe(msg);
  Object.defineProperty(doc,'hidden',{configurable:true,get:()=>false});
  const option=new window.KeyboardEvent('keydown',{code:'KeyK',key:'˚',altKey:true,bubbles:true,cancelable:true});
  msg.dispatchEvent(option);
  expect(option.defaultPrevented).toBe(false);
  expect(doc.getElementById('palette_dlg').open).toBe(false);
  }finally{window.close()}
});

test('a diff comment goes to the session whose history is open, and New session never lands on the wrong computer',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const routes=routesFor(state);routes['/deck/'+DECK+'/api/sessions']=()=>({sessions:[]});
  const window=boot(routes);
  try{
  await settle();await settle();
  window.eval('hist.session="alpha";select("beta")');
  window.eval('appendToMessage("app.py:1 — fix")');
  expect(window.eval('messageDrafts.get("alpha")')).toBe('app.py:1 — fix');
  expect(window.document.getElementById('msg').value).toBe('');
  window.eval('uploading=true');
  window.document.querySelector('#tabs .deck-new').click();await settle();
  expect(window.eval('selectedDeck')).toBe('');
  expect(window.document.getElementById('dlg').open).toBe(false);
  }finally{window.close()}
});

test('a folder that cannot be listed offers a retry instead of loading forever',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);let fail=true;
  routes['/api/files']=url=>fail?{__status:400,error:'Папка не найдена'}:{path:url.searchParams.get('path')||'/home/demo/p',home:'/home/demo',parent:null,entries:[]};
  const window=boot(routes);
  try{
  await settle();await settle();
  await window.eval('openFiles()');await settle();
  const doc=window.document;
  expect(doc.querySelector('#files_body .diff-note').textContent).toBe('Папка не найдена');
  fail=false;[...doc.querySelectorAll('#files_body button')].find(b=>/Повторить|Retry/.test(b.textContent)).click();await settle();
  expect(doc.querySelector('.files-crumbs').textContent).toBe('~/p');
  // A crumb jumps straight to that folder.
  doc.querySelector('.files-crumbs button').click();await settle();
  expect(doc.querySelector('.files-crumbs .here').textContent).toBe('~');
  }finally{window.close()}
});

test('a pending question marks its session in the list and the digits answer it',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const routes=routesFor(state),answers=[];
  routes['/api/question']=url=>url.searchParams.get('name')==='alpha'?{question:{id:'q1',title:'Deploy?',progress:'',selected:0,options:[{label:'Yes',text:false},{label:'No',text:false},{label:'Type something',text:true}]}}:{question:null};
  routes['/api/answer']=(url,options)=>{answers.push(JSON.parse(options.body));return {ok:true}};
  const window=boot(routes);
  try{
  await settle();await settle();
  window.eval('select("alpha");loadQuestion()');
  for(let i=0;i<20&&!window.document.querySelector('#question .q-opt');i++)await settle();
  window.eval('renderTabs()');
  const state=name=>window.document.querySelector(`#tabs [data-session="${name}"] .state`)?.className||'';
  expect(state('alpha')).toContain('ask');
  expect(state('beta')).not.toContain('ask');
  const press=code=>window.dispatchEvent(new window.KeyboardEvent('keydown',{code,key:code.slice(-1),bubbles:true}));
  press('Digit3');await settle();  // A free-text option is never answered blindly.
  expect(answers).toEqual([]);
  press('Digit2');await settle();
  expect(answers).toEqual([{name:'alpha',id:'q1',index:1}]);
  }finally{window.close()}
});

test('tapping a notification opens its session on cold start and when the app resumes',async()=>{
  const state={local:()=>({sessions:[session('alpha',{activity:9}),session('api')]})};
  const window=boot(routesFor(state),{deck:'',session:'api'});
  try{
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('api');
  expect(window.notificationTargets.size).toBe(0);
  // Back from the background: a tap on another notification while the app was suspended.
  window.notificationTargets.set('/__agent-deck-open',JSON.stringify({deck:'',session:'alpha',at:Date.now()}));
  window.document.dispatchEvent(new window.Event('visibilitychange'));
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  // A notification from another computer switches to it and opens that session.
  window.notificationTargets.set('/__agent-deck-open',JSON.stringify({deck:DECK,session:'beta',at:Date.now()}));
  window.dispatchEvent(new window.Event('focus'));
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('beta');
  }finally{window.close()}
});

test('a notification that lands after the app became visible is still opened',async()=>{
  const state={local:()=>({sessions:[session('alpha',{activity:9}),session('api')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  window.document.dispatchEvent(new window.Event('visibilitychange'));
  await new Promise(resolve=>setTimeout(resolve,400));
  // The service worker stores the target only now, after the page has already checked once.
  window.notificationTargets.set('/__agent-deck-open',JSON.stringify({deck:'',session:'api',at:Date.now()}));
  await new Promise(resolve=>setTimeout(resolve,1000));
  expect(window.document.querySelector('#title b').textContent).toBe('api');
  // The worker's last resort navigates to /#session; the page follows the hash.
  window.location.hash='#alpha';
  await settle();await settle();
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  }finally{window.close()}
});

test('a lost connection shows the status pill instead of errors and recovers on its own',async()=>{
  const state={local:()=>({__network:true})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const pill=window.document.getElementById('conn');
  expect(pill.hidden).toBe(false);
  expect(pill.classList.contains('bad')).toBe(true);
  expect(window.document.getElementById('toast').classList.contains('on')).toBe(false);
  state.local=()=>({__html:true});   // A proxy page answering 200 with HTML must not crash the list.
  await window.load();await settle();
  expect(window.problems.filter(p=>!p.includes('window.focus'))).toEqual([]);
  expect(pill.classList.contains('bad')).toBe(true);
  state.local=()=>({sessions:[session('alpha')]});
  await window.load();await settle();
  expect(pill.textContent).toBe('Связь восстановлена');
  expect(window.document.querySelector('#title b').textContent).toBe('alpha');
  await new Promise(resolve=>setTimeout(resolve,1700));
  expect(pill.hidden).toBe(true);
  }finally{window.close()}
});

const phone=w=>{w.matchMedia=query=>({matches:/max-width/.test(query),addEventListener(){},removeEventListener(){}})};
const gitRoutes=routes=>{
  routes['/api/git/log']=()=>({repo:'/r',name:'r',branch:'main',ref:'HEAD',branches:['main'],remote:'',ahead:0,behind:0,commits:[],more:false});
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'main',skipped:0,files:[]});
  return routes;
};

test('a message over the phone drawer sits on the page, not clipped inside the drawer; a modal dialog keeps its own',async()=>{
  const window=boot(gitRoutes(routesFor({local:()=>({sessions:[session('alpha')]})})),null,phone);
  try{
  await settle();await settle();
  const doc=window.document,note=doc.getElementById('toast');
  doc.getElementById('b_project').click();await settle();
  expect(doc.body.classList.contains('project-drawer')).toBe(true);
  window.eval('toast("Saved","success")');
  expect(note.parentNode).toBe(doc.body);
  // A modal dialog is in the top layer: a message outside it would be under it.
  doc.getElementById('confirm_dlg').showModal();
  window.eval('toast("Failed")');
  expect(note.parentNode).toBe(doc.getElementById('confirm_dlg'));
  }finally{window.close()}
});

test('with the keyboard up the open summary gives its room to the terminal and the headline stays',()=>{
  const css=fs.readFileSync(path.resolve(__dirname,'../../frontend/style.css'),'utf8');
  const rule=css.split('\n').find(line=>line.includes('body.keyboard-open #hint_more'));
  expect(rule).toMatch(/body\.keyboard-open #hint_more\{display:none!important\}/);
  expect(css).not.toMatch(/body\.keyboard-open (#session_hint|\.session-hint|#hint_line|#hint_toggle)[,{]/);
});

test('decisions of every computer in one list, each answered on its own computer, and the list keeps checking',async()=>{
  const routes=gitRoutes(routesFor({local:()=>({sessions:[session('alpha')]})})),asked=[],sent=[];
  routes['/deck/'+DECK+'/api/sessions']=()=>({sessions:[session('alpha')]});
  routes['/api/decisions']=()=>({decisions:[decision('a',{question:'Here?',asked:1800000000})]});
  routes['/deck/'+DECK+'/api/decisions']=()=>{asked.push(1);return {decisions:[decision('a',{question:'There?',asked:1800000100})]}};
  routes['/deck/'+DECK+'/api/decisions_answer']=()=>({ok:true});
  routes['/deck/'+DECK+'/api/decisions_send']=(url,options)=>{sent.push(JSON.parse(options.body).ids);return {sent:1}};
  const window=boot(routes,null,w=>{
    const timeout=w.setTimeout;w.setTimeout=(fn,ms,...args)=>timeout(fn,ms===4000?40:ms,...args);  // The poll, quickly.
  });
  try{
  await settle();await settle();
  const doc=window.document,questions=()=>[...doc.querySelectorAll('#decisions_body .dec-q')].map(c=>c.textContent);
  window.eval('openProject("decisions")');await settle();await settle();
  // Newest first, whatever computer it is on; the same id on two computers is two decisions.
  expect(questions()).toEqual(['There?','Here?']);
  expect(doc.querySelector('#decisions_list .dec-meta').textContent).toContain('Mac Studio');
  const card=doc.querySelector('#decisions_list .dec-card');
  card.querySelector('.dec-option').click();card.querySelector('.dec-send').click();
  await settle();await settle();
  expect(sent).toEqual([['a']]);
  const before=asked.length;
  await new Promise(resolve=>setTimeout(resolve,200));
  expect(asked.length).toBeGreaterThan(before);
  }finally{window.close()}
});

test('a silent computer never holds the list back, a pressed button is never redrawn away, and only the sent card waits',async()=>{
  const routes=gitRoutes(routesFor({local:()=>({sessions:[session('alpha',{decisions:1})]})})),asked=[],sent=[];
  let items=[decision('a',{question:'Here?',asked:1800000000})];
  routes['/deck/'+DECK+'/api/sessions']=()=>({sessions:[session('alpha')]});
  routes['/deck/'+DECK+'/api/decisions']=()=>new Promise(()=>{});  // Offline: never answers.
  routes['/api/decisions']=()=>{asked.push(1);return {decisions:items}};
  routes['/api/decisions_answer']=()=>({ok:true});
  routes['/api/decisions_send']=(url,options)=>{sent.push(JSON.parse(options.body).ids);return new Promise(()=>{})};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,questions=()=>[...doc.querySelectorAll('#decisions_body .dec-q')].map(c=>c.textContent);
  window.eval('openProject("decisions")');await settle();await settle();
  expect(questions()).toEqual(['Here?']);
  // A finger is on the card when a new decision arrives: nothing moves until it is lifted, then the card is the same node.
  const card=doc.querySelector('#decisions_list .dec-card'),option=card.querySelector('.dec-option');
  option.dispatchEvent(new window.Event('pointerdown',{bubbles:true}));
  items=[decision('b',{question:'New?',asked:1800000500}),...items];
  window.eval('decisions.raw="";loadDecisions()');await settle();
  expect(questions()).toEqual(['Here?']);
  option.dispatchEvent(new window.Event('pointerup',{bubbles:true}));option.click();await settle();
  expect(questions()).toEqual(['New?','Here?']);
  expect(doc.querySelector('#decisions_list .dec-card[data-ref="/a"]')).toBe(card);
  // A count that changes in the session list asks that computer at once, not at the next check.
  const before=asked.length;
  window.eval('sessions[0].decisions=2;markDecisionCount()');await settle();
  expect(asked.length).toBe(before+1);
  // Sending one answer leaves the other card free.
  card.querySelector('.dec-send').click();await settle();
  expect(sent).toEqual([['a']]);
  expect(card.querySelector('.dec-send').textContent).toBe('Отправляю…');
  const other=doc.querySelector('#decisions_list .dec-card[data-ref="/b"]');
  other.querySelector('.dec-option').click();
  expect(other.querySelector('.dec-send').disabled).toBe(false);
  }finally{window.close()}
});

test('a failed check keeps the summary and the context on screen; another session starts empty',async()=>{
  const routes=routesFor({local:()=>({sessions:[session('alpha'),session('beta')]})});let answer='ok';
  routes['/api/session_info']=()=>answer==='down'?{__network:true}:answer==='broken'?{__status:500,error:'boom'}
    :{supported:true,context:{tokens:90000,window:200000},summary:{line:'Payments webhook',text:'Tests are next.',at:1,model:'Claude Haiku',updating:false},started:1};
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document,shown=()=>[doc.getElementById('session_hint').hidden,doc.getElementById('session_meta').hidden,doc.getElementById('hint_line').textContent];
  expect(shown()).toEqual([false,false,'Payments webhook']);
  answer='down';await window.eval('loadSessionInfo()');
  expect(shown()).toEqual([false,false,'Payments webhook']);
  answer='broken';await window.eval('loadSessionInfo()');
  expect(shown()).toEqual([false,false,'Payments webhook']);
  // What is kept belongs to this session only: one that cannot be read shows nothing.
  window.eval('select("beta")');await settle();await settle();
  expect(shown().slice(0,2)).toEqual([true,true]);
  }finally{window.close()}
});

function fileRoutes(){
  const routes=gitRoutes(routesFor({local:()=>({sessions:[session('alpha')]})}));
  routes['/api/files']=()=>({path:'/home/demo/p',home:'/home/demo',parent:'/home/demo',entries:[{name:'notes.txt',dir:false,size:4},{name:'doc.pdf',dir:false,size:4}]});
  routes['/api/file']=()=>({path:'/home/demo/p/notes.txt',content:'one\n',hash:'h',size:4});
  routes['/api/file_preview']=()=>({path:'/home/demo/p/doc.pdf',type:'application/pdf',size:4,data:'JVBERg=='});
  return routes;
}
const button=(doc,label)=>[...doc.querySelectorAll('#files_body button')].find(b=>b.textContent===label);

test('the phone drawer comes back with the file it showed: it can be edited and saved, and a PDF link still opens',async()=>{
  const window=boot(fileRoutes(),null,phone),revoked=[];
  window.URL.createObjectURL=()=>'blob:https://panel.test/pdf';window.URL.revokeObjectURL=url=>revoked.push(url);
  try{
  await settle();await settle();
  const doc=window.document,rows=()=>[...doc.querySelectorAll('.files-row')];
  await window.eval('openFiles()');await settle();
  rows()[0].click();await settle();
  expect(doc.querySelector('#files_body .files-view .code').textContent).toBe('one');
  await window.eval('closeProject()');
  window.eval('openProject("files")');await settle();
  button(doc,'Изменить').click();
  const area=doc.querySelector('.files-text');
  expect(area.value).toBe('one\n');
  expect(button(doc,'Сохранить').disabled).toBe(true);
  area.value='two\n';area.dispatchEvent(new window.Event('input'));
  expect(button(doc,'Сохранить').disabled).toBe(false);
  // Unsaved text: closing asks, and refusing keeps the drawer and the text.
  const closing=window.eval('closeProject()');await settle();
  expect(doc.getElementById('confirm_dlg').open).toBe(true);
  doc.getElementById('confirm_dlg').close();await closing;
  expect([doc.getElementById('project_dlg').open,doc.querySelector('.files-text').value]).toEqual([true,'two\n']);
  area.value='one\n';area.dispatchEvent(new window.Event('input'));
  button(doc,'К папке').click();await settle();
  rows()[1].click();await settle();
  await window.eval('closeProject()');
  window.eval('openProject("files")');await settle();
  expect(doc.querySelector('#files_body a.btn').getAttribute('href')).toBe('blob:https://panel.test/pdf');
  expect(revoked).toEqual([]);
  }finally{window.close()}
});

test('a closed sidebar lets a clean file go and shows the folder; unsaved text is never dropped by a close',async()=>{
  const window=boot(fileRoutes()),revoked=[];
  window.URL.createObjectURL=()=>'blob:https://panel.test/pdf';window.URL.revokeObjectURL=url=>revoked.push(url);
  try{
  await settle();await settle();
  const doc=window.document,rows=()=>[...doc.querySelectorAll('.files-row')],box=doc.getElementById('project_dlg');
  await window.eval('openFiles()');await settle();
  rows()[1].click();await settle();
  await window.eval('closeProject()');
  expect(revoked).toEqual(['blob:https://panel.test/pdf']);
  window.eval('openProject("files")');await settle();
  // No link to a freed blob and no reader over a forgotten file: the folder.
  expect([doc.querySelector('#files_body a.btn'),rows().length]).toEqual([null,2]);
  rows()[0].click();await settle();
  button(doc,'Изменить').click();
  const area=doc.querySelector('.files-text');
  area.value='typed\n';area.dispatchEvent(new window.Event('input'));
  box.close();  // Closed without the question, as a computer switch closes every dialog.
  expect([window.eval('filesDirty()'),doc.querySelector('.files-text').value]).toEqual([true,'typed\n']);
  }finally{window.close()}
});

test('a download says it started and more taps on the same file do not start it again',async()=>{
  const routes=fileRoutes(),asked=[];let release;
  routes['/api/download']=url=>new Promise(resolve=>{asked.push(url.searchParams.get('path'));release=()=>resolve({__blob:'PK'})});
  const window=boot(routes),saved=[];
  window.URL.createObjectURL=()=>'blob:https://panel.test/z';window.URL.revokeObjectURL=()=>{};
  window.HTMLAnchorElement.prototype.click=function(){saved.push(this.download)};
  try{
  await settle();await settle();
  const doc=window.document,note=doc.getElementById('toast');
  await window.eval('openFiles()');await settle();
  const [first,second]=doc.querySelectorAll('.files-download');
  first.click();first.click();await settle();
  expect(asked).toEqual(['/home/demo/p/notes.txt']);
  expect([note.textContent,note.classList.contains('info'),note.classList.contains('on')]).toEqual(['Скачиваю файл notes.txt…',true,true]);
  // Another file is not held back, and the first one can be downloaded again once it has arrived.
  second.click();await settle();
  expect(asked).toEqual(['/home/demo/p/notes.txt','/home/demo/p/doc.pdf']);
  release();await settle();
  const finishFirst=asked.length;
  first.click();await settle();
  expect(asked.length).toBe(finishFirst);  // Still loading: only doc.pdf was released.
  }finally{window.close()}
});

test('the line-number column is sized for the longer of the two numbers',async()=>{
  const routes=gitRoutes(routesFor({local:()=>({sessions:[session('alpha')]})}));
  routes['/api/git/changes']=()=>({repo:'/r',name:'r',branch:'main',skipped:0,files:[{path:'app.py',old_path:'app.py',status:'modified',added:0,removed:1,binary:false,truncated:false,
    patch:'@@ -8,3 +100,2 @@\n a\n-b\n c\n'}]});
  const window=boot(routes);
  try{
  await settle();await settle();
  window.eval('openHistory()');await settle();await settle();
  const diff=window.document.querySelector('#git_body .diff');
  // Old numbers 8-10, new ones 100-101: a phone shows the new number on unchanged lines.
  expect([...diff.querySelectorAll('.dl.ctx .ln.n')].map(n=>n.textContent)).toEqual(['100','101']);
  expect(diff.style.getPropertyValue('--ln')).toBe('3');
  }finally{window.close()}
});

test('the screen draws the newest lines and more of them when scrolled to the top',async()=>{
  const state={local:()=>({sessions:[session('alpha'),session('beta')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const doc=window.document,text=Array.from({length:900},(_,i)=>'line '+i).join('\n');
  const draw=name=>window.eval(`updateScreen({name:'${name}',preview:${JSON.stringify(text+'\n'+name)}},true)`);
  const shown=()=>[...doc.querySelectorAll('#pre .ln')].map(n=>n.textContent);
  draw('alpha');
  expect(shown()).toHaveLength(200);
  expect(shown()[0]).toBe('line 701');
  window.eval('screenMore()');
  expect(shown()).toHaveLength(800);
  expect(shown()[0]).toBe('line 101');
  window.eval('screenMore()');
  expect(shown()[0]).toBe('line 0');
  expect(window.eval('screenView.cut')).toBe(false);
  // Another session starts again from its newest lines.
  draw('beta');
  expect(shown()).toHaveLength(200);
  }finally{window.close()}
});

test('what tmux forgot is drawn above the screen from the conversation, without what the screen still shows',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const turns=[{role:'user',text:'Пройди доску и проверь задачи'},{role:'assistant',text:'## Нужен один ответ\n\n**#1735.** Кнопка «Сохранить» в записи.'},
    {role:'user',text:'Только состав услуг, пожалуйста'},{role:'assistant',text:'Готово: автосохранение снято у состава услуг.'}];
  const window=boot({...routesFor(state),'/api/session_info':()=>({supported:true}),'/api/conversation':()=>({supported:true,turns})});
  try{
  await settle();await settle();
  const doc=window.document,draw=text=>window.eval(`updateScreen({name:'alpha',preview:${JSON.stringify(text)}},true)`);
  window.eval("activate('alpha')");await settle();await settle();
  // Claude's screen: the last question and the answer, wrapped and marked its own way.
  draw('> Только состав услуг,\n  пожалуйста\n\n⏺ Готово: автосохранение снято у\n  состава услуг.\n\n> ');
  await settle();await settle();
  const history=doc.querySelector('#pre .screen-history');
  expect([...history.querySelectorAll('.talk-who')].map(n=>n.textContent)).toEqual(['Вы','Агент']);
  expect(history.querySelector('.talk-md h2').textContent).toBe('Нужен один ответ');
  // It stays above the terminal lines when the screen is drawn again.
  draw('> Только состав услуг,\n  пожалуйста\n\n⏺ Готово: автосохранение снято у\n  состава услуг.\n\n> ok');
  expect(doc.getElementById('pre').firstChild).toBe(history);
  // While tmux still has older lines to draw, nothing is added.
  draw(Array.from({length:300},(_,i)=>'line '+i).join('\n'));
  expect(doc.querySelector('#pre .screen-history')).toBeNull();
  }finally{window.close()}
});

test('a redraw of the screen keeps the thumbnails already drawn; a failed one is drawn anew',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const doc=window.document,draw=text=>window.eval(`updateScreen({name:'alpha',preview:${JSON.stringify(text)}},true)`);
  draw('done\n/tmp/shots/one.png\nBrewed for 1s');
  const first=doc.querySelector('#pre .img-strip'),image=first.querySelector('img');
  draw('done\n/tmp/shots/one.png\nBrewed for 2s');
  expect(doc.querySelector('#pre').textContent).toContain('Brewed for 2s');
  expect(doc.querySelectorAll('#pre .img-strip').length).toBe(1);
  expect(doc.querySelector('#pre .img-strip img')).toBe(image);
  draw('done\n/tmp/shots/two.png\nBrewed for 3s');
  expect(doc.querySelector('#pre .img-strip')).not.toBe(first);
  const second=doc.querySelector('#pre .img-strip');
  second.querySelector('img').onerror();
  draw('done\n/tmp/shots/two.png\nBrewed for 4s');
  expect(doc.querySelector('#pre .img-strip')).not.toBe(second);
  expect(doc.querySelectorAll('#pre .img-strip img').length).toBe(0);
  // The pause is over (the file was written a moment after its path was printed): the picture is tried again.
  window.eval('missingImages.clear()');
  draw('done\n/tmp/shots/two.png\nBrewed for 5s');
  expect(doc.querySelectorAll('#pre .img-strip img').length).toBe(1);
  }finally{window.close()}
});

test('a photo copied with its caption is offered, not lost, when pasted by the menu',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state),null,w=>w.localStorage.setItem('cc.active','alpha'));
  try{
  await settle();await settle();
  const doc=window.document,photo=new window.File(['x'],'photo.jpg',{type:'image/jpeg'}),sent=[];
  window.uploadImages=files=>sent.push(...files);
  const paste=(types,files)=>{
    const event=new window.Event('paste',{bubbles:true,cancelable:true});
    event.clipboardData={files,types:Object.keys(types),getData:type=>types[type]||''};
    doc.getElementById('msg').dispatchEvent(event);
  };
  paste({'text/plain':'Look at this'},[photo]);
  const action=[...doc.querySelectorAll('button')].find(b=>b.textContent==='Приложить');
  expect(action).toBeTruthy();
  action.click();
  expect(sent).toEqual([photo]);
  // Copied table cells bring a picture of themselves: that one is never offered.
  doc.querySelectorAll('button').forEach(b=>{if(b.textContent==='Приложить')b.remove()});
  paste({'text/plain':'A1','text/html':'<table><tr><td>A1</td></tr></table>'},[photo]);
  expect([...doc.querySelectorAll('button')].some(b=>b.textContent==='Приложить')).toBe(false);
  }finally{window.close()}
});

test('links an agent prints with a hidden address (OSC 8) open from the screen; unsafe ones stay text',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const doc=window.document,draw=ansi=>window.eval(`updateScreen({name:'alpha',preview_ansi:${JSON.stringify(ansi)}},true)`);
  const link=(url,text)=>`\x1b]8;;${url}\x1b\\${text}\x1b]8;;\x1b\\`;
  draw(`Buy: \x1b[34m${link('https://www.ozon.ru/category/x?q=teyes','Провода Teyes на Ozon')}\x1b[39m or ${link('javascript:alert(1)','this')} and https://ya.ru/a\nnext ${link('https://drive2.ru/l/1','DRIVE2')}.`);
  const anchors=[...doc.querySelectorAll('#pre a')];
  expect(anchors.map(a=>[a.textContent,a.getAttribute('href')])).toEqual([
    ['Провода Teyes на Ozon','https://www.ozon.ru/category/x?q=teyes'],['https://ya.ru/a','https://ya.ru/a'],['DRIVE2','https://drive2.ru/l/1']]);
  expect(anchors[0].target).toBe('_blank');expect(anchors[0].rel).toBe('noopener');
  expect(doc.getElementById('pre').textContent).toContain('or this and');
  }finally{window.close()}
});

test('paths and agent links are clickable in the terminal itself',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const opened=[],asked=[];
  const window=boot({...routesFor(state),'/api/files':url=>{asked.push(url.searchParams.get('path'));return {path:'/home/demo/app',home:'/home/demo',parent:'/home/demo',entries:[]}}});
  try{
  await settle();await settle();
  window.eval("activate('alpha')");await settle();
  const rows=['Saved in /home/demo/reports/ and ~/notes.md','see https://ya.ru'];
  let provider;
  // The first provider links paths; the second, cut addresses (wrapped-urls.test.js).
  const term={buffer:{active:{getLine:i=>rows[i]===undefined?undefined:{translateToString:()=>rows[i]}}},options:{},
    registerLinkProvider:p=>{provider??=p}};
  window.open=(url,target,features)=>{opened.push([url,target,features])};
  window.hookTerminalLinks({term},'alpha');
  let links;provider.provideLinks(1,found=>{links=found});
  expect(links.map(l=>[l.text,l.range.start.x,l.range.end.x])).toEqual([['/home/demo/reports/',10,28],['~/notes.md',34,43]]);
  links[0].activate();await settle();await settle();
  expect(asked).toContain('/home/demo/reports');
  // OSC 8 links: web ones open in a tab, a file:// folder in the file browser, anything else nowhere.
  term.options.linkHandler.activate(null,'https://www.ozon.ru/x');
  term.options.linkHandler.activate(null,'javascript:alert(1)');
  expect(opened).toEqual([['https://www.ozon.ru/x','_blank','noopener']]);
  asked.length=0;term.options.linkHandler.activate(null,'file:///home/demo/app/');await settle();await settle();
  expect(asked).toContain('/home/demo/app');
  // A terminal of another session opens nothing.
  provider=undefined;
  const other={buffer:term.buffer,options:{},registerLinkProvider:p=>{provider??=p}};
  window.hookTerminalLinks({term:other},'beta');await settle();await settle();asked.length=0;
  provider.provideLinks(1,found=>{links=found});links[0].activate();await settle();
  expect(asked).toEqual([]);
  }finally{window.close()}
});

test('the new session form lists the project folders, latest worked in first, and a tap fills the form',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state),now=Math.floor(Date.now()/1000);
  routes['/api/projects']=()=>({projects:['alpha','teyes-cable','zeta'],root:'/home/demo/dev',
    folders:[{name:'teyes-cable',changed:now-3600},{name:'zeta',changed:now-86400*3},{name:'alpha',changed:now-86400*40}]});
  const window=boot(routes);
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval('openNew()');await settle();await settle();
  expect(doc.getElementById('n_folders').hidden).toBe(false);
  expect(doc.getElementById('n_folders_state').textContent).toBe('Папки в ~/dev');
  const names=()=>[...doc.querySelectorAll('#n_folders_list .rn')].map(n=>n.textContent);
  expect(names()).toEqual(['teyes-cable','zeta','alpha']);
  const search=doc.getElementById('n_folders_q');search.value='TEY';search.dispatchEvent(new window.Event('input'));
  expect(names()).toEqual(['teyes-cable']);
  doc.getElementById('n_git').value='https://github.com/me/other.git';
  doc.querySelector('#n_folders_list .repo').click();
  expect(doc.getElementById('n_proj').value).toBe('teyes-cable');
  expect(doc.getElementById('n_name').value).toBe('teyes-cable');
  expect(doc.getElementById('n_git').value).toBe('');  // The folder exists: nothing is cloned into it.
  expect(doc.querySelector('#n_folders_list .repo.sel .rn').textContent).toBe('teyes-cable');
  }finally{window.close()}
});

test('a computer that sends folder names only still gets the list',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const routes=routesFor(state);routes['/api/projects']=()=>({projects:['alpha','beta']});
  const window=boot(routes);
  try{
  await settle();await settle();
  window.eval('openNew()');await settle();await settle();
  expect([...window.document.querySelectorAll('#n_folders_list .rn')].map(n=>n.textContent)).toEqual(['alpha','beta']);
  expect(window.document.getElementById('n_folders_state').textContent).toBe('Папки проектов');
  }finally{window.close()}
});

test('copying from the screen puts the agent\'s own text on the clipboard, not its wrapping',async()=>{
  const state={local:()=>({sessions:[session('alpha')]})};
  const window=boot(routesFor(state));
  try{
  await settle();await settle();
  const doc=window.document;
  window.eval(`updateScreen({name:'alpha',preview:${JSON.stringify("  npm run test:all && python3 scripts/bu\n  ild-panel.py --check   ")}},true)`);
  window.eval(`rememberAgentText(sessionInfoKey(),[{role:'assistant',text:'Run:\\n\\n\`\`\`bash\\nnpm run test:all && python3 scripts/build-panel.py --check\\n\`\`\`'}])`);
  const range=doc.createRange();range.selectNodeContents(doc.getElementById('pre'));
  window.getSelection().removeAllRanges();window.getSelection().addRange(range);
  const data={},event=new window.Event('copy',{bubbles:true,cancelable:true});
  event.clipboardData={setData:(type,value)=>{data[type]=value}};
  doc.getElementById('pre').dispatchEvent(event);
  expect(data['text/plain']).toBe('npm run test:all && python3 scripts/build-panel.py --check');
  expect(event.defaultPrevented).toBe(true);
  }finally{window.close()}
});

test('a session upkeep put to sleep says so and one tap continues its conversation',async()=>{
  let running=false;const restarts=[];
  const state={local:()=>({sessions:[session('alpha',{agent:'claude',running,slept:running?undefined:1700000000,activity:1})]})};
  const window=boot({...routesFor(state),'/api/restart':(url,options)=>{restarts.push(JSON.parse(options.body));running=true;return {}}});
  try{
  await settle();await settle();
  const doc=window.document;
  expect(doc.querySelector('.tab .state').textContent).toBe('спит');
  const wake=doc.querySelector('#send_state .wake-btn');
  expect(doc.getElementById('send_state').textContent).toContain('Сообщение разбудит');
  wake.click();await settle();await settle();
  expect(restarts).toEqual([{name:'alpha',mode:'continue'}]);  // No confirmation: nothing is lost.
  expect(doc.querySelector('#send_state .wake-btn')).toBe(null);
  }finally{window.close()}
});

test('a session row shows how long its agent has run since the last start, red after three days',async()=>{
  const now=Date.now()/1000;
  const window=boot(routesFor({local:()=>({sessions:[session('fresh',{spend:{today:{},running:now-5*3600}}),session('old',{spend:{today:{},running:now-4*86400}}),session('shell')]})}));
  try{
  await settle();await settle();
  const age=name=>window.document.querySelector(`#tabs .tab[data-session="${name}"] .meta .age`);
  expect(age('fresh').textContent).toMatch(/5/);
  expect(age('fresh').classList.contains('old')).toBe(false);
  expect(age('old').textContent).toMatch(/4/);
  expect(age('old').classList.contains('old')).toBe(true);
  expect(age('old').title).toMatch(/Агент запущен/);
  expect(age('shell')).toBe(null);
  }finally{window.close()}
});

test('a session row shows the tokens it spent today, with the parts in its tooltip; none, nothing',async()=>{
  const spend={day:'2026-11-22',today:{input:1000,cache_write:20000,cache_read:2400000,output:9000},yesterday:500000};
  const window=boot(routesFor({local:()=>({sessions:[session('alpha',{spend}),session('beta')]})}));
  try{
  await settle();await settle();
  const tags=[...window.document.querySelectorAll('#tabs .tab .spend')];
  expect(tags).toHaveLength(1);
  expect(tags[0].closest('.tab').dataset.session).toBe('alpha');
  expect(tags[0].textContent).toMatch(/2[.,]4/);
  expect(tags[0].title).toMatch(/2[.,]4/);
  expect(tags[0].title).toMatch(/500/);
  }finally{window.close()}
});

test('only an accepted session switch leaves the project or board',async()=>{
  const w=boot({...routesFor({local:()=>({sessions:[session('alpha')]})}),'/api/controller':()=>new Promise(()=>{})});
  try{
    await settle();await settle();
    const body=w.document.body;
    w.openController('1');
    w.eval('uploading=true');
    w.openDeckSession(DECK,'beta');
    expect(body.classList.contains('ctl-on')).toBe(true);
    expect(w.eval('selectedDeck')).toBe('');
    expect(w.document.querySelector('#toast.on').textContent).toContain('Дождитесь окончания отправки или загрузки');
    w.hideToast();
    w.eval('uploading=false');
    w.openDeckSession(DECK,'beta');
    await settle();
    expect(body.classList.contains('ctl-on')).toBe(false);
    expect(w.document.querySelector('#title b').textContent).toBe('beta');
    w.openController('1');
    w.switchDeck('');
    await settle();
    expect(body.classList.contains('ctl-on')).toBe(true);
    w.openDeckSession('','alpha');
    expect(body.classList.contains('ctl-on')).toBe(false);
    w.setBoard(true);
    w.eval('uploading=true');
    w.openTile({deck:DECK,session:session('beta')});
    expect(body.classList.contains('board-on')).toBe(true);
    expect(w.eval('selectedDeck')).toBe('');
    expect(w.document.querySelector('#toast.on').textContent).toContain('Дождитесь окончания отправки или загрузки');
    w.hideToast();
    w.eval('uploading=false');
    w.select('alpha');
    expect(body.classList.contains('board-on')).toBe(false);
    await settle();
  }finally{w.close()}
});

test.each(['',DECK])('an early session notification cancels project restore on %s',async deck=>{
  let reply;
  const pending=new Promise(resolve=>{reply=resolve});
  const w=boot({...routesFor({local:()=>({sessions:[session('alpha')]})}),'/api/controllers':()=>pending},null,
    win=>win.localStorage.setItem('cc.board.controller','1'));
  try{
    w.openNotificationTarget({deck,session:deck?'beta':'alpha'});
    reply({projects:[{id:1,name:'Club',counts:{}}]});
    await settle();await settle();
    expect(w.document.body.classList.contains('ctl-on')).toBe(false);
    expect(JSON.parse(w.localStorage.getItem('cc.board.controller'))).toBeNull();
    expect(w.document.querySelector('#title b').textContent).toBe(deck?'beta':'alpha');
  }finally{w.close()}
});

test.each(['pointerup','pointercancel'])('session refresh waits for %s',async end=>{
  let title='Before';
  const w=boot(routesFor({local:()=>({sessions:[session('alpha',{title})]})}));
  try{
    await settle();await settle();
    const row=w.document.querySelector('[data-session="alpha"].tab');
    row.dispatchEvent(Object.assign(new w.Event('pointerdown',{bubbles:true}),{isPrimary:true,pointerId:1}));
    title='After';
    await w.load();
    expect(row.isConnected).toBe(true);
    row.dispatchEvent(Object.assign(new w.Event(end,{bubbles:true}),{pointerId:1}));
    await new Promise(resolve=>w.setTimeout(resolve,10));
    expect(w.document.querySelector('[data-session="alpha"].tab').textContent).toContain('After');
  }finally{w.close()}
});

test('a restored board opens a remembered session immediately while the computer is offline',async()=>{
  const beta=session('beta',{title:'Booking'});
  const w=boot(routesFor({local:()=>new Promise(()=>{})}),null,win=>{
    win.localStorage.setItem('cc.active','alpha');
    win.localStorage.setItem('cc.shown.sessions',JSON.stringify([session('alpha'),beta]));
    win.localStorage.setItem('cc.board.on','true');
    win.localStorage.setItem('cc.board.controller','1');
  });
  try{
    await settle();
    expect(w.document.body.classList.contains('board-on')).toBe(true);
    expect(w.eval('ctl.back')).toBe('');
    expect(w.load.done).toBeFalsy();
    w.openTile({deck:'',session:beta});
    expect(w.document.querySelector('#title b').textContent).toBe('Booking');
    expect(w.eval('active')).toBe('beta');
    await settle();await settle();
  }finally{w.close()}
});
