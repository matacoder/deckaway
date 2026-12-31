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
