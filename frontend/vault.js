// Secrets agents use by name (integrations/vault.py). Settings keep each computer's names; a value is typed
// once and never shown again. An agent's request is a decision with the key "secret.<NAME>": its card offers the
// computers that have the name (the gateway copies the value panel to panel, never through this page) or a
// field to paste it.
const vault={names:new Map(),at:new Map(),pending:new Map()};
const VAULT_FRESH=60*1000,SECRET_PREFIX="secret.";

const secretName=item=>typeof item.key==="string"&&item.key.startsWith(SECRET_PREFIX)?item.key.slice(SECRET_PREFIX.length):"";
function vaultNames(deck,now=false){
  if(!now&&Date.now()-(vault.at.get(deck)||0)<VAULT_FRESH)return Promise.resolve(vault.names.get(deck)||[]);
  if(vault.pending.has(deck))return vault.pending.get(deck);
  const asked=gatewayApi(instancePath(deck,"/api/vault")).then(data=>{
    const names=(data.names||[]).map(item=>item.name);
    vault.names.set(deck,names);vault.at.set(deck,Date.now());return names;
  }).catch(()=>vault.names.get(deck)||[]).finally(()=>vault.pending.delete(deck));
  vault.pending.set(deck,asked);
  return asked;
}

// Settings: the names on every computer, the one chosen in the page first; a name can be copied to the others.
async function loadVault(){
  const list=$("vault_list");if(!list)return;
  try{
    const data=await api("/api/vault");
    vault.names.set(selectedDeck||"",(data.names||[]).map(item=>item.name));vault.at.set(selectedDeck||"",Date.now());
    const others=decisionDecks().filter(deck=>deck!==(selectedDeck||""));
    const held=new Map(await Promise.all(others.map(async deck=>[deck,await vaultNames(deck,true)])));
    renderVault(data.names||[],held);$("vault_status").textContent="";
  }catch(e){if(e.message!==STALE)$("vault_status").textContent=e.message}
}
function renderVault(names,held=new Map()){
  const list=$("vault_list"),here=selectedDeck||"";
  const all=[...new Set([...names.map(item=>item.name),...[...held.values()].flat()])].sort();
  if(!all.length){list.replaceChildren(el("p","hint",tr("Секретов на этом компьютере пока нет.")));return}
  const updated=new Map(names.map(item=>[item.name,item.updated]));
  list.replaceChildren(...all.map(name=>{
    const holders=[...(updated.has(name)?[here]:[]),...[...held].filter(([,list])=>list.includes(name)).map(([deck])=>deck)];
    const missing=[here,...held.keys()].filter(deck=>!holders.includes(deck));
    const where=el("div","skill-where",...[here,...held.keys()].map(deck=>
      el("span","skill-chip "+(holders.includes(deck)?"same":"missing"),`${decisionDeckName(deck)||tr("этого сервера")} ${holders.includes(deck)?"✓":"—"}`)));
    const when=updated.get(name)?new Date(updated.get(name)*1000).toLocaleDateString(I18N.language):"";
    const row=el("div","vault-row",el("code","",name),el("span","vault-when",when));
    if(missing.length){
      const copy=el("button","btn-secondary",tr("На все компьютеры"));copy.type="button";
      copy.onclick=()=>copySecret(name,holders[0],missing);row.append(copy);
    }
    if(updated.has(name)){
      const remove=el("button","btn-secondary",tr("Удалить"));remove.type="button";
      remove.setAttribute("aria-label",tr("Удалить секрет {0}",[name]));
      remove.onclick=()=>removeSecret(name);row.append(remove);
    }
    return el("div","vault-item",row,where);
  }));
}
async function copySecret(name,source,decks){
  try{
    const {done}=await gatewayApi("/api/vault_copy",{name,source,decks});
    const failed=Object.entries(done||{}).filter(([,r])=>r!=="ok");
    if(failed.length)toast(failed.map(([deck,r])=>`${decisionDeckName(deck)||tr("этого сервера")}: ${r}`).join("; "));
    else toast(tr("Секрет {0} скопирован",[name]),"success");
  }catch(e){if(e.message!==STALE)toast(e.message)}
  finally{for(const deck of decks)vault.at.delete(deck);loadVault()}
}
async function saveSecret(){
  const name=$("vault_name").value.trim(),value=$("vault_value").value;
  if(!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)){toast(tr("Имя: латинские буквы, цифры и _, не с цифры (как переменная окружения)"));return}
  if(!value){toast(tr("Введите значение"));return}
  try{
    const data=await api("/api/vault_set",{name,value});
    $("vault_name").value="";$("vault_value").value="";
    toast(tr("Секрет {0} сохранён",[name]),"success");loadVault();
  }catch(e){if(e.message!==STALE)toast(e.message)}
}
async function removeSecret(name){
  if(!await confirmAction(tr("Удалить секрет {0}?",[name]),{text:tr("Агенты на этом компьютере больше не смогут его взять."),confirm:tr("Удалить")}))return;
  try{await api("/api/vault_remove",{name});loadVault()}
  catch(e){if(e.message!==STALE)toast(e.message)}
}

// The Questions tab: what a card asking for a secret offers instead of an answer field.
function secretActions(item){
  const name=secretName(item),box=el("div","dec-secret"),from=el("div","dec-options");
  from.append(el("span","hint",tr("Ищу {0} на компьютерах…",[name])));
  const others=decisionDecks().filter(deck=>deck!==item.deck);
  Promise.all(others.map(deck=>vaultNames(deck).then(names=>names.includes(name)?deck:null))).then(found=>{
    const holders=found.filter(deck=>deck!==null);
    from.replaceChildren(...(holders.length?holders.map(deck=>{
      const take=el("button","dec-option",tr("Взять с {0}",[decisionDeckName(deck)||tr("этого сервера")]));take.type="button";
      take.onclick=()=>grantSecret(item,{source:deck});
      return take;
    }):[el("span","hint",tr("{0} нет на других компьютерах: вставьте значение",[name]))]));
  });
  const value=document.createElement("input");
  value.type="password";value.autocomplete="off";value.placeholder=tr("Значение {0}",[name]);
  value.setAttribute("aria-label",tr("Значение {0}",[name]));
  const give=el("button","dec-send",tr("Дать"));give.type="button";
  give.onclick=()=>{if(value.value)grantSecret(item,{value:value.value});else value.focus()};
  value.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();give.click()}};
  const deny=el("button","dec-dismiss",tr("Не давать"));deny.type="button";deny.onclick=()=>dismissDecision(item);
  box.append(from,el("div","dec-field",value),el("div","dec-actions",deny,give));
  return box;
}
async function grantSecret(item,{source="",value=""}){
  const name=secretName(item);
  try{
    // Always the gateway's own action: it reaches both computers, the page reaches neither value.
    await gatewayApi("/api/vault_grant",{deck:item.deck,id:item.id,name,source,value});
    vault.at.delete(item.deck);
    markDecisionsLocally([item],()=>({status:"sent",answer:tr("Секрет {0} выдан",[name]),sent:Date.now()/1000}));
    toast(tr("Секрет {0} выдан. Агент получит сообщение, когда сессия освободится",[name]),true);
  }catch(e){await decisionRefused(e,[decisionRef(item)])}
  finally{refreshDecisionDeck(item.deck,true)}
}

if(typeof module!=="undefined")module.exports={secretName};
