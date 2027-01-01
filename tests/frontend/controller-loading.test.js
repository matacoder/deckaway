/** @jest-environment node */
const {boot,settle,routesFor,session,DECK}=require('./harness');
const empty={id:1,name:'Club',settings:{hours:[0,24]},tasks:[],repos:[],messages:[],watchers:[]};
const routes=()=>({...routesFor({local:()=>({sessions:[session('alpha')]})}),
 '/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]})});
const restore=key=>w=>w.localStorage.setItem('cc.board.controller',JSON.stringify(key));

test('only the final opening of A owns the request and its timer',async()=>{
 const pending=[],timers=[];
 const w=boot({...routes(),'/api/controller':()=>new Promise(resolve=>pending.push(resolve))},null,win=>{
  const later=win.setTimeout;
  win.setTimeout=(fn,ms,...args)=>ms===10000?timers.push(fn):later(fn,ms,...args);
 });
 try{
  await settle();
  w.openController('1');w.openController('2');w.openController('1');w.openController('1');
  expect(pending).toHaveLength(3);
  pending[0](empty);pending[1]({__status:500,error:'old'});await settle();
  timers.at(-1)();
  expect(w.document.querySelector('#ctl_now .ctl-slow')).toBeTruthy();
  expect(w.document.querySelectorAll('.ctl-sk.work .ctl-sk-card')).toHaveLength(2);
  expect(w.document.querySelector(".ctl-card, .ctl-task, .ctl-past")).toBeNull();
  await w.loadController();expect(pending).toHaveLength(3);
  pending[2]({__status:500,error:'offline'});await settle();
  expect(w.document.querySelector(':is(#controller,.ctl-side) .sk-line')).toBeNull();
  expect(w.document.querySelector('#ctl_now').textContent).toMatch(/offline.*3/);
  const retry=w.loadController();pending[3](empty);await retry;
  expect(w.document.querySelector('#ctl_talk').textContent).toContain('разговор');
  w.closeController();w.openController('1');
  expect(w.document.querySelector('.ctl-sk')).toBeNull();
  w.openController('2');w.closeController();timers.at(-1)();
  expect(w.document.querySelector('.ctl-slow')).toBeNull();
 }finally{w.close()}
});

test('restore waits for a successful list and never steals the board',async()=>{
 let list={__status:500,error:'offline'};
 const w=boot({...routes(),'/api/controllers':()=>list,'/api/controller':()=>new Promise(()=>{})},null,restore('1'));
 try{
  expect(w.document.querySelector('.ctl-sk.work')).toBeTruthy();
  await settle();expect(w.eval('ctl.on')).toBe(true);
  list={projects:[]};await w.loadControllers();expect(w.eval('ctl.on')).toBe(false);
  w.openController('1','',true);
  list={projects:[{id:1,name:'Club',counts:{}}]};
  const late=w.loadControllers();w.setBoard(true);await late;
  expect(w.eval('board.on&&!ctl.on')).toBe(true);
 }finally{w.close()}
});

test('remote restore needs a confirmed directory before dismissing the project',async()=>{
 let answer;
 const w=boot({...routes(),'/api/decks':()=>new Promise(resolve=>answer=resolve),
  ['/deck/'+DECK+'/api/controller']:()=>new Promise(()=>{})},null,restore(DECK+'/1'));
 try{
  await settle();expect(w.eval('ctl.on')).toBe(true);
  expect(w.document.querySelector('.ctl-sk.talk')).toBeTruthy();
  answer({decks:[]});await settle();expect(w.eval('ctl.on')).toBe(false);
 }finally{w.close()}
});

test('hidden restore starts the slow notice timer only with the request',async()=>{
 const w=boot({...routes(),'/api/controller':()=>new Promise(()=>{})},null,win=>{
  Object.defineProperty(win.document,'hidden',{value:true,configurable:true});
  restore('1')(win);
 });
 try{
  await settle();
  expect(w.eval('ctl.delay')).toBeNull();
  Object.defineProperty(w.document,'hidden',{value:false});
  w.loadController();
  expect(w.eval('ctl.delay')).not.toBeNull();
  w.eval('ctl.read=true');
  w.openController('2');
  expect(w.eval('ctl.read')).toBe(false);
 }finally{w.close()}
});

test('desktop project keeps the question count but pauses the hidden dock until returning',async()=>{
 let asked=0;
 const w=boot({...routes(),'/api/sessions':()=>({sessions:[session('alpha',{decisions:2})]}),
  '/api/files':()=>({path:'/work',home:'/work',entries:[]}),'/api/git/changes':()=>({repo:'/work',branch:'main',files:[],skipped:0}),
  '/api/controller':()=>empty,'/api/decisions':()=>{asked++;return {decisions:[]}}});
 try{
  await settle();
  w.openProject('decisions');await settle();
  expect(w.decisionsShown()).toBe(true);
  const before=asked;
  w.openController('1');await settle();
  expect(w.decisionsShown()).toBe(false);
  const button=w.document.getElementById('ctl_questions');
  expect(button.hidden).toBe(false);
  expect(button.dataset.count).toBe('2');
  expect(button.querySelector('svg.ui-icon use').getAttribute('href')).toBe('#i-help');
  w.showQuestions();await settle();
  expect(asked).toBe(before);
  button.click();await settle();
  expect(w.decisionsShown()).toBe(true);
  expect(asked).toBeGreaterThan(before);
  for(const tab of ['files','changes']){
   w.openController('1');
   if(tab==='files')w.openFiles();else w.openHistory();
   await settle();
   expect(w.document.body.classList.contains('ctl-on')).toBe(false);
   expect(w.document.querySelector('#project_tabs .on').dataset.tab).toBe(tab);
  }
 }finally{w.close()}
});
