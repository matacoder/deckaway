// Controllers: a project's work as tasks going through stages, instead of terminals. The panel's controller
// (integrations/controller.py) runs the agents; this page shows what is going on, what waits, and the history of
// every stage: who did it, what it said, how often it was sent back. Bundled before app.js; nothing runs at load.
const CTL_POLL=3000;
const CTL_STAGES={place:"Выбор репозитория",setup:"Подготовка копии",trial:"Проверка копии",card:"Карточка",journey:"Путь человека",architecture:"План",arch_review:"Ревью плана",samples:"Данные",before:"Как сейчас",mockup:"Мокап",build:"Код",checks:"Проверки",code_review:"Ревью кода",show:"Снимки",design_review:"Ревью дизайна",journey_review:"Ревью пути",commit:"Коммит",rollout:"Способ выката",ship:"Выкат"};
// What the owner follows; the stages above are what is inside.
const CTL_PHASES={plan:["Планирование",["place","setup","trial","card","journey","architecture","arch_review"]],design:["Дизайн",["samples","before","mockup"]],build:["Исполнение",["build","checks"]],review:["Ревью",["code_review","show","design_review","journey_review"]],ship:["Выкат",["commit","rollout","ship"]]};
const CTL_DOING={place:"выбирает репозиторий",card:"открывает карточку в трекере",samples:"готовит данные для снимков",before:"снимает экран как сейчас",mockup:"рисует мокап",show:"снимает результат",journey:"проходит путь человека",architecture:"составляет план",arch_review:"проверяет план",build:"пишет код",checks:"запускает проверки",code_review:"проверяет код",design_review:"проверяет дизайн",journey_review:"проходит путь по готовому",commit:"сохраняет коммит",rollout:"выбирает способ выката",ship:"выкатывает",clone:"скачивает репозиторий",setup:"готовит проект",trial:"запускает проверки"};
const CTL_PREPARE={clone:"Скачать",setup:"Подготовить",trial:"Проверить"};
const CTL_RUN={running:"идёт",ok:"принято",changes:"вернул на доработку",failed:"не справился",stopped:"остановлено",skipped:"пропущено"};
const CTL_ENDED={done:"готово, в ветке",cancelled:"отменено",failed:"не вышло"};
const ctl={on:false,back:"",deck:"",id:null,key:null,projects:[],asked:new Map(),data:null,answered:0,error:"",timer:null,tab:"work",form:"",open:new Set(),logs:new Map(),signs:new Map(),opening:0,busy:null,slow:false,delay:null,read:false};

/* ---------- pure: tests require these ---------- */
// Stages of a task as steps: the latest run of each decides its look; a stage the task skips is not shown.
function ctlRolloutSetup(task){
  if(task.for_ship)return true;
  const commit=task.runs.findIndex(run=>run.stage==="commit"&&run.state==="ok");
  return commit>=0&&task.runs.slice(commit+1).some(run=>["setup","trial"].includes(run.stage));
}
function ctlSteps(task){
  const latest={};
  for(const run of task.runs)latest[run.stage]=run;
  if(task.prepare)return Object.keys(CTL_PREPARE).map(stage=>({stage,agent:"",state:stage===task.stage&&task.state==="running"?"running":latest[stage]?.state||"ahead"}));
  // A task with a screen has the mockup and the pictures; what a project has no command for never appears ahead.
  const order=Object.keys(CTL_STAGES);
  if(ctlRolloutSetup(task)){
    const preparation=order.splice(order.indexOf("setup"),2);
    order.splice(order.indexOf("rollout"),0,...preparation);
  }
  const planned=order.filter(stage=>latest[stage]||stage===task.stage||
    !(stage==="arch_review"&&task.size==="S"||["mockup","show","design_review"].includes(stage)&&task.size&&!task.ui||["place","setup","trial","card"].includes(stage)||stage==="ship"&&!task.ships||stage==="rollout"&&!task.rollout||["samples","before"].includes(stage)&&!(task.stand&&task.ui)));
  const at=planned.indexOf(task.stage);
  return planned.map((stage,i)=>{
    const run=latest[stage];
    // Sent back: what stood after the stage at work is to be done again, also while it waits for an answer.
    const open=task.state==="running"||task.state==="asks";
    // Cut off by an addition and passed since in another way: nothing of it is left to do.
    const state=task.state==="running"&&i===at?"running":!run||open&&i>at?"ahead":run.state==="stopped"&&run!==task.runs.at(-1)?"skipped":run.state;
    return {stage,agent:run?.agent||"",state};
  });
}
// Told by the owner to wait for the limits: it asks nothing, and a computer that says no limit has no such tasks.
function ctlQuiet(task){return task.state==="asks"&&task.choice==="limit"&&Boolean(task.limit?.quiet)}
function ctlActiveRun(task){
  const run=task.runs.at(-1);
  return task.state==="running"&&!task.wait&&!task.behind&&!task.pause&&run?.state==="running"&&run.stage===task.stage?run:null;
}
// A review can run out of returns and pass work on with comments. The current stage
// tells us which phases are over, including when work goes back to an earlier one.
function ctlPhases(task){
  const status=ctlQuiet(task)?"limit":task.state==="asks"?"asks":ctlActiveRun(task)?"running":"wait";
  const steps=ctlSteps(task),ended=task.state==="done"||task.state==="cancelled",current=ended?"":task.stage;
  if(task.prepare)return steps.map(({stage,state})=>({phase:stage,title:CTL_PREPARE[stage],state:stage===current?status:state==="ok"||task.state==="done"?"ok":"ahead",any:true}));
  const phases=Object.entries(CTL_PHASES);
  const rollout=ctlRolloutSetup(task);
  const belongs=(phase,stages,stage)=>rollout&&["setup","trial"].includes(stage)?phase==="ship":stages.includes(stage);
  const at=phases.findIndex(([phase,[,stages]])=>belongs(phase,stages,task.stage));
  return phases.map(([phase,[title,stages]],index)=>{
    const inside=steps.filter(step=>belongs(phase,stages,step.stage));
    let state=index<at?"ok":"ahead";
    if(task.state==="done")state=phase!=="ship"||task.shipped||!task.ships?"ok":"ahead";
    else if(index===at&&!ended&&task.state!=="queued")state=status;
    return {phase,title,state,any:inside.length>0};
  }).filter(phase=>phase.any);
}
// Whose limit is spent and on which model, in one form everywhere; "" for a command, which has neither.
// An unknown model keeps its own name, an unnamed one (Codex chose it itself) leaves the program alone.
const CTL_PROGRAMS={claude:"Claude",codex:"Codex",antigravity:"Antigravity"};
// `local`: what a run keeps of a local model, which the owner knows by its name and its computer.
function ctlModel(agent,model,local){
  if(!agent||agent==="code")return "";
  if(agent==="local")return [tr("Локальная модель"),local?.name||model,local?.computer].filter(Boolean).join(" · ");
  const program=CTL_PROGRAMS[agent]||agent,name=String(model||""),words=text=>text.split("-").map(word=>word[0].toUpperCase()+word.slice(1)).join(" ");
  if(!name)return program;
  if(agent==="claude"&&/^[a-z]+$/.test(name))return program+" "+words(name);
  const gpt=agent==="codex"&&name.match(/^gpt-([\d.]+)((?:-[a-z]+)*)$/),gemini=agent==="antigravity"&&name.match(/^(gemini(?:-[a-z\d.]+)+?)(?:-(?:low|medium|high))?$/);
  return program+" · "+(gpt?"GPT-"+gpt[1]+(gpt[2]?" "+words(gpt[2].slice(1)):""):gemini?words(gemini[1]):name);
}
function ctlRounds(task){return Math.max(1,...task.runs.map(run=>run.round))}
// The local models that worked on a task, each once: its last run and the rounds whose mark "bad result" stands. A start
// for which no model was found has no name, and is told only while nothing came after it.
function ctlLocals(task){
  const found=new Map(),runs=task.runs.filter(run=>run.agent==="local"&&run.local);
  for(const run of runs){
    if(!run.local.name&&run!==runs.at(-1))continue;
    const key=JSON.stringify([run.local.name,run.local.computer]),rounds=found.get(key)?.rounds||[];
    found.set(key,{run,rounds:run.local.mark&&!rounds.includes(run.round)?[...rounds,run.round]:rounds});
  }
  return [...found.values()];
}
// What the block of an opened task is about: every mark that stands, else the last work that can be marked.
function ctlJudged(task){
  const done=task.runs.filter(run=>run.agent==="local"&&run.local?.end==="done"),marked=done.filter(run=>run.local.mark);
  return marked.length?marked:done.slice(-1);
}
// First what waits for the owner, then what is done, then what waits for the limits.
function ctlSplit(tasks){
  const rank=task=>ctlQuiet(task)?2:task.state==="asks"?0:1;
  return {now:tasks.filter(t=>t.state==="running"||t.state==="asks").sort((a,b)=>rank(a)-rank(b)||a.id-b.id),
    queue:tasks.filter(t=>t.state==="queued").sort((a,b)=>a.id-b.id),past:tasks.filter(t=>CTL_ENDED[t.state])};
}

// The pictures of a task the owner sees, in order. A result makes the mockup history. `n` is the server's own number.
const CTL_SHOTS={before:"Как было",mockup:"Мокап",after:"Как стало"};
const CTL_SHOT_SIZES={phone:"Телефон",desktop:"Компьютер"};
const CTL_SHOT_MAKERS={before:["before"],mockup:["mockup"],after:["build","checks","show"]};
function ctlPictures(task){
  const all=task.shots.map((shot,n)=>({...shot,n,size:shot.name.match(/-(phone|desktop)$/)?.[1]||""})),result=all.some(shot=>shot.kind==="after");
  return Object.keys(CTL_SHOTS).filter(kind=>!(kind==="mockup"&&result)).flatMap(kind=>{
    const group=all.filter(shot=>shot.kind===kind);
    // A picture made again keeps its address but for this: the browser would show the earlier one from its cache.
    const version=kind+Math.max(0,...task.runs.filter(run=>run.finished&&CTL_SHOT_MAKERS[kind].includes(run.stage)).map(run=>run.id));
    // Its own name only where the size does not tell it from the others.
    return group.map(shot=>({...shot,version,extra:!shot.size?shot.name:group.filter(other=>other.size===shot.size).length>1?shot.name.slice(0,-shot.size.length-1):""}));
  });
}

/* ---------- data ---------- */
// A project lives on one computer and works there; the page reaches it through the gateway like that computer's sessions.
function ctlKey(deck,id){return deck?deck+"/"+id:String(id)}
function ctlApi(path,body=null,options={}){
  return api(instancePath(ctl.deck,path),body,true,options.timeout||!ctl.deck?options:{timeout:API_READ_TIMEOUT*2});
}
async function loadControllers(confirmed=false){
  const decks=["",...deckDirectory.decks.map(d=>d.id)];
  if(confirmed&&ctl.back&&!decks.includes(ctl.deck))closeController();
  ctl.projects=ctl.projects.filter(p=>decks.includes(p.deck));
  // Each computer answers for itself: one that is off keeps what it last said and holds nobody up.
  await Promise.all(decks.map(async deck=>{
    const asked=ctl.asked.get(deck);
    if(asked&&(asked.pending||Date.now()<asked.retry))return;
    const request={pending:true,retry:0};ctl.asked.set(deck,request);
    let found=[];
    try{found=(await api(instancePath(deck,"/api/controllers"),null,true)).projects;if(!Array.isArray(found))return}
    catch(e){if(deck)request.retry=Date.now()+30000;return}
    finally{request.pending=false}
    ctl.projects=[...ctl.projects.filter(p=>p.deck!==deck),...found.map(p=>({...p,deck,key:ctlKey(deck,p.id)}))];
    if(ctl.back&&ctl.deck===deck){
      if(!ctl.projects.some(p=>p.key===ctl.back))closeController();
      else ctlTitle();
    }
    renderTabs();renderBoard();
  }));
}
async function loadController(){
  if(!ctl.on||!ctl.id)return;
  // Three polls without an answer (a hidden tab, a lost connection): the model's last speed is no longer its speed.
  if(ctl.data?.local&&Date.now()-ctl.answered>CTL_POLL*3){ctl.data.local=null;renderController()}
  if(document.hidden||ctl.busy===ctl.opening)return;
  const opening=ctl.opening,accepted=ctlAccepted(ctl.key);ctl.busy=opening;
  if(!ctl.data&&!ctl.error)ctl.delay=setTimeout(()=>{
    if(ctl.opening===opening&&!ctl.data&&!ctl.error){ctl.slow=true;renderController()}
  },10000);
  try{const data=await ctlApi("/api/controller?id="+ctl.id);if(opening!==ctl.opening)return;
    if(!Array.isArray(data.tasks))throw new Error(tr("Панель вернула неожиданный ответ"));
    for(const id of accepted)ctlStarting.delete(id);const first=!ctl.data;ctl.data=data;ctl.answered=Date.now();ctl.error="";for(const task of data.tasks)for(const run of task.runs)if(run.state==="running"&&run.agent==="code"&&ctl.open.has("r"+run.id))ctlLog(run);if(first&&ctl.form)ctlForm()}
  catch(e){if(opening!==ctl.opening)return;ctl.error=e.message;if(ctl.data)ctl.data.local=null}
  finally{if(ctl.busy===opening){ctl.busy=null;clearTimeout(ctl.delay)}}
  renderController();ctlFindLoad();
}
async function ctlSend(action,body,failed){
  try{const result=await ctlApi("/api/"+action,body);await loadController();loadControllers();return result}
  catch(e){toast(tr(failed)+": "+e.message);return null}
}

/* ---------- sidebar: a computer's projects stand above its sessions ---------- */
// `now` is the task that waits for the owner, is worked on or, last, waits for the limits (`counts.limits`); a computer
// on an earlier version sends counts only.
function ctlNow(p){
  const n=p.counts,phase=p.now&&(CTL_PREPARE[p.now.stage]||Object.values(CTL_PHASES).find(([,stages])=>stages.includes(p.now.stage))?.[0]);
  const state=n.asks?"asks":n.running?"busy":n.limits?"limits":"idle";
  const word=n.asks?tr("ждёт вас"):state==="limits"?tr("ждёт лимитов"):p.now?tr(phase||"работает"):n.running?tr("работает"):n.queued?tr("в очереди: {0}",[n.queued]):tr("свободен");
  return {state,word,text:p.now?.title||(state==="idle"?tr("Контроллер"):"")};
}
function ctlRows(deck,q=""){
  return ctl.projects.filter(p=>p.deck===deck&&p.name.toLowerCase().includes(q)).map(p=>{
    const now=ctlNow(p),row=el("button","tab ctl-row"+(ctl.on&&ctl.key===p.key?" lit":""),el("span","dot "+(now.state==="asks"?"wait":now.state)),el("span","ag",svgIcon("layers")),
      el("span","t",el("span","n",p.name),el("span","s",el("span","state "+(now.state==="asks"?"ask":now.state),now.word),...(now.text?[" · "+now.text]:[]))));
    row.type="button";row.dataset.project=p.key;row.title=[tr("Контроллер"),deckName(p.deck),now.text].filter(Boolean).join(" · ");row.onclick=()=>openController(p.key);return row;
  });
}
// Projects stand on the board too, above the sessions.
function ctlBoard(multi){
  if(!ctl.projects.length)return [];
  const sign=JSON.stringify([ctl.projects,multi]);
  if(ctl.board?.sign!==sign)ctl.board={sign,node:el("section","board-group",el("h3","board-group-head",tr("Проекты"),el("span","board-count",String(ctl.projects.length))),el("div","board-tiles",...ctl.projects.map(p=>{
    const now=ctlNow(p),tile=el("button","tile ctl-tile "+now.state,el("span","tile-top",el("span","tile-head",el("span","ag",svgIcon("layers")),el("span","tile-title",p.name)),el("span","state "+(now.state==="asks"?"ask":now.state),now.word)),
      el("span","tile-where",[tr("Контроллер"),multi?deckName(p.deck):""].filter(Boolean).join(" · ")),...(p.now?[el("span","tile-now",p.now.question||p.now.title)]:[]));
    tile.type="button";tile.onclick=()=>{setBoard(false);openController(p.key)};return tile;
  })))};
  return [ctl.board.node];
}
function ctlAsking(){return ctl.projects.filter(p=>p.counts.asks).length}
function ctlTitle(){
  const {key,deck}=ctl;
  $("board_title").replaceChildren(ctl.projects.find(p=>p.key===key)?.name||tr("Проект"),el("span","ctl-dim"," "+[tr("Контроллер"),deckDirectory.decks.length?deckName(deck):""].filter(Boolean).join(" · ")));
}
// `key` names the computer and the project; `form` opens its settings or the choice of repositories.
function openController(key,form="",restore=false){
  if(board.on)setBoard(false);
  const [deck,id]=key.includes("/")?key.split("/"):["",key];
  if(!ctl.on||ctl.key!==key||form)leaveVoice();
  if(!ctl.on||ctl.key!==key){
    ++ctl.opening;
    clearTimeout(ctl.delay);ctl.slow=false;ctl.error="";ctl.back=restore?key:"";
  }
  // Tasks of two computers have the same numbers: nothing opened or read for one is kept for the other.
  if(ctl.key!==key){
    closeViewer();ctl.read=false;ctl.data=null;ctlInventory={};ctlFindRetries.clear();$("ctl_finds").replaceChildren();ctl.signs.clear();for(const part of ["ctl_watch","ctl_limits","ctl_now","ctl_queue","ctl_past","ctl_talk"])$(part).replaceChildren();
    ctl.open.clear();ctl.logs.clear();quotaOpen.delete($("ctl_limits"));
  }
  ctl.deck=deck;ctl.id=Number(id);ctl.key=key;ctl.on=true;ctl.form=form;
  if(!ctlNode(ctlSayField()))$("ctl_reply").replaceChildren(ctlComposer(ctlSayField(),tr("Что изменить?"),ctlSay));
  document.body.classList.add("ctl-on");boardStore("controller",key);drawer(false);
  ctlTitle();
  clearInterval(ctl.timer);ctl.timer=setInterval(loadController,CTL_POLL);
  if(ctl.form)ctlForm();
  renderTabs();renderController();loadController();
}
function closeController(){
  ctl.back="";boardStore("controller",null);
  if(!ctl.on)return;
  leaveVoice();
  ++ctl.opening;clearTimeout(ctl.delay);
  ctl.on=ctl.read=false;clearInterval(ctl.timer);document.body.classList.remove("ctl-on");
  $("board_title").textContent=tr("Пульт");renderTabs();
  if(projectDocked()&&decisionsShown())showQuestions();
}
// The conversation's field stands under both tabs, so what is spoken to it goes on, unless a question has its place
// there (ctlSettle); an answer is hidden with its card.
function ctlTab(tab){
  if(tab==="watch"||tab!==ctl.tab&&(voice.rec||voice.starting)?.target?.project!==ctlSayField())leaveVoice();
  ctl.tab=tab;renderController();
}
function toggleCtlForm(){leaveVoice();ctl.form=ctl.form?"":"settings";if(ctl.form)ctlForm();renderController()}

/* ---------- view ---------- */
// A part is drawn again only when what it shows changed, and never under a field someone types in.
const ctlEditedSigns=new WeakMap();
function ctlDraw(id,shown,build){
  // Under an open picture the page stands still: closing it returns to the same place and button.
  if(!$("viewer").hidden)return;
  const box=$(id),sign=JSON.stringify(shown);
  if(ctl.signs.get(id)===sign)return;
  if(box.contains(document.activeElement)&&document.activeElement.matches("textarea,input")){
    // Update siblings without detaching the editor, even for a single frame.
    if(id!=="ctl_now")return;
    const editing=document.activeElement.closest(".ctl-card");
    if(!editing||ctlEditedSigns.get(editing)===sign)return;
    const cards=build(editing);
    if(!cards.includes(editing))return;
    for(const child of [...box.children])if(child!==editing)child.remove();
    const at=cards.indexOf(editing);
    editing.before(...cards.slice(0,at));editing.after(...cards.slice(at+1));
    ctlEditedSigns.set(editing,sign);
    ctl.signs.delete(id);
    return;
  }
  ctl.signs.set(id,sign);box.replaceChildren(...build());
}
function ctlSkeleton(part){
  const line=(width,height,cls="")=>{
    const bar=el("span","sk-line "+cls);
    if(width)bar.style.width=width+"%";
    if(height)bar.style.height=height+"px";
    return bar;
  };
  const button=()=>line(0,0,"ctl-sk-btn"),row=(name,...kids)=>el("div","ctl-sk-"+name,...kids);
  const card=width=>el("div","ctl-sk-card",row("top",line(width),button()),row("doing",line(),line()),
    row("steps",...Array.from({length:5},()=>el("span","",el("i","sk-line"),el("b","sk-line")))),row("links",line(),line()));
  const say=(width,height)=>line(width,height,"ctl-sk-say"),answer=(...sizes)=>row("answer",...sizes.map(w=>line(w)),line());
  const box=el("div",part==="limits"?"ctl-sk-limits":"ctl-sk "+part);
  box.setAttribute("aria-hidden","true");
  switch(part){
    case "work":box.append(row("seats",line(),line()),card(58),card(44));break;
    case "queue":box.append(line(),...[46,38,52].map(w=>row("row",el("span","",line(w),line(w===38?24:18)),button(),button())));break;
    case "talk":box.append(say(78,52),answer(96,70),say(56,36),answer(88),say(84,70),answer(94,82));break;
    case "watch":box.append(row("watch-top",line(38),button()),...[[64,42],[78,36],[52,44]].map(([a,b])=>
      row("watcher",el("i","sk-line"),el("span","",line(a),line(b)))));break;
    case "limits":box.append(line(),line(),line());break;
  }
  return box;
}
function ctlLoading(){
  $("ctl_watch").hidden=ctl.tab!=="watch";
  $("ctl_tabs").querySelector(".ctl-tab-dot").hidden=true;
  const state=JSON.stringify([ctl.opening,ctl.error,ctl.slow]);
  if(ctl.loading===state)return;
  ctl.loading=state;
  const title=ctl.error?tr("Проект не загрузился"):tr("Компьютер проекта долго не отвечает");
  const hint=ctl.error?tr("Пробуем снова каждые 3 секунды"):tr("Ждём ответа, проект откроется сам");
  $("ctl_status").textContent=ctl.error||ctl.slow?[title,ctl.error,hint].filter(Boolean).join(". "):tr("Загрузка…");
  for(const [id,part] of Object.entries({now:"work",queue:"queue",talk:"talk",watch:"watch",limits:"limits"})){
    const box=$("ctl_"+id);
    box.replaceChildren();
    if((ctl.error||ctl.slow)&&part!=="queue"&&part!=="limits"){
      const note=ctl.error?el("div","ctl-blocked ctl-failed",el("span","ctl-dot","!"),
        el("div","",el("b","",title),el("span","",ctl.error),el("span","again",el("i","spinner"),hint))):
        el("p","ctl-slow",svgIcon("clock"),el("span","",el("b","",title),hint));
      note.setAttribute("aria-hidden","true");box.append(note);
    }
    if(!ctl.error)box.append(ctlSkeleton(part));
  }
}
function renderController(){
  if(!ctl.on)return;
  const data=ctl.data,view=$("controller");
  ctlHoldSay();view.dataset.tab=$("right_pane").dataset.tab=ctl.tab;$("ctl_form").hidden=!ctl.form;$("ctl_body").hidden=Boolean(ctl.form);
  $("ctl_gear").setAttribute("aria-pressed",String(Boolean(ctl.form)));
  for(const button of $("ctl_tabs").children)button.setAttribute("aria-pressed",String(button.dataset.tab===ctl.tab||ctl.tab==="work"&&button.dataset.tab==="talk"&&!$("ctl_tabs").firstElementChild.offsetWidth));
  $("ctl_error").hidden=!data||!ctl.error;$("ctl_error").textContent=data?ctl.error:"";
  if(!data){ctlLoading();return}
  if(ctl.loading){ctl.loading=null;$("ctl_status").textContent="";$("ctl_watch").replaceChildren()}
  const say=$("ctl_say");
  if(say){
    say.placeholder=tr(data.folders&&!data.repos.some(repo=>!repo.own)?"Что сделать?":"Что изменить?");
    say.setAttribute("aria-label",say.placeholder);
  }
  ctlWatch(data);ctlFindDraw();
  const parts=ctlSplit(data.tasks),minute=Math.floor(now()/60),opened=[...ctl.open],repos=data.repos.map(repo=>[repo.id,repo.name,repo.note,repo.own,repo.ready]);
  ctlDraw("ctl_now",[parts.now,data.settings.paused,data.occupied,data.settings.together,repos,minute,opened,[...ctl.logs.keys()]],editing=>{
    const cards=parts.now.map(task=>ctlCurrent(task,editing?.id==="watch-task-"+task.id?editing:null));
    if(cards.length&&data.settings.together){
      const occupied=data.occupied??parts.now.filter(t=>t.stage!=="place"&&t.stage!=="clone").length;
      cards.unshift(el("div","ctl-seats",ctlHeading(tr("В работе")),ctlButton(tr("Занято мест: {0} из {1}",[occupied,data.settings.together]),toggleCtlForm,"ctl-link")));
    }
    return cards;
  });
  ctlDrawQueue(parts,data,repos,opened);
  ctlDraw("ctl_past",[data.compare,parts.past,repos,parts.now.length,opened,[...ctl.logs.keys()],minute],()=>[...(data.compare?[ctlCompare(data.compare)]:[]),...(parts.past.length?[ctlHeading(tr("Сделано"),parts.past.length),...parts.past.map((task,i)=>ctlPast(task,!i&&!parts.now.length))]:[])]);
  // Just opened (the other tab, the settings or another page stood here), the conversation begins at its last message.
  ctlStayLow(()=>{ctlDrawLimits(data);ctlDraw("ctl_talk",[data.messages,data.thinking,data.thinker,data.finding],()=>ctlTalk(data));ctlSettle()},!ctl.read);
  ctl.read=$("ctl_talk").clientHeight>0;
  if(!ctl.read)controllerScroll.delete($("ctl_talk"));
}
// The limits and the local model of the computer the project lives on, not of the one chosen for the terminals.
function ctlDrawLimits({usage,local}){
  const box=$("ctl_limits"),line=quotaLine(usage,"",local),sign=line?.outerHTML||"";
  if($("viewer").hidden&&ctl.signs.get("ctl_limits")!==sign){ctl.signs.set("ctl_limits",sign);drawQuotas(box,line)}
  fitQuotas(box);
}
function ctlHeading(text,count){return el("h3","ctl-heading",el("span","",text),...(count?[el("span","board-count",String(count))]:[]))}
function ctlAgent(agent){return agent==="local"?el("span","ag local",svgIcon("monitor")):agent&&agent!=="code"?agentIcon({agent}):el("span","ag",svgIcon("terminal"))}
function ctlName({agent,model,local}){return ctlModel(agent,model,local)||tr("Программа")}
// A computer that is off says nothing about a model: only a mark is a judgment, and only it is red.
const CTL_LOCAL_ENDS={unavailable:"Не запустилась",late:"Не хватило времени",stopped:"Прервано",error:"Ошибка"};
const CTL_REASONS={checks:"Не прошли проверки",show:"Снимки показали ошибку",review:"Ревью вернуло работу",answer:"Ответ не в нужном виде"};
function ctlBad(rounds){return el("span","ctl-mark bad",rounds?tr("Плохой результат · круг {0}",[rounds]):tr("Плохой результат"))}
function ctlLocalMark({run,rounds},task){
  const end=CTL_LOCAL_ENDS[run.local.end];
  return rounds.length?[ctlBad(ctlRounds(task)>1?rounds.join(", "):"")]:end?[el("span","ctl-mark",tr(end))]:[];
}
// "Local model · its name · its computer" and a label. `named`: the line above has already said the first words.
function ctlLocalLine(found,task,named=false){
  const [kind,...rest]=ctlName(found.run).split(" · "),who=el("span","ctl-local-who",...(named?[el("span","",rest.join(" · "))]:[ctlAgent("local"),el("span","",el("b","",kind),...(rest.length?[" · "+rest.join(" · ")]:[]))]));
  who.title=found.run.model||"";
  return el("span","ctl-local"+(named?" ctl-under":""),who,...ctlLocalMark(found,task));
}
function ctlWhy(mark){
  const owner=mark.by==="owner",reason=owner?tr("Отмечено вами"):tr(CTL_REASONS[mark.reason]||"Плохой результат");
  return [reason+" ",el("span","ctl-dim","· "+(owner?relativeTime(mark.at):tr("отметила программа")))];
}
function ctlModels(deck){
  if(deck!==selectedDeck)switchDeck(deck);
  if(selectedDeck===deck)openSettings("models");
}
function ctlJudge(task){
  const runs=ctlJudged(task);
  if(!runs.length)return "";
  const row=(text,button)=>el("div","ctl-judge-row",el("div","ctl-judge-text",...text),button),many=ctlRounds(task)>1;
  const rows=runs.map(run=>{
    const mark=run.local.mark,send=()=>ctlSend("controller_act",{id:task.id,do:"mark",run:run.id,bad:!mark},"Отметка не сохранена");
    return row([...(mark?[ctlBad(many?run.round:"")]:[]),el("p","",el("b","",run.local.name)),el("p","ctl-dim",run.local.computer),
      el("p","",...(mark?ctlWhy(mark):[tr("Модель справилась плохо? Отметьте, и это останется видно у задачи.")]))],ctlButton(tr(mark?"Снять отметку":"Плохой результат"),send));
  });
  if(runs[0].local.mark){
    const one=new Set(runs.map(run=>JSON.stringify([run.local.name,run.local.computer]))).size===1;
    rows.push(row([el("p","",one?tr("Если это повторяется, замените эту модель на компьютере «{0}».",[runs[0].local.computer]):tr("Если это повторяется, замените эти модели на их компьютерах."))],ctlButton(tr("Локальные модели"),()=>ctlModels(ctl.deck))));
  }
  return el("div","ctl-judge",...rows);
}
// Who is at work and on what. The model's own full name is in the hint.
function ctlDoing(who,...kids){const line=el("p","ctl-doing",ctlAgent(who.agent),...kids);line.title=who.model||"";return line}
function ctlButton(text,run,cls="ctl-btn"){const b=el("button",cls,text);b.type="button";b.onclick=run;return b}
function ctlPipeline(task){
  const list=el("ol","ctl-steps");
  for(const {title,state} of ctlPhases(task)){
    const item=el("li","ctl-step "+state,el("span","ctl-dot",...(state==="ok"?[svgIcon("check")]:["limit","wait"].includes(state)?[svgIcon("hands")]:[])),el("span","ctl-step-name",tr(title)));
    item.title=tr(title)+" · "+tr({ok:"готово",running:"идёт",wait:"ждёт",asks:"ждёт вас",limit:"ждёт лимитов",ahead:"впереди"}[state]);
    if(state==="running")item.style.setProperty("--phase-delay",-(Date.now()%1200)+"ms");
    if(["running","wait","asks","limit"].includes(state))item.setAttribute("aria-current","step");
    list.append(item);
  }
  return list;
}
function ctlCurrent(task,editing){
  const run=ctlActiveRun(task),asks=task.state==="asks",rounds=ctlRounds(task);
  const card=el("article","ctl-card"+(asks&&!ctlQuiet(task)?" asks":""),el("div","ctl-card-top",el("div","ctl-card-title",el("h3","",task.title),...ctlWhere(task),task.watcher?el("span","ctl-dim",task.watcher.name):""),ctlButton(tr(task.for_ship?"Отменить выкат":task.stage==="place"?"Не брать":"Отменить"),()=>ctlStop(task))));
  const locals=ctlLocals(task),mine=run?.agent==="local"&&locals.find(found=>found.run===run);
  if(asks)card.append(ctlQuestion(task));
  else if(task.wait?.reason&&!task.behind)card.append(el("div","ctl-wait",el("p","ctl-doing ctl-later",svgIcon("clock"),el("span","",ctlReason(task.wait,ctl.data.settings))),...ctlHolders(task.wait)));
  else if(task.behind||task.pause)card.append(el("p","ctl-doing ctl-later",svgIcon("clock"),el("span","",task.pause?tr("Сбой сети или Git. Попробую ещё раз сам."):tr("План готов. Начну писать код, когда закончится «{0}»",[task.behind.title]))));
  else if(run){
    const doing=ctlDoing(run,el("b","",mine?tr("Локальная модель"):ctlName(run)),el("span","",!task.prepare&&["setup","trial"].includes(run.stage)?tr(run.stage==="setup"?"готовит копию {0}":"проверяет копию {0}",[task.copy||""]).trim():tr(CTL_DOING[run.stage])),el("span","ctl-dim",[tr("{0} мин",[Math.max(0,Math.round((now()-run.started)/60))]),rounds>1?tr("круг {0}",[rounds]):""].filter(Boolean).join(" · ")));
    card.append(locals.length?el("div","ctl-doing-local",doing,...(mine?[ctlLocalLine(mine,task,true)]:[]),...locals.filter(found=>found!==mine).map(found=>ctlLocalLine(found,task))):doing);
  }
  else card.append(el("p","ctl-doing ctl-later",svgIcon("clock"),tr("начинаю")));
  if(!asks&&!run&&locals.length)card.append(el("div","ctl-doing-local",...locals.map(found=>ctlLocalLine(found,task))));
  card.append(ctlPipeline(task));
  if(!asks&&run?.stage==="trial")card.append(el("p","ctl-dim",tr("Проверки проекта идут на чистой копии, это может занять несколько минут.")));
  if(!asks&&run?.tail)card.append(el("p","ctl-live",run.tail));
  if(task.shots.length&&!ctl.open.has("t"+task.id))card.append(ctlShots(task));
  card.append(ctlDetails(task));
  card.id="watch-task-"+task.id;
  if(!editing)return card;
  // Keep the focused composer attached while refreshing the status and actions around it.
  const question=editing.querySelector(".ctl-question"),composer=question.querySelector(".ctl-compose");
  const fresh=card.querySelector(".ctl-question");
  for(const node of [...editing.children])if(node!==question)node.remove();
  for(const node of [...question.children])if(node!==composer)node.remove();
  if(fresh){
    fresh.querySelector(".ctl-compose")?.remove();
    question.prepend(...fresh.children);
    fresh.remove();
  }
  editing.className=card.className;
  question.before(card.firstElementChild);
  question.after(...card.children);
  composer.querySelector(".sendbtn").disabled=ctlLocked(composer.dataset.field);
  return editing;
}
function ctlRetry(task){return ctlButton(tr("Попробовать ещё раз"),()=>ctlSend("controller_act",{id:task.id,do:"answer",text:tr("Попробовать ещё раз")},"Ответ не отправлен"),"ctl-btn pri")}
// The field for an answer in words, with its send button in the same row.
function ctlAnswerBox(task,label){
  const field=ctlAnswerField(task);
  return ctlComposer(field,label,()=>ctlSubmit(field,"controller_act",{id:task.id,do:"answer"},"Ответ не отправлен"));
}
function ctlQuestion(task){
  const locals=ctlLocals(task).map(found=>ctlLocalLine(found,task));
  if(task.choice==="fix")return el("div","ctl-question",el("p","ctl-tail",task.question||""),
    el("div","ctl-choice ctl-pair",ctlButton(tr("Исправить"),()=>ctlSend("controller_act",{id:task.id,do:"fix",asked:task.asked},"Ответ не отправлен"),"ctl-btn pri"),
      ctlButton(tr("Не исправлять"),()=>ctlSend("controller_act",{id:task.id,do:"stop"},"Не отменено"))));
  if(task.choice==="limit")return ctlLimitQuestion(task,locals);
  if(task.choice==="again")return ctlAgainQuestion(task,locals);
  if(task.choice==="place")return ctlPlaceQuestion(task);
  if(task.choice==="merge")return ctlMergeQuestion(task);
  if(task.choice==="local")return el("div","ctl-question",...locals,el("p","",task.question||""),
    el("div","ctl-choice",ctlRetry(task),ctlButton(tr("Передать облачному агенту"),()=>ctlSend("controller_act",{id:task.id,do:"cloud"},"Не передано"))));
  if(task.choice==="stuck")return el("div","ctl-question",...locals,el("p","",task.question||""),
    el("div","ctl-choice",ctlRetry(task),ctlButton(tr("Принять как есть"),()=>ctlSend("controller_act",{id:task.id,do:"accept"},"Не принято"))),ctlAnswerBox(task,tr("Подсказка")));
  // A command that failed has nothing to be told: it is only run again.
  if(task.prepare||["setup","trial","checks","show","commit","ship"].includes(task.stage))return el("div","ctl-question",...locals,el("p","ctl-tail",task.question||""),ctlRetry(task));
  return el("div","ctl-question",...locals,el("p","",task.question||""),ctlAnswerBox(task,tr("Ваш ответ")));
}
async function ctlStop(task){
  if(task.for_ship){
    if(!await confirmAction(tr("Отменить выкат?"),{text:tr("Задача вернётся в «Сделано». Выкатить её можно будет позже."),confirm:tr("Отменить выкат"),danger:true}))return;
  }else if(task.state!=="queued"&&task.stage!=="place"&&!await confirmAction(tr("Отменить задачу?"),{text:tr("Агент остановится. Сделанное останется в отдельной рабочей копии."),confirm:tr("Отменить задачу"),danger:true}))return;
  ctlSend("controller_act",{id:task.id,do:"stop"},"Не отменено");
}
// The newest result stands open while nothing else is going on: what was done is seen without looking for it.
function ctlPast(task,newest){
  const rounds=ctlRounds(task),minutes=task.started&&task.finished?Math.max(1,Math.round((task.finished-task.started)/60)):0;
  const facts=[task.watcher?.name,ctlRepoOf(task),tr(task.shipped?"выкачено":task.prepare&&task.state==="done"?"готово":CTL_ENDED[task.state]),task.finished?relativeTime(task.finished):"",minutes?tr("{0} мин",[minutes]):"",ctlPastCount(task,rounds)];
  const key="t"+task.id,open=ctl.open.has(key)!==newest,head=el("button","ctl-past-head",el("span","ctl-dot "+(task.state==="done"?"ok":"stopped"),svgIcon(task.state==="done"?"check":"x")),el("span","ctl-task-text",el("b","",task.title),el("span","ctl-dim",facts.filter(Boolean).join(" · ")),...ctlLocals(task).map(found=>ctlLocalLine(found,task))),svgIcon(open?"chevron-down":"chevron-right"));
  head.type="button";head.setAttribute("aria-expanded",String(open));head.onclick=()=>ctlToggle(key);
  const past=el("div","ctl-past",head,...(open?[ctlPipeline(task),ctlWho(task),...ctlAskedList(task),ctlResult(task),ctlJudge(task),ctlRuns(task)]:[]),
    ...(task.prepare&&task.state==="cancelled"?[ctlButton(tr("Подготовить ещё раз"),()=>ctlSend("controller_act",{id:task.id,do:"again"},"Не начато"))]:[]),
    ...(task.ship_wait?[el("p","ctl-dim ctl-ship-wait",tr("Выкачу, когда освободится рабочая копия")),ctlButton(tr("Отменить выкат"),()=>ctlSend("controller_act",{id:task.id,do:"cancel_ship"},"Не отменено")),...(task.ship_wait.stuck&&task.ship_wait.blocked?.length?[ctlBlocked(task,task.ship_wait)]:[])]:task.state==="done"&&task.ships&&!task.shipped?[ctlButton(ctlSaveLabel(task),()=>ctlShip(task),"ctl-btn pri")]:[]));
  past.id="watch-task-"+task.id;return past;
}
async function ctlShip(task){
  const folder=ctlOwnTask(task);
  if(await confirmAction(folder?tr("Сохранить в папку"):tr("Выкатить?"),{text:task.title,confirm:ctlSaveLabel(task)}))
    ctlSend("controller_act",{id:task.id,do:"ship"},folder?"Не сохранено":"Не выкачено");
}
function ctlToggle(key){ctl.open.has(key)?ctl.open.delete(key):ctl.open.add(key);renderController()}
// What the owner asked for, then what they added, each under the number the controller knows it by. A computer on an
// earlier version sends no additions, a repository being prepared was asked for nothing.
function ctlAsked(task){
  return [...(task.body?[{title:tr("Просьба"),text:task.body,at:task.created}]:[]),...(task.added||[]).map(one=>({...one,title:tr("Дополнение {0}",[one.n])}))];
}
function ctlAskedLink(task){
  if(!ctlAsked(task).length)return [];
  const key="a"+task.id,open=ctl.open.has(key),count=(task.added||[]).length,link=ctlButton(open?tr("Скрыть просьбу"):tr("Что просили"),()=>ctlToggle(key),"ctl-link ctl-asked-link");
  link.setAttribute("aria-expanded",String(open));
  if(count){link.title=tr("Дополнений: {0}",[count]);if(!open)link.append(el("span","ctl-plus","+"+count))}
  return [link];
}
function ctlAskedList(task){
  const rows=ctlAsked(task);
  return rows.length?[el("ol","ctl-asked",...rows.map(({title,text,at,files,n,split})=>el("li","",el("span","ctl-dim",[title,relativeTime(at),split?tr("вынесено в отдельную задачу"):""].filter(Boolean).join(" · ")),el("p","",text),
    ...(files?.length?[ctlSent(files)]:[]),...(n&&!split?ctlTakeOut(task,n):[]))))]:[];
}
function ctlDetails(task){
  const key="t"+task.id,open=ctl.open.has(key),links=ctlAskedLink(task);
  if(task.runs.length){
    const more=ctlButton(open?tr("Скрыть ход работы"):tr("Исполнители и ход работы: шагов {0}",[task.runs.length]),()=>ctlToggle(key),"ctl-link");
    more.setAttribute("aria-expanded",String(open));links.push(more);
  }
  return links.length?el("div","ctl-details",el("div","ctl-links",...links),...(ctl.open.has("a"+task.id)?ctlAskedList(task):[]),...(open?[ctlWho(task),ctlResult(task),ctlJudge(task),ctlRuns(task)]:[])):"";
}
function ctlResult(task){
  const built=task.runs.filter(run=>run.stage==="build"&&run.state==="ok").at(-1)?.report||{},box=el("div","ctl-result");
  if(built.was||built.now)box.append(el("div","ctl-was",el("div","",el("span","ctl-dim",tr("Было")),el("p","",built.was||"—")),el("div","",el("span","ctl-dim",tr("Стало")),el("p","",built.now||"—"))));
  if(task.shots.length)box.append(ctlShots(task));
  if(task.branch)box.append(el("p","ctl-dim",tr("Ветка {0}",[task.branch])+(task.size_of_change?" · "+task.size_of_change:"")));
  return box;
}
// The same screen before and as built (until then, as drawn), side by side; a tap opens it large, with the others beside it.
function ctlShots(task){
  const groups=el("div","ctl-shots"),rows={},shots=ctlPictures(task);
  const items=shots.map(shot=>({url:instancePath(ctl.deck,"/api/controller_shot?id="+task.id+"&n="+shot.n+"&v="+shot.version),title:shot.name,
    group:tr(CTL_SHOTS[shot.kind]),name:[shot.size?tr(CTL_SHOT_SIZES[shot.size]):"",shot.extra].filter(Boolean).join(" · ")}));
  shots.forEach((shot,i)=>{
    const {url,group,name}=items[i],image=el("img"),button=el("button",("ctl-shot "+shot.size).trim(),image);
    button.type="button";button.title=shot.name;button.setAttribute("aria-label",group+" · "+name);button.onclick=()=>showViewer(items,i);
    image.alt="";image.loading="lazy";image.onerror=()=>image.replaceWith(el("span","",tr("Картинка недоступна")));image.src=url;
    if(!rows[shot.kind]){rows[shot.kind]=el("div","ctl-shot-row");groups.append(el("figure","ctl-shot-group",el("figcaption","ctl-dim",group),rows[shot.kind]))}
    rows[shot.kind].append(button);
  });
  return groups;
}
function ctlRuns(task){
  const list=el("div","ctl-runs"),decisions=ctlDecisions(task.runs);let round=0;
  for(const run of task.runs){
    if(run.round!==round){round=run.round;if(round>1)list.append(el("div","ctl-round",tr("Круг {0}: переделка по замечаниям",[round])))}
    const key="r"+run.id,open=ctl.open.has(key),minutes=run.finished?Math.round((run.finished-run.started)/60):0;
    // The local mark is separate from the controller’s decision and survives a manual correction.
    const mark=run.local?.mark,verdict=ctlVerdict(run,decisions);
    const head=el("button","ctl-run-head"+(run.agent==="local"?" local":""),ctlAgent(run.agent),el("span","ctl-run-name",el("b","",tr(CTL_STAGES[run.stage]||CTL_PREPARE[run.stage])),el("span","ctl-dim",[ctlName(run),minutes?tr("{0} мин",[minutes]):""].filter(Boolean).join(" · "))),verdict);
    head.type="button";head.title=run.model||"";head.setAttribute("aria-expanded",String(open));head.onclick=()=>{ctlToggle(key);if(ctl.open.has(key))ctlLog(run)};
    list.append(el("div","ctl-run",head,...(mark?[el("p","ctl-why",ctlBad(""),...ctlWhy(mark))]:[]),...(open?[ctlReport(run)]:run.report.summary?[el("p","ctl-summary",run.report.summary)]:[])));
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
    // A command has no steps: what it printed is shown as it is.
    if(run.agent==="code")return box.append(el("pre","",log.steps.join("\n")||tr("Команда пока ничего не вывела"))),box;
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
// The name stands out inside the sentence, wherever the language puts it.
function ctlThinks(thinker){
  const [before,after]=tr("{0} думает…",["{0}"]).split("{0}").map(part=>part.trim());
  return ctlDoing(thinker,...(before?[el("span","",before)]:[]),el("b","",ctlName(thinker)),...(after?[el("span","",after)]:[]));
}
// Under an answer: who gave it and when. The owner's words, notices and answers from before 3.5 have only the time.
function ctlBy(message){
  if(!message.agent)return el("span","ctl-dim",relativeTime(message.at));
  const line=el("span","ctl-dim ctl-by",ctlAgent(message.agent),el("span","",ctlName(message)+" · "+relativeTime(message.at)));
  line.title=message.model||"";return line;
}
function ctlTalk(data){
  const rows=[];
  for(let i=0;i<data.messages.length;i++){
    const m=data.messages[i];
    if(m.model_text?.startsWith("Watcher: ")){
      const group=el("div","ctl-msg controller"),notes=new Set();
      let last=m;
      while(last){
        const [line,...more]=last.text.split("\n");
        group.append(el("div","watch-result",el("b",line.startsWith("✓")?"ok":"wait",line[0]),el("span","",line.slice(2))));
        for(const note of more)notes.add(note);
        if(!data.messages[i+1]?.model_text?.startsWith("Watcher: "))break;
        last=data.messages[++i];
      }
      for(const note of notes)group.append(el("p","",note));
      group.append(ctlButton(tr(data.requests?.some(r=>r.state!=="ready")?"Закончить подключение":"Открыть наблюдателей"),()=>ctlTab("watch"),"ctl-link"),ctlBy(last));
      rows.push(group);
    }else rows.push(el("div","ctl-msg "+m.who,...(m.text?[el("p","",m.text)]:[]),...(m.files?.length?ctlKept(m):[]),...(/^Found repositories: [1-9]\d*$/.test(m.model_text)?[ctlButton(tr("Посмотреть и подключить"),ctlFindWork,"ctl-link")]:[]),ctlBy(m)));
  }
  if(data.finding)rows.push(el("div","ctl-msg controller",el("p","ctl-doing",el("span","spinner"),tr("Ищу репозитории…"))));
  // A computer on an earlier version does not say who thinks.
  if(data.thinking)rows.push(data.thinker?.agent?el("div","ctl-msg controller",ctlThinks(data.thinker)):el("div","ctl-msg controller ctl-dim",tr("Думает…")));
  return rows.length?rows:[el("p","ctl-dim",tr("Здесь ваш разговор с контроллером и его уведомления."))];
}

/* ---------- a project's settings ---------- */
const CTL_REPO={checks:["Команда проверки","npm test"],base:["От какой ветки начинать","origin/main"],setup:["Команда подготовки","npm ci"],show:["Команда снимков","just shots"],card:["Команда: открыть карточку в трекере",""],note:["Команда: отметить результат в трекере",""],commit:["Команда коммита","git add -A && git commit -q -F -"],ship:["Команда выката",""]};
function ctlRepo(repo){
  const trees=ctlInput("textarea",repo.settings.trees.join("\n"),".claude/worktrees/w1");trees.rows=3;
  const fields=Object.fromEntries(Object.entries(CTL_REPO).map(([name,[,example]])=>[name,ctlInput("text",repo.settings[name]||"",example)]));
  const about=ctlAbout(repo),auto=ctlInput("checkbox","");auto.checked=!!repo.settings.auto;
  const each=ctlInput("checkbox","");each.checked=!!repo.settings.each;
  const hints={checks:tr("Запускается после каждой правки кода, до ревью."),setup:tr("Запускается при подключении и в каждой новой постоянной копии. Команда должна допускать повторный запуск."),ship:tr("Запускается в рабочей копии с веткой задачи: кнопкой «Выкатить» или сама, если это включено ниже."),show:tr("Снимает страницы из DECKAWAY_PAGES и складывает PNG в DECKAWAY_SHOTS: до работы и после неё."),card:tr("Название и текст задачи приходят в DECKAWAY_TITLE и DECKAWAY_BODY, номер карточки — в DECKAWAY_CARD.")};
  const box=el("details","ctl-repo",el("summary","",svgIcon("folder"),el("b","",repo.name),el("span","ctl-dim",repo.path),about.shown),
    about.field,ctlField(tr("Постоянные рабочие деревья, по одному в строке"),trees,tr("Недостающую копию контроллер создаст сам. Пусто: для каждой задачи своя рабочая копия.")),
    ...Object.entries(CTL_REPO).map(([name,[title]])=>ctlField(tr(title),fields[name],hints[name])),
    el("label","ctl-check",each,el("span","",tr("Запускать подготовку и в каждой временной копии"))),
    el("label","ctl-check",auto,el("span","",tr("Выкатывать сразу, как пройдут проверки и ревью"))));
  return {id:repo.id,box,about:()=>about.input.value.trim(),settings:()=>({each:each.checked?"yes":"",auto:auto.checked?"yes":"",trees:trees.value.split("\n").map(line=>line.trim()).filter(Boolean),...Object.fromEntries(Object.entries(fields).map(([name,input])=>[name,input.value]))})};
}
function ctlField(label,input,hint){return el("label","ctl-field",el("span","",label),input,...(hint?[el("small","ctl-dim",hint)]:[]))}
function ctlInput(type,value,placeholder=""){const input=el(type==="textarea"?"textarea":"input");if(type!=="textarea")input.type=type;input.value=value;input.placeholder=placeholder;return input}
function ctlForm(){
  $("ctl_form").oninput=null;
  $("ctl_form").replaceChildren(...(ctl.form==="repos"?ctlMore():ctlSettings()));
}
function ctlAdd(){leaveVoice();ctl.form="repos";ctlForm();renderController()}
function ctlGithub(deck){
  if(deck!==selectedDeck)switchDeck(deck);
  if(selectedDeck===deck){closeController();ghConnect()}
}
function ctlFolder(repo){
  const about=ctlAbout(repo||{});
  const path=repo?.ready?repo.path:tr("Появится при первой задаче, которой нужны файлы");
  const box=el("section","ctl-own",el("div","ctl-own-head",svgIcon("folder"),el("div","ctl-own-text",el("b","",tr("Папка проекта")),el("span","ctl-dim",path))));
  if(repo?.ready)box.append(about.field);
  return {box,id:repo?.ready?repo.id:null,about:()=>about.input.value.trim(),settings:()=>({trees:[]})};
}
function ctlOwnTask(task){return ctl.data.repos.some(r=>r.id===task.repo&&r.own)}
function ctlSaveLabel(task){return ctlOwnTask(task)?tr("Сохранить в папку"):tr("Выкатить")}
function ctlSettings(){
  const s=ctl.data?.settings;
  if(!s)return [el("p","ctl-dim",tr("Загружаю…"))];
  const from=ctlInput("number",s.hours[0]),to=ctlInput("number",s.hours[1]),pace=ctlInput("number",s.per_hour);
  const checks=ctlInput("text",s.checks,"npm test"),memory=ctlInput("textarea",s.memory),paused=ctlInput("checkbox","");paused.checked=s.paused;memory.rows=3;
  const places=ctl.data.repos.map(repo=>repo.own?ctlFolder(repo):ctlRepo(repo)),key=ctl.key,finds=ctlFindSettings();
  if(ctl.data.folders&&!ctl.data.repos.some(repo=>repo.own))places.push(ctlFolder());
  const together=el("select","",...Array.from({length:10},(_,i)=>el("option","",String(i+1))));
  together.value=String(s.together);
  const capacity=el("div","ctl-together",ctlField(tr("Задач одновременно"),together,tr("Каждая идёт в своей рабочей копии. Следующая из очереди начинается сразу, если есть место, в рабочие часы и не на паузе.")));
  function bounds(){
    capacity.querySelectorAll(".ctl-bounds").forEach(node=>node.remove());
    places.forEach((place,i)=>{
      const {trees,auto}=place.settings(),notes=[];
      if(trees.length&&trees.length<Number(together.value))notes.push(tr("Постоянных рабочих деревьев: {0}. Больше задач сразу здесь не пойдёт.",[trees.length]));
      if(auto)notes.push(tr("Включено «Выкатывать сразу». Код здесь пишет одна задача за раз, остальные тем временем планируются."));
      if(notes.length)capacity.append(el("div","ctl-bounds",el("span","ctl-where",svgIcon("folder"),el("span","",ctl.data.repos[i].name)),...notes.map(note=>el("p","",note))));
    });
  }
  if(s.together){bounds();$("ctl_form").oninput=bounds}
  const save=async()=>{
    if(!finds.valid())return;
    const settings={hours:[Number(from.value),Number(to.value)],per_hour:Number(pace.value),checks:checks.value,memory:memory.value,paused:paused.checked};
    if(s.together)settings.together=Number(together.value);
    if(!await ctlSend("controller_project",{id:ctl.id,settings},"Не сохранено"))return;
    for(const place of places.filter(p=>p.id))if(ctl.key!==key||!await ctlSend("controller_repo",{id:place.id,about:place.about(),settings:place.settings()},"Не сохранено"))return;
    if(ctl.key===key&&await finds.save())openController(key);
  };
  return [s.together?capacity:ctlField(tr("Задач в час"),pace,tr("Чтобы выбрать число одновременных задач, обновите DeckAway на компьютере проекта.")),
    el("div","ctl-fields ctl-hours",ctlField(tr("Начинать с, час"),from),ctlField(tr("и до, час"),to)),
    el("label","ctl-check",paused,el("span","",tr("Пауза: новые задачи не начинать"))),
    ...places.map(place=>place.box),el("div","ctl-pair2",ctlFindButton(),ctlButton(tr("Добавить репозиторий"),ctlAdd)),finds.box,
    // A project from before 3.2 has one command for all of its repositories.
    ...(s.checks?[ctlField(tr("Команда проверки"),checks,tr("Для репозиториев, у которых нет своей."))]:[]),ctlField(tr("Что помнить о проекте"),memory),
    ctlButton(tr("Сохранить"),save,"ctl-btn pri")];
}
if(typeof module!=="undefined")module.exports={ctlModel,ctlPictures,ctlSteps,ctlPhases,ctlRounds,ctlSplit,ctlLocals,ctlJudged,ctlQuiet};
