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
  return !row.shared||skillHash(item)===row.shared.hash?"same":"other";
}

function renderSkills(){
  const list=$("skills_list"),rows=skillRows();
  const offline=[...skillsView.decks].filter(([,items])=>items===null).map(([deck])=>deckLabel(deck));
  $("skills_status").textContent=offline.length?tr("Не ответили: {0}",[offline.join(", ")]):"";
  if(!rows.length){list.replaceChildren(el("p","hint",tr("Своих скиллов на компьютерах пока нет.")));return}
  list.replaceChildren(...rows.map(skillRow));
}

function skillRow(row){
  const where=el("div","skill-where");
  where.append(el("span","skill-chip "+(row.shared?"same":"missing"),row.shared?tr("Общий"):tr("Не общий")));
  for(const [deck,items] of skillsView.decks){
    if(items===null)continue;
    const state=skillState(row,deck),mark={same:"✓",other:"≠",missing:"—",error:"!"}[state];
    const chip=el(row.shared&&state!=="same"?"button":"span","skill-chip "+state,`${deckLabel(deck)} ${mark}`);
    if(chip.tagName==="BUTTON"){chip.type="button";chip.title=tr("Поставить общий на {0}",[deckLabel(deck)]);chip.onclick=()=>installSkill(row,[deck])}
    else if(state==="error")chip.title=row.on.get(deck).error;
    where.append(chip);
  }
  const box=el("div","skill-row",el("div","skill-head",el("code","",row.name),el("span","hint",row.description)),where);
  if(row.settings.length)box.append(el("p","hint",tr("Файлы с ключами: {0}",[row.settings.map(p=>"~/"+p).join(", ")])));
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
function shareSkill(row,deck){
  return skillAction(async()=>{
    await gatewayApi("/api/skills_share",{deck,name:row.name,from:deckLabel(deck)});
    toast(tr("Скилл {0} теперь общий",[row.name]),"success");
  });
}
async function installSkill(row,decks){
  const replaced=decks.filter(deck=>skillState(row,deck)==="other").map(deckLabel);
  const text=tr("Скилл ставится всем агентам на компьютере вместе с файлами ключей. Заменённое уходит в ~/.config/cc-panel/skill-trash, ничего не удаляется.");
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
