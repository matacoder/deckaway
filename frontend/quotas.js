/* The panel's one limits line, under the message field of a session and of a project: what is left of every
subscription, the one a session spends standing out, and whether the local model is free or how fast it writes;
and the speed of its own model for a session that runs on a local one.
Functions and plain state only: the listener that refits the lines is in app.js, which defines $. */
function fmtReset(ts){
  if(!ts)return"";
  const ms=ts*1000-Date.now();if(ms<=0)return tr("сбрасывается…");
  const m=Math.round(ms/60000),d=new Date(ts*1000);
  const rel=m<60?tr("{0} мин",[m]):m<1440?tr("{0} ч {1} мин",[Math.floor(m/60),m%60]):tr("{0} д {1} ч",[Math.floor(m/1440),Math.floor(m%1440/60)]);
  const hm=d.toLocaleTimeString(DATE_LOCALE,{hour:"2-digit",minute:"2-digit"});
  const abs=m<1440&&d.getDate()===new Date().getDate()?hm:d.toLocaleDateString(DATE_LOCALE,{weekday:"short",day:"numeric",month:"short"})+" "+hm;
  return tr("сброс через {0} · {1}",[rel,abs]);
}
function compactDuration(minutes){
  const days=Math.floor(minutes/1440),hours=Math.floor(minutes%1440/60);
  return days?tr("{0}д {1}ч",[days,hours]):hours?tr("{0}ч {1}м",[hours,minutes%60]):tr("{0}м",[minutes]);
}
const QUOTA_OF={claude:"claude",codex:"codex",antigravity:"antigravity","claude-kimi":"kimi",kimi:"kimi"};
// Days while days are left, then hours: the line holds every subscription, so each gets a few characters.
function shortReset(ts){
  const minutes=Math.max(0,Math.round((ts*1000-Date.now())/60000));
  return "↻ "+(minutes>=1440?tr("{0}д",[Math.round(minutes/1440)]):minutes>=60?tr("{0}ч",[Math.round(minutes/60)]):tr("{0}м",[minutes]));
}
function quotaItem(name,w,used,stale){
  const percent=Number.isFinite(w.percent)?Math.round(Math.max(0,Math.min(100,100-w.percent))):null,plan=plannedRemaining(w,now());
  const item=el("span","quota-item"+(used?" on":""),agentIcon({agent:name}),
    el("span","quota-percent "+quotaTone(percent,plan),percent===null?"—":percent+"%"),el("span","quota-plan",plan===null?"—":plan+"%"),
    el("span","quota-reset",w.resets_at?shortReset(w.resets_at):"↻ —"));
  item.title=AGENTS[name].label+" · "+tr(w.label||"")+" · "+tr("Остаток")+" / "+tr("По плану к концу текущих суток лимита")+" · "+fmtReset(w.resets_at)+(stale?" · "+tr("⚠ данные устарели"):"");
  item.setAttribute("role","img");item.setAttribute("aria-label",item.title+": "+item.textContent);
  return item;
}
// The local model of that computer (integrations/local_load.py): its speed while it writes, otherwise one word.
const LOCAL_WORDS={waiting:"ждёт ответа",busy:"занята",ready:"готова",unavailable:"недоступна"};
function localModelItem(model){
  if(!model)return null;
  const rate=Math.round(model.tokens_per_second||0),writes=model.state==="generating"&&rate>0,state=model.state==="generating"?"waiting":model.state;
  if(!writes&&!LOCAL_WORDS[state])return null;
  const words=writes?[el("span","quota-percent good",new Intl.NumberFormat(I18N.language,{maximumFractionDigits:0}).format(rate)),el("span","quota-plan",tr("ток/с"))]:[el("span","quota-state",tr(LOCAL_WORDS[state]))];
  const item=el("span","quota-item quota-local"+(state==="unavailable"?" off":state==="ready"?"":" on"),el("span","ag local",svgIcon("cpu")),...words);
  item.title=[model.name,words.map(word=>word.textContent).join(" "),...(state==="unavailable"?[tr("Настройки")+" → "+tr("Локальные модели")]:[])].join(" · ");
  item.setAttribute("role","img");item.setAttribute("aria-label",item.title);
  item.setAttribute("aria-live","off");  // The speed changes every other second: it is there to look at, not to be read out.
  return item;
}
// The session page asks for it by itself: often while the model works, seldom otherwise, never for a page not seen.
const localNow={data:null,busy:null,next:0,until:0};
function resetLocalNow(){localNow.data=null;localNow.busy=null;localNow.next=localNow.until=0}
async function askLocalNow(){
  // An answer nobody renewed (a lost connection, a page that was away) says nothing about now.
  if(localNow.data&&Date.now()>localNow.until){localNow.data=null;renderSendState()}
  if(document.hidden||ctl.on||board.on){localNow.next=0;return}
  if(localNow.busy===deckEpoch||Date.now()<localNow.next)return;
  const epoch=localNow.busy=deckEpoch;
  let data=null;
  try{data=await api("/api/local_now",null,false,{timeout:8000})}catch(e){}
  if(epoch!==deckEpoch)return;
  const wait=data&&(!data.checked||["generating","waiting","busy"].includes(data.model?.state))?2000:10000;
  Object.assign(localNow,{data,busy:null,next:Date.now()+wait,until:Date.now()+wait*3});
  renderSendState();
}
function sessionStatus(session){return quotaLine(usageData,QUOTA_OF[agentOf(session)],localNow.data)}
// `usage` and `local` are answers of the computer the work runs on; `used` the subscription being spent, where there is one.
function quotaLine(usage,used="",local=null){
  const items=["claude","codex","antigravity","kimi"].map(name=>[name,primaryQuota(usage?.[name])]).filter(([,w])=>w).map(([name,w])=>quotaItem(name,w,name===used,usage[name].stale));
  const model=localModelItem(local?.model),limits=items.map(item=>item.outerHTML).join("");
  if(model)items.push(model);
  if(!items.length)return null;
  const more=el("button","quota-more","…");more.type="button";more.hidden=true;more.title=tr("Все лимиты");more.setAttribute("aria-label",more.title);
  more.onclick=()=>{
    const box=more.closest(".composer-status");
    if(!quotaOpen.delete(box))quotaOpen.add(box);
    fitQuotas(box);
  };
  const line=el("span","session-status",...items,more);
  line.limits=limits;
  return line;
}
// The model's speed alone changes its own item only: a press on "…" and its focus outlive the new number.
function drawQuotas(host,line){
  const shown=host.querySelector(".session-status"),before=shown?.querySelector(".quota-local"),after=line?.querySelector(".quota-local");
  if(before&&after&&shown.limits===line.limits)before.replaceWith(after);
  else host.replaceChildren(...(line?[line]:[]));
}
// A narrow screen keeps the limits that fit in one line and a button for the rest; the local model is never folded.
// `box` is the `.composer-status` around a line: new numbers make the line anew, so it is the box that stays unfolded.
const quotaOpen=new WeakSet();
const LOCAL_WIDTH=96;  // The model counts as at least this wide, so its changing words do not make a limit come and go.
function fitQuotas(box){
  const line=box.querySelector(".session-status"),more=line?.querySelector(".quota-more");
  if(!more||!line.getClientRects().length)return;  // A hidden line has no widths to go by.
  const items=[...line.querySelectorAll(".quota-item:not(.quota-local)")],local=line.querySelector(".quota-local");
  const gap=parseFloat(getComputedStyle(line).columnGap)||0;
  for(const item of items)item.hidden=true;  // Alone in the line the model has its full width.
  const taken=local?Math.max(local.offsetWidth,LOCAL_WIDTH)+gap:0;
  for(const item of items)item.hidden=false;
  more.hidden=false;line.classList.toggle("open",quotaOpen.has(box));more.setAttribute("aria-expanded",String(quotaOpen.has(box)));
  const widths=items.map(item=>item.offsetWidth);
  const kept=quotaFit(widths,gap,box.clientWidth-taken,more.offsetWidth,items.findIndex(item=>item.classList.contains("on")));
  more.hidden=kept.length===items.length;
  if(more.hidden)quotaOpen.delete(box);
  if(!quotaOpen.has(box))items.forEach((item,index)=>{item.hidden=!kept.includes(index)});
}
// The speed of a local model, shown under the message field of a session that runs on it.
function localUsage(profile){
  const activity=profile.activity||[],live=activity[0],sample=profile.performance||{};
  const labels={waiting:"Ожидание первого токена",thinking:"Модель рассуждает",tool:"Готовит вызов инструмента",generating:"Генерирует ответ"};
  const line=el("div","local-live-line");
  const seconds=Math.floor(live?.request_time_seconds||0),elapsed=Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
  const state=el("span","local-state",live?(live.phase==="waiting"?"◌ TTFT "+elapsed:(live.phase==="tool"?"⚙ ":"✦ ")+elapsed+(live.chunks?" · "+live.chunks+" Δ":"")):"✓ "+(Number.isFinite(sample.output_tokens)?sample.output_tokens+" tok":"—"));
  state.title=live?tr(labels[live.phase]||labels.waiting):(lmMetrics(sample)||tr("Нет замеров"));
  if(live)state.classList.add("local-active");
  line.append(state);
  const m=Number.isFinite(live?.tokens_per_second)?live:sample;
  const exact=Number.isFinite(m.tokens_per_second),average=!exact&&m.output_tokens>0&&m.request_time_seconds>0;
  const rate=exact?m.tokens_per_second:average?m.output_tokens/m.request_time_seconds:null;
  const speed=el("span","local-rate",rate===null?"— tok/s":(average?"≈":"")+rate.toFixed(1)+" tok/s"+(average?tr(" сред."):""));
  speed.title=(m===sample?tr("Последний ответ")+" · ":"")+(average?tr("Средняя скорость с учётом ожидания"):"tok/s");
  line.append(speed);
  return line;
}
