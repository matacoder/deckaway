const {ctlModel,ctlPictures,ctlSteps,ctlPhases,ctlRounds,ctlSplit,ctlLocals,ctlJudged,ctlQuiet}=require('../../frontend/controller.js');
const {ctlChoices,ctlWanted,ctlPickState,ctlCounted}=require('../../frontend/controller-new.js');
const {ctlPlace,ctlNameParts,ctlRest}=require('../../frontend/controller-compose.js');
const {ctlPlaceOrder,ctlPlaceName}=require('../../frontend/controller-place.js');
const {ctlReturns}=require('../../frontend/controller-limit.js');
const run=(stage,state,round=1)=>({stage,state,round,agent:'claude',report:{}});
const states=task=>Object.fromEntries(ctlSteps(task).map(step=>[step.stage,step.state]));
// Which of `keys` a language lacks, leaves in English or gives with other places for values.
const untranslated=keys=>{
  const fs=require('fs'),path=require('path'),dir=path.join(__dirname,'../../locales');
  const read=name=>JSON.parse(fs.readFileSync(path.join(dir,name),'utf8')).messages;
  const english=read('en.json'),left=[],marks=text=>(text.match(/\{\d\}/g)||[]).sort().join();
  for(const name of fs.readdirSync(dir).filter(name=>name.endsWith('.json')&&name!=='en.json')){
    const own=read(name);
    for(const key of keys)if(!own[key]||own[key]===english[key]||marks(own[key])!==marks(key))left.push(`${name}: ${key}`);
  }
  return left;
};

describe('a task out of limits',()=>{
  const limited=(id,quiet)=>({id,state:'asks',stage:'build',choice:'limit',limit:{quiet,agents:['claude'],tried:[],at:null},runs:[]});
  test('waits quietly only on the owner\'s word',()=>{
    expect([limited(1,true),limited(1,false),{state:'asks',choice:''},{state:'asks',choice:'limit'},{...limited(1,true),state:'running'}].map(ctlQuiet)).toEqual([true,false,false,false,false]);
  });
  test('has its phase waiting, not asking, once told to wait',()=>{
    const build=task=>ctlPhases(task).find(phase=>phase.phase==='build').state;
    expect([build(limited(1,false)),build(limited(1,true))]).toEqual(['asks','limit']);
  });
  test('stands after questions and running work once told to wait',()=>{
    expect(ctlSplit([limited(1,true),{id:2,state:'running'},limited(3,false)]).now.map(task=>task.id)).toEqual([3,2,1]);
  });
  test('names the hour today, the day as well later, and nothing that is unknown or over',()=>{
    const at=Date.parse('2026-12-01T10:00:00')/1000,later=ctlReturns(at+2*86400,at,'en-GB');
    expect(ctlReturns(at+3600,at,'en-GB')).toEqual({when:'11:00',today:true});
    expect(later.today).toBe(false);expect(later.when).toMatch(/3 Dec.*10:00/);
    for(const passed of [null,at,at-60])expect(ctlReturns(passed,at,'en-GB').when).toBe('');
  });
  test('is told in every language of the panel, not in English',()=>{
    expect(untranslated(['Сделать сейчас','Ждать лимитов','ждёт лимитов','Ждёт лимитов, продолжится сама','Когда лимит вернётся, задача продолжится сама.','Она ждёт лимитов и продолжится сама.',
      'Лимит кончился у {0}, поэтому этот шаг сейчас взять некому.','Лимит кончился у {0}.','Сейчас пробовали {0}: лимит ещё не вернулся.',
      'На этом компьютере нет агента, который может взять этот шаг: {0} не установлены или не могут здесь работать.','{0} и {1}','Лимиты вернулись, продолжаю: {0}',
      'Пробую ещё раз, хотя агент недавно отказал: {0}','Примерно в {0}.','Примерно {0}.','Вернётся примерно в {0}.','Вернётся примерно {0}.','Когда вернётся, пока неизвестно.',
      'Проект на паузе: задача продолжится после её снятия.'])).toEqual([]);
  });
});

describe('where a task is done',()=>{
  const repos=[{id:1,name:'site',deck:''},{id:2,name:'app',deck:''},{id:3,name:'far',deck:'d1'},{id:4,name:'bot',deck:''}];
  test('the likely repositories come first, and those of another computer are not offered',()=>{
    expect(ctlPlaceOrder(repos,[4,3,9]).map(repo=>repo.id)).toEqual([4,1,2]);
    expect(ctlPlaceOrder(repos,null).map(repo=>repo.id)).toEqual([1,2,4]);
    expect(ctlPlaceOrder([{id:5,own:true},{id:6,own:true,ready:true}],[5]).map(r=>r.id)).toEqual([6]);
  });
  test('is not told before it is found, nor twice for a repository being prepared',()=>{
    expect(ctlPlaceName({stage:'build',repo:2},repos)).toBe('app');
    for(const task of [{stage:'place',repo:2},{stage:'setup',repo:2,prepare:true},{stage:'build',repo:9}])expect(ctlPlaceName(task,repos)).toBe('');
  });
  test('is a part of planning, and never a step ahead',()=>{
    expect(ctlSteps({state:'queued',stage:'journey',runs:[]}).map(step=>step.stage)).not.toContain('place');
    expect(states({state:'running',stage:'place',runs:[run('place','running')]})).toMatchObject({place:'running',journey:'ahead'});
    expect(ctlPhases({state:'asks',stage:'place',runs:[run('place','ok')]})[0]).toMatchObject({phase:'plan',state:'asks'});
  });
  test('is asked and told in every language of the panel, not in English',()=>{
    const keys=['Не понял, в каком репозитории делать эту задачу. Куда её направить?','Это в {0}, а он на другом компьютере: там я пока не работаю. Где делать задачу?','Похоже, эта задача не для репозитория {0}. Куда её направить?',
      'Перенёс в {0}: {1}','Это дополнение к задаче «{0}» или новая задача?','Выберите репозиторий этого проекта на этом компьютере','Не получилось убрать рабочую копию',
      'Задача уже закончена, дополнить её нельзя','Выбор репозитория','выбирает репозиторий','репозиторий ещё не выбран','Без описания','Или ответьте словами','Дополнить задачу','Новая задача',
      'вынесено в отдельную задачу','Сделать отдельной задачей','Что здесь находится','По этому описанию контроллер решает, куда направить задачу.'];
    expect(untranslated(keys)).toEqual([]);
  });
});

test.each([
  ['claude','haiku','Claude Haiku'],['claude','opus','Claude Opus'],['claude','claude-opus-5-6','Claude · claude-opus-5-6'],
  ['codex','gpt-6-luna','Codex · GPT-6 Luna'],['codex','gpt-6.3-astra','Codex · GPT-6.3 Astra'],['codex','o9_new','Codex · o9_new'],['codex','','Codex'],['codex',undefined,'Codex'],
  ['antigravity','gemini-helium-low','Antigravity · Gemini Helium'],['antigravity','gemini-4-neon-high','Antigravity · Gemini 4 Neon'],['antigravity','gemini-4-neon','Antigravity · Gemini 4 Neon'],
  ['antigravity','other-low','Antigravity · other-low'],['code','',''],['','',''],[undefined,undefined,''],
])('%s with the model "%s" is called "%s"',(agent,model,name)=>expect(ctlModel(agent,model)).toBe(name));

describe('a local model',()=>{
  const lent=(id,local,round=1,state='ok')=>({...run('build',state,round),id,agent:'local',model:'alias',local:{name:'Qwen4 27B',computer:'Office',end:'done',mark:null,...local}});
  const mark={by:'program',reason:'review',at:1},locals=runs=>ctlLocals({runs}).map(({run,rounds})=>[run.id,run.local.name,rounds]);
  beforeAll(()=>{global.tr=text=>text});
  afterAll(()=>{delete global.tr});
  test('is called by the owner\'s name for it and its computer, or by what is known',()=>{
    expect(ctlModel('local','alias',{name:'Qwen4 27B',computer:'Office'})).toBe('Локальная модель · Qwen4 27B · Office');
    expect(ctlModel('local','alias')).toBe('Локальная модель · alias');
    expect(ctlModel('local','',{name:'',computer:''})).toBe('Локальная модель');
  });
  test('is told once per task with the rounds that are marked, each computer apart',()=>{
    expect(locals([lent(1,{mark}),run('code_review','changes'),lent(2,{},2),lent(3,{mark},3)])).toEqual([[3,'Qwen4 27B',[1,3]]]);
    expect(locals([lent(1,{}),lent(2,{computer:'Laptop',mark},2)])).toEqual([[1,'Qwen4 27B',[]],[2,'Qwen4 27B',[2]]]);
  });
  test('that was not found is told only while nothing came after it',()=>{
    const none=id=>lent(id,{name:'',computer:'',end:'unavailable'},1,'failed');
    expect(locals([lent(1,{}),none(2)])).toEqual([[1,'Qwen4 27B',[]],[2,'',[]]]);
    expect(locals([none(1),lent(2,{})])).toEqual([[2,'Qwen4 27B',[]]]);
  });
  test('is judged by every mark, else by its last finished work',()=>{
    const judged=runs=>ctlJudged({runs}).map(run=>run.id);
    expect(judged([lent(1,{mark}),lent(2,{},2)])).toEqual([1]);
    expect(judged([lent(1,{}),lent(2,{},2),lent(3,{end:'late'},3,'failed')])).toEqual([2]);
    expect(judged([lent(1,{end:'unavailable'},1,'failed'),run('build','ok')])).toEqual([]);
  });
  test('is not looked for in the answer of an earlier version',()=>{
    expect(locals([run('build','ok'),{...run('build','ok'),local:{}}])).toEqual([]);
    expect(ctlJudged({runs:[run('build','ok')]})).toEqual([]);
  });
});

test('steps show what is done, what runs and what is ahead',()=>{
  const task={state:'running',stage:'build',size:'M',ui:true,runs:[run('journey','ok'),run('architecture','ok'),run('arch_review','ok'),run('build','running')]};
  expect(states(task)).toEqual({journey:'ok',architecture:'ok',arch_review:'ok',mockup:'ahead',build:'running',checks:'ahead',code_review:'ahead',show:'ahead',design_review:'ahead',journey_review:'ahead',commit:'ahead'});
});
test('work sent back: the reviews after the builder are ahead again',()=>{
  const task={state:'running',stage:'build',size:'M',ui:true,runs:[run('build','ok'),run('code_review','changes'),run('build','running',2)]};
  expect(states(task)).toMatchObject({build:'running',code_review:'ahead'});
  expect(ctlRounds(task)).toBe(2);
});
test('a small task without a screen has no plan and design reviews',()=>{
  const steps=ctlSteps({state:'done',stage:'commit',size:'S',ui:false,runs:[run('build','ok'),run('commit','ok')]}).map(step=>step.stage);
  expect(steps).not.toContain('arch_review');for(const stage of ['design_review','mockup','show','before'])expect(steps).not.toContain(stage);
});
test('a project being prepared shows its own three steps',()=>{
  const phases=task=>ctlPhases({prepare:true,...task}).map(phase=>[phase.phase,phase.state]);
  expect(phases({state:'running',stage:'setup',runs:[run('clone','ok'),run('setup','running')]})).toEqual([['clone','ok'],['setup','running'],['trial','ahead']]);
  expect(phases({state:'asks',stage:'clone',runs:[run('clone','failed')]})[0]).toEqual(['clone','asks']);
  expect(phases({state:'done',stage:'trial',runs:[run('clone','ok'),run('trial','ok')]}).map(([,state])=>state)).toEqual(['ok','ok','ok']);
});
test('questions to the owner come before running work',()=>{
  const {now,queue,past}=ctlSplit([{id:1,state:'running'},{id:2,state:'asks'},{id:3,state:'queued'},{id:4,state:'done'}]);
  expect([now,queue,past].map(list=>list.map(t=>t.id))).toEqual([[2,1],[3],[4]]);
});
test('sample data and the screen as it is belong only to a repository that can take pictures',()=>{
  const stages=stand=>ctlSteps({state:'running',stage:'mockup',size:'M',ui:true,stand,runs:[]}).map(step=>step.stage);
  expect(stages(true)).toEqual(expect.arrayContaining(['samples','before']));
  expect(stages(false)).not.toContain('before');
});
test('the owner sees five phases, and work sent back is building again',()=>{
  const phases=task=>Object.fromEntries(ctlPhases(task).map(phase=>[phase.phase,phase.state]));
  const runs=[run('journey','ok'),run('architecture','ok'),run('arch_review','ok'),run('mockup','ok'),run('build','ok'),run('checks','ok'),run('code_review','changes'),run('build','running',2)];
  expect(phases({state:'running',stage:'build',size:'M',ui:true,runs})).toEqual({plan:'ok',design:'ok',build:'running',review:'ahead',ship:'ahead'});
  expect(phases({state:'asks',stage:'architecture',runs:runs.slice(0,2)})).toMatchObject({plan:'asks',build:'ahead'});
  expect(phases({state:'queued',stage:'journey',runs:[]})).toMatchObject({plan:'ahead'});
  expect(phases({state:'done',stage:'commit',size:'S',ui:false,ships:true,runs:[run('build','ok'),run('commit','ok')]})).not.toHaveProperty('design');
});

test('a task planned again after an addition has its later phases ahead, and a step cut off leaves none unfinished',()=>{
  const phases=task=>Object.fromEntries(ctlPhases({size:'M',ui:true,...task}).map(phase=>[phase.phase,phase.state]));
  const runs=[run('journey','ok'),run('architecture','ok'),run('arch_review','stopped'),run('mockup','ok'),run('build','stopped'),run('architecture','ok')];
  expect(phases({state:'running',stage:'architecture',runs})).toMatchObject({plan:'wait',design:'ahead',build:'ahead'});
  expect(phases({state:'asks',stage:'architecture',runs})).toMatchObject({plan:'asks',design:'ahead',build:'ahead'});
  // The new plan is a small one: the review that was cut off is not made again.
  expect(phases({state:'running',stage:'build',size:'S',runs:[...runs,run('mockup','ok'),run('build','running')]})).toMatchObject({plan:'ok',design:'ok',build:'running'});
  expect(phases({state:'cancelled',stage:'build',runs:[run('journey','ok'),run('build','stopped')]})).toMatchObject({build:'ahead'});
});

test('a field names its computer, project and task',()=>{
  expect(ctlPlace('7:say')).toEqual({key:'7',deck:'',id:7,kind:'say',task:null});
  expect(ctlPlace('abc/7:answer:12')).toEqual({key:'abc/7',deck:'abc',id:7,kind:'answer',task:12});
});
test('the end of a long file name stays in sight, and a letter is never cut in two',()=>{
  expect(ctlNameParts('снимок экрана.png')).toEqual(['снимок э','крана.png']);
  expect(ctlNameParts('a.md')).toEqual(['','a.md']);
  expect(ctlNameParts('😀'.repeat(10))).toEqual(['😀','😀'.repeat(9)]);
});
test('what was typed or spoken while a message was going stays in the field',()=>{
  expect(ctlRest('Готово','Готово')).toBe('');
  expect(ctlRest('Готово и ещё','Готово')).toBe('и ещё');
  expect(ctlRest('Другое','Готово')).toBe('Другое');
});

const pictures=(...names)=>names.map(name=>{const [kind,...rest]=name.split(':');return {kind,name:rest.join(':')}});
test('a result hides the mockup, and every picture keeps the number the server knows it by',()=>{
  const shots=pictures('before:1-panel-desktop','before:1-panel-phone','mockup:1-panel-desktop','mockup:1-panel-phone','after:1-panel-desktop','after:1-panel-phone');
  expect(ctlPictures({shots,runs:[]}).map(shot=>[shot.kind,shot.size,shot.n])).toEqual([['before','desktop',0],['before','phone',1],['after','desktop',4],['after','phone',5]]);
  expect(ctlPictures({shots:shots.slice(0,4),runs:[]}).map(shot=>[shot.kind,shot.n])).toEqual([['before',0],['before',1],['mockup',2],['mockup',3]]);
  expect(ctlPictures({shots:[],runs:[]})).toEqual([]);
});
test('a file name is shown only where the size does not tell pictures apart',()=>{
  const extra=(...names)=>ctlPictures({shots:pictures(...names),runs:[]}).map(shot=>shot.extra);
  expect(extra('before:1-panel-phone','after:1-panel-phone','after:1-panel-desktop')).toEqual(['','','']);
  expect(extra('after:1-list-phone','after:2-card-phone','after:2-card-desktop')).toEqual(['1-list','2-card','']);
  expect(extra('after:wide')).toEqual(['wide']);
});
test('a picture made again gets another address, the others keep theirs',()=>{
  const shots=pictures('before:1-panel-phone','after:1-panel-phone'),done=(id,stage)=>({...run(stage,'ok'),id,finished:5});
  const versions=runs=>ctlPictures({shots,runs}).map(shot=>shot.version),first=[done(1,'before'),done(2,'build'),done(3,'show')];
  expect(versions(first)).toEqual(['before1','after3']);
  expect(versions([...first,done(4,'code_review'),{...run('build','running'),id:5,finished:null}])).toEqual(['before1','after3']);
  expect(versions([...first,done(5,'build'),done(6,'show')])).toEqual(['before1','after6']);
});

test('a repository already on the computer is not offered again from GitHub',()=>{
  const here=[{name:'tool',path:'/p/tool',github:'me/tool',changed:1}],github=[{full_name:'Me/Tool'},{full_name:'me/site',private:true}];
  expect(ctlChoices(here,github).map(repo=>[repo.path||repo.git,Boolean(repo.lock)])).toEqual([['/p/tool',false],['me/site',true]]);
});

test('a repository goes with its own check, else with the one typed',()=>{
  const offer={path:'/p/tool',repo:'',about:'A tool',memory:'',settings:{setup:'npm ci',checks:'npm test'}};
  expect(ctlWanted(3,{offer,checks:''})).toEqual({project:3,path:'/p/tool',about:'A tool',memory:'',repo:{setup:'npm ci',checks:'npm test'}});
  expect(ctlWanted(3,{offer:{...offer,path:'',repo:'me/tool',settings:{checks:''}},checks:'make test'})).toMatchObject({git:'me/tool',repo:{checks:'make test'}});
});

test('a chosen repository says what is wrong with it without being opened',()=>{
  const offer=checks=>({settings:{checks}}),state=one=>ctlPickState({offer:null,error:'',checks:'',...one});
  expect(state({})).toEqual({kind:'',text:'Загружаю…'});
  expect(state({error:'GitHub не ответил'})).toEqual({kind:'bad',text:'GitHub не ответил'});
  expect(state({offer:offer('')})).toEqual({kind:'warn',text:'Нет команды проверки'});
  expect(state({offer:offer(''),checks:'  '}).kind).toBe('warn');
  for(const one of [{offer:offer('npm test')},{offer:offer(''),checks:'make test'}])expect(state(one)).toEqual({kind:'',text:''});
  // It could not be added: the reason comes before everything else.
  expect(state({offer:offer(''),error:'Папка занята'})).toEqual({kind:'bad',text:'Папка занята'});
});
test('a button repeats how many are chosen, and nothing when none is',()=>{
  expect([ctlCounted('Создать',0),ctlCounted('Создать',2)]).toEqual(['Создать','Создать · 2']);
});

const {ctlMayStart}=require('../../frontend/controller-queue.js');
test('priority alone does not confirm skipping a prerequisite or retry delay',()=>{
  const shown=(reason,urgent,accepted)=>ctlMayStart({wait:{reason,urgent,accepted}});
  expect(shown('after',true,true)).toBe(true);
  expect(shown('pause',true,false)).toBe(true);
  expect(shown('pause',true,true)).toBe(false);
  for(const reason of ['places','trees','repo']){
    expect(shown(reason,true,false)).toBe(false);
    expect(shown(reason,true,true)).toBe(false);
  }
  expect(shown('turn',false,false)).toBe(true);
  expect(shown('limits',false,false)).toBe(false);
  expect(shown('repo',false,false)).toBe(false);
  expect(ctlMayStart({})).toBe(true);
});

describe('phase completion follows the current stage',()=>{
  const plan=[run('journey','ok'),run('architecture','ok'),run('arch_review','changes'),run('architecture','ok',2),run('arch_review','changes',2)];
  const reviews=['design_review','journey_review'].flatMap(stage=>[1,2,3].map(round=>run(stage,'changes',round)));
  const phases=task=>Object.fromEntries(ctlPhases({size:'M',ui:true,ships:true,state:'running',runs:plan,...task}).map(p=>[p.phase,p.state]));
  test('the second review can leave comments and let the task proceed',()=>{
    expect(phases({stage:'arch_review'}).plan).toBe('wait');
    expect(phases({stage:'mockup'})).toMatchObject({plan:'ok',design:'wait'});
    for(const task of [{stage:'build'},{stage:'build',behind:7},{stage:'checks'}])
      expect(phases(task)).toMatchObject({plan:'ok',build:'wait'});
    expect(states({state:'done',stage:'commit',runs:plan}).arch_review).toBe('changes');
  });
  test('exhausted reviews are complete through commit and release',()=>{
    const runs=[...plan,...reviews];
    for(const stage of ['commit','ship'])
      expect(phases({stage,runs})).toMatchObject({review:'ok',ship:'wait'});
    expect(phases({state:'done',stage:'ship',shipped:true,runs})).toEqual({plan:'ok',design:'ok',build:'ok',review:'ok',ship:'ok'});
  });
  test('replanning hides past progress even in the queue or waiting for limits',()=>{
    const task={stage:'architecture',runs:[...plan,run('mockup','ok'),run('build','ok'),...reviews]};
    for(const [extra,status] of [[{},'wait'],[{state:'queued'},'ahead'],[{state:'asks'},'asks'],[{state:'asks',choice:'limit',limit:{quiet:true}},'limit']])
      expect(phases({...task,...extra})).toEqual({plan:status,design:'ahead',build:'ahead',review:'ahead',ship:'ahead'});
  });
  test('cancellation keeps only earlier phases complete',()=>{
    for(const [stage,count] of [['architecture',0],['build',2],['ship',4]]){
      const result=phases({stage,state:'cancelled',runs:[...plan,run(stage,'failed')]});
      expect(Object.values(result)).toEqual(Array(5).fill('ahead').fill('ok',0,count));
    }
  });
  test('finished work can still await release after a failed attempt',()=>{
    const task={state:'done',stage:'commit',runs:[...plan,run('commit','ok')]};
    expect(phases(task)).toMatchObject({plan:'ok',ship:'ahead'});
    expect(phases({...task,runs:[...task.runs,run('ship','failed')]}).ship).toBe('ahead');
    expect(phases({...task,ships:false}).ship).toBe('ok');
  });
});

test.each([['setup','running'],['trial','asks']])('rollout preparation keeps completed phases during %s', (stage,state)=>{
  const runs=['journey','mockup','build','code_review','commit'].map(name=>run(name,'ok'));
  if(stage==='trial')runs.push(run('setup','ok'));
  runs.push(run(stage,state==='asks'?'failed':'running'));
  const task={runs,stage,state,for_ship:true,ships:true,ui:true};
  expect(ctlPhases(task).map(p=>[p.phase,p.state])).toEqual([
    ['plan','ok'],['design','ok'],['build','ok'],['review','ok'],['ship',state]
  ]);
  expect(states(task)).toMatchObject({commit:'ok',code_review:'ok',ship:'ahead'});
});

test('completed rollout keeps its worktree checks after commit',()=>{
  const runs=['journey','commit','setup','trial','ship'].map(stage=>run(stage,'ok'));
  const steps=ctlSteps({runs,stage:'ship',state:'done',ships:true,shipped:true}).map(step=>step.stage);
  expect(steps.slice(-4)).toEqual(['commit','setup','trial','ship']);
});

test.each(['build','clone','setup','trial'])('%s only moves during a matching live attempt',stage=>{
  const task={stage,prepare:stage!=='build',state:'running',size:'M',runs:[]};
  const status=extra=>ctlPhases({...task,...extra}).find(p=>p.phase===stage).state;
  expect(status({})).toBe('wait');
  task.runs.push(run('journey','running'));
  expect(status({})).toBe('wait');
  task.runs.push(run(stage,'running'));
  expect(status({})).toBe('running');
  for(const extra of [{pause:true},{behind:{title:'A'}},{wait:{reason:'places'}}])expect(status(extra)).toBe('wait');
  task.runs.at(-1).state='ok';
  expect(status({})).toBe('wait');
  expect(status({state:'asks'})).toBe('asks');
  task.runs.push(run(stage,'running',2));
  expect(status({})).toBe('running');
  expect(status({state:'done'})).toBe('ok');
});

describe('discovering the rollout command',()=>{
  test.each(['running','asks'])('belongs to the rollout phase while %s',state=>{
    const task={stage:'rollout',state,ships:true,rollout:true,size:'S',ui:false,runs:[run('commit','ok'),run('rollout',state==='running'?'running':'ok')]};
    expect(ctlPhases(task).find(p=>p.phase==='ship').state).toBe(state);
    expect(ctlSteps(task).map(s=>s.stage)).toContain('rollout');
  });
  test('configured repositories omit discovery and older branches offer it',()=>{
    const task={stage:'commit',state:'done',ships:true,size:'S',ui:false,runs:[run('commit','ok')]};
    expect(ctlSteps(task).map(s=>s.stage)).not.toContain('rollout');
    expect(ctlSteps({...task,rollout:true}).map(s=>s.stage)).toContain('rollout');
    expect(ctlPhases({...task,rollout:true}).find(p=>p.phase==='ship').state).toBe('ahead');
  });
  test('new rollout copy is prepared before discovery',()=>{
    const task={stage:'setup',state:'running',ships:true,rollout:true,for_ship:true,runs:[run('commit','ok'),run('trial','ok')]};
    const steps=ctlSteps(task).map(s=>s.stage);
    expect(steps.slice(-4)).toEqual(['setup','trial','rollout','ship']);
  });
  test('all new copy is translated',()=>{
    expect(untranslated(['Способ выката','выбирает способ выката','Выкат невозможен: у основной ветки нет удалённого репозитория','Выкат для {0}: {1}. Команду можно изменить в настройках проекта.'])).toEqual([]);
  });
});
