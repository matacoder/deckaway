// The owner's agent skills on every computer (integrations/skill_share.py): which computer has which, one shared
// copy kept on the gateway, and installing it anywhere together with the settings files holding its keys. The page
// sees names, hashes and paths only; contents go computer to computer through the gateway.
const skillsView={shared:[],decks:new Map(),busy:false};

async function loadSkills(){
  const list=$("skills_list");if(!list)return;
  const decks=decisionDecks();
  const [shared,...each]=await Promise.allSettled([gatewayApi("/api/skills_shared"),
    ...decks.map(deck=>gatewayApi(instancePath(deck,"/api/skills")))]);
  skillsView.shared=shared.status==="fulfilled"?shared.value.skills||[]:[];
  skillsView.decks=new Map(decks.map((deck,i)=>[deck,each[i].status==="fulfilled"?each[i].value.skills||[]:null]));
  renderSkills();
}

// One row per skill name: the shared copy first, then each computer's own; DeckAway's own skills are left out.
function skillRows(){
  const rows=new Map();
  const row=name=>rows.get(name)||rows.set(name,{name,shared:null,on:new Map(),description:"",settings:[]}).get(name);
  for(const item of skillsView.shared)Object.assign(row(item.name),{shared:item,description:item.description,settings:item.settings});
  for(const [deck,items] of skillsView.decks)for(const item of items||[]){
    if(item.bundled)continue;
    const r=row(item.name);r.on.set(deck,item);
    if(!r.description)r.description=item.description||"";
    if(!r.settings.length)r.settings=item.settings||[];
  }
  return [...rows.values()].sort((a,b)=>a.name.localeCompare(b.name));
}
const skillHash=item=>(item.hashes||[])[0]||"";
const deckLabel=deck=>decisionDeckName(deck)||tr("этого сервера");

function skillState(row,deck){
  const item=row.on.get(deck);
  if(!item)return "missing";
  if(item.error)return "error";
  // Every agent folder must hold the shared copy: on WSL a Windows profile without it adds an empty hash.
  if(row.shared&&(item.hashes||[]).some(hash=>hash!==row.shared.hash))return "other";
  return keysMissing(row,deck).length?"nokeys":"same";
}
// Key files of the shared copy this computer does not have (the skill there names only files that exist).
function keysMissing(row,deck){
  const have=new Set(row.on.get(deck)?.settings||[]);
  return (row.shared?.settings||[]).filter(path=>!have.has(path));
}
const keyList=row=>row.settings.map(p=>"~/"+p).join(", ");

function renderSkills(){
  const list=$("skills_list"),rows=skillRows();
  const offline=[...skillsView.decks].filter(([,items])=>items===null).map(([deck])=>deckLabel(deck));
  $("skills_status").textContent=offline.length?tr("Не ответили: {0}",[offline.join(", ")]):"";
  if(!rows.length){list.replaceChildren(el("p","hint",tr("Своих скиллов на компьютерах пока нет.")));return}
  list.replaceChildren(...rows.map(skillRow));
}

function skillRow(row){
  const where=el("div","skill-where");
  const keys=row.settings.length>0;
  where.append(el("span","skill-chip "+(row.shared?"same":"missing"),
    row.shared?(keys?tr("Общий, с ключами"):tr("Общий")):tr("Не общий")));
  for(const [deck,items] of skillsView.decks){
    if(items===null)continue;
    const state=skillState(row,deck),mark={same:"✓",nokeys:tr("✓ без ключей"),other:"≠",missing:"—",error:"!"}[state];
    const chip=el(row.shared&&state!=="same"?"button":"span","skill-chip "+state,`${deckLabel(deck)} ${mark}`);
    if(chip.tagName==="BUTTON"){chip.type="button";chip.title=tr("Поставить общий на {0}",[deckLabel(deck)]);chip.onclick=()=>installSkill(row,[deck])}
    else if(state==="error")chip.title=row.on.get(deck).error;
    where.append(chip);
  }
  const box=el("div","skill-row",el("div","skill-head",el("code","",row.name),el("span","hint",row.description)),where);
  if(keys)box.append(row.shared
    ?el("p","skill-keys",tr("Ключи тоже общие: {0}. Их копия лежит на этом сервере и в его бэкапах и записывается на каждый компьютер, куда ставится скилл.",[keyList(row)]))
    :el("p","hint",tr("Файлы с ключами: {0}. Если сделать скилл общим, они станут общими вместе с ним.",[keyList(row)])));
  box.append(skillButtons(row));
  return box;
}

function skillButtons(row){
  const actions=el("div","dec-options"),button=(text,run)=>{const b=el("button","dec-option",text);b.type="button";b.onclick=run;actions.append(b)};
  const holders=[...row.on].filter(([,item])=>!item.error&&(!row.shared||skillHash(item)!==row.shared.hash)).map(([deck])=>deck);
  for(const deck of holders)button(row.shared?tr("Обновить общий с {0}",[deckLabel(deck)]):tr("Сделать общим с {0}",[deckLabel(deck)]),()=>shareSkill(row,deck));
  if(row.shared){
    const missing=[...skillsView.decks].filter(([deck,items])=>items!==null&&skillState(row,deck)!=="same").map(([deck])=>deck);
    if(missing.length)button(tr("Поставить на все"),()=>installSkill(row,missing));
    button(tr("Убрать из общих"),()=>forgetSkill(row));
  }
  return actions;
}

async function skillAction(run){
  if(skillsView.busy)return;
  skillsView.busy=true;
  try{await run()}catch(e){if(e.message!==STALE)toast(e.message)}
  finally{skillsView.busy=false;loadSkills()}
}
async function shareSkill(row,deck){
  const item=row.on.get(deck),keys=(item.settings||[]).map(p=>"~/"+p).join(", ");
  if(keys&&!await confirmAction(tr("Сделать {0} общим вместе с ключами?",[row.name]),{
    text:tr("Файлы {0} копируются на этот сервер и в его бэкапы, а при установке на другой компьютер записываются туда. Любой агент там сможет ими пользоваться.",[keys]),
    confirm:tr("Сделать общим")}))return;
  return skillAction(async()=>{
    await gatewayApi("/api/skills_share",{deck,name:row.name,from:deckLabel(deck)});
    toast(tr("Скилл {0} теперь общий",[row.name]),"success");
  });
}
async function installSkill(row,decks){
  const replaced=decks.filter(deck=>skillState(row,deck)==="other").map(deckLabel);
  const text=tr("Скилл ставится всем агентам на компьютере вместе с файлами ключей. Заменённое уходит в ~/.config/cc-panel/skill-trash, ничего не удаляется.");
  const keys=row.shared.settings||[];
  if(keys.length&&!replaced.length&&!await confirmAction(tr("Поставить {0} с ключами на {1}?",[row.name,decks.map(deckLabel).join(", ")]),
    {text:tr("Вместе со скиллом туда записываются {0}. Любой агент на этом компьютере сможет ими пользоваться.",[keyList(row)]),confirm:tr("Поставить")}))return;
  if(replaced.length&&!await confirmAction(tr("Заменить {0} на {1}?",[row.name,replaced.join(", ")]),{text,confirm:tr("Заменить")}))return;
  return skillAction(async()=>{
    const {done}=await gatewayApi("/api/skills_install",{name:row.name,decks});
    const failed=Object.entries(done||{}).filter(([,r])=>r.error);
    if(failed.length)toast(failed.map(([deck,r])=>`${deckLabel(deck)}: ${r.error}`).join("; "));
    else toast(tr("Скилл {0} поставлен: {1}",[row.name,decks.map(deckLabel).join(", ")]),"success");
  });
}
async function forgetSkill(row){
  if(!await confirmAction(tr("Убрать {0} из общих?",[row.name]),{text:tr("На компьютерах он останется; общая копия и её место в бэкапе удаляются."),confirm:tr("Убрать")}))return;
  return skillAction(()=>gatewayApi("/api/skills_forget",{name:row.name}));
}

if(typeof module!=="undefined")module.exports={skillRows,skillsView};
