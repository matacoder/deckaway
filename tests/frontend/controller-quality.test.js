const {ctlHistory,ctlRated,ctlPastCount,ctlCompare,ctlWho}=require('../../frontend/controller-quality.js');
const run=(id,grade,agent='local')=>({id,stage:'build',agent,model:'',state:'ok',local:{name:'Q',computer:'PC'},outcome:{grade,events:grade==='returned'?[{kind:'sent_back',by:'checks',run:id+1}]:[]}});
beforeEach(()=>{
  Object.assign(global,{
    ctl:{open:new Set(['compare'])},CTL_STAGES:{build:'Код',checks:'Проверки'},CTL_RUN:{running:'идёт',ok:'принято',failed:'сбой'},CTL_LOCAL_ENDS:{},
    ctlAgent:()=>'',ctlName:r=>r.agent,ctlHeading:t=>t,svgIcon:()=>'',ctlButton:()=>document.createElement('button'),
    el:(tag,cls,...kids)=>{const node=document.createElement(tag);node.className=cls;node.append(...kids);return node},
    tr:(key,args=[])=>key.replace(/\{(\d+)\}/g,(_,n)=>args[n])
  });
});
test('returns survive a handoff, failures stay separate and consecutive returns fold',()=>{
  const runs=[run(1,'returned'),run(3,'returned'),{...run(5,null,'claude'),state:'failed'},run(6,'accepted','codex')];
  const history=ctlHistory(runs);
  expect(history.total).toBe(2);
  expect(history.stages[0].failed).toBe(1);
  const table=ctlWho({runs});
  expect(table.querySelectorAll('.ctl-maker')).toHaveLength(3);
  const failure=table.querySelectorAll('.ctl-verdict')[1];
  expect(failure.textContent).toBe('без оценки');
  expect(failure.classList.contains('failed')).toBe(false);
  expect(table.textContent).toContain('облачная, модель не указана');
  expect(table.querySelector('.ctl-grade').textContent).toContain('Проверки');
  expect(table.querySelector('.ctl-grade').textContent).not.toContain('принято');
});
test('an old task keeps the author without a guessed grade',()=>{
  const task={state:'done',runs:[{...run(1),outcome:{}}]};
  expect(ctlPastCount(task,1)).toBe('');
  expect(ctlPastCount(task,3)).toBe('кругов: 3');
  expect(ctlWho(task).textContent).toContain('Причины возвратов');
});
test('only rated attempts count, empty and small groups explain the sample',()=>{
  const row={...run(1),name:'Q',accepted:1,notes:1,returned:0,void:3,unfinished:1};
  expect(ctlRated(row)).toBe(2);
  const show=rows=>ctlCompare({since:123,tasks:1,rows}).textContent;
  expect(show([row])).toContain('1 из 2');
  expect(show([row])).toContain('мало данных');
  expect(show([])).toContain('Пока нечего сравнивать');
});
test('a completed build awaits running checks without a premature grade',()=>{
  const runs=[run(1),{...run(2,null,'code'),stage:'checks',state:'running'}];
  const table=ctlWho({state:'running',runs});
  expect(table.querySelector('.ctl-verdict').textContent).toBe('сделано');
  expect(table.querySelector('.ctl-verdict.running').textContent).toBe('идёт');
});
test('failed commands are highlighted while ungraded model failures and limits stay neutral',()=>{
  const failed=agent=>({...run(1,null,agent),state:'failed'});
  const show=r=>ctlWho({runs:[r]}).querySelector('.ctl-verdict');
  expect(show({...failed('code'),stage:'checks'}).outerHTML).toContain('failed">не удалось выполнить операцию');
  expect(show(failed('claude')).classList.contains('failed')).toBe(false);
  expect(show({...failed('claude'),outcome:{events:[],reason:'limit'}}).classList.contains('failed')).toBe(false);
});
test.each([0,1])('expanded comparison without grades explains the empty state for %i tasks',tasks=>{
  const rows=tasks?[{agent:'claude',accepted:0,returned:0,notes:0,unfinished:1}]:[];
  const body=ctlCompare({since:123,tasks,rows}).querySelector('.ctl-compare-body');
  expect(body.textContent).toContain('Пока нечего сравнивать');
  expect(body.textContent).not.toContain('1 из 2');
  expect(body.textContent).toContain('Этапами управляет программа');
  expect(body.textContent).toContain('Локальные модели');
});
