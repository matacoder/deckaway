// Every agent the panel can start, once: how it is called, drawn and stopped from asking, and which of its own
// commands sit behind "more". Agents marked `cli` are only a program in a terminal (integrations/agents.py
// describes the same ones for the server); the others have their own cards and model sources.
// Bundled before app.js; nothing here runs at load time.
const FORGETS="Агент забудет весь разговор этой сессии.";
const AGENT_LIST=[
  {id:"claude",label:"Claude",glyph:"✻",skip:"--dangerously-skip-permissions",compact:"/compact",fresh:"/clear"},
  {id:"codex",label:"Codex",glyph:"◎",skip:"--dangerously-bypass-approvals-and-sandbox",compact:"/compact",fresh:"/new"},
  {id:"antigravity",label:"Antigravity CLI",glyph:"▲",skip:"--dangerously-skip-permissions",compact:"/compact",fresh:"/clear",cli:true,main:true,short:"Antigravity",
    hint:"Для аккаунта Google с подпиской Google AI. «Войти» запускает Antigravity в терминале: откройте ссылку, которую он покажет, войдите в Google и вставьте полученный код обратно в терминал. После перезапуска продолжает последний разговор в папке."},
  {id:"claude-kimi",label:"Claude · Kimi",glyph:"✻",skip:"--dangerously-skip-permissions",compact:"/compact",fresh:"/clear",hidden:true},
  {id:"claude-provider",label:"Claude",glyph:"✻",skip:"--dangerously-skip-permissions",compact:"/compact",fresh:"/clear",hidden:true},
  {id:"kimi",label:"Kimi Code",glyph:"◈",skip:"--auto"},
  {id:"cursor",label:"Cursor",glyph:"❖",skip:"--force",compact:"/summarize",fresh:"/clear",cli:true,
    hint:"Нужна подписка Cursor: «Войти» открывает вход в браузере."},
  {id:"copilot",label:"GitHub Copilot",glyph:"◉",skip:"--allow-all",compact:"/compact",fresh:"/new",cli:true,short:"Copilot",
    hint:"Использует вход GitHub CLI, если он есть; иначе — «Войти»."},
  {id:"opencode",label:"OpenCode",glyph:"▣",skip:"--auto",compact:"/compact",fresh:"/new",cli:true,always:true,
    hint:"Работает без аккаунта на бесплатной модели; «Войти» подключает ваших провайдеров. После перезапуска продолжает последний разговор в папке."},
  {id:"qwen",label:"Qwen Code",glyph:"⬢",skip:"--yolo",compact:"/compress",fresh:"/clear",cli:true,
    hint:"Ключ и модель выбираются в самом Qwen Code: команды /auth и /model."},
  {id:"pi",label:"Pi",glyph:"π",skip:""},
  {id:"shell",label:"Терминал",glyph:"$",translate:true}];
// The agent's own commands behind "more"; the one that drops the conversation asks first. Pure for tests.
function agentCommands(agent){
  const spec=AGENT_LIST.find(a=>a.id===agent);
  if(!spec||!spec.compact)return [];
  return [{label:spec.compact,text:spec.compact,compact:true},{label:spec.fresh,text:spec.fresh,confirm:FORGETS}];
}
// What the new session dialog offers: the built-in agents and the main ones (`main`, beside Claude and Codex)
// always, another terminal-only one once it is installed. Pure for tests.
function pickableAgents(status){
  return AGENT_LIST.filter(a=>!a.hidden&&(!a.cli||a.main||status?.[a.id]?.installed));
}
const CONTROLLER="controller";
function renderAgentPicker(){
  // The agent chosen on another computer may not be installed on this one: nothing would be highlighted.
  if(newAgent!==CONTROLLER&&!pickableAgents(lastAg).some(a=>a.id===newAgent)){pickAgent("claude");return}
  const tile=(id,icon,label,title)=>{
    const button=el("button","",icon,el("span","",label));button.title=title;
    button.type="button";button.dataset.a=id;button.onclick=()=>pickAgent(id);button.classList.toggle("on",id===newAgent);
    return button;
  };
  // Beside the agents, though it is none: it leads a project and gives the work to them.
  const buttons=[tile(CONTROLLER,el("span","ag",svgIcon("layers")),tr("Контроллер"),tr("Контроллер")),
    ...pickableAgents(lastAg).map(a=>tile(a.id,agentIcon({agent:a.id}),a.short||AGENTS[a.id].label,AGENTS[a.id].label))];
  if(buttons.map(b=>b.dataset.a).join()!==[...$("agsel").children].map(b=>b.dataset.a).join())$("agsel").replaceChildren(...buttons);
}
// A terminal-only agent in Settings: install, sign in, update, and one line on where its key lives.
function cliAgentCard(spec){
  const state=lastAg[spec.id]||{},card=agentCard(spec.id,tr("Установлен"));
  // The line on signing in is for an agent that still needs it; a working one does not repeat it.
  if(spec.hint&&!(state.installed&&state.logged_in&&!spec.always))card.append(el("p","hint",tr(spec.hint)));
  return card;
}

// Readiness is advisory: an older computer may not report its agents yet.
function newAgentReadiness(agent,status,source){
  if(agent==="shell")return {text:"Готов к запуску"};
  const state=status[agent];
  if(!state)return {text:"Готовность агента ещё не проверена",section:"agents",step:"Проверить агента"};
  if(!state.installed)return {text:"Агент не установлен",section:"agents",step:"Установить"};
  if(agent==="pi"&&!source)return {text:"Для Pi подключите локальную модель",section:"models",step:"Настроить модели"};
  if(agent==="kimi"&&!status.kimi_config?.configured)return {text:"Сохраните ключ Kimi в настройках",section:"agents",step:"Настроить"};
  if(!["pi","opencode"].includes(agent)&&!(agent==="claude"&&source&&source.kind!=="default")&&!state.logged_in)
    return {text:"Агенту нужен вход",section:"agents",step:"Войти"};
  return {text:"Готов к запуску"};
}
function renderNewAgentReadiness(){
  const box=$("n_readiness"),step=$("n_agent_step");
  const selected=$("n_source").selectedOptions[0];
  const source=selected?.value?JSON.parse(selected.value):null;
  const unavailable=selected?.disabled&&(lmData.profiles||[]).some(p=>p.id===source?.profile&&p.paired_model)?
    "Проверьте модель на подключённом компьютере":"Запустите установленную модель";
  if((windowsOffered()||nativeWindows())&&newRuntime==="windows"){
    const status=windowsState.status||{};
    if(!status.ready||!WINDOWS_AGENTS.includes(newAgent)){box.hidden=true;return}
    box.hidden=false;
    if(newAgent==="shell"){$("n_agent_status").textContent=tr("Готов к запуску");step.hidden=true;return}
    const installed=(status.agents||[]).includes(newAgent);
    if(!installed){
      $("n_agent_status").textContent=tr("Агент не установлен в Windows");
      step.hidden=false;step.textContent=tr("Установить в Windows");
      step.onclick=()=>{$("dlg").close();agentAction("install",newAgent,"windows")};
      return;
    }
    if(selected?.disabled||newAgent==="pi"&&!source){
      $("n_agent_status").textContent=tr(selected?.disabled?unavailable:"Для Pi подключите локальную модель");
      step.hidden=false;step.textContent=tr("Настроить модели");step.onclick=configureSource;
      return;
    }
    if(source?.kind!=="lmstudio"&&newAgent!=="pi"&&status.signed_in&&status.signed_in[newAgent]===false){
      $("n_agent_status").textContent=tr("Агенту нужен вход");
      step.hidden=false;step.textContent=tr("Войти в Windows");
      step.onclick=()=>{$("dlg").close();agentAction("login",newAgent,"windows")};
      return;
    }
    $("n_agent_status").textContent=tr("Готов к запуску");step.hidden=true;
    return;
  }
  box.hidden=false;
  const ready=selected?.disabled?{text:unavailable,section:"models",step:"Настроить модели"}:newAgentReadiness(newAgent,lastAg,source);
  $("n_agent_status").textContent=tr(ready.text);
  step.hidden=!ready.section;step.textContent=ready.step?tr(ready.step):"";
  step.onclick=()=>{returnToNew=true;$("dlg").close();openSettings(ready.section)};
}

if(typeof module!=="undefined")module.exports={AGENT_LIST,agentCommands,pickableAgents};
