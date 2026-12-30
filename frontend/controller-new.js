// A controller for a project that exists: the "+" of a computer or of a folder offers it beside a single agent and
// lists the repositories of that computer, then of the owner's GitHub. Chosen ones show the commands they bring
// before anything runs. The same list adds more to a project later. Bundled before app.js; nothing runs at load.
let newLead=false,newChooser=null;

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

/* ---------- the list ---------- */
function ctlChooser(deck,{added=new Set(),start="",changed=()=>{}}={}){
  const ask=(path,timeout)=>api(instancePath(deck,path),null,true,{timeout});
  const find=ctlInput("text","",tr("Найти репозиторий")),list=el("div","ctl-pick"),note=el("div","ctl-pick-note"),got={here:null,github:null},picked=new Map();
  find.setAttribute("aria-label",tr("Найти репозиторий"));
  const pick=repo=>{
    if(picked.has(repo.id))picked.delete(repo.id);
    else{
      const one={repo,offer:null,error:"",checks:""};picked.set(repo.id,one);
      one.ready=ask("/api/controller_offer?"+new URLSearchParams(repo.path?{path:repo.path}:{repo:repo.git}),60000)
        .then(offer=>{one.offer=offer},e=>{one.error=e.message}).then(()=>{if(picked.get(repo.id)===one){draw();changed([...picked.values()])}});
    }
    draw();changed([...picked.values()]);
  };
  const details=one=>{
    if(one.error)return el("p","ctl-picked ctl-error",one.error);
    if(!one.offer)return el("p","ctl-picked ctl-dim",tr("Загружаю…"));
    const commands=Object.entries(CTL_REPO).filter(([key])=>key!=="base"&&one.offer.settings[key]?.trim());
    const box=el("div","ctl-picked",...(one.offer.there?[]:[el("span","ctl-dim",tr("Скачаю в {0}",[one.offer.folder]))]),
      el("dl","ctl-commands",...commands.flatMap(([key,[title]])=>[el("dt","ctl-dim",tr(title)),el("dd","",one.offer.settings[key])])),...(one.offer.settings.auto&&one.offer.settings.ship?[el("span","",tr("Выкатывать сразу, как пройдут проверки и ревью"))]:[]));
    if(!one.offer.settings.checks){
      const checks=ctlInput("text",one.checks,"npm test");checks.dataset.checks=one.repo.id;checks.oninput=()=>{one.checks=checks.value};
      box.append(ctlField(tr("Команда проверки"),checks,tr("Запускается после каждой правки кода, до ревью.")));
    }
    return box;
  };
  const row=repo=>{
    const on=picked.has(repo.id),button=el("button","repo"+(on?" sel":""),el("span","rn",repo.name),...(repo.lock?[svgIcon("lock")]:[]),el("span","rm",added.has(repo.path)?tr("добавлен"):repo.at?relativeTime(repo.at):""),...(on?[svgIcon("check")]:[]));
    button.type="button";button.title=repo.note;button.disabled=added.has(repo.path);button.dataset.repo=repo.id;button.setAttribute("aria-pressed",String(on));button.onclick=()=>pick(repo);
    return on?[button,details(picked.get(repo.id))]:[button];
  };
  const draw=()=>{
    const active=list.contains(document.activeElement)?document.activeElement.dataset:null,top=list.scrollTop,words=find.value.trim().toLowerCase();
    const found=ctlChoices(got.here||[],got.github||[]).filter(repo=>picked.has(repo.id)||(repo.name+" "+repo.note).toLowerCase().includes(words)).slice(0,100);
    const part=(title,rows)=>rows.length?[el("p","ctl-dim",title),...rows.flatMap(row)]:[];
    list.replaceChildren(...part(tr("На этом компьютере"),found.filter(repo=>repo.path)),...part("GitHub",found.filter(repo=>repo.git)));
    if(!got.here||!got.github)list.append(el("p","ctl-dim",tr("Загружаю…")));else if(!found.length)list.append(el("p","ctl-dim",tr("Ничего не найдено")));
    list.scrollTop=top;
    // A late answer draws the list again; the field someone types in stays theirs.
    if(active)[...list.querySelectorAll("button,input")].find(node=>active.checks?node.dataset.checks===active.checks:active.repo&&node.dataset.repo===active.repo)?.focus({preventScroll:true});
  };
  const load=(name,path,failed)=>ask(path,90000).then(data=>{got[name]=data.repos},e=>{got[name]=[];failed(e)}).then(()=>{
    draw();const first=name==="here"&&start&&ctlChoices(got.here,[]).find(repo=>repo.path===start);
    if(first&&!picked.size)pick(first);
  });
  find.oninput=draw;draw();
  load("here","/api/controller_repos",e=>note.append(el("p","ctl-dim",e.message)));
  load("github","/api/github/repos",e=>note.append(el("p","ctl-dim","GitHub: "+e.message),ctlButton(tr("Подключить GitHub"),()=>{if($("dlg").open)$("dlg").close();ctlGithub(deck)},"ctl-link")));
  return {node:el("div","ctl-field",find,list,note),picked};
}
// Adds the chosen ones to the project; what could not be added is said by name and stays chosen.
async function ctlAddPicked(deck,project,picked){
  let failed=0;
  for(const [id,one] of [...picked]){
    await one.ready;
    try{if(!one.offer)throw new Error(one.error);await api(instancePath(deck,"/api/controller_prepare"),ctlWanted(project,one),true);picked.delete(id)}
    catch(e){failed++;toast(one.repo.name+": "+e.message)}
  }
  return !failed;
}

/* ---------- the "+" dialog ---------- */
function setNewLead(on){
  newLead=on;$("dlg").classList.toggle("lead",on);
  $("dlg_title").textContent=tr("Создать")+(deckDirectory.decks.length?" · "+currentDeckName():"");
  for(const b of $("n_kind").children)b.setAttribute("aria-pressed",String((b.dataset.kind==="lead")===on));
  $("n_name_label").textContent=tr(on?"Название проекта":"Имя сессии");$("n_name").placeholder=on?tr("Сайт клуба"):"myapp-auth";
  // A name nobody typed belongs to the other kind.
  if($("n_name").dataset.auto){$("n_name").value="";if(!on&&newPreset){$("n_name").value=newPreset.project.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32)}}
  if(!on){newChooser=null;$("n_lead").replaceChildren();renderNewContainers();return}
  $("n_go").disabled=false;
  newChooser=ctlChooser(selectedDeck,{start:newPreset?.path||"",changed:picked=>{
    const name=$("n_name"),first=picked[0];
    if(name.value&&!name.dataset.auto)return;
    name.value=first?first.offer?.name||first.repo.name.split("/").at(-1):"";name.dataset.auto="1";
  }});
  $("n_lead").replaceChildren(el("span","ctl-label",tr("Репозитории")),el("span","ctl-dim",tr("Выберите один или несколько. Добавить можно и позже.")),newChooser.node);
}
async function ctlCreate(){
  const input=$("n_name"),name=input.value.trim(),deck=selectedDeck,chooser=newChooser,go=$("n_go");
  if(!name)return input.focus();
  go.disabled=true;go.textContent=tr("Создаю…");
  try{
    const made=await api(instancePath(deck,"/api/controller_project"),{name},true),all=await ctlAddPicked(deck,made.id,chooser.picked);
    $("dlg").close();input.value="";newPreset=null;
    ctl.asked.delete(deck);await loadControllers();openController(ctlKey(deck,made.id),all?"":"repos");
  }catch(e){toast(tr("Проект не создан")+": "+e.message)}finally{go.disabled=false;go.textContent=tr("Создать")}
}

/* ---------- more repositories for a project ---------- */
function ctlMore(){
  const {key,deck,id}=ctl,chooser=ctlChooser(deck,{added:new Set((ctl.data?.repos||[]).map(repo=>repo.path))});
  const path=ctlInput("text","","~/projects/site"),byPath=async()=>{if(path.value.trim()&&await ctlSend("controller_repo",{project:id,path:path.value},"Репозиторий не добавлен"))openController(key)};
  const add=ctlButton(tr("Добавить и подготовить"),async()=>{
    if(!chooser.picked.size)return;
    add.disabled=true;const all=await ctlAddPicked(deck,id,chooser.picked);add.disabled=false;
    if(ctl.key!==key)return;
    await loadController();if(all)openController(key);
  },"ctl-btn pri");
  return [el("b","",tr("Добавьте репозитории")),chooser.node,
    el("details","ctl-repo",el("summary","",tr("Репозитория нет в списке")),ctlField(tr("Папка на этом компьютере"),path),ctlButton(tr("Добавить"),byPath)),
    el("div","ctl-offer-do",add,ctlButton(tr("Отмена"),()=>openController(key)))];
}
if(typeof module!=="undefined")module.exports={ctlChoices,ctlWanted};
