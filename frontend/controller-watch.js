// Watcher drafts are private to this computer/project pair. Polling only redraws the list.
const WATCH_KINDS={
  telegram:["Группа в Telegram","telegram",60,"group"],log:["Лог ошибок","file",1800,"path"],
  talk:["Разговор","chat",300,"session"],folder:["Папка","folder",300,"path"],site:["Сайт","external",3600,"url"]
};
const WATCH_PERIODS=[60,300,1800,3600,86400];
function watchPeriod(seconds){return seconds===86400?tr("1 день"):seconds===3600?tr("1 час"):tr("{0} мин",[seconds/60])}
function watchTime(seconds){
  if(!seconds)return "—";
  const date=new Date(seconds*1000),today=date.toDateString()===new Date().toDateString();
  return date.toLocaleString(document.documentElement.lang||undefined,{...today?{}:{day:"numeric",month:"short"},hour:"2-digit",minute:"2-digit"});
}
function watchSend(doWhat,w){return ctlSend("controller_watch",{project:ctl.id,id:w.id,version:w.version,mark:w.mark,do:doWhat},"Не сохранено")}
function ctlOffer(p){
  const row=el("div","ctl-task offer",el("div","ctl-task-text",el("span","ctl-offer-wait",tr("Ждёт вашего разрешения")),el("b","",p.title),
    el("p","ctl-offer-body",p.body),el("span","ctl-dim",p.watcher.name)),ctlButton(tr("Разрешить"),()=>watchSend("approve",p),"ctl-btn pri"),ctlButton(tr("Не брать"),()=>watchSend("reject",p)));
  row.id="offer-"+p.id;return row;
}
function watchTask(t,offer){
  const state=offer?tr("Ждёт вашего разрешения"):tr(CTL_ENDED[t.state]||({queued:"В очереди",running:"В работе",asks:"Ждёт вас"})[t.state]||t.state);
  const b=ctlButton(el("span","",t.title,el("small",offer?"wait":"",state)),()=>{
    ctlTab("work");
    const target=$((offer?"offer-":"watch-task-")+t.id);
    if(target){target.scrollIntoView({block:"center"});target.classList.add("watch-focus");setTimeout(()=>target.classList.remove("watch-focus"),2000)}
  },"ctl-watch-task");
  b.append(svgIcon("chevron-right"));return b;
}
function watchCard(w,data){
  const paused=w.paused||data.settings.paused,kind=paused?"paused":w.outcome||"waiting",key="watch"+w.id,open=ctl.open.has(key);
  const status=data.settings.paused?tr("Проект на паузе"):w.checking?tr("Проверяю…"):tr(({paused:"На паузе",found:"Нашёл новое",repeat:"Такая задача уже есть",nothing:"Нового нет",failed:"Не смог проверить"})[kind]||"Ожидает проверки");
  const dot=el("span","ctl-dot",kind==="paused"?el("span","ctl-watch-pause"):kind==="failed"?el("span","ctl-watch-bang","!"):kind==="found"?svgIcon("plus"):["nothing","repeat"].includes(kind)?svgIcon("check"):"…");
  const head=ctlButton(dot,()=>ctlToggle(key),"ctl-watch-head");
  head.setAttribute("aria-expanded",String(open));
  head.append(el("span","ctl-watch-name",el("b","",w.name),el("span","",el("em","",status)," · "+watchTime(w.checked))),svgIcon(open?"chevron-down":"chevron-right"));
  const body=el("div","ctl-watch-body"),source=w.source.title||w.source[WATCH_KINDS[w.kind][3]];
  if(w.error||(!paused&&kind!=="nothing"&&w.answer))body.append(el("p","",w.error?tr(w.error):w.answer));
  if(w.backlog)body.append(el("p","ctl-dim",tr("Остались данные для следующей проверки")));
  const tasks=[...(data.proposals||[]).filter(p=>p.watcher.id===w.id).map(p=>watchTask(p,true)),...(w.tasks||[]).map(t=>watchTask(t,false))];
  if(tasks.length)body.append(el("div","ctl-watch-tasks",...tasks));
  if(w.gap)body.append(el("div","ctl-watch-gap",el("span","",w.gap.count==null?tr("Возможен пропуск данных"):tr("Пропущено сообщений: {0}",[w.gap.count]),w.gap.from?" · "+watchTime(w.gap.from)+" – "+watchTime(w.gap.to):""),ctlButton(tr("Понятно"),()=>watchSend("ack",w),"ctl-link")));
  const local=w.model.where==="local",name=w.model.name==="local"?data.local?.model?.name||tr("Локальная модель"):w.model.name;
  body.append(el("div","ctl-watch-facts",el("div","ctl-where",svgIcon(WATCH_KINDS[w.kind][1]),el("span","",watchPeriod(w.period),paused||!w.next?"":" · "+tr("следующая в {0}",[watchTime(w.next)]))),
    el("div","ctl-where",ctlAgent(w.model.agent),el("span","",[name,w.model.computer,local?tr("бесплатно"):tr("расходует лимиты")].filter(Boolean).join(" · ")))));
  if(open){
    body.append(el("p","ctl-watch-goal",el("small","",tr("Где")),source));
    if(w.goal)body.append(el("p","ctl-watch-goal",el("small","",tr("Что делать")),w.goal));
  }
  if(open||kind==="failed"){
    const buttons=el("div","ctl-watch-do"+(open?" all":""));
    if(!paused)buttons.append(ctlButton(tr("Проверить сейчас"),()=>watchSend("now",w)));
    buttons.append(ctlButton(tr("Изменить"),()=>watchForm(w)));
    if(open)buttons.append(ctlButton(w.paused?tr("Продолжить"):tr("Пауза"),()=>watchSend(w.paused?"resume":"pause",w)),
      ctlButton(tr("Удалить"),async()=>{if(await confirmAction(tr("Удалить наблюдателя?"),{text:w.name,confirm:tr("Удалить")}))watchSend("delete",w)},"ctl-btn risk"));
    if(!open)body.insertBefore(buttons,body.lastElementChild);else body.append(buttons);
  }
  return el("article","ctl-watch "+kind,head,body);
}
function watchKinds(on,chosen){
  return el("div","ctl-kinds",...Object.entries(WATCH_KINDS).map(([k,[label,icon]])=>{
    const button=ctlButton(svgIcon(icon),()=>on(k),"ctl-kind");button.append(tr(label));
    if(chosen){button.setAttribute("role","radio");button.setAttribute("aria-checked",String(chosen===k))}
    return button;
  }));
}
function watchKey(){return "cc.watch."+ctl.key}
function ctlWatch(data){
  const box=$("ctl_watch"),all=data.watchers;
  $("ctl_tabs").querySelector(".ctl-tab-dot").hidden=!all?.some(w=>w.help&&!w.paused);
  box.hidden=ctl.tab!=="watch";
  if(box.hidden||box.querySelector(".ctl-watch-form"))return;
  if(!all){box.replaceChildren(el("p","ctl-dim",tr("Обновите панель на компьютере проекта")));return}
  let draft;
  try{draft=JSON.parse(sessionStorage.getItem(watchKey()))}catch{}
  if(draft?.id){
    const current=all.find(w=>w.id===draft.id);
    if(current)draft.version=current.version;
    else{sessionStorage.removeItem(watchKey());draft=null}
  }
  if(draft){watchForm(draft);return}
  const rank=w=>w.paused?2:w.outcome==="failed"?0:1;
  ctlDraw("ctl_watch",[all,data.proposals,data.settings.paused,[...ctl.open]],()=>{
    if(!all.length)return [el("div","ctl-watchers blank",
      el("p","ctl-dim",tr("Наблюдатель проверяет изменения по расписанию и предлагает задачи в очередь.")),watchKinds(kind=>watchForm({kind})))];
    const add=ctlButton(tr("Добавить"),()=>watchForm({kind:"telegram"}));
    add.prepend(svgIcon("plus"));
    const paused=all.filter(w=>w.paused||data.settings.paused).length,active=all.length-paused;
    const single=active%10===1&&active%100!==11;
    const counts=tr(single?"{0} следит, {1} на паузе":"{0} следят, {1} на паузе",[active,paused]);
    const list=el("div","ctl-watchers",el("div","ctl-watch-top",el("span","ctl-dim",counts),add));
    for(const w of [...all].sort((a,b)=>rank(a)-rank(b)||a.id-b.id))list.append(watchCard(w,data));
    return [list];
  });
}
function watchForm(initial){
  const key=watchKey(),box=$("ctl_watch"),kind=initial.kind,field=WATCH_KINDS[kind][3];
  const d={kind,id:initial.id,version:initial.version,name:initial.name||"",goal:initial.goal||"",period:initial.period||WATCH_KINDS[kind][2],agent:initial.agent||initial.model?.agent||"local",source:{...initial.source}};
  const keep=()=>{try{sessionStorage.setItem(key,JSON.stringify(d))}catch{}};
  const close=()=>{try{sessionStorage.removeItem(key)}catch{}if(key===watchKey()){box.replaceChildren();ctl.signs.delete("ctl_watch");renderController()}};
  const form=el("div","ctl-watch-form",el("h3","",tr(d.id?"Изменить":"Новый наблюдатель")));
  const fieldset=(label,content)=>{const group=el("fieldset","",el("legend","",tr(label)),content);group.setAttribute("role","radiogroup");return group};
  const label=(title,id,...nodes)=>{
    const caption=el("label","",tr(title)),row=el("div","ctl-field",caption,...nodes);
    caption.htmlFor=row.querySelector("input,select,textarea").id="watch-"+id;
    return row;
  };
  const name=el("input"),goal=el("textarea"),select=kind==="telegram"||kind==="talk",source=el(select?"select":"input"),seen=el("span","ctl-watch-seen");
  name.value=d.name;name.maxLength=200;goal.rows=3;goal.value=d.goal;goal.maxLength=2000;
  name.oninput=()=>{d.name=name.value;keep()};goal.oninput=()=>{d.goal=goal.value;keep()};
  const change=value=>{
    if(!d.name||d.name===(d.source.title||d.source[field]))name.value=d.name=value.title||value[field]||"";
    d.source=value;keep();
  };
  form.append(fieldset("За чем следить",watchKinds(k=>{if(k!==kind)watchForm({...d,kind:k,period:null,source:{},name:""})},kind)),
    label(({telegram:"Группа",talk:"Разговор",site:"Публичный сайт HTTPS"})[kind]||"Полный путь","source",select?el("span","ctl-select",source,svgIcon("chevron-down")):source,seen),
    label("Название","name",name),label("Что делать с найденным","goal",goal));
  function error(input,message){
    const row=input.closest(".ctl-field");
    row.classList.toggle("miss",!!message);
    row.querySelector(".ctl-required")?.remove();
    if(message){
      const note=el("span","ctl-required bad",tr(message));
      note.id=input===source?"watch-source-error":"watch-goal-error";
      input.setAttribute("aria-invalid","true");
      input.setAttribute("aria-describedby",note.id);
      row.append(note);
    }else{
      input.removeAttribute("aria-invalid");
      input.removeAttribute("aria-describedby");
    }
  }
  for(const input of [source,goal])input.addEventListener(select&&input===source?"change":"input",()=>{
    if(input.value.trim())error(input);
  });
  const save=ctlButton(tr("Сохранить и проверить"),async()=>{
    if(key!==watchKey())return;
    const missing=!source.value.trim()||!d.source[field],empty=!goal.value.trim();
    error(source,missing&&(kind==="talk"?"Выберите разговор":"Укажите источник"));
    error(goal,empty&&"Напишите, что делать с найденным");
    if(missing||empty){(missing?source:goal).focus();return}
    save.disabled=true;
    if(await ctlSend("controller_watch",{...d,project:ctl.id,do:"save"},"Не сохранено"))close();
    save.disabled=false;
  },"ctl-btn pri");
  watchOptions(form,fieldset,d,keep);
  form.append(el("span","ctl-dim",tr("Первая проверка запомнит текущее состояние без создания задач.")));
  box.replaceChildren(form,el("div","ctl-watch-save",save,ctlButton(tr("Отмена"),close)));keep();
  watchSource({select,kind,form,key,source,d,field,change,seen});
}
function watchOptions(form,fieldset,d,keep){
  function choices(title,cls,prop,items,make){
    const row=el("div",cls);
    function refresh(){[...row.children].forEach((b,i)=>b.setAttribute("aria-checked",String(items[i]===d[prop])))}
    for(const item of items){
      const b=ctlButton(make(item),()=>{d[prop]=item;keep();refresh()},prop==="agent"?"ctl-place":"");
      if(prop==="agent")b.prepend(el("span","ctl-radio"));
      b.setAttribute("role","radio");row.append(b);
    }
    refresh();form.append(fieldset(title,row));
  }
  choices("Как часто проверять","ctl-periods","period",WATCH_PERIODS,watchPeriod);
  choices("Кто проверяет","ctl-places","agent",["local","claude","codex"],agent=>el("span","ctl-place-text",
    el("b","",agent==="local"?ctl.data.local?.model?.name||tr("Локальная модель"):agent==="claude"?"Claude":"Codex"),
    el("span","",agent==="local"?tr("Бесплатно"):tr("Расходует лимиты · до 48 проверок в сутки"))));
}
function watchSource({select,kind,form,key,source,d,field,change,seen}){
  function hint(state="",message=""){
    seen.className="ctl-watch-seen "+state;
    seen.replaceChildren();
    if(state==="ok")seen.append(svgIcon("check"));
    if(message)seen.append(tr(message));
  }
  const failed=()=>hint("bad","Проверьте адрес и доступ к источнику");
  if(select){
    const telegram=kind==="telegram";
    const previous=d.id&&d.source[field]?d.source:null;
    source.append(new Option("—",""));
    if(previous)source.append(new Option(previous.title||previous[field],previous[field],true,true));
    const load=telegram?gatewayApi("/api/watch_groups",{}):ctlApi("/api/sessions");
    load.then(data=>{
      if(!form.isConnected||key!==watchKey())return;
      const rows=telegram?data.groups:data.sessions;
      const options=rows.map(r=>telegram?{group:r.id,title:r.title,bot:r.bot}:{session:r.name,created:r.created,title:sessionTitle(r)});
      const index=options.findIndex(r=>r[field]===d.source[field]&&(telegram?r.bot===d.source.bot:r.created===d.source.created));
      source.replaceChildren(new Option("—",""));
      for(const r of options)source.append(new Option(r.title||r[field],r[field]));
      if(previous&&index<0){
        options.push(previous);
        source.append(new Option(previous.title||previous[field],previous[field]));
      }
      source.selectedIndex=previous&&index<0?options.length:index+1;
      source.onchange=()=>{
        const i=source.selectedIndex-1,r=options[i];
        change(r||{});
        if(previous&&r===previous)failed();
        else if(!telegram)hint();
        else if(rows[i]?.reads_all)hint("ok","Бот видит все сообщения этой группы");
        else hint("warn","Добавьте бота в группу и разрешите чтение сообщений в @BotFather.");
      };
      if(source.selectedIndex>0||!d.source[field])source.onchange();
      else failed();
    }).catch(failed);
  }else{
    source.value=d.source[field]||"";
    source.oninput=()=>{change({[field]:source.value});hint()};
    source.onblur=async()=>{
      const value=source.value;
      if(!value)return;
      try{await ctlApi("/api/controller_watch",{...d,project:ctl.id,do:"test"});if(value===source.value)hint("ok","Доступ есть")}
      catch{if(value===source.value)failed()}
    };
  }
}
