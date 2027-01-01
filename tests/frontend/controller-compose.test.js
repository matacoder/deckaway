/** @jest-environment node */
// A project's page in the real bundled panel: files and speech belong to its fields, never to the session behind it.
const {DECK,boot,session,settle,routesFor}=require('./harness');
const payload={id:1,name:'Padel',attaches:true,settings:{hours:[10,23],per_hour:1,checks:'',memory:'',paused:false},waits:'',thinking:false,standing:{},workers:[],usage:{},repos:[],messages:[],
  tasks:[{id:4,title:'Payment',state:'asks',stage:'build',question:'Which bank?',runs:[],shots:[],round:1}]};

async function project({sessions=[session('alpha')],setup,key='1'}={}){
  const window=boot({...routesFor({local:()=>({sessions})}),'/api/controllers':()=>({projects:[{id:1,name:'Padel',counts:{}}]}),'/api/controller':()=>payload,
    ['/deck/'+DECK+'/api/controllers']:()=>({projects:[]}),['/deck/'+DECK+'/api/controller']:()=>payload},null,setup);
  await settle();await settle();
  window.URL.createObjectURL=()=>'blob:test';window.URL.revokeObjectURL=()=>{};
  window.sent=[];
  window.uploadBody=async file=>file;
  window.uploadRequest=async path=>{window.sent.push(path);return {attachment:String(window.sent.length).padStart(32,'0')+'.png',kind:'image'}};
  window.openController(key);await settle();
  return window;
}
function carry(window,type,field){
  const e=new window.Event(type,{bubbles:true,cancelable:true});
  Object.defineProperty(e,field,{value:{types:['Files'],files:[new window.File(['png'],'shot.png',{type:'image/png'})],getData:()=>'',dropEffect:''}});
  return e;
}
const files=(window,field)=>window.eval(`ctlDraft("${field}").files.map(entry=>entry.name).join()`);

for(const [type,field] of [['drop','dataTransfer'],['paste','clipboardData']])test(`a ${type} on a project's page goes to its conversation or the answer under it, not to the session`,async()=>{
  const window=await project(),behind=jest.fn();
  try{
    window.uploadImages=behind;
    window.document.body.dispatchEvent(carry(window,type,field));await settle();
    expect(files(window,'1:say')).toBe('shot.png');
    window.document.querySelector('.ctl-question textarea').dispatchEvent(carry(window,type,field));await settle();
    expect(files(window,'1:answer:4')).toBe('shot.png');
    expect(files(window,'1:say')).toBe('shot.png');
    expect(behind).not.toHaveBeenCalled();
    expect(window.sent.map(path=>path.split('&')[0])).toEqual(['/api/upload_raw?project=1','/api/upload_raw?project=1']);
  }finally{window.close()}
});

test("files of another computer's project go to that computer, and one that cannot take them says so",async()=>{
  const window=await project({key:DECK+'/1'});
  try{
    await window.eval('ctlAttach(ctlSayField(),[new File(["x"],"a.png",{type:"image/png"})])');
    expect(window.sent).toEqual(['/deck/'+DECK+'/api/upload_raw?project=1&filename=a.png']);
    expect(files(window,DECK+'/1:say')).toBe('a.png');expect(files(window,'1:say')).toBe('');
    window.eval('ctl.data={...ctl.data,attaches:undefined}');
    expect(window.eval('ctlRefusal(ctlSayField())')).toContain('Обновите DeckAway');
  }finally{window.close()}
});

test('a file taken away while it was going is not left in the message',async()=>{
  const window=await project();
  try{
    let arrive;window.uploadRequest=()=>new Promise(done=>{arrive=done});
    const send=window.document.querySelector('#ctl_reply .sendbtn');
    const going=window.eval('ctlAttach(ctlSayField(),[new File(["x"],"a.png",{type:"image/png"})])');await settle();
    expect(send.disabled).toBe(true);
    window.document.querySelector('#ctl_reply .ctl-file button').click();
    arrive({attachment:'1'.repeat(32)+'.png',kind:'image'});await going;
    expect(files(window,'1:say')).toBe('');expect(send.disabled).toBe(false);
  }finally{window.close()}
});

function microphone(tracks){
  return w=>{
    const node=()=>({connect(){},disconnect(){}});
    w.AudioContext=class{constructor(){this.sampleRate=48000}async close(){}async resume(){}createMediaStreamSource(){return node()}createScriptProcessor(){return node()}};
    const stream=()=>{const track={stop:jest.fn()};tracks.push(track);return {getTracks:()=>[track],getAudioTracks:()=>[track]}};
    Object.defineProperty(w.navigator,'mediaDevices',{value:{getUserMedia:async()=>stream()}});
  };
}
test('dictation needs no session, stays in its field unsent, and stops when the page is left',async()=>{
  const tracks=[],window=await project({sessions:[],setup:microphone(tracks)}),doc=window.document;
  try{
    window.runVoice=jest.fn();window.voiceEngine=async()=>'';window.ctlSubmit=jest.fn();
    doc.querySelector('.ctl-question .micbtn').click();await settle();
    expect(window.eval('voice.rec.target.project')).toBe('1:answer:4');
    expect(doc.querySelector('.ctl-question .micbtn').getAttribute('aria-pressed')).toBe('true');
    expect(doc.querySelector('#ctl_reply .micbtn').getAttribute('aria-pressed')).toBe('false');
    window.closeController();
    expect(window.eval('voice.rec')).toBeNull();expect(tracks[0].stop).toHaveBeenCalledTimes(1);
    // What is recognised after the page was left waits in the field it was spoken to.
    window.eval('deliverDictation({target:{project:"1:answer:4"},text:"Any bank"})');
    window.openController('1');await settle();
    expect(doc.querySelector('.ctl-question textarea').value).toBe('Any bank');
    expect(doc.getElementById('ctl_say').value).toBe('');
    expect(window.ctlSubmit).not.toHaveBeenCalled();
  }finally{window.eval('stopVoice()');window.close()}
});

test('Enter sends an answer once, Shift+Enter does not, and a refusal keeps the text and the cursor',async()=>{
  const window=await project(),doc=window.document,input=()=>doc.querySelector('.ctl-question textarea'),send=()=>doc.querySelector('.ctl-question .sendbtn');
  const press=extra=>input().dispatchEvent(new window.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...extra}));
  try{
    const asked=[],real=window.api;let answer;
    window.api=(path,body,...rest)=>path==='/api/controller_act'?(asked.push(body),new Promise((done,fail)=>{answer={done,fail}})):real(path,body,...rest);
    expect(doc.querySelectorAll('.ctl-question .pri')).toHaveLength(0);
    input().focus();input().value='Any';input().dispatchEvent(new window.Event('input'));
    press({shiftKey:true});expect(asked).toEqual([]);
    press();press();send().click();
    expect(asked).toEqual([{id:4,do:'answer',text:'Any'}]);expect(send().disabled).toBe(true);
    answer.fail(new Error('offline'));await settle();
    expect(input().value).toBe('Any');expect(send().disabled).toBe(false);expect(doc.activeElement).toBe(input());
    press();answer.done({ok:true});await settle();
    expect(asked).toHaveLength(2);expect(input().value).toBe('');expect(doc.activeElement).not.toBe(input());
  }finally{window.close()}
});

test('where a question took the place of the conversation, files go to the answer and its recording stops',async()=>{
  const tracks=[],window=await project({setup:microphone(tracks)}),doc=window.document;
  try{
    window.runVoice=jest.fn();window.voiceEngine=async()=>'';
    doc.querySelector('#ctl_reply .micbtn').click();await settle();
    expect(window.eval('voice.rec?.target.project')).toBe('1:say');
    // A narrow screen: jsdom has no layout, so what is in sight is said here.
    Object.defineProperty(doc.getElementById('ctl_tabs'),'offsetParent',{value:doc.body});
    window.renderController();
    expect(window.eval('voice.rec')).toBeNull();expect(tracks[0].stop).toHaveBeenCalledTimes(1);
    doc.body.dispatchEvent(carry(window,'paste','clipboardData'));await settle();
    expect(files(window,'1:answer:4')).toBe('shot.png');expect(files(window,'1:say')).toBe('');
    window.ctlTab('talk');
    doc.body.dispatchEvent(carry(window,'paste','clipboardData'));await settle();
    expect(files(window,'1:say')).toBe('shot.png');
  }finally{window.eval('stopVoice()');window.close()}
});

test('another tab goes on recording for the field under both, and stops an answer hidden with its card',async()=>{
  const tracks=[],window=await project({setup:microphone(tracks)}),doc=window.document;
  const spoken=()=>window.eval('voice.rec?.target.project');
  try{
    window.runVoice=jest.fn();
    // The tab changes while the microphone is still being switched on, and again while it records.
    let ready;window.voiceEngine=()=>new Promise(done=>{ready=done});
    doc.querySelector('#ctl_reply .micbtn').click();window.ctlTab('talk');ready('');await settle();
    expect(spoken()).toBe('1:say');
    window.ctlTab('work');
    expect(spoken()).toBe('1:say');expect(tracks[0].stop).not.toHaveBeenCalled();
    expect(doc.querySelector('#ctl_reply .micbtn').getAttribute('aria-pressed')).toBe('true');
    window.closeController();
    expect(spoken()).toBeUndefined();expect(tracks[0].stop).toHaveBeenCalledTimes(1);

    window.openController('1');await settle();window.voiceEngine=async()=>'';
    doc.querySelector('.ctl-question .micbtn').click();await settle();
    expect(spoken()).toBe('1:answer:4');
    window.ctlTab('talk');
    expect(spoken()).toBeUndefined();expect(tracks[1].stop).toHaveBeenCalledTimes(1);
  }finally{window.eval('stopVoice()');window.close()}
});

test('polling updates a neighbouring stage without replacing the answer or its attachment',async()=>{
  const w=await project(),q=s=>w.document.querySelector(s);
  try{
    const input=q('.ctl-question textarea');
    input.focus();input.value='Use bank A';input.dispatchEvent(new w.Event('input'));input.setSelectionRange(4,8);
    input.dispatchEvent(carry(w,'paste','clipboardData'));await settle();
    const file=q('.ctl-question .ctl-file');
    expect(file).toBeTruthy();
    const task={id:5,title:'Other',stage:'build',state:'running',runs:[],shots:[],round:1};
    payload.tasks.push(task);
    for(const state of ['ok','running','ok']){
      task.runs=[{id:7,stage:'build',round:1,state,agent:'codex',started:1,report:{},tail:'live'}];
      await w.loadController();await settle();
      const card=q('#watch-task-5');
      expect(card.querySelector('.ctl-step.running')!==null).toBe(state==='running');
      expect(card.querySelector('.ctl-doing b')!==null).toBe(state==='running');
      expect(card.querySelector('.ctl-live')!==null).toBe(state==='running');
      await w.loadController();await settle();
      expect(q('#watch-task-5')).toBe(card);
      expect(w.document.activeElement).toBe(input);
      expect([input.value,input.selectionStart,input.selectionEnd]).toEqual(['Use bank A',4,8]);
      expect(q('.ctl-question .ctl-file')).toBe(file);
    }
    Object.assign(task.runs[0],{agent:'local',local:{name:'Qwen',end:'done',mark:{by:'program',reason:'review'}}});
    task.stage='code_review';
    await w.loadController();await settle();
    expect(q('#watch-task-5 .ctl-local').textContent).toContain('Qwen');
    expect(q('#watch-task-5 .ctl-local').textContent).toContain('Плохой результат');
  }finally{payload.tasks=payload.tasks.filter(t=>t.id!==5);w.close()}
});

test('the focused card follows its own stage and retains the unsent answer',async()=>{
  const w=await project(),q=s=>w.document.querySelector('#watch-task-4 '+s),original=payload.tasks[0];
  try{
    const input=q('textarea');
    input.focus();input.value='Use bank A';input.dispatchEvent(new w.Event('input'));input.setSelectionRange(4,8);
    input.dispatchEvent(carry(w,'paste','clipboardData'));await settle();
    const file=q('.ctl-file');
    expect(file).toBeTruthy();
    for(const state of ['running','ok','asks']){
      payload.tasks[0]=state==='asks'?original:{...original,state:'running',stage:'code_review',
        runs:[{id:8,stage:'code_review',round:1,state,agent:'codex',started:1,report:{}}]};
      await w.loadController();await settle();
      expect(Boolean(q('.ctl-step.running'))).toBe(state==='running');
      expect(Boolean(q('.ctl-doing b'))).toBe(state==='running');
      expect(q('.sendbtn').disabled).toBe(state!=='asks');
      expect(w.document.activeElement).toBe(input);
      expect([input.value,input.selectionStart,input.selectionEnd]).toEqual(['Use bank A',4,8]);
      expect(q('.ctl-file')).toBe(file);
    }
  }finally{payload.tasks[0]=original;w.close()}
});

test('failed uploads can retry, survive reload and require consent before omission',async()=>{
  const window=await project();
  try{
    const upload=window.uploadRequest;
    window.uploadRequest=async()=>{throw new Error('offline')};
    await window.eval('ctlAttach(ctlSayField(),[new File(["x"],"a.txt")])');
    window.uploadRequest=upload;
    window.document.querySelector('#ctl_reply .ctl-again').click();await settle();
    expect(window.sent).toHaveLength(1);
    expect(window.document.querySelector('#ctl_reply .ctl-again')).toBeNull();
    window.uploadRequest=async()=>{throw new Error('offline')};
    await window.eval('ctlAttach(ctlSayField(),[new File(["x"],"b.txt")])');
    window.eval('ctlDrafts.all.clear();ctlRestoreDrafts();ctlRenderField(ctlSayField())');
    expect(window.document.querySelector('#ctl_reply .ctl-again').textContent).toBe('Выбрать');
    window.confirmAction=jest.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    window.api=jest.fn().mockResolvedValue({});
    window.loadController=window.loadControllers=()=>{};
    await window.ctlSay();
    expect(files(window,'1:say')).toBe('a.txt,b.txt');
    expect(window.api).not.toHaveBeenCalled();
    await window.ctlSay();
    expect(window.api.mock.calls[0][1].attachments.map(item=>item.name)).toEqual(['a.txt']);
  }finally{window.close()}
});

test('remote pictures and downloads use the project computer without a filename in the URL',async()=>{
  const window=await project({key:DECK+'/1'});
  try{
    const [pictures,files]=window.ctlKept({id:9,kept:[{name:'a.png',image:true,there:true},{name:'b.pdf',size:50,there:true}]});
    expect(files.querySelector('a').getAttribute('href')).toBe('/deck/'+DECK+'/api/controller_file?id=9&n=1&download=1');
    window.showViewer=jest.fn();pictures.querySelector('button').click();
    expect(window.showViewer.mock.calls[0][0][0].name).toBe('a.png');
    pictures.querySelector('img').onerror();
    expect(files.querySelectorAll('a')).toHaveLength(2);
  }finally{window.close()}
});

test('the session sidebar hosts the same conversation and watcher tabs across layout changes',async()=>{
  let change;
  const media={matches:false,addEventListener(_,fn){change=fn}};
  const w=await project({setup:window=>{
    const original=window.matchMedia;
    window.matchMedia=query=>query.includes('1000px')?media:original(query);
  }});
  try{
    const doc=w.document,pane=doc.getElementById('right_pane'),input=doc.getElementById('ctl_say');
    expect(pane.querySelector('#project_dlg')).toBeTruthy();
    expect(pane.querySelector('#ctl_tabs')).toBeTruthy();
    expect(pane.querySelector('#ctl_say')).toBe(input);
    const talk=doc.getElementById('ctl_talk'),body=doc.getElementById('ctl_body');
    const reply=doc.getElementById('ctl_reply');
    Object.defineProperty(reply,'offsetParent',{get:()=>body.contains(reply)&&!reply.classList.contains('held')?null:pane});
    Object.defineProperties(talk,{
      clientHeight:{get:()=>media.matches?(doc.getElementById('controller').dataset.tab==='work'?0:60):100},
      scrollHeight:{get:()=>body.contains(talk)?700:500}
    });
    const scroll=(node,top)=>{node.scrollTop=top;node.dispatchEvent(new w.Event('scroll'))};
    for(const host of [body,pane]){
      host.moveBefore=undefined;
      const insert=host.insertBefore.bind(host);
      host.insertBefore=(node,before)=>{
        if(node.contains(input)){
          doc.activeElement.blur();
          input.setSelectionRange(0,0);
          talk.scrollTop=0;
          const form=node.querySelector('.ctl-watch-form');
          if(form)form.scrollTop=0;
        }
        return insert(node,before);
      };
    }
    input.focus();
    media.matches=true;change();
    expect(reply.classList.contains('held')).toBe(true);
    expect(doc.activeElement).toBe(input);
    expect(talk.clientHeight).toBe(0);
    talk.scrollTop=0;
    media.matches=false;change();
    expect(talk.scrollTop).toBe(500);
    w.ctlTab('talk');
    input.value='Draft';
    input.dispatchEvent(new w.Event('input',{bubbles:true}));
    input.focus();input.setSelectionRange(1,4,'backward');
    scroll(talk,400);
    media.matches=true;change();
    expect(doc.activeElement).toBe(input);
    expect([input.selectionStart,input.selectionEnd,input.selectionDirection]).toEqual([1,4,'backward']);
    expect(talk.scrollTop).toBe(700);
    scroll(talk,123);
    media.matches=false;change();
    expect(talk.scrollTop).toBe(123);
    w.ctlTab('watch');
    const form=doc.createElement('div');
    form.className='ctl-watch-form';
    pane.querySelector('#ctl_watch').replaceChildren(form);
    scroll(form,85);
    form.scrollTop=62; // Already clamped by the new styles.
    expect(pane.querySelector('#ctl_watch').hidden).toBe(false);
    media.matches=true;change();
    expect(form.scrollTop).toBe(85);
    expect(doc.querySelector('#ctl_body #ctl_say')).toBe(input);
    expect(doc.querySelector('#ctl_body #ctl_tabs')).toBeTruthy();
    media.matches=false;change();
    w.ctlTab('talk');
    expect(pane.querySelector('#ctl_say')).toBe(input);
    expect(input.value).toBe('Draft');
  }finally{w.close()}
});

test('monitoring waits for an explicit scope and keeps access keys out of browser drafts',async()=>{
  const w=await project();
  try{
    w.eval(`ctl.data={...ctl.data,watchers:[],requests:[
      {id:1,version:2,state:"needs_scope",kind:"victorialogs",title:"VictoriaLogs",options:[{id:"A",name:"payments"}]},
      {id:2,version:2,state:"needs_access",kind:"beszel",title:"Beszel",saved:true},
      {id:3,version:1,state:"needs_access",kind:"victorialogs",error:""}]}`);
    w.ctlTab('watch');
    const cards=w.document.querySelectorAll('.watch-access');
    expect(cards.length).toBe(3);
    expect(cards[2].querySelector('.ctl-watch-name span em').textContent).toBe('Нужен доступ');
    expect(cards[0].querySelector('.chk input').type).toBe('checkbox');
    const confirm=cards[0].querySelector('.pri');
    expect(confirm.disabled).toBe(true);
    cards[0].querySelector('input').click();
    expect(confirm.disabled).toBe(false);
    const key=cards[1].querySelector('[type=password]');
    key.value='private-example';
    key.dispatchEvent(new w.Event('input',{bubbles:true}));
    expect(JSON.stringify(w.sessionStorage)+JSON.stringify(w.localStorage)).not.toContain(key.value);
    const url=cards[1].querySelector('[type=url]');
    url.value='https://example.test';
    url.dispatchEvent(new w.Event('input'));
    w.eval('ctl.open.add("watch99");ctlWatch(ctl.data)');
    const refreshed=w.document.querySelectorAll('.watch-access');
    expect(refreshed[0].querySelector('input').checked).toBe(true);
    expect(refreshed[1].querySelector('[type=password]').value).toBe('private-example');
    expect(refreshed[1].querySelector('[type=url]').value).toBe(url.value);
    expect(refreshed[1].textContent).toContain('Доступ найден');
    w.eval('Object.assign(ctl.data.requests[1],{version:3,error:"Ошибка"});ctlWatch(ctl.data)');
    expect(w.document.querySelectorAll('.watch-access')[1].querySelector('em').textContent).toBe('Ошибка');
    expect(w.document.querySelector('.watch-access [type=password]').value).toBe('private-example');
    const send=jest.fn();w.ctlSend=send;confirm.click();
    expect(send.mock.calls[0][1]).toMatchObject({project:1,do:'access',scope:['A'],version:2});
    w.eval('ctl.data.requests[1].version=2;ctl.key="other";ctl.signs.clear();$("ctl_watch").replaceChildren();ctlWatch(ctl.data)');
    expect(w.document.querySelector('.watch-access input').checked).toBe(false);
    expect(w.document.querySelector('.watch-access [type=password]').value).toBe('');
    w.eval('ctl.key="1";ctl.signs.clear();$("ctl_watch").replaceChildren();ctlWatch(ctl.data)');
    expect(w.document.querySelector('.watch-access input').checked).toBe(true);
    expect(w.document.querySelector('.watch-access [type=url]').value).toBe(url.value);
    expect(w.document.querySelector('.watch-access [type=password]').value).toBe('private-example');
    w.watchForm({kind:'beszel',id:8,version:2,name:'DB',period:300});
    expect(w.document.querySelector('#watch-name').value).toBe('DB');
    w.document.querySelector('.ctl-periods button').click();
    w.document.querySelector('.ctl-watch-save .pri').click();
    expect(send.mock.calls.at(-1)[1]).toMatchObject({do:'settings',period:60,name:'DB'});
    const fix=w.ctlQuestion({id:9,choice:'fix',question:'Fix?',runs:[]});
    expect(fix.querySelector('textarea')).toBeNull();
    expect(fix.querySelectorAll('button')).toHaveLength(2);
  }finally{w.close()}
});

test('failed monitoring keeps the last read, schedule and cost together below actions',async()=>{
  const w=await project();
  try{
    const card=w.watchCard({id:42,kind:'bugsink',name:'Payments',source:{url:'https://example.org'},
      outcome:'failed',error:'Ошибка',complete:1000,count:12,period:3600},{settings:{}});
    const facts=card.querySelector('.ctl-watch-do + .ctl-watch-facts');
    expect(facts.children).toHaveLength(3);
    expect(facts.children[0].textContent).toContain('Прочитано записей: 12');
    expect(facts.children[1].textContent).toBe('1 час');
    expect(facts.children[2].textContent).toBe('Без модели · бесплатно');
  }finally{w.close()}
});
