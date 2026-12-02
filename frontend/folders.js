// Folders in the projects directory for the new-session form, most recently worked in first: a folder's name
// is easy to forget, when it was last worked in is not. Bundled before app.js; nothing runs at load time.
const projectFolders={deck:null,list:[],root:"",error:""};
const windowsFolders={deck:null,list:[],root:"",error:""};
function setProjectFolders(data,deck){
  projectFolders.deck=deck;projectFolders.error="";projectFolders.root=data?.root||"";
  // A computer before 1.70 sends names only.
  projectFolders.list=Array.isArray(data?.folders)?data.folders:(data?.projects||[]).map(name=>({name}));
  $("projlist").replaceChildren(...projectFolders.list.map(f=>{const o=document.createElement("option");o.value=f.name;return o}));
  renderProjectFolders();
}
function setWindowsFolders(data,deck){
  windowsFolders.deck=deck;windowsFolders.error="";windowsFolders.root=data?.root||"";
  windowsFolders.list=Array.isArray(data?.folders)?data.folders:(data?.projects||[]).map(name=>({name}));
  renderProjectFolders();
}
// Pure for tests.
function matchFolders(list,query){
  const q=(query||"").trim().toLowerCase();
  return list.filter(f=>!q||f.name.toLowerCase().includes(q)||(f.path&&f.path.toLowerCase().includes(q)));
}
async function loadProjectFolders(){
  const deck=selectedDeck;
  try{const data=await api("/api/projects");if(deck===selectedDeck)setProjectFolders(data,deck)}
  catch(e){if(deck===selectedDeck&&e.message!==STALE){projectFolders.deck=deck;projectFolders.error=e.message;renderProjectFolders()}}
}
function renderProjectFolders(){
  const box=$("n_folders");
  const host=typeof currentHost==="undefined"?null:currentHost;
  const status=typeof windowsState!=="undefined"&&windowsState.deck===(selectedDeck||"")?windowsState.status:null;
  const win=newRuntime==="windows"&&((typeof windowsOffered==="function"&&windowsOffered())||host?.platform==="windows"||(!status&&host?.wsl));
  // A failed Windows probe is explained beside the path field; no folder request is in flight.
  if(win&&status&&!status.ready){box.hidden=true;box.removeAttribute("aria-busy");return}
  const store=win?windowsFolders:projectFolders;
  const pending=store.deck!==(win?(selectedDeck||""):selectedDeck);
  if(pending){store.list=[];store.root="";store.error=""}
  // An empty Windows projects folder is still shown: a missing block reads as a missing feature.
  box.hidden=!win&&!pending&&!store.list.length&&!store.error;
  if(box.hidden)return;
  const list=$("n_folders_list");
  box.setAttribute("aria-busy",String(pending));
  if(pending){
    $("n_folders_state").textContent=tr("Папки проектов");
    if(!list.querySelector(".list-skeleton"))list.replaceChildren(listSkeleton());
    return;
  }
  if(store.error){
    list.replaceChildren(errorWithRetry(store.error,win?loadWindowsFolders:loadProjectFolders));return;
  }
  const root=win?store.root:store.root.replace(/^\/(?:Users|home)\/[^/]+/,"~");
  $("n_folders_state").textContent=root?tr("Папки в {0}",[root]):tr("Папки проектов");
  const chosen=win?$("n_winpath").value.trim().toLowerCase():$("n_proj").value.trim();
  const found=matchFolders(store.list,$("n_folders_q").value).slice(0,100);
  list.replaceChildren(...found.map(f=>{
    const fullPath=win?(f.path||windowsFolder(f.name)):"";
    const selected=win?(Boolean(chosen)&&chosen===fullPath.toLowerCase()):chosen===f.name;
    const label=el("span","rn",f.name);
    if(win&&f.outside&&f.path)label.append(el("span","rp",f.path));
    const row=el("button","repo"+(selected?" sel":""),label);row.type="button";
    if(fullPath)row.title=fullPath;
    if(f.changed)row.append(el("span","rm",relativeTime(f.changed)));
    row.onclick=()=>win?pickWindowsFolder(f):pickProjectFolder(f.name);
    return row;
  }));
  if(!found.length)list.append(el("div","hint",tr(store.list.length?"Ничего не найдено":"Здесь пока нет папок")));
}
function pickProjectFolder(name){
  $("n_proj").value=name;
  // The folder is there already: a repository picked before would have been cloned into it.
  if($("n_git").value){$("n_git").value="";renderAdvanced();if($("gh_list"))renderRepos()}
  if(!$("n_name").value||$("n_name").dataset.auto){$("n_name").value=name.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32);$("n_name").dataset.auto="1"}
  renderProjectFolders();
}
function pickWindowsFolder(folder){
  const fullPath=folder.path||windowsFolder(folder.name);
  $("n_winpath").value=fullPath;
  if($("n_git").value){$("n_git").value="";renderAdvanced();if($("gh_list"))renderRepos()}
  if(!$("n_name").value||$("n_name").dataset.auto){$("n_name").value=folder.name.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32);$("n_name").dataset.auto="1"}
  renderProjectFolders();renderNewRuntime();
}
