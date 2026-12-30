// Containers on another computer: which computers lend their Docker and which one this computer's
// sessions use. Always asked from the gateway: it is the one that reaches the others.
let containers=null,containersTimer=null,containersAt=0;
let newContainers={};

// What a row says under a computer's name. Pure for tests.
function containerMeta(machine,translate){
  if(machine.state==="offline")return translate("Не отвечает");
  if(machine.state==="old")return translate("Нужна новая версия панели");
  const d=machine.docker;
  if(!d)return translate(machine.can_start||machine.host?"Docker не запущен":"Docker не найден");
  return translate("Docker {0} · ядер: {1} · память: {2} ГБ",[d.version,d.cpus,Math.round(d.memory/2**30)]);
}
// Computers a session's containers can go to: marked ones only; a saved choice that is gone means "here". Pure for tests.
function containerChoices(data){
  const hosts=data.machines.filter(m=>m.host);
  return {hosts,selected:hosts.some(m=>m.id===data.use)?data.use:""};
}
// Where a session's containers go now: what its agent was started with, not the setting, which may have
// changed since and acts only after a restart; "" is this computer. Pure for tests.
function sessionContainers(session,data){
  const {hosts}=containerChoices(data);
  return hosts.some(m=>m.id===session.docker)?session.docker:"";
}
function containerOptions(select,hosts){
  const local=tr("На этом компьютере");
  const signature=JSON.stringify([local,hosts.map(m=>[m.id,m.name,Boolean(m.disabled)])]);
  if(select.dataset.options===signature)return;
  select.dataset.options=signature;
  const option=(value,label)=>{const o=el("option","",label);o.value=value;return o};
  select.replaceChildren(option("",local),...hosts.map(m=>{const o=option(m.id,m.name);o.disabled=Boolean(m.disabled);return o}));
}
// Only this computer's sessions can send their containers elsewhere, and a terminal chooses by hand.
function containerHostsFor(agent){
  return !selectedDeck&&agent!=="shell"&&containers?containerChoices(containers).hosts:[];
}
// The new-session dialog and the status bar need the list without Settings ever being opened.
async function ensureContainers(){
  if(Date.now()-containersAt<60000)return;
  containersAt=Date.now();
  try{const data=await gatewayApi("/api/containers");containers=data&&Array.isArray(data.machines)?data:null}catch(e){containersAt=0;return}
  renderNewContainers();renderSessionContainers();
}
function resetNewContainers(){
  newContainers={data:selectedDeck?null:containers};
  delete $("n_containers").dataset.touched;
  $("n_go").textContent=tr("Создать");
}
async function refreshNewContainers(){
  if(!$("dlg").open)return;
  const current=newContainers,revision=(current.revision||0)+1;
  current.revision=revision;
  try{
    const data=await api("/api/containers");
    if(current===newContainers&&revision===current.revision&&Array.isArray(data.machines)){
      current.data=data;renderNewContainers();
    }
  }catch(e){}  // Older or offline panels can still let the server validate the request.
}
function newContainerChoices(data,explicit){
  const machines=data?.machines||[];
  const hosts=machines.filter(machine=>machine.host&&(machine.available??!["offline","old"].includes(machine.state)));
  const chosen=explicit??data?.use??"";
  const unavailable=Boolean(chosen&&!hosts.some(machine=>machine.id===chosen));
  return {hosts,chosen,unavailable,name:machines.find(machine=>machine.id===chosen)?.name};
}
function renderNewContainers(){
  const select=$("n_containers"),explicit=select.dataset.touched?select.value:null;
  const {hosts,chosen,unavailable,name}=newContainerChoices(newContainers.data,explicit);
  const windows=newRuntime==="windows"&&(windowsOffered()||nativeWindows());
  const visible=newAgent!=="shell"&&!windows&&Boolean(hosts.length||chosen||explicit!==null);
  $("n_containers_row").hidden=!visible;
  $("n_containers_hint").hidden=!visible||!unavailable;
  if(!newLead)$("n_go").disabled=Boolean(newContainers.submitting||(visible&&unavailable));
  if(!visible)return;
  const previousName=select.value===chosen?select.selectedOptions[0]?.dataset.machine:null;
  const options=unavailable?[...hosts,{id:chosen,disabled:true,name:tr("{0} · недоступен",
    [name||previousName||tr("Компьютер для Docker")])}]:hosts;
  containerOptions(select,options);
  select.value=chosen;
  if((name||previousName)&&select.selectedOptions[0])select.selectedOptions[0].dataset.machine=name||previousName;
}
// Under the context: the computer the session runs on, its runtime, open-folder action (when local) and containers.
function renderSessionContainers(){
  const session=cur(),hosts=session?containerHostsFor(agentOf(session)):[],select=$("session_containers");
  const windows=session?.runtime==="windows";
  const wsl=Boolean(!windows&&session&&(currentHost?.wsl||windowsOffered()));
  const canOpen=Boolean(session&&typeof canOpenLocalFolder==="function"&&canOpenLocalFolder());
  // One computer and nobody marked: show when there is a runtime, local open button, multiple computers, or container hosts.
  $("session_where").hidden=!session||(!hosts.length&&!deckDirectory.decks.length&&!windows&&!wsl&&!canOpen);
  $("session_runtime_box").hidden=!windows&&!wsl;
  if($("session_runtime_label"))$("session_runtime_label").textContent=windows?"Windows":"Linux (WSL)";
  if($("session_open_folder"))$("session_open_folder").hidden=!canOpen;
  if($("s_open_folder"))$("s_open_folder").hidden=!canOpen;
  renderSessionMove();
  $("session_computer").textContent=hereName(currentDeckName(),selectedDeck,here.found,tr);
  $("session_containers_box").hidden=!hosts.length;
  if(!hosts.length||document.activeElement===select)return;
  containerOptions(select,hosts);
  select.value=sessionContainers(session,containers);
  // The list says "on this computer"; the bar names it, next to the same name on the left.
  $("session_containers_name").textContent=select.value?select.selectedOptions[0].textContent:deckDirectory.name;
}
async function saveSessionContainers(){
  // Read now: a refresh during the request puts the list back on the Docker the agent is running with.
  const select=$("session_containers"),name=active,session=cur(),value=select.value,chosen=select.selectedOptions[0].textContent;
  if(!session)return;
  select.blur();
  try{
    await api("/api/session_containers",{name,containers:value});
    session.containers=value||"local";
    toast(tr("Контейнеры этой сессии: {0}. Действует после перезапуска.",[chosen]),"success");
    // The running agent keeps the Docker it started with; offer the restart that keeps the conversation.
    if(session.running&&active===name)restart("continue");
  }catch(e){if(e.message!==STALE)toast(e.message)}
  renderSessionContainers();
}
function containerRow(name,meta,checked,disabled,save){
  const input=el("input");
  input.type="checkbox";input.setAttribute("role","switch");input.checked=checked;input.disabled=disabled;
  input.setAttribute("aria-label",tr("Запускать контейнеры здесь")+": "+name);
  input.onchange=()=>saveContainerHost(input,save);
  return el("label","integration-toggle container-machine",el("span","",el("strong","",name),el("span","card-meta",meta)),input);
}
function renderContainers(){
  const data=containers,card=$("containers_card");
  // One computer has nobody to lend Docker to.
  card.hidden=!data||!data.machines.length;
  if(card.hidden)return;
  const rows=[containerRow(deckDirectory.name,containerMeta({state:"ok",...data},tr),data.host,!data.docker&&!data.can_start&&!data.host,
    host=>gatewayApi("/api/containers_save",{host}))];
  for(const m of data.machines)rows.push(containerRow(m.name,containerMeta(m,tr),m.host,m.state!=="ok"||(!m.docker&&!m.can_start&&!m.host),
    host=>api(instancePath(m.id,"/api/containers_save"),{host},true)));
  $("container_machines").replaceChildren(...rows);
  const {hosts,selected}=containerChoices(data),select=$("containers_use");
  containerOptions(select,hosts);
  select.value=selected;select.disabled=!hosts.length;
  containersAt=Date.now();renderNewContainers();renderSessionContainers();
}
async function loadContainers(){
  // The other computers are asked again: a switch flipped on one of them shows at once.
  let data=null;
  try{data=await gatewayApi("/api/containers?fresh=1")}catch(e){if(e.message===STALE)return}
  containers=data&&Array.isArray(data.machines)?data:null;
  // A computer just switched on is still opening its Docker: look again until it shows.
  clearTimeout(containersTimer);
  const starting=containers&&[containers,...containers.machines].some(m=>m.host&&!m.docker&&m.state!=="offline");
  if(starting&&$("settings_dlg").open&&!document.hidden)containersTimer=setTimeout(loadContainers,8000);
  renderContainers();
}
async function saveContainerHost(input,save){
  input.disabled=true;
  try{await save(input.checked);toast(tr("Настройки сохранены"),"success")}catch(e){input.checked=!input.checked;if(e.message!==STALE)toast(e.message)}
  await loadContainers();
}
async function saveContainersUse(){
  const select=$("containers_use");select.disabled=true;
  try{containers=(await gatewayApi("/api/containers_save",{use:select.value})).containers;toast(tr("Настройки сохранены"),"success")}
  catch(e){if(e.message!==STALE)toast(e.message)}
  renderContainers();
}

if(typeof module!=="undefined")module.exports={containerMeta,containerChoices,newContainerChoices,sessionContainers};
