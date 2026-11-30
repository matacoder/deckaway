const {containerMeta,containerChoices,newContainerChoices,sessionContainers}=require("../../frontend/containers.js");

const translate=(text,args=[])=>text.replace(/\{(\d+)\}/g,(_,n)=>args[n]);

test("a computer's row says what its Docker is or why it cannot be used",()=>{
  expect(containerMeta({state:"ok",docker:{version:"28.3.3",cpus:16,memory:64*2**30}},translate)).toBe("Docker 28.3.3 · ядер: 16 · память: 64 ГБ");
  expect(containerMeta({state:"ok",docker:null,can_start:true},translate)).toBe("Docker не запущен");
  expect(containerMeta({state:"ok",docker:null,host:true},translate)).toBe("Docker не запущен");
  expect(containerMeta({state:"ok",docker:null},translate)).toBe("Docker не найден");
  expect(containerMeta({state:"offline",docker:{version:"1",cpus:1,memory:1}},translate)).toBe("Не отвечает");
  expect(containerMeta({state:"old"},translate)).toBe("Нужна новая версия панели");
});

test("only marked computers can be chosen, and a choice that is gone means this computer",()=>{
  const machines=[{id:"a",name:"Red",host:true},{id:"b",name:"Air",host:false}];
  expect(containerChoices({machines,use:"a"})).toEqual({hosts:[machines[0]],selected:"a"});
  expect(containerChoices({machines,use:"b"}).selected).toBe("");
  expect(containerChoices({machines:[],use:"a"})).toEqual({hosts:[],selected:""});
});

test("a new session keeps an unavailable default or explicit choice until you choose a different target",()=>{
  const data={machines:[{id:"marked",name:"Red",host:true,available:false},{id:"ready",name:"Air",host:true,available:true}],use:"gone"};
  expect(newContainerChoices(data,null)).toMatchObject({chosen:"gone",unavailable:true,hosts:[data.machines[1]]});
  expect(newContainerChoices(data,"marked")).toMatchObject({chosen:"marked",unavailable:true,name:"Red"});
  expect(newContainerChoices(data,"")).toMatchObject({chosen:"",unavailable:false});
  expect(newContainerChoices(data,"ready")).toMatchObject({chosen:"ready",unavailable:false});
});

test("a new session respects current listener readiness and checks legacy computer states",()=>{
  const machines=[{id:"offline",host:true,state:"offline"},{id:"old",host:true,state:"old"},
    {id:"online",host:true,state:"ok"},{id:"unknown",host:true},
    {id:"listener",host:true,state:"offline",available:true}];
  const {hosts,unavailable}=newContainerChoices({machines,use:"offline"},null);
  expect(hosts.map(machine=>machine.id)).toEqual(["online","unknown","listener"]);
  expect(unavailable).toBe(true);
});

test("the bar names what the session was started with, not the setting; a computer no longer marked means this one",()=>{
  const data={machines:[{id:"a",name:"Red",host:true},{id:"b",name:"Air",host:true},{id:"c",name:"Old",host:false}],use:"a"};
  expect(sessionContainers({containers:"",docker:""},data)).toBe("");
  expect(sessionContainers({containers:"a"},data)).toBe("");
  expect(sessionContainers({docker:"local"},data)).toBe("");
  expect(sessionContainers({docker:"b"},data)).toBe("b");
  expect(sessionContainers({docker:"c"},data)).toBe("");
});
