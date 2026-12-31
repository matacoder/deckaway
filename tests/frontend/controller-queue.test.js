/** @jest-environment node */
const {DECK,boot,session,settle,routesFor}=require('./harness');

test('a remote start survives a refresh under the finger and a late read from before acceptance',async()=>{
  const prefix='/deck/'+DECK,first={id:2,title:'Earlier'},calls=[];
  const task={id:3,title:'Next',state:'queued',stage:'journey',repo:1,runs:[],shots:[],wait:{reason:'after',urgent:true,task:first}};
  const project={id:1,name:'Padel',settings:{hours:[0,24]},usage:{},standing:{},workers:[],repos:[{id:1,name:'Club'}],messages:[],tasks:[task]};
  let finish,read,delay=false;
  const window=boot({...routesFor({local:()=>({sessions:[session('alpha')]})}),
    [prefix+'/api/controllers']:()=>({projects:[{id:1,name:'Padel',counts:{}}]}),
    [prefix+'/api/controller']:()=>delay?new Promise(resolve=>{read=resolve}):project,
    [prefix+'/api/controller_act']:(_,options)=>{
      calls.push(JSON.parse(options.body));
      if(calls.length===1)return {ok:false,task:{id:5,title:'Changed'}};
      return new Promise(resolve=>{finish=resolve});
    }});
  try{
    await settle();await settle();window.openController(DECK+'/1');await settle();
    const start=()=>window.document.querySelector('#ctl_queue .go'),button=start();
    const prompts=[];
    window.confirmAction=async(_,options)=>{prompts.push(options.text);return prompts.length>1};
    button.click();await settle();expect(calls).toHaveLength(0);
    button.dispatchEvent(new window.Event('pointerdown',{bubbles:true}));
    task.title='Edited';await window.loadController();
    expect(start()).toBe(button);
    window.dispatchEvent(new window.Event('pointerup'));button.click();await settle();
    expect(prompts[2]).toContain('Changed');
    expect(start().disabled).toBe(true);
    start().click();expect(calls.map(c=>c.without)).toEqual([2,5]);
    delay=true;const stale=window.loadController();
    finish({ok:true});await settle();read(project);await stale;
    expect(start().disabled).toBe(true);
    delay=false;task.wait={reason:'places',urgent:true,accepted:true};await window.loadController();
    expect(start()).toBeNull();
    expect(window.document.querySelector('#ctl_queue').textContent).toContain('освободится место');
  }finally{window.close()}
});

test('a failed start restores the legacy button and success explains the older computer',async()=>{
  const task={id:3,title:'Next',state:'queued',stage:'journey',repo:1,runs:[],shots:[]};
  const project={id:1,name:'Padel',settings:{hours:[0,24]},usage:{},standing:{},workers:[],repos:[{id:1,name:'Club'}],messages:[],tasks:[task]};
  const calls=[];
  const window=boot({...routesFor({local:()=>({sessions:[session('alpha')]})}),
    '/api/controllers':()=>({projects:[{id:1,name:'Padel',counts:{}}]}),
    '/api/controller':()=>project,
    '/api/controller_act':(_,options)=>calls.push(JSON.parse(options.body))===1?{__network:true}:{ok:true}});
  try{
    await settle();await settle();window.openController('1');await settle();
    const start=()=>window.document.querySelector('#ctl_queue .go');
    start().click();await settle();
    expect(start().disabled).toBe(false);
    expect(window.document.querySelector('#toast').textContent).toContain('Не начато');
    const timer=jest.spyOn(window,'setTimeout');
    start().click();await settle();
    expect(timer).toHaveBeenCalledWith(window.hideToast,10000);
    expect(window.document.querySelector('#toast').textContent).toContain('обновите DeckAway');
    expect(window.document.querySelector('#toast').classList.contains('info')).toBe(true);
    expect(calls.map(c=>c.without)).toEqual([0,0]);
  }finally{window.close()}
});

test('project capacity shows holders and updates fixed pool warnings before saving',async()=>{
  const project={id:1,name:'Club',settings:{hours:[0,24],per_hour:1,together:4},occupied:1,usage:{},workers:[],messages:[],
    repos:[{id:1,name:'Site',path:'/site',settings:{trees:['a','b']}}],
    tasks:[{id:1,title:'Next',state:'queued',stage:'journey',repo:1,runs:[],shots:[],wait:{reason:'trees',total:2,outside:1,holders:[{title:'First',asks:true}]}}]};
  const window=boot({...routesFor({local:()=>({sessions:[session('alpha')]})}),
    '/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]}),'/api/controller':()=>project});
  try{
    await settle();await settle();window.openController('1');await settle();
    const find=selector=>window.document.querySelector(selector);
    expect(find('.ctl-holders').textContent).toContain('First · ждёт вашего ответа');
    expect(find('#ctl_queue').textContent).toContain('Все деревья заняты: 2 из 2');
    expect(find('.ctl-holders').textContent).toContain('открыт терминал или есть несохранённая работа');
    const task=project.tasks[0];
    task.wait={reason:'places',total:3,holders:[{title:'A',limits:true},{title:'B',model:true},{title:'C'}]};
    await window.loadController();
    expect([...find('.ctl-holders').children].map(li=>li.textContent)).toEqual(['A · ждёт лимитов','B · ждёт локальную модель','C · в работе']);
    const at=Math.floor(Date.now()/1000)+7*86400;
    task.wait={reason:'limits',at};
    await window.loadController();
    expect(find('#ctl_queue').textContent).toContain('Жду лимитов, вернутся примерно '+new Intl.DateTimeFormat('en',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}).format(at*1000));
    find('#ctl_gear').click();
    const select=find('#ctl_form select');
    expect(select.options.length).toBe(10);
    expect(select.value).toBe('4');
    expect(find('.ctl-bounds').textContent).toContain('Site');
    select.value='2';select.dispatchEvent(new window.Event('input',{bubbles:true}));
    expect(find('.ctl-bounds')).toBeNull();
    delete project.settings.together;
    find('#ctl_gear').click();await window.loadController();find('#ctl_gear').click();
    expect(find('#ctl_form select')).toBeNull();
    expect(find('#ctl_form').textContent).toContain('обновите DeckAway');
  }finally{window.close()}
});
