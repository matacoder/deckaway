// Terminals straight from the computer they run on (integrations/near.py): with its switch on, a connected
// computer serves its own terminals over its Tailscale HTTPS name. The page asks that computer, through the
// gateway, for one session's signed address and uses it only when this browser reaches the address by
// itself; otherwise the terminal keeps coming through the gateway. Bundled before app.js.
const NEAR_TIMEOUT=1500,NEAR_LINK_TIMEOUT=4000,NEAR_OK_FOR=5*60000,NEAR_FAIL_FOR=60000;
const nearReach=new Map(),nearOff=new Map();  // origin -> {ok, until, pending}; computer id -> until
let nearData=null,nearSeq=0,nearTimer=null;

// The origin of a near terminal's address, "" for anything else. Pure for tests.
function nearOrigin(url){
  try{const u=new URL(url);return u.protocol==="https:"&&u.pathname.startsWith("/n/")&&!u.username&&!u.password?u.origin:""}
  catch(e){return ""}
}
// Whether this browser reaches that computer by itself; a failure is asked again a minute later.
async function nearReachable(origin){
  const known=nearReach.get(origin);
  if(known?.pending)return known.pending;
  if(known&&known.until>Date.now())return known.ok;
  const pending=(async()=>{
    const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),NEAR_TIMEOUT);
    // An opaque answer is enough: it means TLS with a trusted certificate and a panel behind it.
    try{await fetch(origin+"/n/ping",{mode:"no-cors",credentials:"omit",cache:"no-store",referrerPolicy:"no-referrer",signal:stop.signal});return true}
    catch(e){return false}
    finally{clearTimeout(timer)}
  })();
  nearReach.set(origin,{ok:false,until:0,pending});
  const ok=await pending;
  nearReach.set(origin,{ok,until:Date.now()+(ok?NEAR_OK_FOR:NEAR_FAIL_FOR)});
  return ok;
}
// The address a session's terminal frame should open, or null for the gateway's own path. Never waits
// longer than a few seconds: a computer that went quiet must not keep its terminal from opening.
async function nearTerminalSrc(deck,name){
  if(!deck||(nearOff.get(deck)||0)>Date.now())return null;
  const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),NEAR_LINK_TIMEOUT);
  try{
    const answer=await fetch(instancePath(deck,"/api/near_link"),{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({name,origin:location.origin}),signal:stop.signal});
    const url=answer.ok?(await answer.json()).url:null,origin=url?nearOrigin(url):"";
    if(!origin){nearOff.set(deck,Date.now()+NEAR_FAIL_FOR);return null}
    return await nearReachable(origin)?url:null;
  }catch(e){return null}  // An older computer, or one that is slow to answer: the gateway's path still works.
  finally{clearTimeout(timer)}
}

// What a row in Settings says under a computer's name. Pure for tests.
function nearMeta(machine,translate){
  if(machine.state==="offline")return translate("Не отвечает");
  if(machine.state==="old")return translate("Нужна новая версия панели");
  // The whole panel's HTTPS address too: there the browser gives it the microphone.
  if(machine.near&&machine.address)return machine.panel?translate("Терминал {0} · панель {1}",[machine.address,machine.panel]):machine.address;
  if(machine.near&&machine.error)return machine.error;
  if(!machine.near)return translate("Выключено");
  // What the computer is doing right now, so a first certificate (up to a minute) does not look like a hang.
  if(machine.step==="check")return translate("Проверяю Tailscale…");
  if(machine.step==="issue")return translate("Получаю сертификат через Tailscale, первый раз до минуты…");
  return translate("Получаю сертификат…");
}
async function loadNear(){
  const seq=++nearSeq,decks=deckDirectory.decks;
  $("near_card").hidden=!decks.length;
  if(!decks.length)return;
  const ask=async id=>{
    try{const data=await api(instancePath(id,"/api/near"),null,true);return typeof data.near==="boolean"?{state:"ok",...data}:{state:"old"}}
    catch(e){return {state:e.offline?"offline":"old"}}
  };
  const answers=await Promise.all(decks.map(d=>ask(d.id)));
  if(seq!==nearSeq)return;
  nearData=decks.map((d,i)=>({id:d.id,name:d.name,...answers[i]}));
  renderNear();
  // A certificate on its way: asked again while Settings stay open, until an address or an error comes.
  clearTimeout(nearTimer);
  if(nearData.some(nearWaiting))nearTimer=setTimeout(()=>{if($("settings_dlg").open)loadNear()},3000);
}
// Pure for tests.
function nearWaiting(machine){return machine.state==="ok"&&(machine.pending===true||(machine.near===true&&!machine.address&&!machine.error))}
function nearRow(machine){
  const input=el("input");
  input.type="checkbox";input.setAttribute("role","switch");input.checked=machine.near===true;
  input.disabled=machine.state!=="ok";
  input.setAttribute("aria-label",tr("Терминал напрямую")+": "+machine.name);
  input.onchange=()=>saveNear(input,machine);
  return el("label","integration-toggle container-machine",el("span","",el("strong","",machine.name),el("span","card-meta",nearMeta(machine,tr))),input);
}
function renderNear(){
  if(nearData)$("near_machines").replaceChildren(...nearData.map(nearRow));
}
async function saveNear(input,machine){
  const enabled=input.checked;
  if(enabled&&!await confirmAction(tr("Открывать терминалы «{0}» напрямую?",[machine.name]),{text:tr("Компьютер получит сертификат Tailscale для своего имени: имя попадёт в публичный журнал сертификатов. В админке Tailscale должны быть включены MagicDNS и HTTPS Certificates."),confirm:tr("Включить")})){input.checked=false;return}
  input.disabled=true;
  const meta=input.closest("label")?.querySelector(".card-meta");
  if(meta)meta.textContent=tr("Сохраняю…");
  try{
    const status=await api(instancePath(machine.id,"/api/near_save"),{enabled},true);nearOff.delete(machine.id);
    // The answer already says what the computer started doing; the regular reads follow it from there.
    if(nearData)nearData=nearData.map(m=>m.id===machine.id?{...m,state:"ok",...status}:m);
    renderNear();
  }catch(e){input.checked=!enabled;if(e.message!==STALE)toast(e.message)}
  await loadNear();
}

if(typeof module!=="undefined")module.exports={nearOrigin,nearMeta,nearWaiting,nearTerminalSrc,nearReach,nearOff};
