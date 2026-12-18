// Managed model setup belongs to the computer selected in Settings.
const localSetupDrafts=new Map();
const LOCAL_INVENTORY_REASONS={
  unsupported_platform:"Встроенная установка доступна на Apple Silicon, Windows 11 x64 и Linux x86-64.",
  windows_unavailable:"Не удалось запустить Windows PowerShell. Проверьте установку DeckAway.",
  powershell_unsupported:"Для установки нужен Windows PowerShell 5.1.",
  nvidia_unavailable:"Не удалось найти NVIDIA GPU. Проверьте драйвер и nvidia-smi.",
  unsupported_gpu:"Для установки нужна поддерживаемая видеокарта с 24 ГБ памяти.",
  macos_intel:"Для встроенной установки нужен Mac с Apple Silicon.",
  macos_rosetta:"Для установки запустите DeckAway и Python в режиме arm64 на Apple Silicon.",
  macos_version:"Обновите macOS до версии {0} или новее.",
  metal_unavailable:"Metal недоступен. Проверьте поддержку Metal на этом Mac.",
  macos_memory_unavailable:"Не удалось определить объём общей памяти на этом Mac.",
  insufficient_unified_memory:"Для установки модели нужно не менее 16 ГиБ общей памяти."
};
const LOCAL_JOB_PHASES={
  install:"Подготовка установки…", inventory:"Проверка GPU и кэшей…", download:"Загрузка файлов…",
  extract:"Распаковка llama.cpp…", unpack:"Распаковка Strata…", unpack_basalt:"Распаковка Basalt…", unpack_seppia:"Распаковка Seppia…", convert_basalt:"Конвертация модели для Basalt…", patch:"Применение патча heretic…", preflight:"Проверка CUDA…", verify:"Проверка файла модели…",
  stop:"Остановка модели…", start:"Запуск модели…", probe:"Проверка ответа и инструментов…",
  register:"Сохранение профиля…", rollback:"Откат модели…", restore:"Восстановление модели…",
  remove:"Удаление установленной модели…"
};
const LOCAL_SEARCH_STATES={
  not_configured:"SearXNG не подключён",unchecked:"Подключение не проверено",ready:"Поиск готов",
  offline:"SearXNG не отвечает",stopped:"Поиск остановлен"
};
const LOCAL_SEARCH_PHASES={
  probe:"Поиск локальной службы…",install:"Подготовка установки поиска…",pull:"Загрузка SearXNG…",
  configure:"Настройка SearXNG…",start:"Запуск SearXNG…",verify:"Проверка ответа поиска…",stop:"Остановка SearXNG…"
};
const LOCAL_DOCKER_STATUS={
  docker_cli_missing:"Docker не установлен",docker_daemon_unavailable:"Запустите Docker Desktop или Docker Engine",
  docker_linux_engine_required:"Для SearXNG нужен Docker с контейнерами Linux"
};
const REMOTE_MODEL_STATUS={offline:"Не отвечает",stopped:"Нет запущенной модели",
  unpaired:"Подключите компьютер заново в настройках компьютеров",unsupported:"Обновите DeckAway на этом компьютере"};
let localSetup={},localPollTimer;
function localSetupVisible(){
  return !document.hidden&&$("settings_dlg").open&&hubSection==="models";
}
function resetLocalSetup(){
  clearTimeout(localPollTimer);localSetup={};
  const draft=localSetupDrafts.get(selectedDeck)||{};
  $("local_root").value=draft.root||"";
  $("local_install_agents").checked=draft.harnesses??true;
  $("local_setup").hidden=true;
  $("local_search_card").hidden=true;
  $("local_setup").open=$("local_params").open=$("lm_connect").open=$("local_search_card").open=false;
  $("local_running").textContent="";
  for(const id of ["local_error","local_progress_label","local_progress","local_releases","local_agents"])$(id).hidden=true;
  resetLocalLoad();
  renderRemoteModels();
}
function localSetupInput(field){
  const draft=localSetupDrafts.get(selectedDeck)||{};
  const input=$("local_"+field);
  if(field==="recipe")delete draft.candidate;
  if(localSetup.errorAction==="install")localSetup.error="";  // it was about the choice now changed
  draft[field==="install_agents"?"harnesses":field]=input.type==="checkbox"?input.checked:input.value;
  localSetupDrafts.set(selectedDeck,draft);
  renderLocalSetup();
}
function localModelOptions(select,options,chosen){
  const signature=JSON.stringify(options);
  if(select.dataset.signature!==signature){
    select.replaceChildren(...options.map(([value,label])=>{const item=el("option","",label);item.value=value;return item}));
    select.dataset.signature=signature;
  }
  if(options.some(([value])=>value===chosen))select.value=chosen;
  else if(options.length)select.selectedIndex=0;
}
// A model in several files (and a patch) is not one cached file to pick: the install takes every file found with
// the same name and size, checks it by its pinned checksum and downloads the rest. Pure for tests.
function localModelFiles(recipe,candidates){
  const model=recipe?.model||{},wanted=[...(model.files||[]),...(model.patch?[model.patch.file]:[])];
  const have=item=>(candidates||[]).some(c=>c.size===item.size&&String(c.name||"").toLowerCase()===item.name.toLowerCase());
  const found=wanted.filter(have);
  return {total:wanted.length,found:found.length,download:wanted.filter(item=>!have(item)).reduce((sum,item)=>sum+item.size,0)};
}
function localSize(bytes){
  return new Intl.NumberFormat(I18N.language,{maximumFractionDigits:1}).format(bytes/1024**3);
}
function localDeviceName(device){
  const total=localSize(device.total_mib*1024**2);
  if(device.memory_kind==="unified")return tr("{0} · {1} ГиБ общей памяти",[device.name,total]);
  return tr("{0} · {1} из {2} ГиБ свободно",[device.name,localSize(device.free_mib*1024**2),total]);
}
function localText(id,text){
  if($(id).textContent!==text)$(id).textContent=text;
}
const LOCAL_ERROR_STEPS={start:"Запуск {0}",stop:"Остановка {0}",rollback:"Откат {0}",switch:"Запуск {0}",install:"Установка {0}",remove:"Удаление"};
function localErrorText({error,errorAction,errorName,data,inventory,jobName},active){
  const recipe=(data?.recipes||[]).find(r=>r.id===$("local_recipe").value);
  const name=jobName||errorName||(errorAction==="install"?recipe?.name:active?.name);
  const step=LOCAL_ERROR_STEPS[errorAction];
  let text=step&&name?tr(step,[name])+": "+error:error;
  // A busy card is usually a model server the scan has already found on this computer.
  const servers=(inventory?.existing_servers||[]).map(s=>s.url);
  if(/видеопамят|video memory|MiB free/i.test(error)&&servers.length)
    text=text.replace(/[.!。]?\s*$/,".")+" "+tr("Видеопамять может держать сервер {0}: выгрузите модель в нём.",[servers.join(", ")]);
  return text;
}
function renderExistingLocalServers(servers){
  const box=$("local_existing_servers");
  const visible=(servers||[]).filter(server=>!(lmData.profiles||[]).some(profile=>profile.url===server.url));
  box.hidden=!visible.length;
  const signature=JSON.stringify(visible);
  if(box.dataset.signature===signature)return;
  box.dataset.signature=signature;
  box.replaceChildren(...visible.map(server=>hubRow({
    title:server.url,meta:(server.models||[]).join(", "),
    status:server.authentication_required?tr("Нужен API-ключ"):tr("Сервер модели найден"),
    actions:[labelledButton(tr("Использовать сервер"),"",()=>editLM({
      name:tr("Локальный сервер модели"),url:server.url,status:server.authentication_required?"needs_key":"online"
    }),server.url)]
  })));
}
function attachedRemoteModel(binding){
  return (lmData.profiles||[]).find(profile=>profile.paired_model&&
    Object.entries(binding).every(([key,value])=>profile.paired_model[key]===value));
}
function renderRemoteModels(){
  const {remoteComputers,remoteAttaching,remoteError,remoteCatalogError}=localSetup;
  const saved=(lmData.profiles||[]).filter(profile=>profile.paired_model);
  const box=$("remote_model_rows"),error=remoteError||remoteCatalogError||"";
  $("remote_model_pair").hidden=Boolean(remoteComputers?.length)||!returnToNew;
  $("remote_model_error").hidden=!error;
  localText("remote_model_error",error);
  const rows=(remoteComputers||[]).flatMap(computer=>{
    if(computer.status!=="online"||!computer.models?.length){
      // Nothing to use there: named only to someone choosing a model for a new session, who looks for that computer.
      if(!returnToNew)return [];
      return [{title:computer.name,status:tr(REMOTE_MODEL_STATUS[computer.status]||REMOTE_MODEL_STATUS.stopped),tone:"warn"}];
    }
    return computer.models.map(model=>{
      const binding={deck:computer.deck,instance:computer.instance,profile:model.profile,model:model.model};
      const attached=attachedRemoteModel(binding);
      return {title:computer.name,meta:model.name,status:tr(attached?"Модель подключена":"Модель готова"),tone:"ok",
        binding:!attached||returnToNew?binding:null,profile:attached?.id};
    });
  });
  for(const profile of saved){
    if(!rows.some(row=>row.profile===profile.id))
      rows.push({title:profile.name,status:tr("Сохранённая модель недоступна"),tone:"warn",profile:profile.id});
  }
  $("remote_models_card").hidden=!rows.length&&!error&&!(returnToNew&&remoteComputers);
  const signature=JSON.stringify(rows);
  if(box.dataset.signature!==signature){
    box.dataset.signature=signature;
    box.replaceChildren(...rows.map(({binding,profile,...row})=>{
      const actions=[];
      if(binding)actions.push(labelledButton(tr("Использовать модель"),"",()=>attachRemoteModel(binding),row.meta+" · "+row.title));
      if(profile)actions.push(labelledButton(tr("Отключить модель"),"danger",()=>disconnectRemoteModel(profile),row.meta||row.title));
      return hubRow({...row,actions});
    }));
  }
  for(const button of box.querySelectorAll("button"))
    button.disabled=Boolean(remoteAttaching||remoteCatalogError&&!button.classList.contains("danger"));
}

async function disconnectRemoteModel(identity){
  const current=localSetup,profile=(lmData.profiles||[]).find(item=>item.id===identity&&item.paired_model);
  if(!profile||current.remoteAttaching||
    !await confirmAction(tr("Отключить модель «{0}»?",[profile.name]),{confirm:tr("Отключить"),danger:true})||
    current!==localSetup)return;
  current.remoteAttaching=true;current.remoteError="";renderRemoteModels();
  try{
    const {lmstudio}=await api("/api/lm_remove",{id:identity});
    if(current!==localSetup)return;
    lmData=lmstudio;renderSources();
  }catch(e){
    if(current===localSetup&&e.message!==STALE)current.remoteError=e.message;
  }finally{
    current.remoteAttaching=false;
    if(current===localSetup)renderRemoteModels();
  }
}
async function refreshRemoteModels(force){
  const current=localSetup;
  if(!localSetupVisible()||current.remoteLoading||current.remoteAttaching||current.remoteUnavailable||
    (!force&&Date.now()-(current.remoteChecked||0)<30000))return;
  current.remoteLoading=true;current.remoteChecked=Date.now();
  try{
    const {computers}=await api("/api/remote_models");
    if(current!==localSetup)return;
    current.remoteComputers=computers||[];current.remoteCatalogError="";
  }catch(e){
    if(current!==localSetup||e.message===STALE)return;
    current.remoteUnavailable=e.message===tr("Эта функция недоступна: обновите DeckAway на этом компьютере");
    current.remoteCatalogError=e.message;
  }finally{
    current.remoteLoading=false;
    if(current===localSetup)renderRemoteModels();
  }
}
async function attachRemoteModel(binding){
  const current=localSetup;
  if(current.remoteAttaching)return;
  current.remoteAttaching=true;current.remoteError="";renderRemoteModels();
  try{
    const {profile,lmstudio}=await api("/api/remote_model_attach",binding);
    if(current!==localSetup)return;
    lmData=lmstudio;
    renderSources();
    if(returnToNew&&localSetupVisible()){
      const picker=$("n_source"),source=JSON.stringify({kind:"lmstudio",profile:profile.id,model:binding.model});
      if([...picker.options].some(option=>option.value===source&&!option.disabled)){
        picker.value=source;$("settings_dlg").close();
      }
    }
  }catch(e){if(current===localSetup&&e.message!==STALE)current.remoteError=e.message}
  finally{
    current.remoteAttaching=false;
    if(current===localSetup)renderRemoteModels();
  }
}
function renderLocalSearch(){
  const {data,pending,dockerSession,searchError}=localSetup,search=data?.search;
  $("local_search_card").hidden=!search;
  if(!search)return;
  const docker=search.docker||{},job=search.job||{},busy=Boolean(pending||job.state==="running");
  const status=job.state==="running"?tr(LOCAL_SEARCH_PHASES[job.phase]||"Проверка SearXNG…"):tr(LOCAL_SEARCH_STATES[search.state]||"SearXNG не подключён");
  const location=search.url?search.url+(search.owned?"":" · "+tr("Найденный сервер")):"";
  localText("local_search_status",[status,location].filter(Boolean).join(" · "));
  $("local_search_status").className="card-status "+(search.state==="ready"?"ok":"idle");
  let dockerText=LOCAL_DOCKER_STATUS[docker.reason]||"";
  if(data.native&&!docker.installed&&docker.hyper_v===false)dockerText="Для установки Docker Desktop здесь нужен Hyper-V. Можно подключить уже работающий SearXNG.";
  localText("local_search_docker_status",dockerText?tr(dockerText):"");
  $("local_search_probe").disabled=busy;
  $("local_search_install").hidden=search.state==="ready";
  $("local_search_install").disabled=busy||!docker.available;
  $("local_search_stop").hidden=!search.owned||search.state==="stopped";
  $("local_search_stop").disabled=busy||!docker.available;
  $("local_search_docker").hidden=!data.native||docker.installed||docker.hyper_v!==true||Boolean(dockerSession);
  $("local_search_docker").disabled=busy;
  $("local_search_docker_terminal").hidden=!dockerSession;
  const error=searchError||(job.state==="error"?tr(job.error):"");
  $("local_search_error").hidden=!error;
  localText("local_search_error",error||"");
}
function renderLocalSetup(){
  const {data,inventory,pending,error,harnessError}=localSetup;
  const state=data?.state||{},job=state.job||{};
  const active=state.releases?.find(r=>r.id===state.active);
  const busy=Boolean(pending||job.state==="running");
  const draft=localSetupDrafts.get(selectedDeck)||{};
  localText("local_running",data&&!state.releases?.length?tr("Модель не установлена"):"");
  $("local_setup").hidden=!data;
  // With no model at all the way to get one is open; closed by hand, it stays closed.
  if(data&&!localSetup.offered){
    localSetup.offered=true;
    if(!state.releases?.length&&!(lmData.profiles||[]).length)$("local_setup").open=true;
  }
  if(job.action==="install"&&job.state==="error"&&!localSetup.failureShown)localSetup.failureShown=$("local_setup").open=true;
  // An error says which model and which step it is about, and stands next to the control that failed.
  const installing=localSetup.errorAction==="install",message=error?localErrorText(localSetup,active):"";
  $("local_error").hidden=!message||installing;localText("local_error",installing?"":message);
  $("local_install_error").hidden=!message||!installing;localText("local_install_error",installing?message:"");
  renderLocalSearch();
  renderRemoteModels();
  if(!data)return;
  const windows=data.platform==="windows",macos=data.platform==="macos";
  const version=data.recipes?.[0]?.runtime?.min_macos_version;
  localText("local_platform_hint",macos?tr(
    "Для установки нужны Apple Silicon и не менее 16 ГиБ общей памяти. Metal делит память с macOS и приложениями. На Mac с 16 ГиБ закройте приложения, которые занимают много памяти, перед запуском модели.")+(version?" "+tr("Нужна macOS {0} или новее.",[version]):""):tr(windows?
    "Модель и агенты работают в Windows 11 x64 через PowerShell 5.1. Нужна NVIDIA RTX 3090, 4090 или 5090 с 24 ГБ видеопамяти.":
    "Для установки на Linux x86-64 нужна NVIDIA RTX 3090, 4090 или 5090 с 24 ГБ видеопамяти."));
  $("local_root").placeholder=windows?"D:\\models":macos?"/Users/you/Models":"/mnt/models";
  localText("local_scan",tr(macos?"Проверить Metal и кэши":"Проверить GPU и кэши"));
  const deviceLabel=$("local_gpu").labels[0],deviceName=tr(macos?"Устройство Metal":"Видеокарта");
  if(deviceLabel&&deviceLabel.textContent!==deviceName)deviceLabel.textContent=deviceName;
  renderExistingLocalServers(inventory?.existing_servers);
  $("local_scan").disabled=Boolean(pending);
  const inventoryMessage=[];
  if(pending==="inventory")inventoryMessage.push(tr(macos?"Проверка Metal и кэшей…":LOCAL_JOB_PHASES.inventory));
  else if(inventory){
    if(!inventory.supported){
      inventoryMessage.push(tr(LOCAL_INVENTORY_REASONS[inventory.reason]||"Установка локальных моделей недоступна на этом компьютере.",[version||"13.3"]));
      if(inventory.gpus?.length)inventoryMessage.push(inventory.gpus.map(g=>g.memory_kind==="unified"?localDeviceName(g):g.name).join(", "));
    }else{
      if(Number.isFinite(inventory.free_disk_bytes))inventoryMessage.push(tr("Свободно на диске: {0} ГиБ",[localSize(inventory.free_disk_bytes)]));
      if(inventory.truncated)inventoryMessage.push(tr("Показана часть результатов. Укажите папку модели для более точного поиска."));
    }
  }
  localText("local_inventory_status",inventoryMessage.join(" · "));
  for(const id of ["local_options","local_choices","local_install_acts"])$(id).hidden=!inventory?.supported;
  if(inventory?.supported){
    const recipes=data.recipes||[];
    localModelOptions($("local_recipe"),recipes.map(r=>[r.id,r.name]),draft.recipe);
    const recipe=recipes.find(r=>r.id===$("local_recipe").value);
    const minimum=recipe?.min_memory_mib??recipe?.min_vram_mib??0;
    const gpus=inventory.gpus.filter(g=>g.eligible&&g.total_mib>=minimum);
    localModelOptions($("local_gpu"),gpus.map(g=>[g.id,localDeviceName(g)]),draft.gpu);
    const candidates=inventory.candidates.filter(c=>c.size===recipe?.model.size);
    localModelOptions($("local_candidate"),[...candidates.map(c=>[c.id,c.path]),["",tr("Скачать файл модели")]],draft.candidate);
    const parts=recipe?.model.files?localModelFiles(recipe,inventory.candidates):null;
    $("local_candidate_box").hidden=Boolean(parts)||!candidates.length;$("local_files").hidden=!parts;
    if(parts)localText("local_files",parts.found?tr("Уже на компьютере: {0} из {1} файлов модели, их проверят по контрольной сумме. Скачается: {2} ГиБ.",[parts.found,parts.total,localSize(parts.download)]):
      tr("Файлов этой модели на компьютере не найдено, скачается {0} ГиБ. Если они уже есть, укажите их папку выше и проверьте снова.",[localSize(parts.download)]));
    const meta=!recipe?"":recipe.runtime.name?tr("Рецепт v{0} · {1} {2} · {3} ГиБ · контекст {4}",[recipe.version,recipe.runtime.name,recipe.runtime.version,localSize(recipe.model.size),recipe.parameters.context]):
      tr("Рецепт v{0} · llama.cpp {1} · {2} ГиБ · контекст {3}",[recipe.version,recipe.runtime.version,localSize(recipe.model.size),recipe.parameters.context]);
    const slots=macos&&recipe?tr("Слотов: {0} · KV {1}",[recipe.parameters.parallel,recipe.parameters.kv_cache]):"";
    localText("local_recipe_meta",[meta,slots].filter(Boolean).join(" · "));
    const source=recipe?.source||recipe?.source_url||"";
    $("local_recipe_source").hidden=!source.startsWith("https://");
    if(source.startsWith("https://"))$("local_recipe_source").href=source;
    $("local_install").disabled=busy||!recipe||!gpus.length||$("local_root").value.trim()!==localSetup.scannedRoot;
  }
  const progress=$("local_progress");
  progress.hidden=job.state!=="running";
  if(!progress.hidden){
    if(job.total>0){progress.max=job.total;progress.value=job.done}
    else progress.removeAttribute("value");
  }
  const phase=macos?{inventory:"Проверка Metal и кэшей…",preflight:"Проверка Metal…"}[job.phase]:null;
  const failed=job.state==="error"?tr(job.error||"Не удалось выполнить операцию с моделью"):"";
  let label=failed?localErrorText({...localSetup,error:failed,errorAction:job.action,jobName:job.name},active):
    job.state==="running"?tr(phase||LOCAL_JOB_PHASES[job.phase]||"Выполняется операция с моделью…"):"";
  // A failed install is shown by the install button (when it is on screen), not under the installed model.
  if(failed&&job.action==="install"&&!$("local_options").hidden&&$("local_install_error").hidden){
    $("local_install_error").hidden=false;localText("local_install_error",label);label="";
  }
  $("local_progress_label").hidden=!label;
  const percent=job.state==="running"&&job.total>0?" · "+new Intl.NumberFormat(I18N.language,{style:"percent"}).format(job.done/job.total):"";
  localText("local_progress_label",label+percent);
  $("local_progress_label").className="card-status "+(job.state==="error"?"bad":"idle");
  renderInstalledReleases(state,busy);
  const harnesses=data.harnesses||{};
  const agents=[["claude","Claude Code"],["pi","Pi"]];
  $("local_agents").hidden=!active&&job.action!=="install"||!harnessError&&agents.every(([agent])=>harnesses[agent]?.installed);
  localText("local_agents_status",[...agents.map(([agent,name])=>{
    const status=harnesses[agent]||{};
    $("local_open_"+agent).hidden=!status.session;
    return tr("{0} · {1}",[name,tr(status.installed?"Установлен":status.session?"Терминал установки открыт":"Не установлен")]);
  }),...(harnessError?[harnessError]:[])].join(" · "));
  $("local_harnesses").hidden=!agents.some(([agent])=>!harnesses[agent]?.installed&&!harnesses[agent]?.session);
  $("local_harnesses").disabled=Boolean(pending);
}
// One line per installed model: the running one first with its stop, any other with a start. Deleting is in the menu.
function renderInstalledReleases(state,busy){
  const box=$("local_releases");
  const rank=release=>release.active?0:release.previous?1:2;
  const releases=(state.releases||[]).map(release=>({...release,active:release.id===state.active,
    previous:release.id===state.previous,running:release.id===state.active&&Boolean(state.running)})).sort((a,b)=>rank(a)-rank(b));
  box.hidden=!releases.length;
  const signature=JSON.stringify(releases);
  if(box.dataset.signature!==signature){
    box.dataset.signature=signature;
    box.replaceChildren(...releases.map(release=>hubRow({
      title:release.name,
      status:release.removing?tr("Удаление не завершено"):release.running?tr("Запущена"):"",
      tone:release.running?"ok":"warn",
      actions:release.removing?[labelledButton(tr("Повторить удаление"),"danger",()=>removeInstalledRelease(release),release.name)]:[
        release.running?labelledButton(tr("Остановить"),"",()=>localModelAction("stop"),release.name):
          labelledButton(tr("Запустить"),"",()=>startInstalledRelease(release),release.name),
        release.active?null:moreMenu([[tr("Удалить"),()=>removeInstalledRelease(release),true]],release.name)]
    })));
  }
  for(const button of box.querySelectorAll("button"))button.disabled=busy;
}
async function startInstalledRelease(release){
  if(release.active)return localModelAction("start");
  const current=localSetup,state=current.data?.state||{},running=state.running&&state.releases.find(r=>r.id===state.active);
  if(running&&!await confirmAction(tr("Запустить «{0}»?",[release.name]),{
    text:tr("Модель «{0}» остановится.",[running.name]),confirm:tr("Запустить")})||current!==localSetup)return;
  await localModelAction("switch",{release:release.id});
}
async function removeInstalledRelease(release){
  const current=localSetup;
  if(!await confirmAction(tr("Удалить установленную модель «{0}»?",[release.name]),{
    text:tr(release.previous?"Установленные файлы будут удалены. Откат к этой версии станет недоступен.":
      "Установленные файлы этой версии будут удалены."),confirm:tr("Удалить"),danger:true
  })||current!==localSetup)return;
  await localModelAction("remove",{release:release.id,lose_rollback:release.previous});
}
function localPoll(){
  clearTimeout(localPollTimer);
  if(!localSetupVisible()||localSetup.unavailable)return;
  const {state,harnesses,search}=localSetup.data||{};
  const working=state?.job?.state==="running"||search?.job?.state==="running"||Object.values(harnesses||{}).some(h=>h.session);
  localPollTimer=setTimeout(refreshLocalSetup,working?2000:12000);
}
function updateLocalSetup(data){
  const signature=state=>JSON.stringify([state?.active,state?.running,state?.releases]);
  const before=signature(localSetup.data?.state);
  localSetup.data={...localSetup.data,...data};
  if(data.state&&before!==signature(data.state))loadLM(false).then(renderSources);
  renderLocalSetup();
}
async function refreshLocalSetup(forceRemote=false){
  refreshRemoteModels(forceRemote);
  refreshLocalLoad();
  if(!localSetupVisible()||localSetup.refreshing||localSetup.pending)return;
  const current=localSetup,revision=current.revision;
  current.refreshing=true;
  try{
    const data=await api("/api/local_inference");
    if(current!==localSetup||revision!==current.revision)return;
    current.error="";current.errorAction="";current.unavailable=false;
    updateLocalSetup(data);
    if(!current.inventory&&localSetupVisible())await scanLocalModels();
    if(!current.searchScanned&&data.search?.docker?.reason==="unchecked"&&localSetupVisible()){
      current.searchScanned=true;
      await localModelAction("search_probe");
    }
  }catch(e){
    if(current===localSetup&&revision===current.revision&&e.message!==STALE){
      current.error=e.message;
      current.unavailable=e.message===tr("Эта функция недоступна: обновите DeckAway на этом компьютере");
      renderLocalSetup();
    }
  }finally{
    current.refreshing=false;
    if(current===localSetup)localPoll();
  }
}
async function localModelAction(action,payload={}){
  if(localSetup.pending)return;
  const current=localSetup;
  const searching=action.startsWith("search_");
  current.pending=action;current.revision=(current.revision||0)+1;
  if(searching)current.searchError="";else{
    current.error="";current.errorAction=action;
    current.errorName=action==="switch"?current.data?.state?.releases?.find(r=>r.id===payload.release)?.name:"";
  }
  if(action==="install"||action==="harnesses")current.harnessError="";
  renderLocalSetup();
  try{
    const result=await api("/api/local_"+action,payload);
    if(current!==localSetup)return;
    if(result.inventory){
      current.inventory=result.inventory;
      current.scannedRoot=payload.roots[0]||"";
    }
    if(result.harness_error)current.harnessError=tr(result.harness_error);
    if(action==="search_docker"&&result.session)current.dockerSession=result.session;
    if(result.search?.docker?.installed)delete current.dockerSession;
    updateLocalSetup(result);
  }catch(e){
    if(current===localSetup&&e.message!==STALE){
      if(searching)current.searchError=e.message;else current.error=e.message;
    }
  }finally{
    current.pending=null;
    if(current===localSetup){renderLocalSetup();localPoll()}
  }
}
function localModelRoots(){
  const path=$("local_root").value.trim();
  return path?[path]:[];
}
function scanLocalModels(){
  return localModelAction("inventory",{roots:localModelRoots()});
}
function installLocalModel(){
  if($("local_install").disabled)return;
  return localModelAction("install",{
    recipe_id:$("local_recipe").value,gpu_id:$("local_gpu").value,candidate_id:$("local_candidate").value,
    roots:localModelRoots(),harnesses:$("local_install_agents").checked
  });
}
function openLocalInstaller(agent){
  return openLocalJob(localSetup.data?.harnesses?.[agent]?.session);
}
async function openLocalJob(name){
  const current=localSetup;
  if(!name)return;
  returnToNew=false;$("settings_dlg").close();
  await load();
  if(current===localSetup)select(name);
}

if(typeof module!=="undefined")module.exports={localModelFiles};
