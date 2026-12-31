// A task no agent can take now: its limits are used up (it goes on by itself, "Do it now" and "Wait for limits"), or no
// agent fit for the step is on that computer. The server's side is integrations/controller_limits.py; whether a task
// waits quietly is `ctlQuiet` in controller.js. Bundled before app.js; nothing runs at load.

/* ---------- pure: tests require these ---------- */
// When the limit is expected back: the hour today, the day as well later, "" when it is not known or has passed.
function ctlReturns(at,seconds,locale){
  if(!at||at<=seconds)return {when:"",today:false};
  const date=new Date(at*1000),today=date.toDateString()===new Date(seconds*1000).toDateString();
  return {today,when:new Intl.DateTimeFormat(locale,{...(today?{}:{day:"numeric",month:"short"}),hour:"2-digit",minute:"2-digit"}).format(date)};
}

/* ---------- view ---------- */
// Buttons already pressed, by the very question they stood under: a card drawn again meanwhile offers no second press.
const ctlPressed=new Set();
function ctlPressOne(task,...options){
  const key=[ctl.key,task.id,task.asked,ctlQuiet(task)].join("/");
  const buttons=options.map(([label,body,cls])=>ctlButton(tr(label),async()=>{
    ctlPressed.add(key);
    for(const button of buttons)button.disabled=true;
    if(await ctlSend("controller_act",{id:task.id,...body},"Ответ не отправлен"))return;
    ctlPressed.delete(key);ctl.signs.delete("ctl_now");renderController();
  },cls));
  for(const button of buttons)button.disabled=ctlPressed.has(key);
  return el("div","ctl-choice ctl-pair",...buttons);
}
function ctlLimitQuestion(task,locals){
  const {quiet,agents,tried,at}=task.limit,{when,today}=ctlReturns(at,now(),DATE_LOCALE),line=(...parts)=>parts.filter(Boolean).join(" ");
  const paused=ctl.data.settings.paused?tr("Проект на паузе: задача продолжится после её снятия."):"";
  const names=new Intl.ListFormat(DATE_LOCALE,{type:"conjunction"}).format(agents.map(agent=>CTL_PROGRAMS[agent]||agent));
  if(!quiet)return el("div","ctl-question",...locals,
    el("div","ctl-limit",el("p","",task.question||""),el("p","ctl-dim",line(tr("Когда лимит вернётся, задача продолжится сама."),when&&tr(today?"Примерно в {0}.":"Примерно {0}.",[when]),paused))),
    ctlPressOne(task,["Сделать сейчас",{do:"now"},"ctl-btn pri"],["Ждать лимитов",{do:"wait"}]));
  const back=when?tr(today?"Вернётся примерно в {0}.":"Вернётся примерно {0}.",[when]):tr("Когда вернётся, пока неизвестно.");
  return el("div","ctl-question",...locals,
    el("div","ctl-limit",el("p","ctl-doing",svgIcon("clock"),el("b","",tr("Ждёт лимитов, продолжится сама"))),
      el("p","ctl-dim ctl-under",line(tried.length?task.question:tr("Лимит кончился у {0}.",[names]),back,paused))),
    ctlPressOne(task,["Сделать сейчас",{do:"now"}]));
}
// Nothing to wait for: an agent has to be installed or repaired first.
function ctlAgainQuestion(task,locals){
  return el("div","ctl-question",...locals,el("p","",task.question||""),
    ctlPressOne(task,["Попробовать ещё раз",{do:"answer",text:tr("Попробовать ещё раз")},"ctl-btn pri"]));
}
if(typeof module!=="undefined")module.exports={ctlReturns};
