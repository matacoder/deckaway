/**
 * @jest-environment node
 *
 * The local model in the limits line, under a session's field and under a project's.
 */
const {DECK,boot,session,settle,routesFor}=require('./harness');

const model=(state,tokens_per_second=null)=>({checked:true,model:{name:'Qwen4',state,tokens_per_second}});
const project=(id,local)=>({id,name:'P'+id,settings:{hours:[0,24],per_hour:2},tasks:[],usage:{},standing:{},workers:[],waits:'',repos:[],messages:[],attaches:true,thinking:false,thinker:null,local});

async function open(routes){
  const window=boot({...routesFor({local:()=>({sessions:[session('alpha')]})}),...routes},null,w=>w.localStorage.setItem('cc.active','alpha'));
  await settle();await settle();await settle();
  const item=box=>window.document.querySelector(box+' .quota-local');
  const ask=async()=>{window.eval('localNow.next=0');await window.askLocalNow();await settle()};
  return {window,item,ask};
}

test('a session shows the model without any saved profile, in words or as a speed, and nothing when there is none',async()=>{
  let answer=model('generating',41.6);
  const {window,item,ask}=await open({'/api/local_now':()=>answer});
  try{
    expect(window.eval('lmData.profiles||[]')).toHaveLength(0);
    expect(item('#send_state').textContent).toBe('42ток/с');
    expect(item('#send_state').title).toBe('Qwen4 · 42 ток/с');
    for(const [next,text,look] of [[model('generating',0.4),'ждёт ответа','on'],[model('waiting'),'ждёт ответа','on'],[model('busy'),'занята','on'],[model('ready'),'готова',''],[model('unavailable'),'недоступна','off']]){
      answer=next;await ask();
      expect(item('#send_state').textContent).toBe(text);
      expect(item('#send_state').className).toBe(('quota-item quota-local '+look).trim());
    }
    expect(item('#send_state').title).toBe('Qwen4 · недоступна · Настройки → Локальные модели');
    answer={checked:true,model:null};await ask();
    expect(item('#send_state')).toBeNull();
  }finally{window.close()}
});

test('it is asked often while the model works, seldom otherwise, and never behind a project or the board',async()=>{
  let answer=model('generating',41.6),asked=0;
  const {window,ask}=await open({'/api/local_now':()=>{asked++;return answer},'/api/controller':()=>project(1,model('ready'))});
  const wait=()=>window.eval('localNow.next-Date.now()');
  try{
    await ask();expect(wait()).toBeLessThanOrEqual(2000);
    answer={checked:false,model:null};await ask();expect(wait()).toBeLessThanOrEqual(2000);
    answer=model('ready');await ask();expect(wait()).toBeGreaterThan(5000);
    const before=asked;
    await window.askLocalNow();expect(asked).toBe(before);
    window.openController('1');await ask();expect(asked).toBe(before);
    window.closeController();window.eval('board.on=true');await ask();expect(asked).toBe(before);
    window.eval('board.on=false');await window.askLocalNow();expect(asked).toBe(before+1);
  }finally{window.close()}
});

test('an old speed leaves the session with a lost answer, with time and with the computer it was of',async()=>{
  let answer=model('generating',41.6),late=null;
  const {window,item,ask}=await open({'/api/local_now':()=>late||answer,['/deck/'+DECK+'/api/local_now']:()=>({__status:404,error:'not found'})});
  try{
    expect(item('#send_state')).not.toBeNull();
    answer={__status:503,error:'no'};await ask();
    expect(item('#send_state')).toBeNull();
    answer=model('generating',41.6);await ask();
    window.eval('localNow.until=Date.now()-1;localNow.next=Date.now()+60000');await window.askLocalNow();
    expect(item('#send_state')).toBeNull();
    await ask();expect(item('#send_state')).not.toBeNull();
    // The answer of the computer left behind arrives after the switch.
    let release;late=new Promise(resolve=>{release=resolve});
    window.eval('localNow.next=0');const pending=window.askLocalNow();
    window.switchDeck(DECK);
    expect(item('#send_state')).toBeNull();
    release(model('generating',99));await pending;await settle();
    expect(item('#send_state')).toBeNull();
  }finally{window.close()}
});

test('a project shows its own computer\'s model and drops the speed when it cannot be read or another project opens',async()=>{
  let broken=false;
  const {window,item}=await open({'/api/controller':url=>broken?{__status:503,error:'no'}:project(Number(url.searchParams.get('id')),url.searchParams.get('id')==='1'?model('generating',41.6):null)});
  try{
    window.openController('1');await settle();
    expect(item('#ctl_limits').textContent).toBe('42ток/с');
    broken=true;await window.loadController();
    expect(item('#ctl_limits')).toBeNull();
    broken=false;await window.loadController();
    expect(item('#ctl_limits')).not.toBeNull();
    window.openController('2');
    expect(item('#ctl_limits')).toBeNull();
    await settle();expect(item('#ctl_limits')).toBeNull();
  }finally{window.close()}
});

test('a new speed replaces only the model: the limits and the button beside it stay the same nodes',async()=>{
  const usage={claude:{windows:[{label:'Week',percent:5,secs:604800,resets_at:Date.now()/1000+6*86400}]}};
  let speed=41.6;
  const {window,item}=await open({'/api/controller':()=>({...project(1,model('generating',speed)),usage})});
  try{
    window.openController('1');await settle();
    const doc=window.document,button=doc.querySelector('#ctl_limits .quota-more');
    speed=80;await window.loadController();
    expect(item('#ctl_limits').textContent).toBe('80ток/с');
    expect(doc.querySelector('#ctl_limits .quota-more')).toBe(button);
    expect([...doc.querySelectorAll('#ctl_limits .session-status > *')].map(node=>node.className)).toEqual(['quota-item','quota-item quota-local on','quota-more']);
  }finally{window.close()}
});
