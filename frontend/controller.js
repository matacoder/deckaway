// Controllers: a project's work as tasks going through stages, instead of terminals. The panel's controller
// (integrations/controller.py) runs the agents; this page shows what is going on, what waits, and the history of
// every stage: who did it, what it said, how often it was sent back. Bundled before app.js; nothing runs at load.
const CTL_POLL=3000;
const CTL_STAGES={card:"Карточка",journey:"Путь человека",architecture:"План",arch_review:"Ревью плана",samples:"Данные",before:"Как сейчас",mockup:"Мокап",build:"Код",checks:"Проверки",code_review:"Ревью кода",show:"Снимки",design_review:"Ревью дизайна",journey_review:"Ревью пути",commit:"Коммит",ship:"Выкат"};
// What the owner follows; the stages above are what is inside.
const CTL_PHASES={plan:["Планирование",["card","journey","architecture","arch_review"]],design:["Дизайн",["samples","before","mockup"]],build:["Исполнение",["build","checks"]],review:["Ревью",["code_review","show","design_review","journey_review"]],ship:["Выкат",["commit","ship"]]};
const CTL_DOING={card:"открывает карточку в трекере",samples:"готовит данные для снимков",before:"снимает экран как сейчас",mockup:"рисует мокап",show:"снимает результат",journey:"проходит путь человека",architecture:"составляет план",arch_review:"проверяет план",build:"пишет код",checks:"запускает проверки",code_review:"проверяет код",design_review:"проверяет дизайн",journey_review:"проходит путь по готовому",commit:"сохраняет коммит",ship:"выкатывает",clone:"скачивает репозиторий",setup:"готовит проект",trial:"запускает проверки"};
const CTL_PREPARE={clone:"Скачать",setup:"Подготовить",trial:"Проверить"};
const CTL_RUN={running:"идёт",ok:"принято",changes:"вернул на доработку",failed:"не справился",stopped:"остановлено",skipped:"пропущено"};
const CTL_ENDED={done:"готово, в ветке",cancelled:"отменено",failed:"не вышло"};
const CTL_LIMIT={plenty:"запас",on_pace:"по плану",over_pace:"быстрее плана",tight:"почти всё",blocked:"исчерпан",unknown:"нет данных"};
const ctl={on:false,back:"",deck:"",id:null,key:null,projects:[],asked:new Map(),data:null,error:"",timer:null,tab:"work",form:"",open:new Set(),logs:new Map(),answers:{},signs:new Map(),busy:""};

/* ---------- pure: tests require these ---------- */
// Stages of a task as steps: the latest run of each decides its look; a stage the task skips is not shown.
function ctlSteps(task){
  const latest={};
  for(const run of task.runs)latest[run.stage]=run;
  if(task.prepare)return Object.keys(CTL_PREPARE).map(stage=>({stage,agent:"",state:stage===task.stage&&task.state==="running"?"running":latest[stage]?.state||"ahead"}));
  // A task with a screen has the mockup and the pictures; what a project has no command for never appears ahead.
  const planned=Object.keys(CTL_STAGES).filter(stage=>latest[stage]||stage===task.stage||
    !(stage==="arch_review"&&task.size==="S"||["mockup","show","design_review"].includes(stage)&&task.size&&!task.ui||stage==="card"||stage==="ship"&&!task.ships||["samples","before"].includes(stage)&&!(task.stand&&task.ui)));
  const at=planned.indexOf(task.stage);
  return planned.map((stage,i)=>{
    const run=latest[stage];
    // Sent back: what stood after the builder is to be done again.
    const state=task.state==="running"&&i===at?"running":run&&(i<at||task.state==="done")?run.state:run&&task.state!=="running"?run.state:"ahead";
    return {stage,agent:run?.agent||"",state};
  });
}
// Five phases out of the stages: a phase is over when nothing of it is ahead, and is left out when it has no stages.
function ctlPhases(task){
  const steps=ctlSteps(task),ended=task.state==="done"||task.state==="cancelled",current=ended?"":task.stage;
  if(task.prepare)return steps.map(({stage,state})=>({phase:stage,title:CTL_PREPARE[stage],state:stage===current?task.state==="asks"?"asks":"running":state==="ok"||task.state==="done"?"ok":"ahead",any:true}));
  return Object.entries(CTL_PHASES).map(([phase,[title,stages]])=>{
    const inside=steps.filter(step=>stages.includes(step.stage)),over=inside.every(step=>["ok","skipped","failed"].includes(step.state));
    const state=task.state!=="queued"&&stages.includes(current)?task.state==="asks"?"asks":"running":inside.some(step=>step.state!=="ahead")&&over||phase==="ship"&&task.shipped?"ok":"ahead";
    return {phase,title,state,any:inside.length>0};
  }).filter(phase=>phase.any);
}
function ctlRounds(task){return Math.max(1,...task.runs.map(run=>run.round))}
function ctlSplit(tasks){
  return {now:tasks.filter(t=>t.state==="running"||t.state==="asks").sort((a,b)=>(a.state==="asks"?0:1)-(b.state==="asks"?0:1)||a.id-b.id),
    queue:tasks.filter(t=>t.state==="queued").sort((a,b)=>a.id-b.id),past:tasks.filter(t=>CTL_ENDED[t.state])};
}

/* ---------- data ---------- */
// A project lives on one computer and works there; the page reaches it through the gateway like that computer's sessions.
function ctlKey(deck,id){return deck?deck+"/"+id:String(id)}
function ctlApi(path,body=null,options={}){
  return api(instancePath(ctl.deck,path),body,true,options.timeout||!ctl.deck?options:{timeout:API_READ_TIMEOUT*2});
}
async function loadControllers(){
  const decks=["",...deckDirectory.decks.map(d=>d.id)];
  ctl.projects=ctl.projects.filter(p=>decks.includes(p.deck));
  // Each computer answers for itself: one that is off keeps what it last said and holds nobody up.
  await Promise.all(decks.map(async deck=>{
    const asked=ctl.asked.get(deck);
    if(asked&&(asked.pending||Date.now()<asked.retry))return;
    const request={pending:true,retry:0};ctl.asked.set(deck,request);
    let found=[];
    try{found=(await api(instancePath(deck,"/api/controllers"),null,true)).projects||[]}
    catch(e){if(deck)request.retry=Date.now()+30000;if(e.offline)return}
    finally{request.pending=false}
    ctl.projects=[...ctl.projects.filter(p=>p.deck!==deck),...found.map(p=>({...p,deck,key:ctlKey(deck,p.id)}))];
    // The project open before a reload, once its computer has answered and nothing else was chosen meanwhile.
    const back=ctl.back;
    if(back&&!board.on&&ctl.projects.some(p=>p.key===back))openController(back);else renderTabs();
  }));
}
async function loadController(){
  if(!ctl.on||!ctl.id||document.hidden||ctl.busy===ctl.key)return;
  const key=ctl.key;ctl.busy=key;
  try{const data=await ctlApi("/api/controller?id="+ctl.id);if(ctl.key!==key)return;const first=!ctl.data;ctl.data=data;ctl.error="";if(first&&ctl.form)ctlForm()}
  catch(e){if(ctl.key===key)ctl.error=e.message}finally{if(ctl.busy===key)ctl.busy=""}
  renderController();
}
async function ctlSend(action,body,failed){
  try{const result=await ctlApi("/api/"+action,body);await loadController();loadControllers();return result}
  catch(e){toast(tr(failed)+": "+e.message);return null}
}

/* ---------- sidebar: a computer's projects stand above its sessions ---------- */
function ctlRows(deck,q=""){
  return ctl.projects.filter(p=>p.deck===deck&&p.name.toLowerCase().includes(q)).map(p=>{
    const n=p.counts,words=n.asks?tr("ждёт вас"):n.running?tr("работает"):n.queued?tr("в очереди: {0}",[n.queued]):"";
    const row=el("button","ctl-row"+(ctl.on&&ctl.key===p.key?" on":""),el("span","ag",svgIcon("layers")),el("span","ctl-row-name",p.name),el("span","ctl-row-state"+(n.asks?" asks":n.running?" busy":""),words));
    row.type="button";row.dataset.project=p.key;row.onclick=()=>openController(p.key);return row;
  });
}
function ctlAsking(){return ctl.projects.filter(p=>p.counts.asks).length}
// `key` names the computer and the project; `form` opens its settings or the choice of repositories.
function openController(key,form=""){
  if(board.on)setBoard(false);
  const [deck,id]=key.includes("/")?key.split("/"):["",key];
  // Tasks of two computers have the same numbers: nothing opened or read for one is kept for the other.
  if(ctl.key!==key){
    ctl.data=null;ctl.signs.clear();for(const part of ["ctl_limits","ctl_now","ctl_queue","ctl_past","ctl_talk"])$(part).replaceChildren();
    ctl.open.clear();ctl.logs.clear();$("ctl_say").value=ctl.answers["say"+key]||"";
  }
  ctl.deck=deck;ctl.id=Number(id);ctl.key=key;ctl.back="";ctl.on=true;ctl.form=form;ctl.error="";
  document.body.classList.add("ctl-on");boardStore("controller",key);drawer(false);
  $("board_title").textContent=ctl.projects.find(p=>p.key===key)?.name||tr("Проект");
  clearInterval(ctl.timer);ctl.timer=setInterval(loadController,CTL_POLL);
  if(ctl.form)ctlForm();
  renderTabs();renderController();loadController();
}
function closeController(){
  ctl.back="";
  if(!ctl.on)return;
  ctl.on=false;clearInterval(ctl.timer);document.body.classList.remove("ctl-on");boardStore("controller",null);
  $("board_title").textContent=tr("Пульт");renderTabs();
}
function ctlTab(tab){ctl.tab=tab;renderController()}
function toggleCtlForm(){ctl.form=ctl.form?"":"settings";if(ctl.form)ctlForm();renderController()}

/* ---------- view ---------- */
// A part is drawn again only when what it shows changed, and never under a field someone types in.
function ctlDraw(id,shown,build){
  const box=$(id),sign=JSON.stringify(shown);
  if(ctl.signs.get(id)===sign||box.contains(document.activeElement)&&document.activeElement.matches("textarea,input"))return;
  ctl.signs.set(id,sign);box.replaceChildren(...build());
}
function renderController(){
  if(!ctl.on)return;
  const data=ctl.data,view=$("controller");
  view.dataset.tab=ctl.tab;$("ctl_form").hidden=!ctl.form;$("ctl_body").hidden=Boolean(ctl.form);
  $("ctl_gear").setAttribute("aria-pressed",String(Boolean(ctl.form)));
  for(const button of $("ctl_tabs").children)button.setAttribute("aria-pressed",String(button.dataset.tab===ctl.tab));
  $("ctl_error").hidden=!ctl.error;$("ctl_error").textContent=ctl.error;
  if(!data)return;
  const parts=ctlSplit(data.tasks),minute=Math.floor(now()/60),opened=[...ctl.open];
  ctlDraw("ctl_limits",[data.standing,data.usage,data.workers],()=>ctlLimits(data));
  ctlDraw("ctl_now",[parts.now,minute,opened,[...ctl.logs.keys()]],()=>parts.now.map(ctlCurrent));
  ctlDraw("ctl_queue",[parts.queue,data.waits,data.settings,data.repos.length,parts.now.length,Math.floor(now()/10)],()=>ctlQueue(parts,data));
  ctlDraw("ctl_past",[parts.past,parts.now.length,opened,[...ctl.logs.keys()],minute],()=>parts.past.length?[ctlHeading(tr("Сделано"),parts.past.length),...parts.past.map((task,i)=>ctlPast(task,!i&&!parts.now.length))]:[]);
  const talk=$("ctl_talk"),low=talk.scrollHeight-talk.scrollTop-talk.clientHeight<60;
  ctlDraw("ctl_talk",[data.messages,data.thinking],()=>ctlTalk(data));
  if(low)talk.scrollTop=talk.scrollHeight;
}
function ctlHeading(text,count){return el("h3","ctl-heading",el("span","",text),...(count?[el("span","board-count",String(count))]:[]))}
function ctlAgent(agent){return agent&&agent!=="code"?agentIcon({agent}):el("span","ag",svgIcon("terminal"))}
function ctlName(agent){return agent==="code"?tr("Программа"):AGENTS[agent]?.label||agent}
function ctlButton(text,run,cls="ctl-btn"){const b=el("button",cls,text);b.type="button";b.onclick=run;return b}
function ctlLimits(data){
  return ["claude","codex","antigravity"].map(agent=>{
    const w=primaryQuota(data.usage[agent]),left=Number.isFinite(w?.percent)?Math.round(100-w.percent)+"%":"—",able=data.workers.includes(agent),state=able?data.standing[agent]:"blocked";
    return el("div","ctl-limit "+state,agentIcon({agent}),el("b","",left),el("span","",able?tr(CTL_LIMIT[state]):agent==="codex"?tr("нет песочницы"):tr("не установлен")));
  });
}
function ctlPipeline(task){
  const list=el("ol","ctl-steps");
  for(const {title,state} of ctlPhases(task)){
    const item=el("li","ctl-step "+state,el("span","ctl-dot",...(state==="ok"?[svgIcon("check")]:[])),el("span","ctl-step-name",tr(title)));
    item.title=tr(title)+" · "+tr({ok:"готово",running:"идёт",asks:"ждёт вас",ahead:"впереди"}[state]);
    if(state==="running"||state==="asks")item.setAttribute("aria-current","step");
    list.append(item);
  }
  return list;
}
function ctlCurrent(task){
  const run=task.runs.at(-1),asks=task.state==="asks",rounds=ctlRounds(task);
  const card=el("article","ctl-card"+(asks?" asks":""),el("div","ctl-card-top",el("h3","",task.title),ctlButton(tr("Отменить"),()=>ctlStop(task))));
  if(asks)card.append(ctlQuestion(task));
  else if(run)card.append(el("p","ctl-doing",ctlAgent(run.agent),el("b","",ctlName(run.agent)),el("span","",tr(CTL_DOING[run.stage])),el("span","ctl-dim",[tr("{0} мин",[Math.max(0,Math.round((now()-run.started)/60))]),rounds>1?tr("круг {0}",[rounds]):""].filter(Boolean).join(" · "))));
  card.append(ctlPipeline(task));
  if(task.shots.length&&!ctl.open.has("t"+task.id))card.append(ctlShots(task));
  card.append(ctlDetails(task));
  return card;
}
function ctlQuestion(task){
  if(task.prepare)return el("div","ctl-question",el("p","ctl-tail",task.question||""),ctlButton(tr("Попробовать ещё раз"),()=>ctlSend("controller_act",{id:task.id,do:"answer",text:tr("Попробовать ещё раз")},"Ответ не отправлен"),"ctl-btn pri"));
  const input=el("textarea"),key="answer"+task.id;input.rows=2;input.placeholder=tr("Ваш ответ");input.setAttribute("aria-label",tr("Ваш ответ"));
  input.value=ctl.answers[key]||"";input.oninput=()=>{ctl.answers[key]=input.value};
  const send=async()=>{if(!input.value.trim())return input.focus();input.blur();if(await ctlSend("controller_act",{id:task.id,do:"answer",text:input.value},"Ответ не отправлен"))delete ctl.answers[key]};
  return el("div","ctl-question",el("p","",task.question||""),input,ctlButton(tr("Ответить"),send,"ctl-btn pri"));
}
async function ctlStop(task){
  if(task.state!=="queued"&&!await confirmAction(tr("Отменить задачу?"),{text:tr("Агент остановится. Сделанное останется в отдельной рабочей копии."),confirm:tr("Отменить задачу"),danger:true}))return;
  ctlSend("controller_act",{id:task.id,do:"stop"},"Не отменено");
}
function ctlQueue({queue,now:current},data){
  const [from,to]=data.settings.hours,why={paused:tr("Проект на паузе"),hours:tr("Новые задачи начинаются с {0}:00 до {1}:00",[from,to]),pace:tr("Темп: задач в час — {0}",[data.settings.per_hour]),trees:tr("Все рабочие деревья заняты")}[data.waits];
  if(!data.repos.length)return [el("div","ctl-empty",el("b","",tr("Добавьте репозитории")),el("p","",tr("Контроллер покажет те, что уже есть на этом компьютере, и те, что есть в GitHub.")),ctlButton(tr("Добавить репозиторий"),ctlAdd,"ctl-btn pri"))];
  if(!queue.length)return current.length?[]:[el("div","ctl-empty",el("b","",tr("Сейчас задач нет")),el("p","",tr("Напишите контроллеру, что должно измениться: он сам заведёт задачу и начнёт.")))];
  const rows=queue.map((task,i)=>{
    const wait=Math.round(task.start_after-now());
    const when=task.held?tr("Начну, когда репозиторий будет готов"):i||current.length?tr("после текущей"):wait>0?tr("начну через {0} с",[wait]):why||tr("начинаю");
    return el("div","ctl-task",el("div","ctl-task-text",el("b","",task.title),el("span","ctl-dim",when)),ctlButton(tr("Начать сейчас"),()=>ctlSend("controller_act",{id:task.id,do:"go"},"Не начато")),ctlButton(tr("Не брать"),()=>ctlStop(task)));
  });
  return [ctlHeading(tr("Очередь"),queue.length),...rows];
}
// The newest result stands open while nothing else is going on: what was done is seen without looking for it.
function ctlPast(task,newest){
  const rounds=ctlRounds(task),minutes=task.started&&task.finished?Math.max(1,Math.round((task.finished-task.started)/60)):0;
  const facts=[tr(task.shipped?"выкачено":task.prepare&&task.state==="done"?"готово":CTL_ENDED[task.state]),task.finished?relativeTime(task.finished):"",minutes?tr("{0} мин",[minutes]):"",rounds>1?tr("переделок: {0}",[rounds-1]):task.state==="done"&&!task.prepare?tr("с первого раза"):""];
  const key="t"+task.id,open=ctl.open.has(key)!==newest,head=el("button","ctl-past-head",el("span","ctl-dot "+(task.state==="done"?"ok":"stopped"),svgIcon(task.state==="done"?"check":"x")),el("span","ctl-task-text",el("b","",task.title),el("span","ctl-dim",facts.filter(Boolean).join(" · "))),svgIcon(open?"chevron-down":"chevron-right"));
  head.type="button";head.setAttribute("aria-expanded",String(open));head.onclick=()=>ctlToggle(key);
  return el("div","ctl-past",head,...(open?[ctlPipeline(task),ctlResult(task),ctlRuns(task)]:[]),
    ...(task.prepare&&task.state==="cancelled"?[ctlButton(tr("Подготовить ещё раз"),()=>ctlSend("controller_act",{id:task.id,do:"again"},"Не начато"))]:[]),
    ...(task.state==="done"&&task.ships&&!task.shipped?[ctlButton(tr("Выкатить"),()=>ctlShip(task),"ctl-btn pri")]:[]));
}
async function ctlShip(task){
  if(await confirmAction(tr("Выкатить?"),{text:task.title,confirm:tr("Выкатить")}))ctlSend("controller_act",{id:task.id,do:"ship"},"Не выкачено");
}
function ctlToggle(key){ctl.open.has(key)?ctl.open.delete(key):ctl.open.add(key);renderController()}
function ctlDetails(task){
  if(!task.runs.length)return "";
  const key="t"+task.id,open=ctl.open.has(key),more=ctlButton(open?tr("Скрыть ход работы"):tr("Ход работы: шагов {0}",[task.runs.length]),()=>ctlToggle(key),"ctl-link");
  more.setAttribute("aria-expanded",String(open));
  return el("div","",more,...(open?[ctlResult(task),ctlRuns(task)]:[]));
}
function ctlResult(task){
  const built=task.runs.filter(run=>run.stage==="build"&&run.state==="ok").at(-1)?.report||{},box=el("div","ctl-result");
  if(built.was||built.now)box.append(el("div","ctl-was",el("div","",el("span","ctl-dim",tr("Было")),el("p","",built.was||"—")),el("div","",el("span","ctl-dim",tr("Стало")),el("p","",built.now||"—"))));
  if(task.shots.length)box.append(ctlShots(task));
  if(task.branch)box.append(el("p","ctl-dim",tr("Ветка {0}",[task.branch])+(task.size_of_change?" · "+task.size_of_change:"")));
  return box;
}
// The same screen before, as drawn and as built, side by side: the owner judges the look without opening anything.
const CTL_SHOTS={before:"Как было",mockup:"Мокап",after:"Как стало"};
function ctlShots(task){
  const groups=el("div","ctl-shots");
  for(const [kind,title] of Object.entries(CTL_SHOTS)){
    const row=el("div","ctl-shot-row");
    task.shots.forEach((shot,n)=>{
      if(shot.kind!==kind)return;
      const link=el("a"),image=el("img");link.href=image.src=instancePath(ctl.deck,"/api/controller_shot?id="+task.id+"&n="+n+"&v="+kind+task.round);
      link.target="_blank";link.rel="noopener";image.alt=tr(title)+": "+shot.name;image.loading="lazy";link.append(image);row.append(link);
    });
    if(row.children.length)groups.append(el("figure","ctl-shot-group",el("figcaption","ctl-dim",tr(title)),row));
  }
  return groups;
}
function ctlRuns(task){
  const list=el("div","ctl-runs");let round=0;
  for(const run of task.runs){
    if(run.round!==round){round=run.round;if(round>1)list.append(el("div","ctl-round",tr("Круг {0}: переделка по замечаниям",[round])))}
    const key="r"+run.id,open=ctl.open.has(key),minutes=run.finished?Math.round((run.finished-run.started)/60):0;
    const head=el("button","ctl-run-head",ctlAgent(run.agent),el("span","ctl-run-name",el("b","",tr(CTL_STAGES[run.stage]||CTL_PREPARE[run.stage])),el("span","ctl-dim",[ctlName(run.agent),run.model,minutes?tr("{0} мин",[minutes]):""].filter(Boolean).join(" · "))),el("span","ctl-verdict "+run.state,tr(CTL_RUN[run.state])));
    head.type="button";head.setAttribute("aria-expanded",String(open));head.onclick=()=>{ctlToggle(key);if(ctl.open.has(key))ctlLog(run)};
    list.append(el("div","ctl-run",head,...(open?[ctlReport(run)]:run.report.summary?[el("p","ctl-summary",run.report.summary)]:[])));
  }
  return list;
}
const CTL_LISTS={notes:"Замечания",decisions:"Решения по дизайну",steps:"Путь",requirements:"Требования",plan:"План",acceptance:"Когда готово",risks:"Риски",checked:"Проверено",left:"Не сделано или под вопросом"};
function ctlReport(run){
  const box=el("div","ctl-report"),report=run.report;
  if(report.summary)box.append(el("p","",report.summary));
  for(const [name,title] of Object.entries(CTL_LISTS)){
    const items=Array.isArray(report[name])?report[name]:[];
    if(items.length)box.append(el("h4","",tr(title)),el("ul","",...items.map(item=>el("li","",item&&typeof item==="object"?[item.step,item.does,item.risk].filter(Boolean).join(" — "):String(item)))));
  }
  const log=ctl.logs.get(run.id);
  if(log){
    const pre=el("details","",el("summary","",tr("Что делал агент: {0}",[log.steps.length])),el("pre","",log.steps.join("\n")||"—"));
    box.append(pre);if(log.brief)box.append(el("details","",el("summary","",tr("Что ему поручили")),el("pre","",log.brief)));
    if(log.errors)box.append(el("pre","",log.errors));
  }
  return box;
}
async function ctlLog(run){
  if(ctl.logs.has(run.id)&&run.state!=="running")return;
  try{ctl.logs.set(run.id,await ctlApi("/api/controller_log?id="+run.id));ctl.signs.delete("ctl_past");ctl.signs.delete("ctl_now");renderController()}catch(e){toast(e.message)}
}
function ctlTalk(data){
  const rows=data.messages.map(m=>el("div","ctl-msg "+m.who,el("p","",m.text),el("span","ctl-dim",relativeTime(m.at))));
  if(data.thinking)rows.push(el("div","ctl-msg controller ctl-dim",tr("Думает…")));
  return rows.length?rows:[el("p","ctl-dim",tr("Здесь ваш разговор с контроллером и его уведомления."))];
}
async function ctlSay(){
  const input=$("ctl_say"),text=input.value.trim();
  if(!text)return input.focus();
  const key=ctl.key;input.value="";
  if(await ctlSend("controller_say",{project:ctl.id,text},"Не отправлено"))delete ctl.answers["say"+key];else if(ctl.key===key)input.value=text;else ctl.answers["say"+key]=text;
}

/* ---------- a project's settings ---------- */
const CTL_REPO={checks:["Команда проверки","npm test"],base:["От какой ветки начинать","origin/main"],setup:["Команда подготовки","npm ci"],show:["Команда снимков","just shots"],card:["Команда: открыть карточку в трекере",""],note:["Команда: отметить результат в трекере",""],commit:["Команда коммита","git add -A && git commit -q -F -"],ship:["Команда выката",""]};
function ctlRepo(repo){
  const trees=ctlInput("textarea",repo.settings.trees.join("\n"),".claude/worktrees/w1");trees.rows=3;
  const fields=Object.fromEntries(Object.entries(CTL_REPO).map(([name,[,example]])=>[name,ctlInput("text",repo.settings[name]||"",example)]));
  const hints={checks:tr("Запускается после каждой правки кода, до ревью."),setup:tr("Запускается один раз, когда репозиторий подготавливается к работе."),ship:tr("Запускается только кнопкой «Выкатить», в рабочей копии с веткой задачи."),show:tr("Снимает страницы из DECKAWAY_PAGES и складывает PNG в DECKAWAY_SHOTS: до работы и после неё."),card:tr("Название и текст задачи приходят в DECKAWAY_TITLE и DECKAWAY_BODY, номер карточки — в DECKAWAY_CARD.")};
  const box=el("details","ctl-repo",el("summary","",svgIcon("folder"),el("b","",repo.name),el("span","ctl-dim",repo.path)),
    ctlField(tr("Постоянные рабочие деревья, по одному в строке"),trees,tr("Пусто: для каждой задачи своя рабочая копия.")),
    ...Object.entries(CTL_REPO).map(([name,[title]])=>ctlField(tr(title),fields[name],hints[name])));
  return {id:repo.id,box,settings:()=>({trees:trees.value.split("\n").map(line=>line.trim()).filter(Boolean),...Object.fromEntries(Object.entries(fields).map(([name,input])=>[name,input.value]))})};
}
function ctlField(label,input,hint){return el("label","ctl-field",el("span","",label),input,...(hint?[el("small","ctl-dim",hint)]:[]))}
function ctlInput(type,value,placeholder=""){const input=el(type==="textarea"?"textarea":"input");if(type!=="textarea")input.type=type;input.value=value;input.placeholder=placeholder;return input}
function ctlForm(){
  $("ctl_form").oninput=null;
  $("ctl_form").replaceChildren(...(ctl.form==="repos"?[ctlPick()]:ctlSettings()));
}
// From the "+" of a computer: a name is all a new project needs, its repositories come next.
async function ctlCreate(){
  const name=$("n_name").value.trim(),deck=selectedDeck;
  if(!name)return;
  $("n_go").disabled=true;
  try{
    const made=await api(instancePath(deck,"/api/controller_project"),{name},true);
    $("dlg").close();$("n_name").value="";newAgent="claude";
    ctl.asked.delete(deck);await loadControllers();openController(ctlKey(deck,made.id),"repos");
  }catch(e){toast(tr("Проект не создан")+": "+e.message)}finally{$("n_go").disabled=false}
}
function ctlAdd(){ctl.form="repos";ctlForm();renderController()}
// Repositories already on the project's computer first, then the rest of the owner's GitHub.
function ctlChoices(here,github){
  const known=new Set(here.map(repo=>repo.github).filter(Boolean));
  return [...here.map(repo=>({name:repo.name,path:repo.path,note:repo.github,at:repo.changed*1000})),
    ...github.filter(repo=>!known.has(repo.full_name.toLowerCase())).map(repo=>({name:repo.full_name,git:repo.full_name,note:repo.description||"",lock:repo.private,at:Date.parse(repo.pushed_at)||0}))];
}
function ctlPick(){
  const find=ctlInput("text","",tr("Найти репозиторий")),list=el("div","ctl-pick"),note=el("div","ctl-pick-note"),key=ctl.key,got={here:null,github:null};
  find.setAttribute("aria-label",tr("Найти репозиторий"));
  const draw=()=>{
    const words=find.value.trim().toLowerCase(),added=new Set((ctl.data?.repos||[]).map(repo=>repo.path));
    const found=ctlChoices(got.here||[],got.github||[]).filter(repo=>(repo.name+" "+repo.note).toLowerCase().includes(words)).slice(0,80);
    const part=(title,rows)=>rows.length?[el("p","ctl-dim",title),...rows.map(repo=>{
      const row=el("button","repo",el("span","rn",repo.name),...(repo.lock?[svgIcon("lock")]:[]),el("span","rm",added.has(repo.path)?tr("добавлен"):repo.at?relativeTime(repo.at/1000):""));
      row.type="button";row.title=repo.note;row.disabled=added.has(repo.path);row.onclick=()=>ctlOffer(repo,list);return row;
    })]:[];
    list.replaceChildren(...part(tr("На этом компьютере"),found.filter(repo=>repo.path)),...part("GitHub",found.filter(repo=>repo.git)));
    if(!got.here||!got.github)list.append(el("p","ctl-dim",tr("Загружаю…")));else if(!found.length)list.append(el("p","ctl-dim",tr("Ничего не найдено")));
  };
  const load=(name,path,pick,failed)=>ctlApi(path,null,{timeout:90000}).then(data=>{got[name]=pick(data)},e=>{got[name]=[];if(ctl.key===key)failed(e)}).then(()=>{if(ctl.key===key&&list.isConnected)draw()});
  find.oninput=draw;draw();
  load("here","/api/controller_repos",data=>data.repos,e=>note.append(el("p","ctl-dim",e.message)));
  load("github","/api/github/repos",data=>data.repos,e=>note.append(el("p","ctl-dim","GitHub: "+e.message),ctlButton(tr("Подключить GitHub"),ctlGithub,"ctl-link")));
  const path=ctlInput("text","","~/projects/site"),byPath=async()=>{if(path.value.trim()&&await ctlSend("controller_repo",{project:ctl.id,path:path.value},"Репозиторий не добавлен"))ctlForm()};
  return el("div","ctl-field",el("b","",tr("Добавьте репозитории")),el("span","ctl-dim",tr("Нажмите на нужный. Их может быть несколько.")),find,list,note,
    el("details","ctl-repo",el("summary","",tr("Репозитория нет в списке")),ctlField(tr("Папка на этом компьютере"),path),ctlButton(tr("Добавить"),byPath)),
    el("div","ctl-offer-do",ctlButton(tr("Готово"),()=>openController(ctl.key),"ctl-btn")));
}
function ctlGithub(){
  const deck=ctl.deck;
  if(deck!==selectedDeck)switchDeck(deck);
  if(selectedDeck===deck){closeController();ghConnect()}
}
// What the repository offers about itself is shown first, and nothing runs before the button.
async function ctlOffer(repo,list){
  const key=ctl.key,here=()=>ctl.key===key&&ctl.form==="repos"&&list.isConnected;
  list.replaceChildren(el("p","ctl-dim",tr("Загружаю…")));
  try{const offer=await ctlApi("/api/controller_offer?"+new URLSearchParams(repo.path?{path:repo.path}:{repo:repo.git}),null,{timeout:60000});if(here())ctlOffered(offer)}
  catch(e){toast(e.message);if(here())ctlForm()}
}
function ctlOffered(offer){
  const place=ctlRepo({id:null,name:offer.repo||offer.name,path:offer.folder,settings:{...offer.settings,checks:offer.checks||offer.settings.checks}});
  const commands=el("dl","ctl-commands"),list=()=>{
    const own=place.settings();
    commands.replaceChildren(...Object.entries(CTL_REPO).filter(([key])=>key!=="base"&&own[key].trim()).flatMap(([key,[title]])=>[el("dt","ctl-dim",tr(title)),el("dd","",own[key])]));
  };
  const add=async()=>{
    const from=offer.path?{path:offer.path}:{git:offer.repo};
    if(await ctlSend("controller_prepare",{project:ctl.id,...from,about:offer.about,memory:offer.memory,repo:place.settings()},"Репозиторий не добавлен")&&ctl.form==="repos")ctlForm();
  };
  const text=offer.described?tr("Команды взяты из файла .deckaway/project.json этого репозитория. Они будут выполняться на этом компьютере: посмотрите их перед началом."):tr("В репозитории нет файла .deckaway/project.json: задайте хотя бы команду проверки.");
  // The commands as they are in the fields below: what is read here is what will run.
  list();place.box.open=!offer.described;$("ctl_form").oninput=list;
  $("ctl_form").replaceChildren(el("div","ctl-offer",el("b","",offer.repo||offer.name),el("span","ctl-dim",tr(offer.there?"Уже скачан: {0}":"Скачаю в {0}",[offer.folder])),el("p","",text),commands,
    el("div","ctl-offer-do",ctlButton(tr("Добавить и подготовить"),add,"ctl-btn pri"),ctlButton(tr("Выбрать другой"),ctlForm,"ctl-link"))),place.box);
}
function ctlSettings(){
  const s=ctl.data?.settings;
  if(!s)return [el("p","ctl-dim",tr("Загружаю…"))];
  const from=ctlInput("number",s.hours[0]),to=ctlInput("number",s.hours[1]),pace=ctlInput("number",s.per_hour);
  const checks=ctlInput("text",s.checks,"npm test"),memory=ctlInput("textarea",s.memory),paused=ctlInput("checkbox","");paused.checked=s.paused;memory.rows=3;
  const places=ctl.data.repos.map(ctlRepo),key=ctl.key;
  const save=async()=>{
    const settings={hours:[Number(from.value),Number(to.value)],per_hour:Number(pace.value),checks:checks.value,memory:memory.value,paused:paused.checked};
    if(!await ctlSend("controller_project",{id:ctl.id,settings},"Не сохранено"))return;
    for(const place of places)if(ctl.key!==key||!await ctlSend("controller_repo",{id:place.id,settings:place.settings()},"Не сохранено"))return;
    openController(key);
  };
  return [...places.map(place=>place.box),ctlButton(tr("Добавить репозиторий"),ctlAdd),
    // A project from before 3.2 has one command for all of its repositories.
    ...(s.checks?[ctlField(tr("Команда проверки"),checks,tr("Для репозиториев, у которых нет своей."))]:[]),ctlField(tr("Что помнить о проекте"),memory),
    el("div","ctl-fields",ctlField(tr("Начинать с, час"),from),ctlField(tr("и до, час"),to),ctlField(tr("Задач в час"),pace)),
    el("label","ctl-check",paused,el("span","",tr("Пауза: новые задачи не начинать"))),ctlButton(tr("Сохранить"),save,"ctl-btn pri")];
}
if(typeof module!=="undefined")module.exports={ctlSteps,ctlPhases,ctlRounds,ctlSplit,ctlChoices};
