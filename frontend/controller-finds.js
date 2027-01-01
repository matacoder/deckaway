// The project computer owns the inventory. Selections stay in this view until confirmed.
let ctlInventory={},ctlFindRequest=0,ctlFindJoining=false,ctlFindSaving=0;
const ctlFindRetries=new Map();
async function ctlFindLoad(body){
  if(!body&&(ctlFindJoining||ctlFindSaving))return;
  const opening=ctl.opening,request=++ctlFindRequest;
  if(body)ctlFindSaving=request;
  try{
    const value=await ctlApi(body?"/api/controller_find":"/api/controller_finds?id="+ctl.id,body?{project:ctl.id,...body}:null);
    if(opening!==ctl.opening||request!==ctlFindRequest)return;
    if(!Array.isArray(value.finds))throw new Error(tr("Обновите DeckAway на компьютере проекта"));
    const first=!Array.isArray(ctlInventory.finds);
    delete value.ok;ctlInventory=value;ctlFindDraw();
    if(first&&ctl.form==="settings"&&$("ctl_find_loading")){
      const loading=$("ctl_find_loading"),ready=ctlFindSettings();loading.valid=ready.valid;loading.save=ready.save;loading.replaceWith(ready.box);
    }
    if(body)loadControllers();
    return true;
  }catch(e){
    if(opening!==ctl.opening||request!==ctlFindRequest)return false;
    const message=e.message||tr("Обновите DeckAway на компьютере проекта");
    if(body)toast(message);
    else if(!Array.isArray(ctlInventory.finds)){
      ctlInventory.error=message;
      const loading=ctl.form==="settings"&&document?.getElementById("ctl_find_loading");if(loading)loading.textContent=message;
    }
    return false;
  }
  finally{if(ctlFindSaving===request)ctlFindSaving=0}
}
function ctlFindWork(){
  ctl.form="";ctlTab("work");$("ctl_finds").scrollIntoView?.({block:"start"});
}
function ctlFindStart(){
  ctlFindWork();ctlFindLoad({do:"scan"});
}
function ctlFindButton(cls="ctl-btn"){
  const button=ctlButton(tr("Найти репозитории проекта"),ctlFindStart,cls);
  button.disabled=!!ctlInventory.running;return button;
}
function ctlFindSettings(){
  if(!Array.isArray(ctlInventory.finds)){
    const box=el("p","ctl-dim",ctlInventory.error||tr("Загружаю…"));box.id="ctl_find_loading";
    return {box,valid:()=>box.valid?.()??true,save:async()=>box.save?box.save():true};
  }
  const {settings:s={},orgs=[],known_orgs:known=[]}=ctlInventory;
  const select=items=>el("select","",...items.map(([id,text])=>new Option(text,id)));
  const judge=select([["","—"],["none",tr("Без модели")],["local",tr("Локальная модель")],["claude","Claude"],["codex","Codex"]]);
  judge.firstChild.disabled=true;judge.value=s.judge||"";
  const privacy=select([["","—"],["no",tr("Нет")],["yes",tr("Да")]]);
  privacy.value=s.private==null?"":s.private?"yes":"no";
  const daily=ctlInput("checkbox",""),org=ctlInput("text",orgs.join(", "));
  daily.checked=!!s.daily;
  const hint=el("small","ctl-dim",tr("Для ежедневного поиска выберите, кто оценивает репозитории. Для модели укажите, можно ли передавать закрытые данные."));
  function valid(){
    const missing=!!judge.value&&!privacy.value;
    privacy.setAttribute("aria-invalid",String(missing));
    hint.className=missing?"ctl-error":"ctl-dim";
    if(missing)privacy.focus();
    return !missing;
  }
  function enable(){
    privacy.removeAttribute("aria-invalid");hint.className="ctl-dim";
    privacy.disabled=!judge.value||judge.value==="none";
    daily.disabled=!judge.value||!privacy.value;hint.hidden=!daily.disabled;if(daily.disabled)daily.checked=false;
  }
  judge.onchange=()=>{privacy.value=judge.value==="none"?"no":"";daily.checked=false;enable()};
  privacy.onchange=enable;enable();
  let dirty=false;
  const box=el("div","ctl-find-set",el("h4","",tr("Поиск репозиториев")),
    ctlField(tr("Кто оценивает"),judge),ctlField(tr("Передавать модели имена и описания закрытых репозиториев?"),privacy,
      tr("Модель увидит и неподходящие репозитории. Код и пути не передаются.")),
    hint,el("label","ctl-check",daily,el("span","",tr("Проверять раз в день"))),
    ctlField(tr("Организации GitHub через запятую"),org));
  box.oninput=box.onchange=()=>{dirty=true};
  const choices=el("div","ctl-find-orgs");
  for(const name of known)choices.append(ctlButton(name,()=>{
    dirty=true;org.value=[...new Set([...org.value.split(/[,\s]+/).filter(Boolean),name])].join(", ");
  },"ctl-link"));
  if(known.length)box.append(choices);
  return {box,valid,save:async()=>{
    if(!dirty)return true;
    if(!valid())return false
    return ctlFindLoad({do:"settings",judge:judge.value||"none",private:privacy.value==="yes",daily:daily.checked,orgs:org.value.split(/[,\s]+/)});
  }};
}
function ctlFindDraw(){
  if(!ctl.data||!ctl.on||ctlFindJoining)return;
  const d=ctlInventory,all=d.finds||[],rows=all.filter(r=>!r.archived&&!r.fork),old=all.filter(r=>r.archived||r.fork);
  const pending=rows.some(r=>r.state==="new");
  $("ctl_tabs").querySelector(".ctl-find-dot").hidden=!pending;
  const count=ctl.data.repos.filter(repo=>!repo.own).length;
  ctlDraw("ctl_finds",[ctl.key,count,d],()=>{
    const top=el("div","ctl-seats",ctlHeading(tr("Репозитории"),count),ctlFindButton("ctl-link"));
    if(d.running)return [top,el("div","ctl-card",el("p","ctl-doing",el("span","spinner"),tr("Ищу репозитории…")))];
    if(!d.checked&&!all.length&&!d.sources?.length&&!d.rejected?.length)return count?[top]:[];
    const title=rows.length?tr("Нашёл репозитории, которых нет в проекте")+":\u00a0"+rows.length:tr("Новых репозиториев не нашёл");
    if(rows.length&&!pending)return [top,ctlButton(title,()=>ctlFindLoad({do:"open"}))];
    const card=el("article","ctl-card"+(pending?" asks":""),el("div","ctl-card-top",el("div","ctl-card-title",el("h3","",title)),
      ...(pending?[ctlButton(tr("Позже"),()=>ctlFindLoad({do:"later"}))]:[])));
    ctlFindChoices(card,rows);
    ctlFindDetails(card,d,old);
    return [top,card];
  });
}

function ctlFindChoices(card,rows){
  const picked=new Set(),opening=ctl.opening,project=ctl.id;
  let busy=false;
  const join=ctlButton("",async()=>{
    busy=true;ctlFindJoining=true;update();
    for(const one of [...picked]){
      if(opening!==ctl.opening)break;
      try{
        const answer=await ctlApi("/api/controller_prepare",{project,find:one.id,fingerprint:one.offer.fingerprint,checks:one.checks?.value||""});
        if(answer.changed){one.changed(answer.changed);ctlFindRetries.set(one.key,{changed:true,offer:answer.changed});continue}
        if(!answer.id)throw new Error(tr("Панель вернула неожиданный ответ"));
        ctlFindRetries.delete(one.key);picked.delete(one);one.item.remove();
      }catch(e){one.error.textContent=e.message;ctlFindRetries.set(one.key,{error:e.message,offer:one.offer,checks:one.checks?.value})}
    }
    busy=false;ctlFindJoining=false;update();
    if(opening===ctl.opening){loadController();loadControllers();if(!picked.size)ctlFindLoad()}
  },"ctl-btn pri");
  function update(){
    join.textContent=tr("Подключить")+(picked.size?" · "+picked.size:"");
    join.disabled=busy||!picked.size||[...picked].some(x=>!x.offer);
  }
  for(const [kind,label] of [["likely",tr("Похоже, относятся к проекту")],["maybe",tr("Возможно")]]){
    const group=rows.filter(r=>r.sure===kind);
    if(group.length)card.append(el("div","ctl-find-group",el("h4","",label),el("ul","ctl-find-list",...group.map(r=>ctlFindEntry(r,picked,project,update)))));
  }
  update();if(rows.length)card.append(el("div","ctl-find-do",join));
}

function ctlFindEntry(r,picked,project,update){
  const name=r.name.split("/"),last=name.pop(),body=el("div","ctl-find-body"),error=el("p","ctl-error");
  const one={id:r.id,error,key:ctl.key+"/"+r.id},pick=ctlButton("",()=>toggle(!picked.has(one)),"ctl-find-pick");
  pick.setAttribute("role","checkbox");pick.setAttribute("aria-checked","false");
  pick.replaceChildren(el("span","ctl-box",svgIcon("check")),el("span","ctl-find-name",name.length?name.join("/")+"/":"",el("b","",last),...(r.private?[svgIcon("lock")]:[])));
  const run=el("div","ctl-find-run"),commands=ctlButton(tr("Команды"),()=>show(),"ctl-link");
  run.hidden=true;
  const where=(icon,text)=>el("span","ctl-where",svgIcon(icon),el("span","",text));
  body.append(el("p",r.about?"":"none",r.about||tr("Описания нет")),where(r.path?"folder":"download",r.path?(r.place==="both"?"GitHub · ":"")+tr("На этом компьютере")+" · "+r.path:"GitHub"),
    where("link",r.reason),run,error,el("div","ctl-links",commands,ctlButton(tr("Не относится к проекту"),()=>ctlFindLoad({do:"reject",id:r.id}),"ctl-link")));
  function render(offer){
    one.offer=offer;one.checks=null;
    const dl=el("dl");
    for(const [key,value] of Object.entries(offer.settings)){
      if(!value||Array.isArray(value)&&!value.length)continue;
      if(key==="auto"||key==="each")continue;
      dl.append(el("dt","",CTL_REPO[key]?tr(CTL_REPO[key][0]):key),el("dd","",String(value)));
    }
    run.replaceChildren(el("span","ctl-dim",[offer.repo,offer.repo?tr("Скачаю в {0}",[offer.folder]):offer.folder,offer.revision].filter(Boolean).join(" · ")),dl);
    if(offer.settings.each&&offer.settings.setup&&!offer.settings.trees?.length)run.append(el("span","",tr("Запускать подготовку и в каждой временной копии")));
    if(offer.settings.auto&&offer.settings.ship)run.append(el("span","",tr("Выкатывать сразу, как пройдут проверки и ревью")));
    if(offer.memory)run.append(el("small","ctl-dim",tr("Что помнить о проекте")+" · "+offer.memory));
    if(!offer.settings.checks){
      one.checks=ctlInput("text","","npm test");one.checks.oninput=()=>{remember();update()};
      run.append(ctlField(tr("Команда проверки"),one.checks));
    }
    update();
  }
  one.changed=offer=>{toggle(false);render(offer);run.hidden=false;commands.hidden=true;error.textContent=tr("Команды изменились, проверьте ещё раз")};
  async function show(){
    run.hidden=false;commands.hidden=true;
    if(one.offer||one.loading)return;
    one.loading=true;run.textContent=tr("Загружаю…");
    try{render(await ctlApi("/api/controller_offer?id="+project+"&find="+r.id))}
    catch(e){run.textContent=e.message;commands.hidden=false}
    finally{one.loading=false;remember()}
  }
  function remember(){
    if(picked.has(one)&&one.item?.isConnected)ctlFindRetries.set(one.key,{offer:one.offer,checks:one.checks?.value});
  }
  function toggle(on){
    if(on){ctlFindRetries.delete(one.key);picked.add(one);show();remember()}else{ctlFindRetries.delete(one.key);picked.delete(one);run.hidden=true;commands.hidden=false}
    pick.setAttribute("aria-checked",String(on));update();
  }
  one.item=el("li","ctl-find",pick,body);
  const retry=ctlFindRetries.get(one.key);
  if(retry?.changed)one.changed(retry.offer);
  else if(retry){if(retry.offer)render(retry.offer);if(one.checks)one.checks.value=retry.checks||"";error.textContent=retry.error||"";toggle(true);ctlFindRetries.set(one.key,retry)}
  return one.item;
}

function ctlFindFix(source){
  const action=source.action||(source.name==="folders"?"directory":"github");
  if(action==="organization")return toggleCtlForm;
  if(action==="directory")return ()=>{
    const deck=ctl.deck;
    if(deck!==selectedDeck)switchDeck(deck);
    if(selectedDeck===deck){closeController();openSettings("general");$("project_directory").focus()}
  };
  return ()=>ctlGithub(ctl.deck);
}

function ctlFindDetails(card,d,old){
  const folds=el("div","ctl-find-folds");
  for(const [list,label,restore] of [[old,tr("Архивные и копии чужих проектов"),false],[d.rejected||[],tr("Отклонённые"),true]]){
    if(list.length)folds.append(el("details","ctl-find-more",el("summary","",el("span","",label),el("span","board-count",String(list.length)),svgIcon("chevron-right")),
      ...list.map(r=>el("div","ctl-find-old",el("div","",el("b","",r.name),el("div","ctl-dim",r.about||tr("Описания нет"))),
        ...(restore?[ctlButton(tr("Вернуть"),()=>ctlFindLoad({do:"restore",id:r.id}))]:[])))));
  }
  if(folds.children.length)card.append(folds);
  const src=el("ul");
  for(const s of d.sources||[]){
    const ok=s.state==="checked";
    src.append(el("li",ok?"":"miss",svgIcon(ok?"check":"lock"),el("div","",
      (s.name==="folders"?tr("На этом компьютере"):s.name==="github"?"GitHub":s.name==="GitHub · orgs"?tr("Организации GitHub"):s.name)+(ok?" · "+s.count:": "+tr("не удалось проверить")),
      ...(s.note?[el("span","ctl-dim",s.note)]:[]),...(!ok&&(s.action??s.state==="unavailable")?[ctlButton(tr("Настройки"),ctlFindFix(s),"ctl-link")]:[]))));
  }
  card.append(el("div","ctl-find-src",el("h4","",tr("Где искал"),el("span","ctl-dim",d.checked?relativeTime(d.checked):"")),src,
    el("p","ctl-dim",tr("Видны только доступные программе репозитории GitHub. Список может быть неполным. Папки других компьютеров не просматриваются."))));
}
