// Where a task is done: the repository on its card, the buttons that choose one, the question "an addition or a new
// task", and the button that makes an addition a task of its own. The server's side
// is integrations/controller_routing.py. Bundled before app.js; nothing runs at load.

/* ---------- pure: tests require these ---------- */
// The repositories a task can go to: those the controller found likely first, the others in the project's order.
function ctlPlaceOrder(repos,candidates){
  const likely=candidates||[],here=repos.filter(repo=>!repo.deck&&(!repo.own||repo.ready));
  return [...likely.map(id=>here.find(repo=>repo.id===id)).filter(Boolean),...here.filter(repo=>!likely.includes(repo.id))];
}
// Until a place is found the server's `repo` is only a stand-in; a preparation has the name in its title.
function ctlPlaceName(task,repos){return task.stage==="place"||task.prepare?"":repos.find(repo=>repo.id===task.repo)?.name||""}

/* ---------- view ---------- */
function ctlRepoOf(task){
  const repos=ctl.data?.repos||[],name=ctlPlaceName(task,repos);
  return name&&repos.find(repo=>repo.id===task.repo)?.own?tr("Папка проекта"):name;
}
function ctlWhere(task){
  const name=ctlRepoOf(task);
  return name?[el("span","ctl-where",svgIcon("folder"),el("span","",name))]:[];
}
// One wide button of a choice; a second tap waits until the first one is answered.
function ctlOption(title,note,icon,send,cls=""){
  const button=ctlButton("",async()=>{
    const all=[...button.closest(".ctl-places").querySelectorAll("button")];
    for(const one of all)one.disabled=true;
    if(!await send())for(const one of all)one.disabled=false;
  },("ctl-place "+cls).trim());
  button.append(el("span","ctl-place-text",cls?title:el("b","",title),...(note?[el("span","",note)]:[])),svgIcon(icon));
  return el("li","",button);
}
function ctlRoute(task,body){return ctlSend("controller_act",{id:task.id,...body},"Ответ не отправлен")}
function ctlPlaceQuestion(task){
  const rows=ctlPlaceOrder(ctl.data.repos,task.candidates).map(repo=>ctlOption(repo.own?tr("Папка проекта"):repo.name,repo.note||tr("Без описания"),"chevron-right",()=>ctlRoute(task,{do:"place",repo:repo.id})));
  return el("div","ctl-question",el("p","",task.question||""),
    el("ul","ctl-places",...rows,ctlOption(tr("Добавить репозиторий"),"","plus",async()=>{ctlAdd()},"add")),
    ctlAnswerBox(task,tr("Или ответьте словами")));
}
function ctlMergeQuestion(task){
  const like=task.like;
  return el("div","ctl-question",el("p","",task.question||""),el("ul","ctl-places",
    ...(like?.open?[ctlOption(tr("Дополнить задачу"),like.title,"chevron-right",()=>ctlRoute(task,{do:"merge"}))]:[]),
    ctlOption(tr("Новая задача"),"","chevron-right",()=>ctlRoute(task,{do:"new"}))));
}
// Beside an addition in the list of what was asked. A computer on an earlier version knows no such step and sends no `like`.
function ctlTakeOut(task,n){
  if(task.like===undefined)return [];
  const button=ctlButton(tr("Сделать отдельной задачей"),async()=>{button.disabled=true;if(!await ctlSend("controller_act",{id:task.id,do:"split",added:n},"Не отправлено"))button.disabled=false});
  return [button];
}
// What a repository is about, on its folded settings and as their first field: the controller goes by it.
function ctlAbout(repo){
  const input=ctlInput("textarea",repo.note||"");input.rows=2;input.maxLength=300;
  return {input,shown:el("span","ctl-repo-about"+(repo.note?"":" none"),repo.note||tr("Без описания")),
    field:ctlField(tr("Что здесь находится"),input,tr("По этому описанию контроллер решает, куда направить задачу."))};
}
if(typeof module!=="undefined")module.exports={ctlPlaceOrder,ctlPlaceName};
