function ctlQueue({queue,now:current},data){
  const [from,to]=data.settings.hours,why={paused:tr("Проект на паузе"),hours:tr("Новые задачи начинаются с {0}:00 до {1}:00",[from,to]),pace:tr("Темп: задач в час — {0}",[data.settings.per_hour]),trees:tr("Все рабочие деревья заняты")}[data.waits];
  const offers=(data.proposals||[]).map(ctlOffer);
  if(data.folders&&!data.repos.some(repo=>!repo.own)&&!queue.length&&!current.length)
    return [...offers,el("div","ctl-empty",el("b","",tr("Напишите, что нужно сделать")),el("p","",tr("Репозиторий не обязателен: когда понадобятся файлы, папка для них появится сама.")),ctlButton(tr("Добавить репозиторий"),ctlAdd))];
  if(!data.repos.length)return [...offers,el("div","ctl-empty",el("b","",tr("Добавьте репозитории")),el("p","",tr("Контроллер покажет те, что уже есть на этом компьютере, и те, что есть в GitHub.")),el("div","ctl-pair2",ctlFindButton(),ctlButton(tr("Добавить репозиторий"),ctlAdd)))];
  if(!queue.length&&!offers.length)return current.length?[]:[el("div","ctl-empty",el("b","",tr("Сейчас задач нет")),el("p","",tr("Напишите контроллеру, что должно измениться: он сам заведёт задачу и начнёт.")))];
  const rows=queue.map((task,i)=>{
    const pending=ctlStarting.has(ctlStartKey(task)),wait=task.wait;
    const seconds=Math.round(task.start_after-now());
    const legacy=()=>task.held?tr("Начну, когда репозиторий будет готов"):i||current.length?tr("после текущей"):seconds>0?tr("начну через {0} с",[seconds]):why||tr("начинаю");
    const when=pending?"":wait?ctlReason(wait,data.settings):legacy();
    const where=[task.watcher?.name,task.stage==="place"?tr("репозиторий ещё не выбран"):ctlRepoOf(task),when].filter(Boolean).join(" · ");
    const row=el("div","ctl-task",el("div","ctl-task-text",el("b","",task.title),el("div","ctl-task-when",el("span","ctl-dim",where),...ctlAskedLink(task))),...(ctl.open.has("a"+task.id)?ctlAskedList(task):[]));
    row.firstChild.append(...ctlHolders(wait));
    if(pending||ctlMayStart(task)){
      const button=ctlButton(tr("Начать сейчас"),()=>ctlStart(task),"ctl-btn go");
      if(pending){
        button.disabled=true;button.setAttribute("aria-busy","true");
        button.replaceChildren(el("span","spinner"),tr("Начинаю…"));
      }
      row.append(button);
    }
    row.append(ctlButton(tr("Не брать"),()=>ctlStop(task)));
    row.id="watch-task-"+task.id;return row;
  });
  const blocked=new Map();
  for(const task of queue)if(task.wait?.stuck&&task.wait.blocked?.length&&!blocked.has(task.repo))blocked.set(task.repo,ctlBlocked(task,task.wait));
  return [ctlHeading(tr("Очередь"),queue.length+offers.length),...blocked.values(),...offers,...rows];
}

function ctlHolders(wait){
  if(!wait?.holders)return [];
  const items=wait.holders.map(h=>{
    const status=h.asks?tr("ждёт вашего ответа"):h.limits?tr("ждёт лимитов"):h.model?tr("ждёт локальную модель"):tr(CTL_DOING[h.stage]||"в работе");
    return el("li","",h.title+" · "+status);
  });
  if(wait.outside&&!(wait.stuck&&wait.blocked?.length))items.push(el("li","",tr("Деревьев вне проекта: {0}. В них открыт терминал или есть несохранённая работа.",[wait.outside])));
  return items.length?[el("ul","ctl-holders",...items)]:[];
}
function ctlMayStart({wait,held}){
  if(wait?.stuck)return false;
  return wait?wait.reason==="after"||!["repo","limits"].includes(wait.reason)&&!wait.accepted&&(!wait.urgent||["pause","hold"].includes(wait.reason)):!held;
}
function ctlReason(wait,settings){
  switch(wait.reason){
    case "repo":return tr("Начну, когда репозиторий будет готов");
    case "after":return tr("начну после «{0}»",[wait.task.title]);
    case "limits":{
      const {when,today}=ctlReturns(wait.at,now(),DATE_LOCALE);
      return when?tr(today?"Жду лимитов, вернутся примерно в {0}":"Жду лимитов, вернутся примерно {0}",[when]):tr("Жду лимитов");
    }
    case "model":return tr("Жду, когда освободится локальная модель");
    case "places":return wait.holders?tr("Занято мест: {0} из {1}",[wait.holders.length,wait.total]):tr("Начну, как только освободится место");
    case "trees":return wait.stuck?tr("Нет свободной рабочей копии"):wait.total?tr("Все деревья заняты: {0} из {1}",[wait.total,wait.total]):tr("Начну, как только освободится рабочая копия");
    case "turn":return tr("после текущей");
    case "hold":return tr("начну через {0} с",[Math.max(0,Math.round(wait.at-now()))]);
    case "paused":return tr("Проект на паузе");
    case "hours":return tr("Новые задачи начинаются с {0}:00 до {1}:00",settings.hours);
    case "pace":return tr("Темп: задач в час — {0}",[settings.per_hour]);
    case "pause":return tr("Сбой сети или Git. Попробую ещё раз в {0}",[new Intl.DateTimeFormat(document.documentElement.lang||undefined,{hour:"2-digit",minute:"2-digit"}).format(wait.at*1000)]);
    default:return tr("начинаю");
  }
}

// A read already in flight when the command succeeded cannot acknowledge it.
const ctlStarting=new Map();
function ctlStartKey(task){return ctl.key+":"+task.id}
function ctlAccepted(key){return [...ctlStarting].filter(([,project])=>project===key).map(([id])=>id)}
async function ctlStart(task){
  const key=ctl.key,id=ctlStartKey(task);
  let first=task.wait?.task;
  while(ctl.key===key&&!ctlStarting.has(id)){
    if(first&&!await confirmAction(tr("Начать, не дожидаясь?"),{text:tr("Задача «{0}» ещё не закончена, её изменений в этой работе не будет.",[first.title]),confirm:tr("Начать сейчас")}))return;
    if(ctl.key!==key||!ctl.on||ctlStarting.has(id))return;
    ctlStarting.set(id,null);renderController();
    try{
      const answer=await ctlApi("/api/controller_act",{id:task.id,do:"go",without:first?.id||0});
      if(answer.ok===false){
        if(!answer.task)throw new Error(tr("Состояние задачи уже изменилось"));
        first=answer.task;ctlStarting.delete(id);renderController();continue;
      }
      ctlStarting.set(id,key);
      if(!task.wait)toast(tr("Принято. Если задача не начнётся, обновите DeckAway на компьютере проекта"),true,null,10000);
      loadController();loadControllers();
    }catch(e){
      ctlStarting.delete(id);renderController();toast(tr("Не начато")+": "+e.message);
    }
    return;
  }
}

function ctlDrawQueue(parts,data,repos,opened){
  const box=$("ctl_queue");
  if(box.pressed)return;
  if(!box.watching)box.addEventListener("pointerdown",event=>{
    if(!event.target.closest("button"))return;
    box.pressed=true;
    const release=e=>{
      if(e.pointerId!==event.pointerId)return;
      window.removeEventListener("pointerup",release,true);
      window.removeEventListener("pointercancel",release,true);
      box.pressed=false;
      // The matching click is dispatched after pointerup.
      setTimeout(renderController,0);
    };
    window.addEventListener("pointerup",release,true);
    window.addEventListener("pointercancel",release,true);
  });box.watching=true;
  const countdown=parts.queue.some((t,i)=>t.wait?t.wait.reason==="hold":!i&&!parts.now.length&&!t.held&&t.start_after>now());
  ctlDraw("ctl_queue",[parts.queue,data.folders,data.proposals,data.waits,data.settings,repos,parts.now.length,countdown&&Math.floor(now()/10),opened,[...ctlStarting.keys()]],()=>ctlQueue(parts,data));
}
if(typeof module!=="undefined")module.exports={ctlMayStart,ctlReason};

function ctlBlocked(task,wait){
  const reasons={
    dirty:["Есть несохранённые изменения","Сохраните их в коммит или уберите"],
    unpushed:["Есть неотправленные коммиты","Отправьте их в репозиторий"],
    unavailable:["Папка или диск недоступны","Подключите диск или верните доступ к папке"],
    terminal:["В копии открыт терминал","Закройте терминал или перейдите в другую папку"],
    folder:["Путь занят другой папкой","Укажите свободный путь в настройках"],
    locked:["Копия закреплена в Git","Проверьте причину блокировки в Git"],
    missing:["Копия ещё не создана",task.ship_wait?"Подготовьте копию для выката":"Проверьте рабочую копию"],
    setup:["Копия ещё не готова",task.ship_wait?"Подготовьте копию для выката":"Проверьте рабочую копию"],
    git:["Ошибка Git","Проверьте рабочую копию"]
  };
  const rows=wait.blocked.map(({name,path,reason})=>{
    const [why,action]=reasons[reason]||reasons.git;
    const label=el("b","",name);label.title=path;
    return el("li","ctl-copy",label,el("div","ctl-copy-text",el("span","",tr(why)),el("span","ctl-dim",tr(action))));
  });
  const title=tr("{0}: нет свободной рабочей копии",[ctlRepoOf(task)]);
  const box=el("section","ctl-blocked",el("div","ctl-blocked-head",svgIcon("clock"),el("div","ctl-blocked-title",el("b","",title),el("span","ctl-dim",tr("Освободите любую копию, и я начну сам в течение минуты")))),
    el("ul","ctl-copies",...rows),ctlButton(tr("Добавить копию в настройках"),toggleCtlForm));
  box.setAttribute("aria-label",title);
  return box;
}
