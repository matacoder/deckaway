// Settings cards for LM Studio servers and for other computers running DeckAway. Bundled before app.js.

/* ---------- local models (LM Studio) ---------- */
const LM_STATUS={online:["Подключён","ok"],needs_key:["Нужен API-ключ","warn"],offline:["Не отвечает","bad"]};
function lmMetrics(m){
  const label=m.source==="session"?tr("Последний ответ"):m.source==="benchmark"?tr("Тест скорости"):tr("Замер");
  const parts=[];
  if(Number.isFinite(m.tokens_per_second))parts.push(m.tokens_per_second.toFixed(1)+" tok/s");
  if(Number.isFinite(m.time_to_first_token_seconds))parts.push(tr("первый токен {0} с",[m.time_to_first_token_seconds.toFixed(2)]));
  if(Number.isFinite(m.model_load_time_seconds))parts.push(tr("загрузка {0} с",[m.model_load_time_seconds.toFixed(2)]));
  return parts.length?label+": "+parts.join(" · "):"";
}
function lmModelPicker(p,selection){
  const select=el("select","");select.dataset.profile=p.id;select.setAttribute("aria-label",tr("Модель на {0}",[p.name]));
  for(const m of p.models){const o=el("option","",m.name+(m.loaded?" · "+tr("загружена"):"")+(m.tool_tested?" · ✓ "+tr("инструменты"):""));o.value=m.id;select.append(o)}
  if(selection)select.value=selection;if(!select.value&&select.options.length)select.selectedIndex=0;
  const detail=el("p","card-meta");
  const describe=()=>{const m=p.models.find(x=>x.id===select.value)||{};detail.textContent=[m.context_length||m.max_context_length?tr("Контекст: {0}",[m.context_length||m.max_context_length]):"",m.quantization||"",m.tool_tested?tr("Инструменты: ✓"):tr("Инструменты: не проверены")].filter(Boolean).join(" · ")};
  select.onchange=describe;describe();
  const actions=el("div","acts",btn(tr("Проверить инструменты"),"",()=>lmAction("test",{id:p.id,model:select.value})),btn(tr("Измерить скорость"),"",()=>lmAction("benchmark",{id:p.id,model:select.value})));
  return [select,detail,actions];
}
function lmCard(p,selection){
  const [status,tone]=LM_STATUS[p.status]||["Не проверен","idle"];
  const primary=p.status==="needs_key"?{label:tr("Указать ключ"),run:()=>editLM(p)}:p.status==="offline"?{label:tr("Проверить снова"),run:()=>lmAction("probe",{id:p.id}),quiet:true}:null;
  const samples=p.measurements?Object.values(p.measurements).flatMap(group=>Object.values(group)):[p.performance||{}];
  const body=samples.map(lmMetrics).filter(Boolean).map(text=>el("p","card-metrics",text));
  if(p.status==="offline")body.unshift(el("p","hint",tr("{0} не отвечает. Запустите LM Studio, включите Developer → Start server и проверьте порт.",[p.url])));
  if(p.models?.length)body.push(...lmModelPicker(p,selection));
  return hubCard({key:"lm:"+p.id,icon:"cpu",title:p.name,status:tr(status),tone,meta:p.url,primary,
    more:[[tr("Обновить список моделей"),()=>lmAction("probe",{id:p.id})],[tr("Изменить"),()=>editLM(p)],[tr("Удалить"),()=>removeLM(p),true]],body});
}
function renderModelCards(){
  if(editorInUse($("lm_editor")))return;
  const selections=new Map([...$("model_cards").querySelectorAll("select")].map(x=>[x.dataset.profile,x.value]));
  const cards=(lmData.profiles||[]).filter(p=>!p.managed_release&&!p.paired_model).map(p=>lmCard(p,selections.get(p.id)));
  if(!cards.length&&$("lm_editor").hidden)cards.push(el("p","hub-empty",tr("Серверов пока нет. Добавьте адрес LM Studio или найдите его в сети ниже.")));
  $("model_cards").replaceChildren(...placeEditor(cards,"lm:"+$("lm_id").value,$("lm_editor")));
}
async function refreshLMModels(){
  if(document.hidden)return;
  if(lmRefreshPending)return lmRefreshPending;
  lmModelsChecked=Date.now();
  lmRefreshPending=(async()=>{try{lmData=await refreshModelCatalog(api);if($("settings_dlg").open)renderHub();renderDiscovery();renderSources()}catch(e){if(!e.offline)toast(e.message)}finally{lmRefreshPending=null}})();
  return lmRefreshPending;
}
async function loadLM(refresh=true){try{lmData=await api("/api/lmstudio");keepShown(deckLocalStorage,selectedDeck,"models",(lmData.profiles||[]).map(({activity,...profile})=>profile));if($("settings_dlg").open&&refresh)renderHub();renderDiscovery()}catch(e){if(e.message!==STALE)$("lm_progress").textContent=e.message}finally{integReady.lm=true}}
function editLM(p={}){
  $("lm_id").value=p.id||"";$("lm_name").value=p.name||"";$("lm_url").value=p.url||"";$("lm_key").value="";$("lm_clear_key").checked=false;
  $("lm_clear_row").hidden=!p.id;
  $("lm_editor_title").textContent=p.id?tr("Изменить · {0}",[p.name]):tr("Новый сервер LM Studio");
  $("lm_editor").hidden=false;snapshotEditor($("lm_editor"));if(hubSection!=="models")settingsSection("models");
  renderModelCards();$("lm_editor").scrollIntoView({block:"nearest"});
  if(!isMobile()&&lastPointer!=="touch")$(p.id&&p.status==="needs_key"?"lm_key":"lm_name").focus({preventScroll:true});
}
function resetLM(){
  const key=$("lm_id").value,wasOpen=!$("lm_editor").hidden;
  $("lm_editor").hidden=true;$("lm_id").value="";$("lm_name").value="";$("lm_url").value="";$("lm_key").value="";
  if($("settings_dlg").open&&wasOpen){renderModelCards();if(key)focusCard("lm:"+key)}
}
async function saveLM(){
  const button=$("lm_save");button.disabled=true;
  try{
    const saved=await api("/api/lm_save",{id:$("lm_id").value||undefined,name:$("lm_name").value.trim(),url:$("lm_url").value.trim(),key:$("lm_key").value,clear_key:$("lm_clear_key").checked});
    $("lm_key").value="";await api("/api/lm_probe",{id:saved.profile.id});resetLM();await loadLM();renderSources();focusCard("lm:"+saved.profile.id);
  }catch(e){toast(e.message)}finally{button.disabled=false}
}
const LM_WORKING={probe:"Проверяю модели…",test:"Проверяю инструменты…",benchmark:"Измеряю скорость…",remove:"Удаляю…"};
async function lmAction(action,data){
  if($("model_cards").getAttribute("aria-busy")==="true")return;
  const buttons=[...$("model_cards").querySelectorAll("button")];buttons.forEach(b=>b.disabled=true);$("model_cards").setAttribute("aria-busy","true");toast(tr(LM_WORKING[action]),true);
  let r=null;
  try{r=await api("/api/lm_"+action,data);if(r.result)toast(r.result.ok?tr("Проверка завершена"):r.result.error,r.result.ok?"success":"error");else if(action!=="remove")hideToast()}catch(e){toast(e.message)}
  finally{buttons.forEach(b=>b.disabled=false);$("model_cards").removeAttribute("aria-busy")}
  // Reload after clearing aria-busy, otherwise renderHub would skip the refreshed model cards.
  if(r){if(action==="remove")toast(tr("Профиль удалён"),"success");await loadLM();renderSources()}
}
async function removeLM(p){
  const deck=selectedDeck;
  if(await confirmAction(tr("Удалить профиль LM Studio «{0}»?",[p.name]),{
    text:tr("Сохранённое подключение исчезнет из списка источников."),confirm:tr("Удалить"),danger:true
  })&&deck===selectedDeck)lmAction("remove",{id:p.id});
}
function lmPorts(){return $("lm_ports").value.split(/[\s,;]+/).filter(Boolean).map(Number)}
async function discoverLM(cancel=false){try{await api("/api/lm_discover",cancel?{cancel:true}:{ports:lmPorts()});await loadLM()}catch(e){toast(e.message)}}
function renderDiscovery(){
  const d=lmData.discovery||{},running=d.phase==="running";
  $("lm_progress").textContent=d.error||[tr(running?"Поиск…":d.phase==="done"?"Поиск завершён":d.phase==="cancelled"?"Остановлено":""),d.total?d.checked+" / "+d.total:""].filter(Boolean).join(" · ");
  $("lm_cancel").hidden=!running;$("lm_find").disabled=running;
  $("lm_results").replaceChildren(...(d.results||[]).map(p=>hubRow({title:p.name,meta:p.url,status:p.status==="needs_key"?tr("Нужен API-ключ"):"",tone:"warn",
    actions:[labelledButton(tr("Добавить"),"",()=>editLM({name:p.name,url:p.url}),p.name)]})));
}
function configureSource(){returnToNew=true;$("dlg").close();openSettings("models")}

/* ---------- computers ---------- */
function renderComputers(data,network){
  for(const id of ["network_name","network_public_url","network_isolate","show_results","auto_titles","screen_digests","share_network"]){
    const input=$(id);if(input.dataset.ready!=="1"){input.disabled=false;input.dataset.ready="1"}
  }
  syncField($("network_name"),network.name);syncField($("network_public_url"),network.public_url);for(const [id,value] of [["network_isolate",network.isolate_terminals===true],["show_results",network.show_results!==false],["auto_titles",network.auto_titles!==false],["screen_digests",network.screen_digests===true],["share_network",network.share_network===true]])if(!$(id).disabled)$(id).checked=value;
  $("network_bind").textContent="http://"+network.bind_host+":"+network.bind_port+(network.lan_address?" · http://"+network.lan_address+":"+network.bind_port:"");
  $("network_browser").textContent=location.origin;
  const count=data.decks.length;
  $("deck_summary").textContent=count?tr("Подключено: {0}",[count]):tr("Пока не подключены");
  $("deck_summary").className="card-status "+(count?"ok":"idle");
  $("network_isolate_row").hidden=$("network_isolate_hint").hidden=!count;
  $("share_network_row").hidden=$("share_network_hint").hidden=!count;
  if($("settings_dlg").open){loadContainers();loadLan();loadNear();loadTunnels()}else renderContainers();
  renderDeckDiscovery(data.discovery);
  if(editorInUse($("deck_editor")))return;
  const rows=data.decks.map(deck=>{
    const row=hubRow({title:deck.name,meta:deckAddresses(deck,tr)+(deck.link===0?" · "+tr("связь через интернет сейчас не установлена"):""),status:"…",
      actions:[deck.id===selectedDeck?el("span","card-meta",tr("открыт")):labelledButton(tr("Открыть"),"",()=>switchDeck(deck.id),deck.name),
        moreMenu([[tr("Изменить"),()=>editDeck(deck)],
          ...(deckHasLink(deck)?[]:[[tr("Связать без Tailscale"),()=>linkDeck(deck)]]),
          [here.found===deck.id?tr("Это не этот компьютер"):tr("Браузер открыт на этом компьютере"),()=>{setManualHere(here.found===deck.id?null:deck.id);loadDeckSettings();renderSessionContainers();renderTitle();if(projectTab==="files"&&files.listing)renderFiles()}],
          [tr("Отключить"),()=>removeDeck(deck),true]],deck.name)]});
    row.querySelector(".card-status").dataset.deckVersion=deck.id;row.dataset.card="deck:"+deck.id;return row;
  });
  $("deck_connections").replaceChildren(...placeEditor(rows,"deck:"+$("deck_id").value,$("deck_editor")));
}
function editDeck(deck={}){
  // A computer found on two networks is connected with both addresses; an edited one keeps its own.
  deckExtraUrls=deck.id?null:deck.urls||null;
  $("deck_id").value=deck.id||"";$("deck_name").value=deck.name||"";$("deck_url").value=deck.url||"";syncDeckLanHint();$("deck_username").value=deck.username||"";$("deck_password").value="";
  $("deck_editor_title").textContent=deck.id?tr("Изменить · {0}",[deck.name]):tr("Подключить другой DeckAway");
  $("deck_save").textContent=deck.id?tr("Сохранить"):tr("Подключить");
  $("deck_editor").hidden=false;snapshotEditor($("deck_editor"));
  for(const hidden of $("deck_connections").querySelectorAll(".hub-row[hidden]"))hidden.hidden=false;  // Another computer's row.
  const row=deck.id&&$("deck_connections").querySelector(`[data-card="deck:${deck.id}"]`);
  if(row){row.hidden=true;row.after($("deck_editor"))}else $("deck_connections").prepend($("deck_editor"));
  $("deck_editor").scrollIntoView({block:"nearest"});
  if(!isMobile()&&lastPointer!=="touch")$(deck.url?"deck_username":"deck_name").focus({preventScroll:true});
}
let deckExtraUrls=null;
function syncDeckLanHint(){
  let host="";try{host=new URL($("deck_url").value.trim()).hostname}catch(e){}
  $("deck_lan_hint").hidden=!isLanHost(host);
}
function closeDeckEditor(){
  const key=$("deck_id").value;
  $("deck_editor").hidden=true;$("deck_password").value="";$("deck_id").value="";$("deck_url").value="";
  for(const row of $("deck_connections").querySelectorAll(".hub-row[hidden]"))row.hidden=false;
  // The editor lives in the section, not inside a row that the next render replaces.
  $("hub_computers").append($("deck_editor"));
  if(key)focusCard("deck:"+key);
}
async function saveDeck(){
  const button=$("deck_save");button.disabled=true;
  try{await gatewayApi("/api/decks_save",{id:$("deck_id").value||undefined,name:$("deck_name").value.trim(),url:$("deck_url").value.trim(),urls:deckExtraUrls?deckExtraUrls.filter(u=>u!==$("deck_url").value.trim()):undefined,username:$("deck_username").value.trim(),password:$("deck_password").value});closeDeckEditor();await loadDeckSettings();toast(tr("DeckAway подключён"),"success")}
  catch(e){$("deck_password").value="";toast(e.message)}finally{button.disabled=false}
}
async function removeDeck(deck){
  if(!await confirmAction(tr("Отключить «{0}»?",[deck.name]),{text:tr("Сессии на нём продолжат работать; сохранённый пароль будет удалён с этого сервера."),confirm:tr("Отключить"),danger:true}))return;
  try{await gatewayApi("/api/decks_remove",{id:deck.id});if(deck.id===selectedDeck)switchDeck("");else await loadDeckSettings()}catch(e){toast(e.message)}
}
function renderDeckDiscovery(discovery){
  $("deck_discover").disabled=discovery.phase==="running";
  $("deck_discovery_status").textContent=discovery.error||tr(discovery.phase==="running"?"Поиск…":discovery.phase==="done"?"Поиск завершён":"");
  $("deck_discovery_results").replaceChildren(...(discovery.results||[]).map(found=>{
    // The same machine may be connected under another name; the address tells them apart.
    const known=deckDirectory.decks.find(d=>deckAddress(d.url)===deckAddress(found.url));
    if(!known)return hubRow({title:found.name,meta:deckAddresses(found,tr),actions:[labelledButton(tr("Подключить"),"",()=>editDeck(found),found.name)]});
    const status=known.name===found.name?tr("Подключено"):tr("Подключено как «{0}»",[known.name]);
    return hubRow({title:found.name,meta:found.url,status,tone:"ok",
      actions:[known.id===selectedDeck?el("span","card-meta",tr("открыт")):labelledButton(tr("Открыть"),"",()=>switchDeck(known.id),known.name)]});
  }));
  clearInterval(deckTimer);
  if(discovery.phase==="running")deckTimer=setInterval(async()=>{if(document.hidden||!$("settings_dlg").open)return;try{const data=await gatewayApi("/api/decks");renderDeckDiscovery(data.discovery)}catch(e){toast(e.message);clearInterval(deckTimer)}},2000);
}
function deckAddress(url){try{const u=new URL(url);return u.hostname+":"+(u.port||"80")}catch(e){return String(url)}}
async function discoverDecks(){
  try{const result=await gatewayApi("/api/decks_discover",{port:Number($("deck_port").value)});renderDeckDiscovery(result.discovery)}catch(e){toast(e.message)}
}
// fields: the name and public address to save; the isolation switch saves alone with the stored ones.
async function saveNetworkSettings(isolate,fields){
  const changed=isolate!==(deckDirectory.network?.isolate_terminals===true);
  await gatewayApi("/api/network_save",{...fields,isolate_terminals:isolate});
  // Open terminal frames were loaded under the previous mode; reopen them under the new one.
  if(changed&&selectedDeck)for(const frame of frames.values())frame.src=frame.src;
  await loadDeckSettings();
}
async function saveNetwork(){
  const button=$("network_save");button.disabled=true;
  try{await saveNetworkSettings($("network_isolate").checked,{name:$("network_name").value.trim(),public_url:$("network_public_url").value.trim()});toast(tr("Настройки сохранены"),"success")}catch(e){toast(e.message)}finally{button.disabled=false}
}
async function saveIsolation(){
  const input=$("network_isolate");input.disabled=true;
  const stored=deckDirectory.network||{};
  try{await saveNetworkSettings(input.checked,{name:stored.name||deckDirectory.name,public_url:stored.public_url||""});toast(tr("Настройки сохранены"),"success")}catch(e){input.checked=!input.checked;toast(e.message)}finally{input.disabled=false}
}
async function saveShowResults(){
  const input=$("show_results");input.disabled=true;
  const stored=deckDirectory.network||{};
  try{await saveNetworkSettings(stored.isolate_terminals===true,{name:stored.name||deckDirectory.name,public_url:stored.public_url||"",show_results:input.checked});toast(tr("Настройки сохранены"),"success")}catch(e){input.checked=!input.checked;toast(e.message)}finally{input.disabled=false}
}
async function saveAutoTitles(){
  const input=$("auto_titles");input.disabled=true;
  const stored=deckDirectory.network||{};
  try{await saveNetworkSettings(stored.isolate_terminals===true,{name:stored.name||deckDirectory.name,public_url:stored.public_url||"",auto_titles:input.checked});toast(tr("Настройки сохранены"),"success");loadSessions()}catch(e){input.checked=!input.checked;toast(e.message)}finally{input.disabled=false}
}

async function saveShareNetwork(){
  const input=$("share_network");input.disabled=true;
  const stored=deckDirectory.network||{};
  try{
    await saveNetworkSettings(stored.isolate_terminals===true,{name:stored.name||deckDirectory.name,public_url:stored.public_url||"",share_network:input.checked});
    toast(input.checked?tr("Компьютеры получают подключения друг к другу; через минуту обновите их панели"):tr("Настройки сохранены"),"success");
  }catch(e){input.checked=!input.checked;toast(e.message)}finally{input.disabled=false}
}

async function saveScreenDigests(){
  const input=$("screen_digests");input.disabled=true;
  const stored=deckDirectory.network||{};
  try{await saveNetworkSettings(stored.isolate_terminals===true,{name:stored.name||deckDirectory.name,public_url:stored.public_url||"",screen_digests:input.checked});toast(tr("Настройки сохранены"),"success");loadBoard()}catch(e){input.checked=!input.checked;toast(e.message)}finally{input.disabled=false}
}

if(typeof module!=="undefined")module.exports={lmMetrics,deckAddress,saveShowResults,saveAutoTitles,saveScreenDigests};
