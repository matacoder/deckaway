/** @jest-environment jsdom */
global.instancePath=require("../../frontend/decks.js").instancePath;
const {nearOrigin,nearMeta,nearWaiting,nearTerminalSrc,nearReach,nearOff}=require("../../frontend/near.js");
const t=(text,args=[])=>text.replace(/\{(\d)\}/g,(_,i)=>args[i]);
const DECK="a".repeat(24),LINK="https://mac.tail1.ts.net:8791/n/work/abc.def.0123/t/?arg=%3Dcc-work";

beforeEach(()=>{nearReach.clear();nearOff.clear()});

test("only an https near path counts as a near terminal address",()=>{
  expect(nearOrigin(LINK)).toBe("https://mac.tail1.ts.net:8791");
  for(const url of ["http://mac.tail1.ts.net:8791/n/work/x/t/","https://mac.tail1.ts.net/t/","javascript:alert(1)","https://u:p@mac.example/n/x",null,""])
    expect(nearOrigin(url)).toBe("");
});

test("the settings row says what the computer does",()=>{
  expect(nearMeta({state:"offline"},t)).toBe("Не отвечает");
  expect(nearMeta({state:"old"},t)).toBe("Нужна новая версия панели");
  expect(nearMeta({state:"ok",near:false},t)).toBe("Выключено");
  expect(nearMeta({state:"ok",near:true},t)).toBe("Получаю сертификат…");
  expect(nearMeta({state:"ok",near:true,step:"check"},t)).toBe("Проверяю Tailscale…");
  expect(nearMeta({state:"ok",near:true,step:"issue"},t)).toBe("Получаю сертификат через Tailscale, первый раз до минуты…");
  expect(nearMeta({state:"ok",near:true,address:"https://mac.tail1.ts.net:8791"},t)).toBe("https://mac.tail1.ts.net:8791");
  expect(nearMeta({state:"ok",near:true,error:"Turn on HTTPS Certificates"},t)).toBe("Turn on HTTPS Certificates");
  expect(nearMeta({state:"ok",near:true,address:"https://mac.tail1.ts.net:8791",panel:"https://mac.tail1.ts.net:8792"},t))
    .toBe("Терминал https://mac.tail1.ts.net:8791 · панель https://mac.tail1.ts.net:8792");
});

function answers({link=LINK,ping=true,status=200}={}){
  const calls=[];
  global.fetch=jest.fn(async(url,options)=>{
    calls.push([url,options]);
    if(String(url).endsWith("/n/ping")){if(!ping)throw new TypeError("Load failed");return {}}
    return {ok:status===200,json:async()=>({url:link})};
  });
  return calls;
}

test("a reachable computer's terminal comes straight from it, asked through the gateway with the page origin",async()=>{
  const calls=answers();
  expect(await nearTerminalSrc(DECK,"work")).toBe(LINK);
  expect(calls[0][0]).toBe(`/deck/${DECK}/api/near_link`);
  expect(JSON.parse(calls[0][1].body)).toEqual({name:"work",origin:location.origin});
  expect(calls[1][0]).toBe("https://mac.tail1.ts.net:8791/n/ping");
  expect(calls[1][1]).toMatchObject({mode:"no-cors",credentials:"omit"});
  await nearTerminalSrc(DECK,"work");
  expect(calls.filter(([url])=>url.endsWith("/n/ping"))).toHaveLength(1);  // Reachability is remembered.
});

test("the gateway path stays for this computer, an unreachable address, a switch that is off or an older panel",async()=>{
  answers();
  expect(await nearTerminalSrc("","work")).toBeNull();
  answers({ping:false});
  expect(await nearTerminalSrc(DECK,"work")).toBeNull();
  nearReach.clear();
  const calls=answers({link:null});
  expect(await nearTerminalSrc(DECK,"work")).toBeNull();
  expect(await nearTerminalSrc(DECK,"other")).toBeNull();
  expect(calls).toHaveLength(1);  // A computer without the switch is not asked again for every terminal.
  nearOff.clear();
  answers({status:404});
  expect(await nearTerminalSrc(DECK,"work")).toBeNull();
  nearOff.clear();
  global.fetch=jest.fn(async()=>{throw new TypeError("offline")});
  expect(await nearTerminalSrc(DECK,"work")).toBeNull();
});

test("a row is read again while its computer is still getting a certificate",()=>{
  expect(nearWaiting({state:"ok",near:true})).toBe(true);
  expect(nearWaiting({state:"ok",near:true,pending:true,address:"https://mac.tail1.ts.net:8791"})).toBe(true);  // A renewal.
  expect(nearWaiting({state:"ok",near:true,address:"https://mac.tail1.ts.net:8791"})).toBe(false);
  expect(nearWaiting({state:"ok",near:true,error:"Turn on HTTPS Certificates"})).toBe(false);
  expect(nearWaiting({state:"ok",near:false})).toBe(false);
  expect(nearWaiting({state:"offline",near:true})).toBe(false);
});
