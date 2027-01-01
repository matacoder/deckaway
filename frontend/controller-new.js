// A controller for a project that exists: the "+" of a computer or of a folder offers it beside a single agent and
// lists the repositories of that computer, then of the owner's GitHub. Every row has a box to tick; the chosen ones
// stand under the list with the commands they bring. The same list adds more to a project later. Bundled before
// app.js; nothing runs at load.
let newLead=false,newChooser=null,newMaking=false;
// What is chosen for a project and not added yet, by the project's key: its form is built again while it is open.
const ctlLeft=new Map(),ctlAdding=new Set();

/* ---------- pure: tests require these ---------- */
function ctlChoices(here,github){
  const known=new Set(here.map(repo=>repo.github).filter(Boolean));
  return [...here.map(repo=>({id:repo.path,name:repo.name,path:repo.path,note:repo.github,at:repo.changed})),
    ...github.filter(repo=>!known.has(repo.full_name.toLowerCase())).map(repo=>({id:repo.full_name,name:repo.full_name,git:repo.full_name,note:repo.description||"",lock:repo.private,at:(Date.parse(repo.pushed_at)||0)/1000}))];
}
// What is sent for one chosen repository: its own commands, and the check typed here when it has none.
function ctlWanted(project,{offer,checks}){
  return {project,...(offer.path?{path:offer.path}:{git:offer.repo}),about:offer.about,memory:offer.memory,repo:{...offer.settings,checks:checks||offer.settings.checks}};
}
// What the owner has to know about a chosen one without opening it.
function ctlPickState({offer,error,checks}){
  if(error)return {kind:"bad",text:error};
  if(!offer)return {kind:"",text:"Загружаю…"};
  return offer.settings.checks||checks.trim()?{kind:"",text:""}:{kind:"warn",text:"Нет команды проверки"};
}
function ctlCounted(text,count){return count?text+" · "+count:text}

/* ---------- the list ---------- */
// `error` without an offer: its commands could not be read; with one: it could not be added.
function ctlAskOffer(deck,one){
  const {path,git}=one.repo;one.error="";
  one.ready=api(instancePath(deck,"/api/controller_offer?"+new URLSearchParams(path?{path}:{repo:git})),null,true,{timeout:60000})
    .then(offer=>{one.offer=offer},e=>{one.error=e.message});
}
function ctlPickRow(repo,added,pick){
  const button=ctlButton("",()=>pick(repo),"repo");
  button.append(el("span","ctl-box",svgIcon("check")),el("span","rn",repo.name),...(repo.lock?[svgIcon("lock")]:[]),el("span","rm",added?tr("добавлен"):repo.at?relativeTime(repo.at):""));
  button.title=repo.note||"";button.disabled=added;button.dataset.repo=repo.id;button.setAttribute("role","checkbox");
  return button;
}
function ctlPickBody(one,typed){
  const {settings,there,folder}=one.offer,commands=Object.entries(CTL_REPO).filter(([key])=>key!=="base"&&settings[key]?.trim());
  const box=el("div","ctl-one-body",...(there?[]:[el("span","ctl-dim",tr("Скачаю в {0}",[folder]))]),
    ...(commands.length?[el("dl","ctl-commands",...commands.flatMap(([key,[title]])=>[el("dt","ctl-dim",tr(title)),el("dd","",settings[key])]))]:[]),
    ...(settings.each&&settings.setup&&!settings.trees?.length?[el("span","",tr("Запускать подготовку и в каждой временной копии"))]:[]),
    ...(settings.auto&&settings.ship?[el("span","",tr("Выкатывать сразу, как пройдут проверки и ревью"))]:[]));
  if(!settings.checks){
    const checks=ctlInput("text",one.checks,"npm test");checks.oninput=()=>{one.checks=checks.value;typed()};
    box.append(ctlField(tr("Команда проверки"),checks,tr("Запускается после каждой правки кода, до ревью.")));
  }
  return box;
}
// One node for as long as it is chosen: a late answer neither folds it nor takes the field someone types in.
function ctlPickCard(one,drop){
  const state=el("small"),text=el("span","ctl-one-text",el("b","",one.repo.name),state),cross=ctlButton("",drop,"ctl-drop");
  cross.append(svgIcon("x"));cross.setAttribute("aria-label",tr("Убрать")+" "+one.repo.name);
  const node=el("li","ctl-one",el("div","ctl-one-flat",text),cross);
  const update=()=>{
    const shown=ctlPickState(one),top=node.firstChild;
    state.className=shown.kind;state.textContent=shown.kind==="bad"?shown.text:tr(shown.text);state.hidden=!shown.text;
    if(one.offer&&top.tagName!=="DETAILS")top.replaceWith(el("details","",el("summary","",svgIcon("chevron-right"),text),ctlPickBody(one,update)));
  };
  return {one,node,cross,update};
}
// The chosen ones under the list; `draw` brings them in step with `picked`.
function ctlPickedCards(picked,find,unpick){
  const head=el("span","ctl-chosen-head"),list=el("ul","ctl-chosen"),cards=new Map();
  head.setAttribute("aria-live","polite");head.tabIndex=-1;
  const drop=id=>{
    const at=[...cards.keys()].indexOf(id);unpick(id);
    const left=[...cards.values()],next=left[at]||left[at-1];
    // On a phone the search field would bring up the keyboard.
    (next?next.cross:isMobile()?head:find).focus();
  };
  const draw=()=>{
    for(const [id,card] of cards)if(picked.get(id)!==card.one){card.node.remove();cards.delete(id)}
    for(const [id,one] of picked){
      if(!cards.has(id)){const card=ctlPickCard(one,()=>drop(id));cards.set(id,card);list.append(card.node)}
      cards.get(id).update();
    }
    const count=tr("Выбрано: {0}",[picked.size]);
    if(head.textContent!==count)head.textContent=count;
    list.hidden=!picked.size;
  };
  return {nodes:[head,list],draw};
}
// The search field and the rows of both sources; `mark` ticks the rows again without drawing them.
function ctlRepoList(deck,{isAdded,isChosen,pick,loaded}){
  const find=ctlInput("text","",tr("Найти репозиторий")),list=el("div","ctl-pick"),note=el("div","ctl-pick-note"),got={here:null,github:null};
  find.setAttribute("aria-label",tr("Найти репозиторий"));list.setAttribute("role","group");list.setAttribute("aria-label",tr("Репозитории"));
  let rows=[];
  const mark=()=>{for(const [repo,row] of rows)row.setAttribute("aria-checked",String(isAdded(repo)||isChosen(repo)))};
  const fill=()=>{
    const active=list.contains(document.activeElement)?document.activeElement.dataset.repo:null,top=list.scrollTop,words=find.value.trim().toLowerCase();
    const found=ctlChoices(got.here||[],got.github||[]).filter(repo=>(repo.name+" "+(repo.note||"")).toLowerCase().includes(words)).slice(0,100);
    rows=found.map(repo=>[repo,ctlPickRow(repo,isAdded(repo),pick)]);mark();
    const part=(title,kind)=>{const nodes=rows.filter(([repo])=>repo[kind]).map(([,row])=>row);return nodes.length?[el("p","ctl-dim",title),...nodes]:[]};
    list.replaceChildren(...part(tr("На этом компьютере"),"path"),...part("GitHub","git"));
    if(!got.here||!got.github)list.append(el("p","ctl-dim",tr("Загружаю…")));else if(!found.length)list.append(el("p","ctl-dim",tr("Ничего не найдено")));
    list.scrollTop=top;
    // A late answer fills the list again; the row someone stands on stays theirs.
    if(active)rows.find(([repo])=>repo.id===active)?.[1].focus({preventScroll:true});
  };
  const load=(name,path,failed)=>api(instancePath(deck,path),null,true,{timeout:90000}).then(data=>{got[name]=data.repos},e=>{got[name]=[];failed(e)}).then(()=>{fill();loaded(name,got[name])});
  find.oninput=fill;
  return {nodes:[find,list,note],find,fill,mark,load:()=>{
    fill();
    load("here","/api/controller_repos",e=>note.append(el("p","ctl-dim",e.message)));
    load("github","/api/github/repos",e=>note.append(el("p","ctl-dim","GitHub: "+e.message),ctlButton(tr("Подключить GitHub"),()=>{if($("dlg").open)$("dlg").close();ctlGithub(deck)},"ctl-link")));
  }};
}
function ctlChooser(deck,{added=new Set(),start="",picked=new Map(),changed=()=>{}}={}){
  // One chosen from GitHub before this computer's list came may turn out to be here already.
  const chosenAs=repo=>picked.has(repo.id)?repo.id:repo.path&&repo.note?[...picked.keys()].find(id=>id.toLowerCase()===repo.note):undefined;
  const draw=()=>{list.mark();chosen.draw();changed()};
  const ask=one=>{ctlAskOffer(deck,one);follow(one)},follow=one=>one.ready.then(()=>{if(picked.get(one.repo.id)===one)draw()});
  const pick=repo=>{
    const id=chosenAs(repo);
    if(id!==undefined)picked.delete(id);
    else{const one={repo,offer:null,error:"",checks:""};picked.set(repo.id,one);ask(one)}
    draw();
  };
  const list=ctlRepoList(deck,{isAdded:repo=>added.has(repo.id),isChosen:repo=>chosenAs(repo)!==undefined,pick,loaded:(name,repos)=>{
    const first=name==="here"&&start&&ctlChoices(repos,[]).find(repo=>repo.path===start);
    if(first&&!picked.size)pick(first);
  }});
  const chosen=ctlPickedCards(picked,list.find,id=>{picked.delete(id);draw()});
  chosen.draw();
  // Handed over from the "+" dialog or from this form as it was before: what is still on its way is waited for here too.
  for(const one of picked.values())if(!one.offer&&!one.error)follow(one);
  list.load();
  return {deck,node:el("div","ctl-field",...list.nodes,...chosen.nodes),picked,draw,
    again(){for(const one of picked.values())if(!one.offer&&one.error)ask(one);draw()},
    joined(id){added.add(id);picked.delete(id);list.fill();draw()}};
}
// Adds the chosen ones to the project; what could not be added stays chosen with the reason and what was typed for it.
async function ctlAddPicked(deck,project,chooser){
  const {picked}=chooser;
  for(const [id,one] of [...picked]){
    await one.ready;
    if(picked.get(id)!==one)continue;  // Taken back meanwhile.
    if(one.offer&&one.error){one.error="";chooser.draw()}
    try{if(!one.offer)throw new Error(one.error);await api(instancePath(deck,"/api/controller_prepare"),ctlWanted(project,one),true);chooser.joined(id)}
    catch(e){one.error=e.message;chooser.draw();toast(one.repo.name+": "+e.message)}
  }
  return !picked.size;
}

/* ---------- the "+" dialog ---------- */
function resetNewLead(){newChooser=null;$("n_lead").replaceChildren()}
function renderNewGo(){
  const go=$("n_go");
  if(!newLead){go.textContent=tr(newContainers.submitting?"Создаю…":"Создать");renderNewContainers();return}
  go.disabled=newMaking;go.textContent=newMaking?tr("Создаю…"):ctlCounted(tr("Создать"),newChooser.picked.size);
}
// The project is called after the first chosen repository until its owner types a name.
function nameNewLead(){
  const name=$("n_name"),[first]=newChooser.picked.values();
  if(name.value&&!name.dataset.auto)return;
  name.value=first?first.offer?.name||first.repo.name.split("/").at(-1):"";name.dataset.auto="1";
}
function setNewLead(on){
  newLead=on;$("dlg").classList.toggle("lead",on);
  $("dlg_title").textContent=tr("Создать")+(deckDirectory.decks.length?" · "+currentDeckName():"");
  for(const b of $("n_kind").children)b.setAttribute("aria-pressed",String((b.dataset.kind==="lead")===on));
  $("n_name_label").textContent=tr(on?"Название проекта":"Имя сессии");$("n_name").placeholder=on?tr("Сайт клуба"):"myapp-auth";
  // A name nobody typed belongs to the other kind.
  if($("n_name").dataset.auto){$("n_name").value="";if(!on&&newPreset){$("n_name").value=newPreset.project.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32)}}
  // What is chosen waits, hidden, while the other kind is looked at.
  if(on&&newChooser?.deck!==selectedDeck){
    const chooser=newChooser=ctlChooser(selectedDeck,{start:newPreset?.path||"",changed:()=>{
      if(!newLead||newMaking||newChooser!==chooser)return;
      nameNewLead();renderNewGo();
    }});
    $("n_lead").replaceChildren(el("span","ctl-label",tr("Репозитории")),el("span","ctl-dim ctl-hint",tr("Можно не выбирать: папка для файлов появится сама. Добавить репозиторий можно и позже.")),chooser.node);
  }
  if(on)nameNewLead();
  renderNewGo();
}
async function ctlCreate(){
  const input=$("n_name"),name=input.value.trim(),deck=selectedDeck,chooser=newChooser;
  if(!name)return input.focus();
  newMaking=true;renderNewGo();
  try{
    const made=await api(instancePath(deck,"/api/controller_project"),{name},true),key=ctlKey(deck,made.id),all=await ctlAddPicked(deck,made.id,chooser);
    if(!all)ctlLeft.set(key,chooser.picked);
    $("dlg").close();input.value="";newPreset=null;
    ctl.asked.delete(deck);await loadControllers();openController(key,all?"":"repos");
  }catch(e){toast(tr("Проект не создан")+": "+e.message)}finally{newMaking=false;renderNewGo()}
}

/* ---------- more repositories for a project ---------- */
function ctlMore(){
  const {key,deck,id}=ctl,added=new Set((ctl.data?.repos||[]).map(repo=>repo.path)),picked=ctlLeft.get(key)||new Map();
  ctlLeft.set(key,picked);
  for(const [repo,one] of picked)if(added.has(repo)||added.has(one.offer?.folder))picked.delete(repo);
  const path=ctlInput("text","","~/projects/site"),byPath=async()=>{if(path.value.trim()&&await ctlSend("controller_repo",{project:id,path:path.value},"Репозиторий не добавлен"))openController(key)};
  const add=ctlButton("",async()=>{
    ctlAdding.add(key);chooser.again();
    const all=await ctlAddPicked(deck,id,chooser);
    ctlAdding.delete(key);count();
    if(all)ctlLeft.delete(key);
    if(ctl.key!==key)return;
    await loadController();
    if(ctl.key!==key)return;
    // The form may have been closed and opened again meanwhile: the new one shows what is left.
    if(all)openController(key);else if(ctl.form==="repos"&&!chooser.node.isConnected)ctlForm();
  },"ctl-btn pri");
  const count=()=>{add.textContent=ctlCounted(tr("Добавить и подготовить"),picked.size);add.disabled=!picked.size||ctlAdding.has(key)};
  const chooser=ctlChooser(deck,{added,picked,changed:count});
  chooser.again();
  return [el("b","",tr("Добавьте репозитории")),chooser.node,
    el("details","ctl-repo",el("summary","",tr("Репозитория нет в списке")),ctlField(tr("Папка на этом компьютере"),path),ctlButton(tr("Добавить"),byPath)),
    el("div","ctl-offer-do",add,ctlButton(tr("Отмена"),()=>{ctlLeft.delete(key);openController(key)}))];
}
if(typeof module!=="undefined")module.exports={ctlChoices,ctlWanted,ctlPickState,ctlCounted};
