/** @jest-environment node */
const {boot,settle,routesFor}=require('./harness');
test.each([390,1280])('review before connecting at %i',async width=>{
  const payload={id:1,name:'Club',settings:{hours:[0,24]},usage:{},tasks:[],repos:[{id:1,name:'app'}],messages:[]};
  const prepare=jest.fn(()=>({changed:{fingerprint:'new',settings:{checks:'new test'}}}));
  const w=boot({...routesFor({local:()=>({sessions:[]})}),'/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]}),
    '/api/controller':()=>payload,'/api/controller_finds':()=>({checked:1,sources:[{name:'club',state:'unavailable',count:0}],finds:[{id:3,name:'club/bot',about:'<script>text</script>',sure:'likely',reason:'same organization',state:'new'}]}),
    '/api/controller_offer':()=>({fingerprint:'one',settings:{checks:'npm test',each:'yes',setup:'npm ci',ship:'deploy',auto:'yes'}}),'/api/controller_prepare':prepare});
  try{
    expect(w.ctlFindSettings().box.textContent).toBe(w.tr('Загружаю…'));
    w.innerWidth=width;await settle();await settle();w.openController('1');await settle();await settle();
    const q=s=>w.document.querySelector(s);
    expect(q('#ctl_finds .ctl-card-title h3').textContent).toMatch(/:\u00a01$/);
    expect(q('.ctl-find-src .miss').textContent).toContain('club: '+w.tr('не удалось проверить'));
    expect(w.ctlFindSettings().box.querySelector('.ctl-find-orgs')).toBeNull();
    expect(q('.ctl-find-body').textContent).toContain('<script>text</script>');
    expect(q('.ctl-find-do button').disabled).toBe(true);
    q('.ctl-find-pick').click();await settle();
    expect(q('.ctl-find-run').textContent).toContain('npm test');
    expect(q('.ctl-find-run').textContent).toContain(w.tr('Выкатывать сразу, как пройдут проверки и ревью'));
    expect(q('.ctl-find-run').textContent).toContain(w.tr('Запускать подготовку и в каждой временной копии'));
    expect(prepare).not.toHaveBeenCalled();
    q('.ctl-find-do button').click();await settle();
    expect(q('.ctl-find-run').textContent).toContain('new test');
    expect(q('.ctl-find-run').hidden).toBe(false);
    expect(q('.ctl-find-body .ctl-links button').hidden).toBe(true);
    expect(q('.ctl-find-do button').disabled).toBe(true);
  }finally{w.close()}
});
test('a failed connection stays selected while the rest continue',async()=>{
  const finds=[1,2,3].map(id=>({id,name:'club/bot'+id,sure:'likely',state:'new',reason:'same organization'}));
  const attempts=[],repos=[];
  let resume;
  const waiting=new Promise(resolve=>{resume=resolve});
  const w=boot({...routesFor({local:()=>({sessions:[]})}),'/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]}),
    '/api/controller':()=>({id:1,name:'Club',settings:{hours:[0,24]},usage:{},tasks:[],repos,messages:[]}),
    '/api/controller_finds':()=>({checked:1,finds:finds.filter(r=>!attempts.includes(r.id)||r.id===2)}),
    '/api/controller_offer':()=>({fingerprint:'one',settings:{checks:'npm test'}}),
    '/api/controller_prepare':(_,options)=>{
      const {find}=JSON.parse(options.body);attempts.push(find);
      if(find===2)return waiting;
      repos.push({id:find,name:'added'+find});
      return {id:1};
    }});
  try{
    await settle();await settle();w.openController('1');await settle();await settle();
    const q=s=>w.document.querySelector(s);
    for(const button of w.document.querySelectorAll('.ctl-find-pick'))button.click();
    await settle();q('.ctl-find-do button').click();await settle();await settle();
    const join=q('.ctl-find-do button');
    await w.loadController();await settle();
    expect(q('.ctl-find-do button')).toBe(join);
    expect(join.disabled).toBe(true);
    resume({__status:400,error:'occupied'});await settle();await settle();
    expect(attempts).toEqual([1,2,3]);
    expect(q('.ctl-find-pick[aria-checked=true]').textContent).toContain('bot2');
    expect(q('.ctl-find-body').textContent).toContain('occupied');
  }finally{w.close()}
});

test('polling does not supersede a settings save',async()=>{
  let finish;
  const waiting=new Promise(resolve=>{finish=resolve});
  const w=boot({...routesFor({local:()=>({sessions:[]})}),'/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]}),
    '/api/controller':()=>({id:1,name:'Club',settings:{hours:[0,24]},usage:{},tasks:[],repos:[],messages:[]}),
    '/api/controller_finds':()=>({finds:[],known_orgs:['club','team']}),'/api/controller_find':()=>waiting});
  try{
    await settle();await settle();w.openController('1');await settle();await settle();
    const form=w.ctlFindSettings(),box=form.box,judge=box.querySelector('select');
    const privacy=box.querySelectorAll('select')[1],daily=box.querySelector('input[type=checkbox]');
    expect(daily.disabled).toBe(true);
    judge.value='codex';judge.dispatchEvent(new w.Event('change',{bubbles:true}));
    expect(form.valid()).toBe(false);
    expect(privacy.getAttribute('aria-invalid')).toBe('true');
    expect(box.querySelector('.ctl-error').hidden).toBe(false);
    privacy.value='no';privacy.dispatchEvent(new w.Event('change',{bubbles:true}));
    expect(form.valid()).toBe(true);
    expect(daily.disabled).toBe(false);
    expect(box.textContent.match(/club/g)).toHaveLength(1);
    box.querySelector('.ctl-find-orgs button').click();
    expect(box.querySelector('input[type=text]').value).toBe('club');
    expect([...judge.options].filter(o=>o.text===w.tr('Без модели')).map(o=>o.value)).toEqual(['none']);
    const saved=w.ctlFindLoad({do:'settings',judge:'none',private:false,daily:true});
    await w.loadController();await settle();
    finish({finds:[],settings:{judge:'none',private:false,daily:true}});
    expect(await saved).toBe(true);await settle();await settle();
  }finally{w.close()}
});

test('selection and typed check survive a background scan',async()=>{
  let running=false;
  const w=boot({...routesFor({local:()=>({sessions:[]})}),'/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]}),
    '/api/controller':()=>({id:1,name:'Club',settings:{hours:[0,24]},usage:{},tasks:[],repos:[],messages:[]}),
    '/api/controller_finds':()=>({running,finds:[{id:2,name:'club/bot',sure:'likely',state:'new'}]}),
    '/api/controller_offer':()=>({fingerprint:'one',settings:{}})});
  try{
    await settle();await settle();w.openController('1');await settle();await settle();
    const q=s=>w.document.querySelector(s);
    q('.ctl-find-pick').click();await settle();
    expect(q('.ctl-find-do button').disabled).toBe(false);
    const input=q('.ctl-find-run input');
    input.value='make check';input.dispatchEvent(new w.Event('input'));
    running=true;await w.ctlFindLoad();
    running=false;await w.ctlFindLoad();
    expect(q('.ctl-find-pick').getAttribute('aria-checked')).toBe('true');
    expect(q('.ctl-find-run input').value).toBe('make check');
    expect(q('.ctl-find-do button').disabled).toBe(false);
  }finally{w.close()}
});

test('conversation shows progress and only links positive results',async()=>{
  const w=boot(routesFor({local:()=>({sessions:[]})}));
  try{
    await settle();
    const messages=[0,3,0].map(count=>({who:'event',at:1,text:'result',model_text:'Found repositories: '+count}));
    const rows=w.ctlTalk({messages,finding:true});
    expect(rows.map(row=>!!row.querySelector('button'))).toEqual([false,true,false,false]);
    expect(rows[3].textContent).toContain(w.tr('Ищу репозитории…'));
    expect(w.ctlTalk({messages,finding:false})).toHaveLength(3);
    expect(w.ctlFindFix({action:'organization'})).toBe(w.toggleCtlForm);
    w.ctlGithub=jest.fn();w.ctlFindFix({action:'github'})();
    expect(w.ctlGithub).toHaveBeenCalled();
    w.openSettings=jest.fn();w.ctlFindFix({name:'folders'})();
    expect(w.openSettings).toHaveBeenCalledWith('general');
  }finally{w.close()}
});
