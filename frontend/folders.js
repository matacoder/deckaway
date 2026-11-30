// Folders in the projects directory for the new-session form, most recently worked in first: a folder's name
// is easy to forget, when it was last worked in is not. Bundled before app.js; nothing runs at load time.
const projectFolders={deck:null,list:[],root:""};
const windowsFolders={deck:null,list:[],root:""};
function setProjectFolders(data,deck){
  projectFolders.deck=deck;projectFolders.root=data?.root||"";
  // A computer before 1.70 sends names only.
  projectFolders.list=Array.isArray(data?.folders)?data.folders:(data?.projects||[]).map(name=>({name}));
  $("projlist").replaceChildren(...projectFolders.list.map(f=>{const o=document.createElement("option");o.value=f.name;return o}));
  renderProjectFolders();
}
function setWindowsFolders(data,deck){
  windowsFolders.deck=deck;windowsFolders.root=data?.root||"";
  windowsFolders.list=Array.isArray(data?.folders)?data.folders:(data?.projects||[]).map(name=>({name}));
  renderProjectFolders();
}
// Pure for tests.
function matchFolders(list,query){
  const q=(query||"").trim().toLowerCase();
  return list.filter(f=>!q||f.name.toLowerCase().includes(q)||(f.path&&f.path.toLowerCase().includes(q)));
}
function renderProjectFolders(){
  const box=$("n_folders");
  const win=newRuntime==="windows"&&((typeof windowsOffered==="function"&&windowsOffered())||(typeof currentHost!=="undefined"&&(currentHost?.wsl||currentHost?.platform==="windows")));
  const store=win?windowsFolders:projectFolders;
  if(store.deck!==(win?(selectedDeck||""):selectedDeck)){store.list=[];store.root=""}
  box.hidden=!store.list.length;
  if(box.hidden)return;
  const root=win?store.root:store.root.replace(/^\/(?:Users|home)\/[^/]+/,"~");
  $("n_folders_state").textContent=root?tr("Папки в {0}",[root]):tr("Папки проектов");
  const list=$("n_folders_list");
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
  if(!found.length)list.append(el("div","hint",tr("Ничего не найдено")));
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
  if(!$("n_name").value||$("n_name").dataset.auto){$("n_name").value=folder.name.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32);$("n_name").dataset.auto="1"}
  renderProjectFolders();renderNewRuntime();
}
