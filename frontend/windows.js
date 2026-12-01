// Agents in Windows itself, on a computer where DeckAway runs in WSL: whether that computer can start them, the
// choice in the new-session dialog, installing/signing in Windows agents and moving a session to the other side.
// Bundled before app.js.
const windowsState={deck:null,status:null,at:0};
const WINDOWS_AGENTS=["claude","codex","antigravity","pi","shell"];
const WINDOWS_INSTALLABLE=["claude","codex","antigravity","pi"];
let newRuntime="wsl";
function nativeWindows(){return Boolean(currentHost?.platform==="windows"||windowsState.deck===(selectedDeck||"")&&windowsState.status?.native)}
function savedRuntime(){
  if(nativeWindows())return "windows";
  try{const v=deckLocalStorage.getItem("cc.runtime");if(v==="windows"||v==="wsl")return v}catch(e){}
  return "windows";
}
function mntToWindowsPath(path){
  const drive=/^\/mnt\/([a-z])(\/.*)?$/i.exec(path||"");
  return drive?drive[1].toUpperCase()+":"+(drive[2]||"\\").replace(/\//g,"\\"):/^[a-z]:[\\/]/i.test(path||"")?path.replace(/\//g,"\\"):"";
}
function sessionDisplayPath(session){
  const raw=session?.path||"";
  if(session?.runtime==="windows")return mntToWindowsPath(raw)||raw;
  return raw.replace(/^\/(?:home|Users)\/[^/]+/,"~");
}
function sessionShortPath(session){
  const raw=session?.path||"";
  if(session?.runtime==="windows"){
    const win=mntToWindowsPath(raw)||raw;
    return win.replace(/^([A-Za-z]:)\\Users\\[^\\]+\\(?:dev|projects)\\/i,"$1\\…\\").replace(/\.worktrees\\/,"⎇ ");
  }
  return raw.replace(/^.*\/(?:projects|dev)\//,"~/").replace(/^\/(?:home|Users)\/[^/]+/,"~").replace(/\.worktrees\//,"⎇ ");
}
function sessionRuntimeTag(session,host){
  if(session?.runtime==="windows")return "Windows";
  if(host?.wsl)return "WSL";
  return "";
}
function sessionWhereTooltip(session,computer,host,translate){
  const parts=[];
  if(computer)parts.push(computer);
  if(session?.runtime==="windows")parts.push("Windows (PowerShell)");
  else if(host?.wsl)parts.push("Linux (WSL)");
  const path=sessionDisplayPath(session);
  if(path)parts.push(path);
  return parts.join(" · ")||session?.name||"";
}
async function loadWindowsFolders(){
  const deck=selectedDeck||"";
  try{
    const data=await api("/api/projects?runtime=windows");
    if((selectedDeck||"")===deck)setWindowsFolders(data,deck);
  }catch(e){if((selectedDeck||"")===deck&&e.message!==STALE){windowsFolders.deck=deck;windowsFolders.error=e.message;renderProjectFolders()}}
}
// Asked when the dialog or settings open, never on a timer: the computer starts PowerShell to answer.
async function ensureWindows(again=false){
  const deck=selectedDeck||"";
  if(windowsState.deck!==deck){
    Object.assign(windowsState,{deck,status:null,at:0});
    if(typeof windowsFolders!=="undefined")Object.assign(windowsFolders,{deck:null,list:[],root:""});
  }
  if(!again&&windowsState.status?.ready&&Date.now()-windowsState.at<300000){
    if(windowsFolders.deck!==deck)loadWindowsFolders();
    return windowsState.status;
  }
  windowsState.at=Date.now();
  try{const data=await api("/api/windows_status",again?{again:true}:{});if((selectedDeck||"")===deck)windowsState.status=data.windows||null}
  catch(e){windowsState.at=0}
  if(windowsState.deck===deck&&windowsState.status?.available&&!newPreset){
    const preferred=savedRuntime();
    if(preferred==="windows"&&newRuntime!=="windows")newRuntime="windows";
  }
  if(windowsState.deck===deck&&windowsState.status?.ready)loadWindowsFolders();
  renderNewRuntime();renderSessionMove();renderProjectFolders();
  if($("settings_dlg")?.open){renderAgentCards();syncWindowsDirectoryField()}
  return windowsState.status;
}
const windowsOffered=()=>windowsState.deck===(selectedDeck||"")&&Boolean(windowsState.status?.available);
// C:\Users\me\dev (or the configured Windows projects directory).
function windowsRoot(){
  const status=windowsState.status;
  if(status?.projects_dir)return status.projects_dir.replace(/\\$/,"");
  const home=status?.windows_home;
  return home?home.replace(/\\$/,"")+"\\dev":"";
}
// C:\Users\me\dev\<name>: the field's suggestion, and what is used when it is left empty.
function windowsFolder(name){
  const root=windowsRoot();
  return root?root+"\\"+(name||"project"):"";
}
function pickRuntime(value,remember=true){
  newRuntime=value;
  if(remember)try{deckLocalStorage.setItem("cc.runtime",value)}catch(e){}
  if(value==="windows"&&windowsState.status?.ready&&windowsFolders.deck!==(selectedDeck||""))loadWindowsFolders();
  renderNewRuntime();renderProjectFolders();
}
function renderNewRuntime(){
  const offered=windowsOffered()||nativeWindows(),win=offered&&newRuntime==="windows",status=windowsState.status||{};
  $("n_runtime").hidden=nativeWindows();
  $("n_runtime_label").hidden=nativeWindows();
  $("n_runtime_row").hidden=!offered;
  for(const b of $("n_runtime").children){const on=b.dataset.runtime===(win?"windows":"wsl");b.classList.toggle("on",on);b.setAttribute("aria-pressed",String(on))}
  $("dlg").classList.toggle("windows-run",win);
  $("n_winpath").placeholder=windowsFolder($("n_name").value.trim());
  const agents=(status.agents||[]).map(a=>AGENTS[a]?.label||a).join(", ");
  $("n_win_hint").textContent=!win?"":!status.ready?tr("Windows-программы не запускаются с этого компьютера: {0}",[status.error||""])
    :!WINDOWS_AGENTS.includes(newAgent)?tr("В Windows запускаются Claude, Codex, Antigravity, Pi и терминал")
    :tr(status.admin?"PowerShell {0}. Установлены в Windows: {1}. Агент работает от имени администратора.":"PowerShell {0}. Установлены в Windows: {1}. Агент работает без прав администратора.",[status.version||"",agents||tr("нет")]);
  $("n_win_hint").classList.toggle("warn",win&&(!status.ready||!WINDOWS_AGENTS.includes(newAgent)));
  renderNewContainers();
  renderSources();
}
// A Windows session keeps a selected local model and its Windows project path.
function newRuntimeFields(){
  if((!windowsOffered()&&!nativeWindows())||newRuntime!=="windows")return {};
  const chosen=$("n_source").value,source=chosen?JSON.parse(chosen):null;
  return {runtime:"windows",windows_path:$("n_winpath").value.trim()||windowsFolder($("n_name").value.trim()),
    source:source?.kind==="lmstudio"?source:undefined,containers:undefined};
}
function syncWindowsDirectoryField(){
  const box=$("win_project_dir_box");if(!box)return;
  const ready=windowsOffered()&&Boolean(windowsState.status?.ready);
  box.hidden=!ready;
  if(ready)syncField($("win_project_directory"),windowsRoot());
}
async function saveWindowsProjectDirectory(){
  const input=$("win_project_directory"),button=$("win_project_directory_save");
  if(!input||!button)return;
  button.disabled=true;
  try{
    const data=await api("/api/windows_project_directory",{directory:input.value});
    input.value=data.directory;
    if(windowsState.status)windowsState.status.projects_dir=data.directory;
    windowsFolders.deck=null;
    loadWindowsFolders();renderNewRuntime();
    toast(tr("Папка проектов сохранена"),"success");
  }catch(e){toast(e.message)}finally{button.disabled=false}
}
function renderSessionMove(){
  const s=cur(),item=$("s_move");
  item.hidden=!s||nativeWindows()||!windowsOffered()||isLocal(s)||!WINDOWS_AGENTS.includes(agentOf(s));
  if(!item.hidden)$("s_move_label").textContent=tr(s.runtime==="windows"?"Перенести в Linux (WSL)":"Перенести в Windows");
}
function openMove(){
  const s=cur();if(!s)return;
  if(s.runtime==="windows")return moveSession(s.name,"wsl");
  const translated=mntToWindowsPath(s.path);
  $("move_path").value=translated||windowsFolder(s.group&&s.group!=="другое"?s.group:s.name);
  $("move_dlg").dataset.session=s.name;$("move_dlg").showModal();
}
async function moveSession(name,runtime,windowsPath){
  if(runtime==="wsl"&&!await confirmAction(tr("Перенести в Linux (WSL)?"),{text:tr("Агент начнёт новый разговор: история не переносится, он получит краткое резюме этой сессии. Эта сессия останется как есть.")}))return;
  const done=await post("/api/session_move",{name,runtime,windows_path:windowsPath});
  if(!done)return;
  if($("move_dlg").open)$("move_dlg").close();
  toast(tr(done.summary?"Новая сессия получит резюме, когда агент будет готов":"Резюме этой сессии ещё нет: расскажите агенту задачу сами"),true);
  select(done.name);
}

if(typeof module!=="undefined")module.exports={WINDOWS_AGENTS,WINDOWS_INSTALLABLE,mntToWindowsPath,sessionDisplayPath,sessionShortPath,sessionRuntimeTag,sessionWhereTooltip,windowsRoot,windowsFolder,windowsState};
