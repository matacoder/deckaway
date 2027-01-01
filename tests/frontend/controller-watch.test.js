/** @jest-environment node */
const {boot,settle,routesFor}=require('./harness');
async function open(data){
  const payload={id:1,name:'Club',settings:{hours:[0,24]},usage:{},tasks:[],repos:[{id:1,name:'app'}],messages:[],...data};
  const w=boot({...routesFor({local:()=>({sessions:[]})}),'/api/controllers':()=>({projects:[{id:1,name:'Club',counts:{}}]}),'/api/controller':()=>payload});
  await settle();await settle();w.openController('1');await settle();w.ctlTab('watch');return w;
}
test('a watcher form survives polling and switching tabs',async()=>{
  const w=await open({watchers:[],proposals:[]}),q=s=>w.document.querySelector(s);
  try{
    w.document.querySelectorAll('.ctl-kind')[1].click();
    expect(q('.ctl-periods [aria-checked=true]').textContent).toContain('30');
    const goal=q('.ctl-watch-form textarea');
    goal.value='payment';goal.oninput();
    w.ctlTab('talk');w.ctlTab('watch');await w.loadController();
    expect(q('.ctl-watch-form textarea')).toBe(goal);
    expect(JSON.parse(w.sessionStorage.getItem('cc.watch.1')).goal).toBe('payment');
    expect(q('.ctl-places button').getAttribute('aria-checked')).toBe('true');
  }finally{w.close()}
});
test('only the displayed proposal revision is approved, and source text is inert',async()=>{
  const watcher={id:3,name:'Bank',kind:'log',source:{path:'/test'},period:60,model:{where:'local',agent:'local',name:'test'},outcome:'failed',help:true,error:'offline'};
  const w=await open({watchers:[watcher],proposals:[{id:9,watcher:{id:3,name:'Bank'},mark:'revision',title:'Fix',body:'<script>unsafe</script>'}]}),q=s=>w.document.querySelector(s);
  try{
    expect(q('.ctl-tab-dot').hidden).toBe(false);
    expect(q('.ctl-watch.failed .ctl-watch-task').textContent).toContain('Fix');
    expect(q('.ctl-offer-body').textContent).toBe('<script>unsafe</script>');
    w.ctlSend=jest.fn();q('.offer .pri').click();
    expect(w.ctlSend.mock.calls[0][1]).toMatchObject({project:1,id:9,do:'approve',mark:'revision'});
  }finally{w.close()}
});
test('drops and pastes cannot attach to the hidden conversation',async()=>{
  const w=await open({watchers:[],proposals:[],attaches:true});
  try{
    const target=w.document.querySelector('#ctl_watch');
    const data={types:['Files'],files:[new w.File(['x'],'hidden.txt')],getData:()=>''};
    w.ctlAttach=jest.fn();
    expect(w.ctlFileGoal({target})).toMatchObject({ok:false,text:'Откройте разговор, чтобы приложить файл'});
    w.onFileDrop({target,dataTransfer:data,preventDefault(){}});
    w.onFilePaste({target,clipboardData:data,preventDefault(){},stopPropagation(){}});
    expect(w.ctlAttach).not.toHaveBeenCalled();
    w.ctlTab('talk');
    expect(w.ctlFileGoal({target}).ok).toBe(true);
  }finally{w.close()}
});
test.each([['talk',{session:'closed',created:123}],['telegram',{group:'-42',bot:'old',title:'Club'}]])('edit keeps missing %s source and restores the current revision',async(kind,source)=>{
  const watcher={id:3,version:5,name:'Source',kind,source,period:60,goal:'alerts',model:{where:'local',agent:'local'},outcome:'repeat'};
  const w=await open({watchers:[watcher],proposals:[]}),q=s=>w.document.querySelector(s);
  try{
    expect(q('.ctl-watch em').textContent).toBe('Такая задача уже есть');
    w.gatewayApi=async()=>({groups:[]});
    w.ctlApi=async()=>({sessions:[]});
    w.sessionStorage.setItem('cc.watch.1',JSON.stringify({...watcher,version:1}));
    w.renderController();await settle();
    expect(q('.ctl-watch-seen.bad')).toBeTruthy();
    expect(q('.ctl-watch-form select').value).toBe(source.session||source.group);
    q('.ctl-periods button:nth-child(2)').click();
    w.ctlSend=jest.fn();q('.ctl-watch-save .pri').click();
    expect(w.ctlSend.mock.calls[0][1]).toMatchObject({source,version:5,period:300});
  }finally{w.close()}
});
test('a conversation uses its panel title and keeps the session identity',async()=>{
  const w=await open({watchers:[],proposals:[]});
  try{
    w.ctlApi=async()=>({sessions:[{name:'agent-42',created:12,title:'Club support'}]});
    w.document.querySelectorAll('.ctl-kind')[2].click();await settle();
    const select=w.document.querySelector('.ctl-watch-form select');
    expect(select.options[1].text).toBe('Club support');
    select.selectedIndex=1;select.onchange();
    expect(w.document.querySelector('.ctl-watch-form input').value).toBe('Club support');
    expect(JSON.parse(w.sessionStorage.getItem('cc.watch.1')).source).toEqual({session:'agent-42',created:12,title:'Club support'});
  }finally{w.close()}
});
test('quiet cards keep tasks above gaps and details below the schedule',async()=>{
  const base={name:'Club',kind:'telegram',source:{title:'Group'},period:60,model:{where:'local',agent:'local'},answer:'No news',outcome:'nothing'};
  const w=await open({watchers:[{...base,id:1,goal:'Report',gap:{count:3},tasks:[{id:7,title:'Fix',state:'done'}]},{...base,id:2,paused:true,outcome:'found'}]});
  const q=s=>w.document.querySelector(s);
  try{
    expect(q('.ctl-watch-top').textContent).toContain('1 следит, 1 на паузе');
    expect(q('.ctl-watchers').textContent).not.toMatch(/No news|следующая/);
    expect(q('.ctl-watch-tasks + .ctl-watch-gap .ctl-link')).toBeTruthy();
    q('.ctl-watch-head').click();
    expect(q('.ctl-watch-facts + .ctl-watch-goal').textContent).toBe('ГдеGroup');
    expect(q('.ctl-watch-goal + .ctl-watch-goal').textContent).toBe('Что делатьReport');
  }finally{w.close()}
});
test('empty list and group source hints distinguish access from warnings',async()=>{
  const w=await open({watchers:[]}),q=s=>w.document.querySelector(s);
  try{
    expect(q('.ctl-watch-top')).toBeNull();
    w.gatewayApi=async()=>({groups:[{id:'1',title:'Club',reads_all:true}]});
    q('.ctl-kind').click();await settle();
    expect(q('.ctl-watch-seen.warn').textContent).toContain('@BotFather');
    const select=q('.ctl-watch-form select');select.selectedIndex=1;select.onchange();
    expect(q('.ctl-watch-seen.ok svg')).toBeTruthy();
  }finally{w.close()}
});
test('a blank watcher explains both fields and focuses the first remaining error',async()=>{
  const w=await open({watchers:[]}),q=s=>w.document.querySelector(s);
  try{
    w.ctlSend=jest.fn();
    expect(q('.ctl-watchers.blank')).toBeTruthy();
    w.document.querySelectorAll('.ctl-kind')[2].click();await settle();
    const save=q('.ctl-watch-save .pri'),source=q('.ctl-watch-form select'),goal=q('.ctl-watch-form textarea');
    save.click();
    expect(w.document.activeElement).toBe(source);
    expect(q('.ctl-required').textContent).toBe('Выберите разговор');
    for(const input of [source,goal]){
      const note=w.document.getElementById(input.getAttribute('aria-describedby'));
      expect(note.textContent).toBeTruthy();
      expect(input.labels[0].contains(note)).toBe(false);
    }
    expect(goal.getAttribute('aria-invalid')).toBe('true');
    goal.value='Check';goal.dispatchEvent(new w.Event('input'));
    expect(goal.hasAttribute('aria-invalid')).toBe(false);
    save.click();
    expect(w.ctlSend).not.toHaveBeenCalled();
    expect(goal.value).toBe('Check');
  }finally{w.close()}
});

test('selecting the source clears its warning and only one save can be in flight',async()=>{
  const w=await open({watchers:[]}),q=s=>w.document.querySelector(s);
  try{
    w.ctlApi=async()=>({sessions:[{name:'agent',created:12,title:'Club'}]});
    w.document.querySelectorAll('.ctl-kind')[2].click();await settle();
    const save=q('.ctl-watch-save .pri'),source=q('.ctl-watch-form select'),goal=q('.ctl-watch-form textarea');
    save.click();
    source.selectedIndex=1;source.dispatchEvent(new w.Event('change'));
    expect(source.hasAttribute('aria-invalid')).toBe(false);
    save.click();
    expect(w.document.activeElement).toBe(goal);
    goal.value='Check';goal.dispatchEvent(new w.Event('input'));
    let finish;
    w.ctlSend=jest.fn(()=>new Promise(resolve=>{finish=resolve}));
    save.click();save.click();
    expect(w.ctlSend).toHaveBeenCalledTimes(1);
    expect(w.ctlSend.mock.calls[0][1]).toMatchObject({source:{session:'agent'},goal:'Check'});
    finish(false);await settle();
    expect(save.disabled).toBe(false);
    expect(goal.value).toBe('Check');
  }finally{w.close()}
});
