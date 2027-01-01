const I18N=__PANEL_I18N__;
const DATE_LOCALE=(()=>{try{return Intl.getCanonicalLocales(I18N.language)[0]}catch(e){return "en"}})();
const $=id=>document.getElementById(id);
function tr(message,params=[]){return (I18N.messages[message]??message).replace(/\{(\d+)\}/g,(_,n)=>String(params[n]??""))}

// Blocked storage throws SecurityError on access; an in-memory fallback keeps the app usable.
function browserStorage(name){
  try{const storage=window[name];if(storage)return storage}catch(e){}
  const memory=new Map();
  return {getItem:k=>memory.has(k)?memory.get(k):null,setItem:(k,v)=>{memory.set(k,String(v))},removeItem:k=>{memory.delete(k)}};
}
const localStore=browserStorage("localStorage"),sessionStore=browserStorage("sessionStorage");
let selectedDeck="";
// Notification links carry ?deck=<id> so a cold start opens the right computer.
try{
  const params=new URLSearchParams(location.search);
  if(params.has("deck")){const deck=params.get("deck");if(deck===""||/^[0-9a-f]{24}$/.test(deck))localStore.setItem("cc.deck",deck);history.replaceState(null,"",location.pathname+location.hash)}
}catch(e){}
try{selectedDeck=localStore.getItem("cc.deck")||""}catch(e){}
if(!/^[0-9a-f]{24}$/.test(selectedDeck))selectedDeck="";
let deckLocalStorage=instanceStorage(localStore,selectedDeck);
let deckSessionStorage=instanceStorage(sessionStore,selectedDeck);
// Bumped on every computer switch; responses started for the previous computer are dropped.
let deckEpoch=0;
let currentHost=null;
const STALE="stale DeckAway response";
function activePath(path){return instancePath(selectedDeck,path)}
async function gatewayApi(path,body){return api(path,body,true)}

const BUSY_SEC=6;
const UI_REVISION="__PANEL_REVISION__";
// Phone landscape (932×430 on a Pro Max) keeps the phone layout; keep in sync with the mobile block in style.css.
const MOBILE_QUERY="(max-width:760px),(pointer:coarse) and (max-height:500px)";
const isMobile=()=>matchMedia(MOBILE_QUERY).matches;
// Layout follows the width; touch handling follows the pointer, so an iPad or an unfolded iPhone in the
// wide layout still gets finger-sized controls, keyboard handling and the Screen view by default.
const isTouch=()=>matchMedia("(pointer:coarse)").matches;
const modKey=()=>/Mac|iPhone|iPad/.test(navigator.platform||navigator.userAgent)?"⌥":"Alt+";
let lastPointer="mouse";
addEventListener("pointerdown",e=>{lastPointer=e.pointerType},true);
let sessions=[],active=null,mode=null,clockSkew=0;
const frames=new Map(),wasBusy=new Map(),attention=new Set();

/* keep layout glued to the visible area when the iOS keyboard opens */
// A keyboard can only be up while something that types has focus (the terminal frame counts).
function editableFocused(){
  const a=document.activeElement;
  return Boolean(a&&(a.isContentEditable||/^(INPUT|TEXTAREA|SELECT|IFRAME)$/.test(a.tagName)));
}
// A field of the page itself, not a terminal: what is typed there must keep going there.
function typingOutside(){
  const a=document.activeElement;
  return Boolean(a&&(a.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)));
}
function steadyTerminalCursor(term){
  if(!term.options)return;
  const steady=()=>{if(term.options.cursorBlink)term.options.cursorBlink=false};
  // Apply xterm's own cursor shape and other mode changes first, then keep the caret steady before paint.
  const afterCursorChange=()=>{queueMicrotask(steady);return false};
  steady();
  term.parser?.registerCsiHandler?.({intermediates:" ",final:"q"},afterCursorChange);
  term.parser?.registerCsiHandler?.({prefix:"?",final:"h"},params=>params.includes(12)?afterCursorChange():false);
}
// ttyd focuses its terminal every time its connection opens, which may be seconds after the frame appeared
// and again after each reconnect. Its terminal is wrapped the moment it is created, before that first call.
function keepPageFocus(w){
  const wrap=t=>{
    if(!t||t._ccFocus||typeof t.focus!=="function")return t;
    steadyTerminalCursor(t);
    const focus=t.focus.bind(t);t._ccFocus=true;t.focus=(...args)=>{if(!typingOutside())focus(...args)};
    return t;
  };
  if(w.term)return void wrap(w.term);
  let term;
  Object.defineProperty(w,"term",{configurable:true,enumerable:true,get:()=>term,set:value=>{term=wrap(value)}});
}
function fitViewport(){
  const vv=window.visualViewport;if(!vv)return;
  if(Math.abs(vv.scale-1)>0.01)return; // Pinch zoom must not resize the document layout.
  const root=document.documentElement;
  const shrunk=(isMobile()||isTouch())&&root.clientHeight-vv.height>150,keyboard=shrunk&&editableFocused();
  // Keep controls inside the web view: the OS-owned strip below an installed
  // app is outside its drawable viewport, even when screen.height is larger.
  // After an app switch iOS can keep reporting the keyboard's height with no keyboard on screen;
  // shrunk with nothing focused means that height is stale, so the layout viewport is used instead.
  root.style.setProperty("--app-h",(shrunk&&!keyboard?root.clientHeight:vv.height)+"px");
  root.style.setProperty("--app-top",keyboard?vv.offsetTop+"px":"0px");
  document.body.classList.toggle("keyboard-open",keyboard);
  // Safari pans the page before the form has finished shrinking. Keep the
  // focused field inside its own scroll area after the new size is applied.
  if(keyboard)requestAnimationFrame(()=>{
    const field=document.activeElement,body=field?.closest("dialog[open] .dlg-body");
    if(!body)return;
    const bounds=body.getBoundingClientRect(),rect=field.getBoundingClientRect();
    if(rect.bottom>bounds.bottom)body.scrollTop+=rect.bottom-bounds.bottom+12;
    else if(rect.top<bounds.top)body.scrollTop+=rect.top-bounds.top-12;
  });
}
// iOS settles the viewport a moment after the app returns; measure again a few times.
function refitViewport(){for(const ms of [0,100,300,700])setTimeout(fitViewport,ms)}
// Leaving the app closes the keyboard anyway; dropping focus too keeps the page from returning
// with a field focused but no keyboard, which is what leaves the empty gap at the bottom.
function blurForBackground(){
  const a=document.activeElement;if(!editableFocused())return;
  try{if(a.tagName==="IFRAME")a.contentDocument?.activeElement?.blur()}catch(e){}
  a.blur();
}
// Only touch devices have the on-screen keyboard; on a desktop a tab switch must keep the typing focus.
document.addEventListener("visibilitychange",()=>{if(document.hidden){if(isMobile()||isTouch())blurForBackground()}else refitViewport()});
addEventListener("focus",refitViewport);
if(window.visualViewport){visualViewport.addEventListener("resize",fitViewport);visualViewport.addEventListener("scroll",fitViewport);fitViewport()}
addEventListener("pageshow",refitViewport);
addEventListener("orientationchange",()=>requestAnimationFrame(fitViewport));

// Network failures and proxy/restart answers are "offline", not bugs: they go to the connection pill.
class OfflineError extends Error{constructor(message){super(message);this.offline=true}}
const API_READ_TIMEOUT=25000;
async function api(path,body,gateway=false,options={}){
  const epoch=deckEpoch;
  let r;
  // iOS can park a request while the app is in the background and never settle it; every poll
  // guarded by "one request at a time" would then wait forever. Reads give up; mutations are not
  // retried blindly, so they keep waiting for a definite answer.
  // Another computer is reached through the gateway, which itself waits up to 30 s for it.
  const limit=options.timeout||(selectedDeck&&!gateway?API_READ_TIMEOUT*2:API_READ_TIMEOUT);
  const controller=body?null:new AbortController(),timer=controller&&setTimeout(()=>controller.abort(),limit);
  try{r=await fetch(gateway?path:activePath(path),body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{cache:"no-store",signal:controller.signal})}
  catch(e){
    clearTimeout(timer);if(!gateway&&epoch!==deckEpoch)throw new Error(STALE);
    throw new OfflineError(controller?.signal.aborted?tr("Панель не ответила за {0} с",[Math.round(limit/1000)]):tr("Нет связи с панелью"));
  }
  if(r.status===401){
    try{stashDrafts();location.href="/login"}catch(e){toast(tr("Войдите в новой вкладке: здесь сохранён несохранённый текст."),true,{label:tr("Войти"),run:()=>window.open("/login","_blank","noopener")})}
    // Already handled above; a caller's toast(e.message) must not replace the login prompt.
    throw new Error(STALE);
  }
  const d=r.headers.get("Date");if(d)clockSkew=Date.now()/1000-Date.parse(d)/1000;
  let j=null;try{j=await r.json()}catch(e){}  // An aborted body read lands here and reads as offline below.
  clearTimeout(timer);
  // Gateway answers (other computers, inbox, update-all) do not depend on the selected computer.
  if(!gateway&&epoch!==deckEpoch)throw new Error(STALE);
  if([502,503,504].includes(r.status))throw new OfflineError(j?.error||tr("Нет связи с панелью"));
  // A proxy or captive page can answer 200 with HTML; never hand that to code expecting JSON.
  if(!j||typeof j!=="object")throw new OfflineError(controller?.signal.aborted?tr("Панель не ответила за {0} с",[Math.round(limit/1000)]):tr("Панель вернула неожиданный ответ"));
  // A route this computer's DeckAway does not have yet: say what to do instead of "Not Found".
  if(r.status===404&&(!j.error||/^(not found|Agent Deck route not found)$/i.test(j.error)))throw new Error(tr("Эта функция недоступна: обновите DeckAway на этом компьютере"));
  if(!r.ok)throw new Error(tr(j.error||r.statusText));return j;
}
// Shown only when connecting takes noticeable time, so a quick resume does not flicker.
let connection="online",connectionTimer=null;
function setConnection(next){
  const pill=$("conn");clearTimeout(connectionTimer);
  if(next==="online"){
    if(connection!=="online"&&!pill.hidden){pill.className="conn ok";pill.textContent=tr("Связь восстановлена");connectionTimer=setTimeout(()=>{pill.hidden=true},1500)}
    else pill.hidden=true;
  }else if(next==="connecting"){
    connectionTimer=setTimeout(()=>{pill.className="conn";pill.textContent=tr("Подключаюсь…");pill.hidden=false},400);
  }else{pill.className="conn bad";pill.textContent=tr("Нет связи с панелью · повторяю");pill.hidden=false}
  connection=next;
}
function toast(m,info,action,duration){
  if(m===STALE)return;
  // The phone drawer is not in the top layer and clips what is inside it: the toast stays on the page, above it.
  const drawer=document.body.classList.contains("project-drawer")?$("project_dlg"):null;
  const t=$("toast"),dialogs=Array.from(document.querySelectorAll("dialog[open]:not(.docked)")).filter(d=>d!==drawer);
  (dialogs[dialogs.length-1]||document.body).append(t);t.className=info==="success"?"success":info?"info":"";t.replaceChildren(el("span","",m));
  if(action){const b=document.createElement("button");b.textContent=action.label;b.onclick=e=>{e.stopPropagation();action.run();hideToast()};t.append(b)}
  // The whole toast closes on a tap; the mark only says so.
  const close=svgIcon("x");close.classList.add("toast-x");t.append(close);
  t.setAttribute("role",info?"status":"alert");t.setAttribute("aria-live",info?"polite":"assertive");
  t.classList.add("on");clearTimeout(t._h);t._h=setTimeout(hideToast,duration??(action?12000:info?2200:8000));
}
function hideToast(){$("toast").classList.remove("on")}
$("toast").addEventListener("click",hideToast);

/* tmux (set-clipboard on) sends selections as OSC 52 -> put them on the browser clipboard.
   Over plain HTTP there is no Clipboard API, so copy via execCommand right after the mouse-up
   (still inside the user activation window); if the browser refuses, offer a button. */
async function copyToClipboard(text,w){
  const done=()=>toast(tr("Скопировано: {0} симв.",[text.length]),"success");
  try{if(navigator.clipboard&&window.isSecureContext){await navigator.clipboard.writeText(text);return done()}}catch(e){}
  const ok=execCopy(text,w.document);
  try{w.term.focus()}catch(e){}
  if(ok)return done();
  toast(tr("Выделение из терминала готово"),true,{label:tr("Копировать"),run:()=>{execCopy(text,document)?done():toast(tr("Браузер запретил копирование"))}});
}
// ttyd keeps its dark palette when the panel theme changes. Older WebKit needs explicit scrollbar colours.
function darkScrollbars(doc){
  if(!doc?.head||doc.getElementById("cc-terminal-scrollbars"))return;
  const palette=getComputedStyle(document.documentElement);
  const track=palette.getPropertyValue("--terminal-scrollbar-track").trim();
  const thumb=palette.getPropertyValue("--terminal-scrollbar-thumb").trim();
  const style=doc.createElement("style");style.id="cc-terminal-scrollbars";
  style.textContent=`:root{color-scheme:dark;--terminal-scrollbar-track:${track};--terminal-scrollbar-thumb:${thumb}}
.xterm .xterm-viewport{color-scheme:dark}
@media not (forced-colors:active){
  .xterm .xterm-viewport{scrollbar-color:var(--terminal-scrollbar-thumb) var(--terminal-scrollbar-track)}
  .xterm .xterm-viewport::-webkit-scrollbar,.xterm .xterm-viewport::-webkit-scrollbar-track{background-color:var(--terminal-scrollbar-track)}
  .xterm .xterm-viewport::-webkit-scrollbar-thumb{background-color:var(--terminal-scrollbar-thumb)}
}`;
  doc.head.append(style);
}
function hookClipboard(w,tries=0){
  const t=w.term;
  if(!t||!t.parser){if(tries<100)setTimeout(()=>hookClipboard(w,tries+1),100);return}
  if(t._ccClip)return;t._ccClip=true;
  t.parser.registerOscHandler(52,data=>{
    const b64=data.slice(data.indexOf(";")+1);
    if(!b64||b64==="?")return true;
    try{copyToClipboard(copiedFromScreen(new TextDecoder().decode(Uint8Array.from(atob(b64),c=>c.charCodeAt(0)))),w)}catch(e){}
    return true;
  });
}
const now=()=>Date.now()/1000-clockSkew;
const AGENTS=Object.fromEntries(AGENT_LIST.map(a=>[a.id,{label:a.translate?tr(a.label):a.label,glyph:a.glyph,skip:a.skip}]));
const agentOf=s=>AGENTS[s&&s.agent]?s.agent:"claude";
const isLocal=s=>s?.source?.kind==="lmstudio";
function localSourceLabel(source){
  const profile=lmData.profiles.find(p=>p.id===source.profile),label=source.label;
  if(profile?.paired_model||profile?.managed_release)return profile.name;
  if(label?.startsWith("DeckAway · "))return label.split(" · ")[1];
  if(label&&!label.startsWith("LM Studio · "))return label;
  return shortModel(source.model||tr("локальная модель"))+" · "+(profile?.name||label?.split(" · ")[1]||"LM Studio");
}
const agentLabel=s=>isLocal(s)?localSourceLabel(s.source):AGENTS[agentOf(s)].label;
function agentIcon(s){
  const icon=el("span","ag "+(isLocal(s)?"local":agentOf(s)));
  icon.setAttribute("aria-hidden","true");
  if(isLocal(s))icon.innerHTML='<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4"/></svg>';
  else icon.textContent=AGENTS[agentOf(s)].glyph;
  return icon;
}
const state=s=>{
  const recent=now()-s.activity<BUSY_SEC;
  if(agentOf(s)==="shell")return recent?"busy":"sh";
  return !s.running?"off":(recent?"busy":"idle");
};
function stateText(s,a=agentLabel(s)){
  const st=state(s);
  if(agentOf(s)==="shell")return st==="busy"?tr("терминал · вывод…"):(s.running?tr("терминал · ")+s.command:tr("терминал"));
  if(st==="off"&&s.slept)return tr("{0} остановлен после простоя",[a]);
  return {off:a+tr(" не запущен"),busy:a+tr(" работает…"),idle:a+tr(" ждёт")}[st];
}
function el(tag,cls,...kids){const e=document.createElement(tag);if(cls)e.className=cls;e.append(...kids);return e}
const shortPath=p=>p.replace(/^.*\/(?:projects|dev)\//,"~/").replace(/\.worktrees\//,"⎇ ");
const curMode=()=>mode||(isMobile()||isTouch()?"screen":"term");

function drawer(on){document.body.classList.toggle("drawer",on);if(on)$("q").blur()}
const drawerSwipe={panel:document.querySelector("aside"),isOpen:()=>document.body.classList.contains("drawer"),setOpen:on=>drawer(on),
  enabled:()=>isMobile()&&!document.querySelector("dialog[open]")&&$("viewer").hidden&&!$("sheet").classList.contains("on")};
attachDrawerSwipe(document,drawerSwipe);
// The project panel (changes, commits, files, decisions) slides in from the right edge on a phone.
const projectSwipe={panel:()=>$("project_dlg"),right:true,
  isOpen:()=>$("project_dlg").open&&!$("project_dlg").classList.contains("docked"),
  setOpen:on=>on?$("project_dlg").open||openProject(project.tab):closeProject(),reveal:()=>openProject(project.tab),
  enabled:()=>isMobile()&&Boolean(active)&&![...document.querySelectorAll("dialog[open]")].some(d=>d.id!=="project_dlg")&&$("viewer").hidden&&!$("sheet").classList.contains("on")&&!document.body.classList.contains("drawer")};
attachDrawerSwipe(document,projectSwipe);
function sheet(on){
  if(on){
    const s=cur();
    // On a wide screen the menu hangs under its button, wherever the right sidebar has moved it.
    const anchor=$("b_actions").getBoundingClientRect(),panel=$("sheet");
    panel.style.setProperty("--sheet-top",Math.round(anchor.bottom+4)+"px");
    panel.style.setProperty("--sheet-right",Math.max(8,Math.round(innerWidth-anchor.right))+"px");
    $("sheetCap").textContent=s?sessionTitle(s):"DeckAway";
    renderSessionMove();ensureWindows();
    $("s_session").hidden=$("s_manage").hidden=!s;
    // A phone has no help button in the bar: it is here. Update and closed drafts appear only when there is
    // something to do; an empty group would be a stray line.
    $("s_help").hidden=!isMobile();
    $("s_app").hidden=$("s_help").hidden&&$("s_update").style.display==="none"&&$("s_drafts").style.display==="none";
  }
  const wasOpen=$("sheet").classList.contains("on");
  $("sheet").classList.toggle("on",on);
  $("b_actions").setAttribute("aria-expanded",String(on));
  // Keyboard users land in the menu and return to its button; taps keep focus where it was.
  if(on&&!wasOpen&&lastPointer!=="touch"&&!isMobile())[...$("sheet").querySelectorAll(".panel button")].find(b=>b.offsetParent)?.focus();
  if(!on&&wasOpen&&$("sheet").contains(document.activeElement))$("b_actions").focus();
}
for(const item of $("sheet").querySelectorAll(".panel button"))item.setAttribute("role","menuitem");
// Escape on an edited file asks first instead of dropping the changes.
$("project_dlg").addEventListener("cancel",e=>{if(filesDirty()){e.preventDefault();leaveFile()}});
$("project_dlg").addEventListener("close",projectClosed);
$("project_dlg").addEventListener("focusin",skipClosedDrawer);
// A tap beside the phone drawer (on its backdrop) closes it, like the menu on the left.
// The phone drawer is not a modal dialog (see placeProject), so Escape is handled here.
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&document.body.classList.contains("project-drawer")){e.preventDefault();closeProject()}});
$("project_dlg").addEventListener("click",e=>{if(e.target===e.currentTarget&&!e.currentTarget.classList.contains("docked"))closeProject()});
addEventListener("keydown",e=>{if(e.key==="Escape"&&$("sheet").classList.contains("on"))sheet(false)});
async function confirmAction(title,{text="",confirm=tr("Продолжить"),danger=false}={}){
  return askConfirm($("confirm_dlg"),{title,text,confirm,danger});
}
const cur=()=>sessions.find(x=>x.name===active);
const messageDrafts=new Map();
const closedDrafts=new Map();
// A pending question is the state that needs you most, so the list says so, not only the inbox count.
function waitingFor(deck,name){
  if((deck||"")===selectedDeck&&name===active&&question.data)return true;
  return openQuestions().some(q=>(q.deck||"")===(deck||"")&&q.session===name);
}
function renderTabs(){
  const q=$("q").value.trim().toLowerCase(),view=$("tabs"),box=document.createElement("div");
  // Built on every poll but swapped in only when it differs, so focus, hover tooltips and the
  // screen-reader position survive; on a swap, keyboard focus stays on the same session row.
  const was=view.contains(document.activeElement)?document.activeElement:null;
  const focused=was?.dataset.session?'[data-session="'+CSS.escape(was.dataset.session)+'"]':was?.dataset.project?'[data-project="'+CSS.escape(was.dataset.project)+'"]':was?.dataset.deck?'[data-deck="'+CSS.escape(was.dataset.deck)+'"]':null;
  const list=sessions.filter(s=>matchesSessionQuery(s,q)),others=otherDecks.filter(d=>d.id!==selectedDeck);
  // Computers keep one order whichever is selected: switching only moves the highlight, never the rows.
  const order=deckOrder();
  if(order.length<2&&!others.length){showComputer(null);box.append(...ctlRows(selectedDeck,q));renderCurrentSessions(box,list);finishTabs(view,box,focused);return}
  showComputer(list.length);
  for(const id of order){
    // The row above the list already names the selected computer: a heading right under it would repeat it.
    if(id===selectedDeck){if(id!==order[0])box.append(deckHeader({id,name:currentDeckName(),count:list.length},true));box.append(...ctlRows(id,q));renderCurrentSessions(box,list);continue}
    const deck=others.find(d=>d.id===id);
    if(deck)renderDeckSection(box,deck,q);
    else if(!q)box.append(deckHeader({id,name:deckName(id),count:"…"},false));  // Its list has not arrived yet.
  }
  finishTabs(view,box,focused);
}
// This computer first, then connected ones in the order they were added; any list we know but the
// directory does not (yet) goes last.
function deckOrder(){
  const ids=["",...deckDirectory.decks.map(d=>d.id)];
  for(const d of otherDecks)if(!ids.includes(d.id))ids.push(d.id);
  if(!ids.includes(selectedDeck))ids.push(selectedDeck);
  return ids;
}
// Next to the flag: the selected computer and how many sessions it has; alone, the machine's own name.
let serverHost="";
function showComputer(count){
  $("srv_name").textContent=count===null?serverHost:currentDeckName();
  $("srv_count").textContent=count===null?"":count;
}
function deckName(id){return id?deckDirectory.decks.find(d=>d.id===id)?.name||"DeckAway":deckDirectory.name||tr("Этот компьютер")}
function renderCurrentSessions(box,list){
  let grp=null,i=0;
  for(const s of list){
    if(s.group!==grp){grp=s.group;box.append(groupHeader(selectedDeck,grp,list))}
    i++;const st=state(s);
    const t=el("div","tab"+(s.name===active?" on":""));
    const dot=el("span","dot "+st);dot.title=stateText(s);
    // State is spelled out next to the path so it does not depend on the dot colour alone.
    const word=waitingFor(selectedDeck,s.name)?["ask",tr("ждёт ответа")]:attention.has(s.name)?["ready",tr("готово")]:st==="busy"?["busy",tr("работает")]:st==="off"?["off",s.slept?tr("спит"):tr("остановлен")]:null;
    const runtimePrefix=s.runtime==="windows"?[el("span","runtime-pill","Windows")," · "]:[];
    const sub=el("div","s",...(word?[el("span","state "+word[0],word[1])," · "]:[]),...runtimePrefix,sessionShortPath(s));
    t.append(dot,agentIcon(s),el("div","t",el("div","n",sessionTitle(s),...(s.decisions?[decisionBadge(s.decisions)]:[])),...(isLocal(s)?[el("div","s session-source",agentLabel(s))]:[]),sub));
    t.title=isLocal(s)?agentLabel(s):sessionWhereTooltip(s,currentDeckName(),currentHost,tr);
    t.append(...rowMeta(s));
    if(attention.has(s.name))t.append(el("span","bell"));
    else if(i<10)t.append(el("span","k",modKey()+i));
    // A click (not Enter) leaves the focus free, so the keys go straight to the agent's menu on the screen.
    t.dataset.session=s.name;t.onclick=e=>{select(s.name);if(e.detail>0&&curMode()==="screen")document.activeElement?.blur()};
    t.tabIndex=0;t.setAttribute("role","button");if(s.name===active)t.setAttribute("aria-current","true");
    t.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();select(s.name)}};
    box.append(t);
  }
  if(!sessions.length&&!load.done){box.append(...skeletonRows(4,sessionSkeleton));return}
  if(!sessions.length){
    const start=el("button","empty-new",svgIcon("plus"),el("span","",tr("Создать")));start.type="button";start.onclick=openNew;
    box.append(el("div","empty-list",el("span","",tr("Сессий пока нет")),start));
  }
}
function finishTabs(view,box,focused){
  if(!view.watching){
    view.watching=true;
    view.addEventListener("pointerdown",event=>{
      if(!event.isPrimary)return;
      view.pressed=true;
      const release=e=>{
        if(e.pointerId!==event.pointerId)return;
        window.removeEventListener("pointerup",release,true);
        window.removeEventListener("pointercancel",release,true);
        view.pressed=false;
        // Let the click reach the original row before replacing it.
        if(view.pending)setTimeout(renderTabs,0);
      };
      window.addEventListener("pointerup",release,true);
      window.addEventListener("pointercancel",release,true);
    });
  }
  view.pending=Boolean(view.pressed);
  if(!view.pressed&&box.innerHTML!==view.innerHTML){
    view.replaceChildren(...box.childNodes);
    if(focused)view.querySelector(focused)?.focus({preventScroll:true});
  }
  markDecisionCount();
  const ready=renderInboxBadge()+ctlAsking();
  $("menuBadge").textContent=ready;$("menuBadge").classList.toggle("on",ready>0);
  document.title=(ready?`(${ready}) `:"")+"DeckAway";
  // Home-screen icon badge (iOS 16.4+ with notifications allowed, desktop PWAs); ignored elsewhere.
  try{if(navigator.setAppBadge)ready?navigator.setAppBadge(ready).catch(()=>{}):navigator.clearAppBadge().catch(()=>{})}catch(e){}
}
function renderTitle(){
  const s=cur(),t=$("title");t.replaceChildren();
  document.body.classList.toggle("is-shell",!!s&&agentOf(s)==="shell");
  document.body.classList.toggle("is-codex",!!s&&agentOf(s)==="codex");
  $("msg").placeholder=s&&!isLocal(s)?tr("Сообщение в ")+(s.source?.kind==="provider"&&s.source.label?s.source.label:agentLabel(s))+"…":tr("Сообщение агенту…");
  $("bar_tools").hidden=!s;
  renderTalkWorking(s);
  if(!s){t.textContent=isMobile()?"DeckAway":"";t.title="";return}
  const tag=sessionRuntimeTag(s,currentHost);
  const shownPath=sessionDisplayPath(s);
  t.title=sessionWhereTooltip(s,currentDeckName(),currentHost,tr);
  const label=isLocal(s)?agentLabel(s):s.source?.label||agentLabel(s);
  t.append(el("b","",sessionTitle(s)),...(tag?[el("span","runtime-tag"+(tag==="WSL"?" wsl":""),tag)]:[]),
    el("span","st",stateText(s,label)+(shownPath?" · "+shownPath:"")));
}

// The active terminal plus the ones warmTerminals opens ahead; anything older is closed with its tmux client.
const TERMINAL_LIMIT=1+WARM_TERMINALS;
function trimTerminals(){
  for(const[name,frame]of frames){
    if(frames.size<=TERMINAL_LIMIT)break;
    if(name!==active){frame.remove();frames.delete(name)}
  }
}
function openFrame(f,name,src){
  f.dataset.crossOrigin=new URL(src,location.href).origin!==location.origin?"1":"";
  // Only the overlay reacts: a full show() would scroll the Screen view or move focus into the terminal.
  f.addEventListener("load",()=>{delete f.dataset.loading;if(frames.get(active)===f&&curMode()==="term")$("term_loading").hidden=true},{once:true});
  f.onload=()=>{
    if(f.dataset.crossOrigin)return;
    try{
      const doc=f.contentDocument,terminal=f.contentWindow;
      if(!doc)return; // An isolated or near terminal is a document of another origin and styles itself.
      darkScrollbars(doc);keepPageFocus(terminal);terminal.addEventListener("keydown",hotkeys,true);
      watchFileDrops(terminal);hookClipboard(terminal);hookTerminalLinks(terminal,name);hookTerminalQuote(terminal,name);
      attachDrawerSwipe(doc,drawerSwipe);attachDrawerSwipe(doc,projectSwipe);
    }catch(e){}
  };
  f.src=src;
}
function frameFor(name){
  let f=frames.get(name);
  if(!f){
    f=document.createElement("iframe");f.dataset.loading="1";
    const gateway=activePath("/t/?arg="+encodeURIComponent("=cc-"+name)),deck=selectedDeck;
    // Another computer's terminal may come straight from it (near.js); the frame waits for that answer
    // without a src, so no blank page counts as loaded. This computer's own terminal opens at once.
    if(deck)nearTerminalSrc(deck,name).then(src=>{if(frames.get(name)===f)openFrame(f,name,src||gateway)});
    else openFrame(f,name,gateway);
    $("stage").append(f);frames.set(name,f);
  }
  // Map order is visit order, so capacity eviction always removes the least recently used client.
  frames.delete(name);frames.set(name,f);trimTerminals();
  return f;
}
function show(){
  watchSessionInfo();watchLater();renderSessionContainers();ensureContainers();
  const s=cur(),m=curMode();
  $("empty").style.display=s?"none":"grid";
  if(!s){$("empty_text").textContent=load.done?tr("Сессий пока нет"):tr("Загружаю сессии…");$("empty_new").hidden=!load.done}
  renderTitle();renderSendState();renderAttachments();renderQuestion();
  for(const[n,f]of frames){
    f.classList.toggle("on",!!s&&m==="term"&&n===active);
    const session=sessions.find(x=>x.name===n);f.inert=isLocal(session)&&!session.running;
  }
  placeSessionKeys({row:$("session_keys"),composer:$("session_composer"),screen:$("screen"),terminal:$("terminal_keys"),wrap:$("b_wrap"),reconnect:$("b_reconnect"),mode:m,active:!!s});
  $("screen").classList.toggle("on",!!s&&m==="screen");
  $("term_loading").hidden=!(s&&m==="term"&&frameFor(active).dataset.loading);
  if(s&&m==="term"){const f=frameFor(active);f.classList.add("on");f.inert=isLocal(s)&&!s.running;if(!isMobile()&&!isTouch()&&!f.inert&&!typingOutside())setTimeout(()=>{try{if(typingOutside())return;f.contentWindow.focus();if(!f.dataset.crossOrigin&&f.contentWindow.term)f.contentWindow.term.focus()}catch(e){}},30)}
  if(s&&m==="screen")updateScreen(s,true);
  $("b_mode").setAttribute("aria-pressed",String(!!s&&m==="term"));
  fitKeyRow();syncProject();searchSession();watchLive();
}
function reconnectTerminal(){
  if(!active)return;
  const frame=frames.get(active);
  if(frame)frame.remove();
  frames.delete(active);show();
}
// The view switch lives in the ⋯ menu; the bar keeps Files and History, which are used more often.
function toggleMode(){setMode(curMode()==="term"?"screen":"term")}
function setMode(m){mode=m;try{deckLocalStorage.setItem("cc.mode."+(isMobile()?"m":"d"),m)}catch(e){}show();if(m==="screen")load()}

let wrapPreview=true;
function applyWrap(){
  $("pre").classList.toggle("no-wrap",!wrapPreview);
  $("b_wrap").setAttribute("aria-pressed",String(wrapPreview));
}
function toggleWrap(){
  wrapPreview=!wrapPreview;
  try{deckLocalStorage.setItem("cc.wrap",wrapPreview?"1":"0")}catch(e){}
  applyWrap();
}

$("pre").addEventListener("scroll",()=>{updateJump(false);screenMore()},{passive:true});
// A reader who scrolls right after jumping down is not pulled back to the bottom.
for(const type of ["wheel","touchstart"])$("pre").addEventListener(type,()=>{screenView.stickUntil=0},{passive:true});
function activate(name){
  if(name===active)return;
  closeConversation();
  if(active)messageDrafts.set(active,$("msg").value);
  active=name;attention.delete(name);closeQuote();
  $("msg").value=messageDrafts.get(name)||"";$("msg").style.height="";
  $("msg").dispatchEvent(new Event("input"));
  try{if(name)deckLocalStorage.setItem("cc.active",name);else deckLocalStorage.removeItem("cc.active")}catch(e){}
  history.replaceState(null,"","#"+(name?encodeURIComponent(name):""));
  // Never leave the previous session's screen up while the new one loads: a known screen shows at
  // once, otherwise a skeleton until the first answer. The marker differs from any real screen.
  const p=$("pre");p.dataset.raw="\u0000";
  if(!previewCache.has(name))p.replaceChildren(screenSkeleton());
}
function showSessionView(){
  if(board.on)setBoard(false);
  closeController();
}
function select(name){
  showSessionView();
  if(!sessions.some(s=>s.name===name))return;
  if(name===active){drawer(false);return}
  activate(name);
  // A screen fetched quietly since the last list is shown now, not after the next one.
  Object.assign(cur(),previewCache.get(name)||{});
  drawer(false);renderTabs();show();screenNow(name);load();
  // The question card is asked for alongside the list, not after it.
  if(question.name!==name)loadQuestion();
}
function openHelp(){if(!$("help_dlg").open)$("help_dlg").showModal()}
function showClosedDrafts(){
  drawer(false);sheet(false);
  renderClosedDraftList({box:$("closed_drafts"),drafts:closedDrafts,copy:text=>copyToClipboard(text,window),remove:name=>{closedDrafts.delete(name);saveClosedDrafts();showClosedDrafts()},translate:tr});
  if(!$("draft_dlg").open)$("draft_dlg").showModal();
}
function saveClosedDrafts(){
  try{deckSessionStorage.setItem("cc.closed-drafts",JSON.stringify([...closedDrafts]))}catch(e){}
  $("s_drafts").style.display=closedDrafts.size?"flex":"none";
  $("b_drafts").style.display=closedDrafts.size?"flex":"none";
}

let loadingSessions=null,sessionsQueued=false,queuedSessions=null;
const previewCache=new Map();
function load(){
  if(document.hidden)return Promise.resolve();
  // A caller arriving mid-request (e.g. right after a mutation) must wait for a list fetched after it.
  if(loadingSessions)return queuedSessions||(queuedSessions=loadingSessions.then(()=>{queuedSessions=null;return loadingSessions||load()}));
  const pending=loadSessions().finally(()=>{
    // A computer switch may have started a newer request; only the owner clears the guard.
    if(loadingSessions!==pending)return;
    loadingSessions=null;if(sessionsQueued){sessionsQueued=false;if(!queuedSessions)load()}
  });return loadingSessions=pending;
}
async function loadSessions(){
  const requested=active;
  try{
    const revision=previewCache.get(requested)?.preview_revision;
    const preview=requested&&!liveCarries(requested)?"?preview="+encodeURIComponent(requested)+(revision?"&preview_revision="+encodeURIComponent(revision):""):"";
    const{sessions:list,host}=await api("/api/sessions"+preview);
    if(!Array.isArray(list))throw new OfflineError(tr("Панель вернула неожиданный ответ"));
    const hostChanged=host&&JSON.stringify(host)!==JSON.stringify(currentHost);
    if(host)currentHost=host;
    if(hostChanged){renderTitle();renderSessionContainers();if(nativeWindows()&&!newPreset){newRuntime="windows";renderNewRuntime()} if(projectTab==="files"&&files.listing)renderFiles()}
    setConnection("online");
    for(const s of list){
      if(s.preview!==undefined||s.preview_ansi!==undefined)previewCache.set(s.name,{preview:s.preview,preview_ansi:s.preview_ansi,model:s.model,preview_revision:s.preview_revision});
      else Object.assign(s,previewCache.get(s.name)||{});
    }
    for(const s of list){
      const busy=state(s)==="busy";
      if(wasBusy.get(s.name)&&!busy&&s.name!==active)attention.add(s.name);
      wasBusy.set(s.name,busy);noteQuiet(selectedDeck,s);
    }
    const names=new Set(list.map(s=>s.name));
    for(const[n,f]of frames)if(!names.has(n)){f.remove();frames.delete(n);attention.delete(n)}
    const first=!load.done,previousActive=active;load.done=true;
    sessions=list;keepShown(deckLocalStorage,selectedDeck,"sessions",sessionsToKeep(list));
    for(const[n,f]of frames){const session=sessions.find(x=>x.name===n);f.inert=isLocal(session)&&!session.running}
    if(!active||!names.has(active)){
      activate(sessions.length?sessions.reduce((latest,s)=>Number(s.activity)>Number(latest.activity)?s:latest).name:null);
    }
    for(const[name,text]of messageDrafts)if(!names.has(name)){
      if(text)closedDrafts.set(name,text);messageDrafts.delete(name);previewCache.delete(name);
    }
    for(const[name,images]of imageAttachments)if(!names.has(name)){
      for(const image of images)if(image.preview)URL.revokeObjectURL(image.preview);imageAttachments.delete(name);sendStates.delete(name);
    }
    saveClosedDrafts();
    if(active!==requested)sessionsQueued=true;
    if(first&&!active&&isMobile())drawer(true);
    warmScreens();warmTerminals();
    renderTabs();renderTitle();renderSessionContainers();
    const s=cur(),m=curMode();
    if(first||active!==previousActive||!s||(m==="term"&&!frames.has(active)))show();
    else if(m==="screen")updateScreen(s);
    loadQuestion();
  }catch(e){if(e.offline)setConnection("offline");else toast(e.message)}
}
async function post(path,body,ask){
  if(panelUpdating){toast(tr("Панель обновляется. Дождитесь завершения."));return false}
  if(ask&&!await confirmAction(ask.title,ask))return false;
  try{const result=await api(path,body);await load();return result}catch(e){toast(e.message);return false}
}
function openRename(){
  const s=cur();if(!s)return;
  $("session_title").value=sessionTitle(s);$("rename_dlg").dataset.session=s.name;
  $("rename_dlg").showModal();$("session_title").focus({preventScroll:true});
}
async function saveSessionTitle(){
  await saveSessionName({request:api,input:$("session_title"),button:$("rename_save"),dialog:$("rename_dlg"),refresh:load,notify:toast});
}
function restart(m){
  const s=cur();if(!s)return;const a=agentLabel(s);
  const title=m==="new"?tr("Перезапустить {0} в «{1}» с НОВЫМ разговором?",[a,sessionTitle(s)]):tr("Перезапустить {0} в «{1}», продолжив разговор?",[a,sessionTitle(s)]);
  post("/api/restart",{name:active,mode:m},{title,confirm:tr("Перезапустить")});
}
async function kill(){
  const s=cur();if(!s)return;
  await post("/api/kill",{name:s.name},{title:tr("Закрыть сессию «{0}»? Агент будет остановлен.",[sessionTitle(s)]),confirm:tr("Закрыть сессию"),danger:true});
}
// Same folder, agent, permissions and model as the open session, with a fresh conversation.
async function duplicateSession(){
  const s=cur();if(!s)return;
  const source=s.source&&["kimi","lmstudio","provider"].includes(s.source.kind)?{kind:s.source.kind,profile:s.source.profile,provider:s.source.provider,model:s.source.model}:undefined;
  const base={name:s.name,agent:["claude-kimi","claude-provider"].includes(s.agent)?"claude":s.agent||"claude",skip:s.skip};
  const payload=s.runtime==="windows"?{...base,runtime:"windows",windows_path:mntToWindowsPath(s.path)||s.path,source}:{...base,path:s.path,source};
  const created=await post("/api/new",payload);
  if(created)select(created.name);
}
let uploading=false,choosingImages=false;
const imageAttachments=new Map();
const attachmentsFor=name=>imageAttachments.get(name)||[];
function renderAttachments(){
  const list=$("attachments");list.replaceChildren();
  for(const entry of attachmentsFor(active)){
    const chip=el("div","attachment");
    if(entry.preview){const img=document.createElement("img");img.src=entry.preview;img.alt="";chip.append(img)}
    chip.append(el("span","",entry.label));
    const remove=el("button","","×");remove.type="button";
    remove.setAttribute("aria-label",tr("Убрать ")+entry.label);remove.disabled=sending||uploading;
    remove.onclick=()=>{
      api("/api/discard_upload",{name:active,attachments:[entry.attachment]}).catch(e=>toast(e.message));
      imageAttachments.set(active,attachmentsFor(active).filter(x=>x!==entry));
      if(entry.preview)URL.revokeObjectURL(entry.preview);renderAttachments();
    };
    chip.append(remove);list.append(chip);
  }
  $("b_attach").disabled=!active||sending||uploading||panelUpdating;
  $("b_later").disabled=!active||panelUpdating;
  $("b_send").disabled=sending||uploading||panelUpdating;
}
// XHR instead of fetch: large phone videos take minutes and need visible progress.
// The file goes as a raw body: a phone never holds a base64 copy of a large video in memory.
// `started` is given a way to stop it.
function uploadRequest(address,contentType,payload,progress,started=()=>{}){
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();xhr.open("POST",address);xhr.setRequestHeader("Content-Type",contentType);
    started(()=>xhr.abort());xhr.onabort=()=>reject(new Error("stopped"));
    xhr.upload.onprogress=e=>{if(e.lengthComputable)progress(Math.round(e.loaded/e.total*100))};
    xhr.onerror=()=>reject(new Error(tr("Не удалось загрузить файл: нет соединения")));
    xhr.onload=()=>{
      if(xhr.status===401){try{stashDrafts()}catch(e){}location.href="/login";return reject(new Error("login required"))}
      let data={};try{data=JSON.parse(xhr.responseText)}catch(e){data={error:xhr.statusText}}
      if(xhr.status>=200&&xhr.status<300)resolve(data);
      else{const error=new Error(data.error||xhr.statusText);error.status=xhr.status;reject(error)}
    };
    xhr.send(payload);
  });
}
// A photo picked from the iPhone library is exported as it is read, and its size can differ from what is
// then sent; the computer would see a cut-off upload at 100%. Read whole first, it is sent exactly as read.
const UPLOAD_READ_FIRST=64*1024*1024;
async function uploadBody(file){
  if(file.size>UPLOAD_READ_FIRST)return file;
  try{return new Blob([await file.arrayBuffer()],{type:file.type})}
  catch(e){throw new Error(tr("Не удалось прочитать файл"))}
}
async function uploadFile(name,file,image,progress){
  const query="?name="+encodeURIComponent(name)+"&filename="+encodeURIComponent(file.name||"file");
  image=await uploadBody(image);
  try{return await uploadRequest(activePath("/api/upload_raw"+query),"application/octet-stream",image,progress)}
  catch(error){
    if(error.status!==404)throw error;
    // A connected DeckAway older than 1.9 only knows the JSON upload.
    return uploadRequest(activePath("/api/upload"),"application/json",JSON.stringify({name,data:await readImageData(image),filename:file.name||"file"}),progress);
  }
}
function chooseImages(){
  if(!active||sending||uploading||panelUpdating)return;
  choosingImages=true;
  $("image_files").click();
}
function readImageData(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);
    reader.onerror=()=>reject(new Error(tr("Не удалось прочитать файл")));reader.readAsDataURL(file);
  });
}
async function prepareImage(file){
  if(["image/png","image/jpeg","image/webp","image/gif"].includes(file.type))return file;
  // Safari can decode some photo formats that the terminal agents do not accept.
  const url=URL.createObjectURL(file),img=new Image();
  try{
    await new Promise((resolve,reject)=>{img.onload=resolve;img.onerror=()=>reject(new Error(tr("Выберите PNG или JPEG: этот формат не удалось открыть")));img.src=url});
    const scale=Math.min(1,4096/Math.max(img.naturalWidth,img.naturalHeight));
    const canvas=document.createElement("canvas");canvas.width=Math.max(1,Math.round(img.naturalWidth*scale));canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));
    const ctx=canvas.getContext("2d");ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height);
    return await new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(new Error(tr("Не удалось подготовить изображение"))),"image/jpeg",0.9));
  }finally{URL.revokeObjectURL(url)}
}
async function uploadImages(files){
  if(!active||sending||uploading||panelUpdating||!files.length)return;
  const name=active;
  if(agentOf(cur())==="shell"){toast(tr("Откройте сессию агента: в терминал файлы не прикладываются"));return}
  if(attachmentsFor(name).length+files.length>MAX_ATTACHMENTS){toast(tr("Можно приложить до 10 файлов"));return}
  uploading=true;renderAttachments();
  sendStates.set(name,{text:tr("Загружаю файлы…"),phase:"pending"});renderSendState();
  let failed="";
  for(const file of files){
    try{
      const isImage=file.type.startsWith("image/");
      const limit=200*1024*1024;
      if(file.size>limit)throw new Error(tr("Файл слишком большой: максимум 200 МБ"));
      let image=file;
      if(["image/heic","image/heif"].includes(file.type)){try{image=await prepareImage(file)}catch(e){image=file}}
      const result=await uploadFile(name,file,image,percent=>{
        sendStates.set(name,{text:tr("Загружаю файлы…")+" "+percent+"%",phase:"pending"});if(active===name)renderSendState();
      });
      imageAttachments.set(name,[...attachmentsFor(name),{attachment:result.attachment,label:file.name||tr("Файл"),preview:result.kind==="image"||(result.kind===undefined&&isImage)?URL.createObjectURL(image):null}]);
    }catch(e){failed=e.message;toast(e.message)}
  }
  uploading=false;
  // After the loop: the next file's progress would otherwise leave "uploading" on screen for good.
  sendStates.set(name,failed?{text:tr("Не удалось приложить: ")+failed,error:true}:{text:tr("Файлы приложены · нажмите ↑ для отправки"),phase:"success"});
  renderAttachments();renderSendState();
}
$("image_files").addEventListener("cancel",()=>{choosingImages=false});
// Browsers without the cancel event only report that the picker closed via focus/visibility.
function settleImageChoice(){if(choosingImages)setTimeout(()=>{choosingImages=false},1000)}
addEventListener("focus",settleImageChoice);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)settleImageChoice()});
$("image_files").addEventListener("change",e=>{choosingImages=false;const files=Array.from(e.target.files||[]);e.target.value="";uploadImages(files)});
watchFileDrops(window);

let sending=false;
const sendStates=new Map();
// "Sent", "Files attached": read for a few seconds, then the limits line comes back in their place.
const CONFIRMATION_MS=4000;
function confirmationSeen(status){
  if(!status)return true;
  if(status.phase!=="success")return false;
  if(!status.until){status.until=Date.now()+CONFIRMATION_MS;setTimeout(renderSendState,CONFIRMATION_MS+50)}
  return Date.now()>=status.until;
}
function renderSendState(){
  const status=sendStates.get(active),d=$("send_state"),shown=d.dataset.line;
  delete d.dataset.line;  // Set again only while the limits are what is shown.
  const session=cur(),settled=confirmationSeen(status);
  if(isLocal(session)&&!session.running){d.textContent=agentLabel(session)+tr(" не запущен")}
  else if(session?.slept&&!session.running&&settled){
    // Redrawn every second: the same button stays, or a tap on it would land on a node already gone.
    const line=sleepLine(session);if(shown!==line.outerHTML)d.replaceChildren(line);d.dataset.line=line.outerHTML;
  }
  else if(isLocal(session)&&settled){
    const profile=lmData.profiles.find(p=>p.id===session.source.profile);
    if(profile){
      const metrics=localUsage({...profile,activity:(profile.activity||[]).filter(a=>!a.binding||a.binding===session.source.binding),performance:profile.measurements?.session?.[session.source.model]||profile.performance});
      d.replaceChildren(el("span","composer-model",shortModel(session.source.model)),metrics);
    }else d.textContent=shortModel(session.source.model);
  }else{
    const line=session&&settled?sessionStatus(session):null;
    // The status is live for screen readers; re-rendering identical text every second would be re-announced.
    if(line){const sign=line.outerHTML;if(shown!==sign)drawQuotas(d,line);d.dataset.line=sign;fitQuotas(d.parentElement)}
    else d.textContent=status?status.text:(isMobile()?tr("Enter ↵ · ↑ отправить"):tr("Enter отправить · ⇧Enter ↵"));
  }
  d.classList.toggle("error",Boolean(status&&status.error));
  d.classList.toggle("pending",Boolean(status&&status.phase==="pending"));
  d.classList.toggle("success",Boolean(status&&status.phase==="success"&&!settled));
}
// Upkeep (integrations/upkeep.py) stopped this idle agent: one tap, or simply a message, continues the conversation.
function sleepLine(s){
  const days=Math.max(1,Math.round((now()-s.activity)/86400));
  const wake=el("button","wake-btn",tr("Разбудить"));wake.type="button";wake.dataset.session=s.name;wake.onclick=()=>wakeSession(s.name);
  return el("span","sleep-line",tr("{0} остановлен: {1} дн. без работы. Сообщение разбудит его",[agentLabel(s),days])," ",wake);
}
async function wakeSession(name){
  sendStates.set(name,{text:tr("Продолжаю разговор…"),phase:"pending"});renderSendState();
  await post("/api/restart",{name,mode:"continue"});
  sendStates.delete(name);renderSendState();
}
async function send(){
  const t=$("msg");if(sending||uploading||panelUpdating||!active||(!t.value.trim()&&!attachmentsFor(active).length))return;
  if(isLocal(cur())&&!cur().running){sendStates.set(active,{text:agentLabel(cur())+tr(" не запущен"),error:true});renderSendState();return}
  // Bound to the computer it was typed on: switching computers meanwhile does not stop or misroute it.
  const deck=selectedDeck,epoch=deckEpoch,name=active,text=t.value,images=attachmentsFor(active).slice();
  const sent=new Set(images.map(x=>x.attachment)),store=deckSessionStorage;
  sending=true;renderAttachments();
  sendStates.set(name,{text:tr("Отправляю…"),phase:"pending"});renderSendState();
  try{
    const result=await api(instancePath(deck,"/api/send"),{name,text,attachments:[...sent]},true);
    for(const image of images)if(image.preview)URL.revokeObjectURL(image.preview);
    if(selectedDeck!==deck){forgetStashedSend(store,name,text,sent);return}
    imageAttachments.set(name,attachmentsFor(name).filter(x=>!sent.has(x.attachment)));
    if(messageDrafts.get(name)===text)messageDrafts.delete(name);
    if(active===name&&t.value===text){t.value="";t.style.height=""}
    sendStates.set(name,result?.woke?{text:tr("Агент просыпается: сообщение уйдёт, когда он будет готов"),phase:"success"}
      :{text:tr("Отправлено в ")+agentLabel(sessions.find(s=>s.name===name))+" · "+new Date().toLocaleTimeString(DATE_LOCALE,{hour:"2-digit",minute:"2-digit"}),phase:"success"});
    // The pictures leave with the text, not a list request later.
    renderAttachments();renderSendState();
    await load();
    if(active===name)$("pre").scrollTop=$("pre").scrollHeight;
  }catch(e){
    // The draft stays where it was typed; from another computer only a notice is left.
    if(epoch===deckEpoch)sendStates.set(name,{text:tr("Не отправлено: ")+e.message,error:true});
    else toast(tr("Не отправлено: ")+e.message);
  }finally{
    sending=false;renderAttachments();renderSendState();
  }
}
// The computer was switched while sending: its draft now sits in that computer's stash, so the
// message that did arrive is removed there and does not come back when the user returns.
function forgetStashedSend(store,name,text,sent){
  const edit=(key,change)=>{try{const raw=store.getItem(key);if(raw)store.setItem(key,JSON.stringify(change(JSON.parse(raw))))}catch(e){}};
  edit("cc.session-drafts",drafts=>drafts.filter(([n,v])=>!(n===name&&v===text)));
  edit("cc.reload-draft",draft=>draft&&draft.name===name&&draft.text===text?{name,text:""}:draft);
  edit("cc.reload-images",list=>list.map(([n,items])=>n===name?[n,items.filter(x=>!sent.has(x.attachment))]:[n,items]));
}
$("session_keys").addEventListener("pointerdown",e=>{if(e.target.closest("button"))e.preventDefault()});
function key(k){if(active&&!sending&&!uploading&&!panelUpdating)post("/api/send",{name:active,key:k})}
async function logout(){
  try{stashDrafts()}catch(e){}
  try{
    const response=await fetch("/logout",{method:"POST"});
    if(!response.ok){toast(tr("Не удалось выйти. Повторите попытку."));return}
  }catch(e){toast(tr("Нет связи с панелью"));return}
  signedOut=true;forgetShown(localStore);forgetShown(sessionStore);
  location.href="/login";
}
function toggleKeys(){const expanded=$("keys").classList.toggle("expanded");$("b_keymore").setAttribute("aria-expanded",String(expanded));fitKeyRow()}
// keepMore: "…" stays even if every key fits, because it also opens the agent's commands.
function fitKeys(keepMore){
  const box=$("keys"),more=$("b_keymore"),keys=[...box.children].filter(k=>k!==more);
  for(const k of keys)k.classList.remove("key-overflow");
  more.classList.remove("all-fit");
  if(box.classList.contains("expanded")||!box.clientWidth)return;
  if(!keepMore&&box.scrollWidth<=box.clientWidth){more.classList.add("all-fit");return}
  // Extra keys go first, then Codex's question keys, the higher numbers, ← and →, so ⏎ stays on the narrowest screens.
  const has=name=>k=>k.classList.contains(name),primary=has("key-primary"),question=has("question-key"),num=has("num");
  const main=keys.filter(k=>primary(k)&&!question(k)),back=list=>list.reverse();
  const order=[back(keys.filter(k=>!primary(k))),back(keys.filter(question)),back(main.filter(num)),main.filter(k=>!num(k))].flat();
  for(const k of order){if(box.scrollWidth<=box.clientWidth)break;if(k.offsetParent)k.classList.add("key-overflow")}
}
// The quick prompts follow: they share "…" with the keys whenever the keys show it.
// In a wide window the keys and the quick prompts share a row. Decided once, in order, so neither depends on
// the other's result: all keys fit beside the prompts' own buttons, or the keys fold and take the whole row
// (less the room of saved prompts, which stay visible either way).
const QUICK_ROOM=140,QUICK_BUTTONS=88;
function fitKeyRow(){
  const composer=$("session_composer"),session=cur();
  const saved=Boolean(session&&quickChips(agentOf(session),quick.saved).length);
  composer.style.setProperty("--quick-room",(saved?QUICK_ROOM:QUICK_BUTTONS)+"px");
  fitKeys();
  if(!$("b_keymore").classList.contains("all-fit")&&!$("keys").classList.contains("expanded")){
    composer.style.setProperty("--quick-room",(saved?QUICK_ROOM:0)+"px");fitKeys(true);
  }
  renderQuickPrompts();
}
// Watched: the room the row is given, never the row itself. Its own width follows what fitKeys() hides, so a
// row that watches itself fits, shrinks, is fitted again and blinks without end.
if(window.ResizeObserver){
  const room=new Map();
  const watch=new ResizeObserver(entries=>{
    let changed=false;
    for(const entry of entries){const width=Math.round(entry.contentRect.width);if(room.get(entry.target)!==width){room.set(entry.target,width);changed=true}}
    if(changed)fitKeyRow();
  });
  for(const id of ["session_composer","terminal_keys"])watch.observe($(id));
}
function hideKeyboard(){
  const focused=document.activeElement;
  if(focused&&typeof focused.blur==="function")focused.blur();
  document.body.classList.remove("message-focused");
  requestAnimationFrame(fitViewport);
}
// The keyboard button shown while typing takes room from the keys, so they are fitted again.
$("msg").addEventListener("focus",()=>{document.body.classList.add("message-focused");fitKeyRow()});
$("msg").addEventListener("blur",()=>{document.body.classList.remove("message-focused");fitKeyRow()});

// The field grows with its text. Its height includes the border (border-box), otherwise it stays 2 px
// short and Safari scrolls it on every key. It is collapsed and measured again only when the text got
// shorter: typing forward changes the height only when a line is added.
let msgLength=0,msgLines=1;
function fitMessage(box){
  if(!box.offsetParent)return;  // Not on screen: nothing to measure; the next input sizes it.
  const lines=box.value.split("\n").length;
  if(box.value.length<msgLength||lines<msgLines||!box.value)box.style.height="";
  msgLength=box.value.length;msgLines=lines;
  const border=box.offsetHeight-box.clientHeight,next=Math.min(box.scrollHeight+border,160)+"px";
  if(box.style.height!==next&&(box.scrollHeight>box.clientHeight||!box.style.height))box.style.height=next;
}
$("msg").addEventListener("input",e=>{
  if(active)messageDrafts.set(active,e.target.value);fitMessage(e.target);
  // A failure is about the last attempt; it must not stand over the next one.
  if(active&&sendStates.get(active)?.error){sendStates.delete(active);renderSendState()}
});
$("msg").addEventListener("keydown",e=>{
  if(e.key==="Enter"&&!e.shiftKey&&(isMobile()?false:true)&&!e.isComposing){e.preventDefault();send()}
  else if(e.key==="Enter"&&(e.metaKey||e.ctrlKey)){e.preventDefault();send()}
});
// The sidebar's bottom line is as high as the session's, so the border above both is one line. That row
// changes height (a second line on a phone, hidden for a shell), so it is measured, not assumed.
if(window.ResizeObserver)new ResizeObserver(()=>document.documentElement.style.setProperty("--meta-height",$("session_meta").offsetHeight+"px")).observe($("session_meta"));
$("q").addEventListener("input",renderTabs);
// Sessions are rarely searched: the field opens from its button and takes its filter away when closed.
function toggleFind(on=$("side_find").hidden){
  const q=$("q");$("side_find").hidden=!on;$("b_find").setAttribute("aria-expanded",String(on));
  if(on)q.focus();else if(q.value){q.value="";renderTabs()}
}
$("q").addEventListener("keydown",e=>{if(e.key==="Escape"){e.preventDefault();toggleFind(false);$("b_find").focus()}});
$("search_form").addEventListener("submit",e=>{e.preventDefault();runOutputSearch()});
$("search_q").addEventListener("focus",()=>{if(outputSearch.result||outputSearch.busy||outputSearch.error)showSearchPop(true)});
$("search_q").addEventListener("keydown",e=>{if(e.key==="Escape"){e.preventDefault();e.stopPropagation();closeOutputSearch()}});
// Results float under the bar; a tap or click anywhere else folds them away and keeps the query.
document.addEventListener("pointerdown",e=>{if(!$("search_pop").hidden&&!$("search_pop").contains(e.target)&&!$("search_form").contains(e.target))showSearchPop(false)});
$("palette_q").addEventListener("input",filterPalette);
$("palette_q").addEventListener("keydown",paletteKey);
// A click on the backdrop (outside the box) closes the switcher, as Escape does.
$("palette_dlg").addEventListener("close",()=>{$("palette_q").setAttribute("aria-expanded","false");$("palette_q").removeAttribute("aria-activedescendant")});
$("palette_dlg").addEventListener("click",e=>{if(e.target===$("palette_dlg"))$("palette_dlg").close()});

/* ---------- GitHub ---------- */
const GH_ICON='<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>';
let repos=[],ghLogin=null;
async function ghStatus(){const epoch=deckEpoch;try{const st=await api("/api/github/status");if(epoch!==deckEpoch)return;ghLogin=st.connected?st.login:null;keepShown(deckLocalStorage,selectedDeck,"github",{login:ghLogin})}catch(e){if(epoch===deckEpoch)ghLogin=null}return ghLogin}
async function ghConnect(){if(await post("/api/github_login",{})){if($("dlg").open)$("dlg").close();select("github-login");setMode("screen")}}
function btn(label,cls,fn,title){const b=el("button",cls||"",label);b.onclick=fn;if(title)b.title=title;return b}
let lastGh=0,lastAg={},usageData={};
const githubChecks=new Set();
async function checkGithubFoot(force){
  const epoch=deckEpoch;
  if(document.hidden||githubChecks.has(epoch))return;
  githubChecks.add(epoch);
  try{
    try{const agents=await api("/api/agents");if(epoch!==deckEpoch)return;lastAg=agents;if($("dlg").open){renderAgentPicker();renderNewAgentReadiness()}}catch(e){}
    if(epoch!==deckEpoch)return;
    if(force===true||Date.now()-lastGh>30000||sessions.some(s=>s.name==="github-login")){await ghStatus();if(epoch===deckEpoch)lastGh=Date.now()}
    if(epoch===deckEpoch)renderInteg();
  }finally{githubChecks.delete(epoch)}
}
async function loadUsage(){if(document.hidden)return;try{usageData=await api("/api/usage");keepShown(deckLocalStorage,selectedDeck,"usage",usageData)}catch(e){}integReady.usage=true;renderInteg()}

// The room changes without the window: the sidebar folds, the project panel docks, the keyboard closes.
const quotaBoxes=[$("send_state").parentElement,$("ctl_limits")];
if(window.ResizeObserver){
  const watch=new ResizeObserver(changed=>changed.forEach(({target})=>fitQuotas(target)));
  quotaBoxes.forEach(box=>watch.observe(box));
}else addEventListener("resize",()=>quotaBoxes.forEach(box=>fitQuotas(box)));
let hubSignature="";
function renderInteg(){
  renderSendState();
  const signature=JSON.stringify([lastAg,ghLogin,telegramConfig,lmData.profiles,panelVersion]);
  if($("settings_dlg").open&&signature!==hubSignature&&!$("settings_dlg").contains(document.activeElement)){hubSignature=signature;renderHub()}
}
hubInit();
async function saveProjectDirectory(){
  await saveDirectorySetting({request:api,input:$("project_directory"),button:$("project_directory_save"),notify:toast,translate:tr});
}
async function loadDeckSettings(){
  const [data,network]=await Promise.all([gatewayApi("/api/decks"),gatewayApi("/api/network")]);
  const current=data.decks.find(deck=>deck.id===selectedDeck);
  panelOrigins=current?[current.url,location.origin]:[location.origin,"http://"+network.bind_host+":"+network.bind_port,"http://127.0.0.1:"+network.bind_port,"http://localhost:"+network.bind_port];
  if(!current&&network.public_url)panelOrigins.push(network.public_url);
  const names=()=>populateDeckSelector($("deck_select"),data.decks,selectedDeck,network.name,(name,id)=>hereName(name,id,here.found,tr));
  names();
  // The computer this browser runs on is named so: with it selected, nothing on screen is far away.
  findHere(network,data.decks).then(found=>{if(found!==null&&deckDirectory.decks===data.decks){names();renderSessionContainers();renderTitle();if(projectTab==="files"&&files.listing)renderFiles()}});
  // Most installs have a single machine; the switcher appears once another DeckAway is connected.
  $("deck_switch").hidden=!data.decks.length&&!selectedDeck;$("deck_direct").hidden=!selectedDeck;
  deckDirectory={decks:data.decks,name:network.name,network};loadOtherDecks();loadControllers(true);
  keepShown(localStore,"","decks",decksToKeep(data,network));
  if(Date.now()-fleet.loadedAt>10*60*1000||$("settings_dlg").open)loadFleet();else renderFleet();
  renderComputers(data,network);
  if(selectedDeck&&!data.decks.some(d=>d.id===selectedDeck))switchDeck("");
}
// Sessions of every connected machine, so switching environments is one tap from the sidebar.
let deckDirectory={decks:[],name:"",network:{}},otherDecks=[],deckOpen={};
const otherRequests=new Map();
const otherBusy=new Map(),otherAttention=new Set();
try{deckOpen=JSON.parse(localStore.getItem("cc.deck-open")||"{}")||{}}catch(e){}
const currentDeckName=()=>selectedDeck?deckDirectory.decks.find(d=>d.id===selectedDeck)?.name||"DeckAway":deckDirectory.name||tr("Этот компьютер");
async function loadOtherDecks(){
  if(document.hidden)return;
  if(!deckDirectory.decks.length){if(otherDecks.length){otherDecks=[];renderTabs()}return}
  const epoch=deckEpoch;
  const targets=[{id:"",name:deckDirectory.name||tr("Этот компьютер")},...deckDirectory.decks.map(d=>({id:d.id,name:d.name}))].filter(d=>d.id!==selectedDeck);
  otherDecks=otherDecks.filter(d=>targets.some(t=>t.id===d.id));
  await Promise.all(targets.map(async d=>{
    const previous=otherRequests.get(d.id);
    if(previous?.epoch===epoch&&(previous.pending||Date.now()<previous.retry))return;
    const request={epoch,pending:true,retry:0};otherRequests.set(d.id,request);
    let result;
    try{const res=await api(instancePath(d.id,"/api/sessions"),null,true);result={...d,sessions:res.sessions,host:res.host||null};if(!Array.isArray(result.sessions))throw new Error()}
    catch(e){const known=otherDecks.find(x=>x.id===d.id);result={...d,sessions:[],error:true,lastCount:known?.error?known.lastCount:known?.sessions.length};request.retry=Date.now()+30000}
    finally{request.pending=false}
    if(epoch!==deckEpoch||otherRequests.get(d.id)!==request)return;
    // Publish independently: an offline computer must not hold back another computer's fresh list.
    otherDecks=targets.map(target=>target.id===d.id?result:otherDecks.find(x=>x.id===target.id)).filter(Boolean);
    if(!result.error)keepShown(instanceStorage(localStore,d.id),d.id,"sessions",sessionsToKeep(result.sessions));
    for(const s of result.sessions){
      const key=d.id+"/"+s.name,busy=state(s)==="busy";
      if(otherBusy.get(key)&&!busy)otherAttention.add(key);
      otherBusy.set(key,busy);noteQuiet(d.id,s);
    }
    renderTabs();
  }));
}
function deckHeader(deck,current){
  const key=deck.id||"local",open=current||deckOpen[key]!==false;
  const head=el(current?"div":"button","deck-head"+(current?" current":"")+(deck.error?" off":""),svgIcon("monitor"),el("span","deck-name",deck.name),
    el("span","deck-count",deck.error?tr("Недоступен")+(deck.lastCount===undefined?"":" · "+tr("Последнее число сессий: {0}",[deck.lastCount])):String(deck.count)));
  // A connected computer behind the latest release shows an arrow; Settings → Network updates it.
  if(!current&&fleet.versions.get(deck.id)?.update){const mark=el("span","deck-update","↑");mark.title=tr("Доступно обновление");head.append(mark)}
  if(!current){
    head.type="button";head.dataset.deck=key;head.setAttribute("aria-expanded",String(open));head.append(svgIcon(deck.error?"restart":open?"chevron-down":"chevron-right"));
    head.onclick=()=>{deckOpen[key]=!open;try{localStore.setItem("cc.deck-open",JSON.stringify(deckOpen))}catch(e){}renderTabs()};
  }
  if(deck.error){head.title=tr("Повторить подключение");head.setAttribute("aria-label",head.textContent+" · "+head.title);head.removeAttribute("aria-expanded");head.onclick=()=>{otherRequests.delete(deck.id);loadOtherDecks()};return head}
  return el("div","head-row",head,addButton(tr("Создать на «{0}»",[deck.name]),()=>newSessionOn(deck.id,{})));
}
// A project heading with its own "+": a new session in that folder, on that computer.
function groupHeader(deckId,group,list){
  const folder=groupFolder(list.find(s=>s.group===group)?.path||"",group);
  if(!folder)return el("div","grp",group);
  return el("div","head-row grp-row",el("div","grp",group),addButton(tr("Создать в «{0}»",[group]),()=>newSessionOn(deckId,{path:folder,project:group})));
}
// The project folder is the path component named like the group (a "<name>.worktrees" sibling counts as it).
function groupFolder(path,group){
  const parts=path.split("/");
  for(let i=parts.length-1;i>0;i--)if(parts[i]===group||parts[i]===group+".worktrees")return [...parts.slice(0,i),group].join("/");
  return "";
}
function addButton(label,run){
  const b=el("button","row-add",svgIcon("plus"));b.type="button";b.setAttribute("aria-label",label);b.title=label;
  b.onclick=e=>{e.stopPropagation();run()};return b;
}
// The form opens on the right computer; a refused switch (a send in progress) never opens it on the wrong one.
function newSessionOn(deckId,preset){
  if(deckId!==selectedDeck){switchDeck(deckId);if(selectedDeck!==deckId)return}
  openNew(preset);
}
function renderDeckSection(box,deck,q){
  const list=deck.sessions.filter(s=>matchesSessionQuery(s,q));
  const projects=ctlRows(deck.id,q);
  if(q&&!list.length&&!projects.length)return;
  box.append(deckHeader({...deck,count:list.length},false));
  if(deckOpen[deck.id||"local"]===false)return;
  box.append(...projects);
  // A computer with no sessions still needs a way to start one without selecting it first.
  if(!deck.sessions.length&&!deck.error){
    const start=el("button","empty-new deck-new",svgIcon("plus"),el("span","",tr("Создать")));start.type="button";
    start.setAttribute("aria-label",tr("Создать на «{0}»",[deck.name]));
    // The switch can be refused (a send in progress); then no session may start on the wrong computer.
    start.onclick=()=>{switchDeck(deck.id);if(selectedDeck===deck.id)openNew()};
    box.append(start);return;
  }
  let grp=null;
  for(const s of list){
    // Project headings as on this computer, so a session reads the same wherever you look from.
    if(s.group&&s.group!==grp){grp=s.group;box.append(groupHeader(deck.id,grp,list))}
    const st=state(s),word=waitingFor(deck.id,s.name)?["ask",tr("ждёт ответа")]:st==="busy"?["busy",tr("работает")]:st==="off"?["off",s.slept?tr("спит"):tr("остановлен")]:null;
    const runtimePrefix=s.runtime==="windows"?[el("span","runtime-pill","Windows")," · "]:[];
    const t=el("div","tab remote",el("span","dot "+st),agentIcon(s),el("div","t",el("div","n",sessionTitle(s)),
      el("div","s",...(word?[el("span","state "+word[0],word[1])," · "]:[]),...runtimePrefix,sessionShortPath(s))),...rowMeta(s));
    if(otherAttention.has(deck.id+"/"+s.name))t.append(el("span","bell"));
    t.title=sessionWhereTooltip(s,deck.name,deck.host,tr);t.tabIndex=0;t.setAttribute("role","button");
    t.onclick=()=>openDeckSession(deck.id,s.name);
    t.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();openDeckSession(deck.id,s.name)}};
    box.append(t);
  }
}
function openDeckSession(identity,name){
  if(identity!==selectedDeck)return switchDeck(identity,name);
  if(!name)return;
  drawer(false);
  if(load.done||sessions.some(s=>s.name===name))select(name);
  else{showSessionView();activate(name);renderTabs();show()}
}
setInterval(loadOtherDecks,10000);
setInterval(pollChanges,15000);
function switchDeck(identity,session=""){
  if(identity===selectedDeck)return;
  if(uploading||choosingImages||question.busy!==null){$("deck_select").value=selectedDeck;toast(tr("Дождитесь окончания отправки или загрузки"));return}
  // An unsaved file would otherwise be saved under the same path on the computer chosen now.
  if(filesDirty()){$("deck_select").value=selectedDeck;toast(tr("Сохраните или закройте файл: он открыт на этом компьютере"));return}
  keepScreens();
  try{stashDrafts();localStore.setItem("cc.deck",identity)}catch(e){$("deck_select").value=selectedDeck;toast(tr("Не удалось сохранить черновик. Очистите поле перед обновлением."));return}
  if(session){
    showSessionView();
    otherAttention.delete(identity+"/"+session);
    try{instanceStorage(localStore,identity).setItem("cc.active",session)}catch(e){}
  }
  for(const dialog of document.querySelectorAll("dialog[open]"))dialog.close();
  drawer(false);sheet(false);hideToast();closeViewer();
  // The computer we leave stays in the sidebar right away; the one we enter shows its known list.
  const target=otherDecks.find(d=>d.id===identity&&!d.error);
  otherDecks=[...otherDecks.filter(d=>d.id!==identity),{id:selectedDeck,name:currentDeckName(),host:currentHost,sessions:sessions.map(({preview,preview_ansi,...rest})=>rest)}];
  deckEpoch++;selectedDeck=identity;
  deckLocalStorage=instanceStorage(localStore,identity);deckSessionStorage=instanceStorage(sessionStore,identity);
  history.replaceState(null,"","#");
  const previousMode=curMode();
  resetInstanceState(target?target.sessions:[],target?.host||null);
  restoreInstance();showRemembered();
  if(mode===null)mode=previousMode;  // A computer without its own choice keeps the current view.
  renderTabs();show();
  load();checkGithubFoot(true);loadUsage();loadLM().then(renderInteg);showCachedServer();loadServer();loadVersion();loadMetrics();loadIntegrations();
  loadDeckSettings().catch(e=>{if(!e.offline)toast(e.message)});
}
// Everything below belongs to one computer; a switch must not carry any of it to the next.
function resetInstanceState(known,host=null){
  for(const key of [...otherAttention,...otherBusy.keys()])if(key.startsWith(selectedDeck+"/")){otherAttention.delete(key);otherBusy.delete(key)}
  // The same session name on another computer is another repository: its panel starts over.
  hist.session=null;if(!filesDirty())files.session=null;
  for(const frame of frames.values())frame.remove();
  frames.clear();wasBusy.clear();attention.clear();previewCache.clear();sendStates.clear();
  sessions=known;currentHost=host;
  question={name:null,data:null,expanded:false,busy:null,textIndex:null};loadingQuestion=false;
  loadingSessions=null;queuedSessions=null;sessionsQueued=false;load.done=false;
  lastAg={};usageData={};resetLocalNow();ghLogin=null;lastGh=0;repos=[];integReady.usage=integReady.lm=false;
  lmData={profiles:[],discovery:{}};lmRefreshPending=null;resetLocalSetup();
  telegramConfig={};panelVersion=null;UI_PANEL_VERSION=null;panelUpdating=false;hubSignature="";
  // Backups, the recovery code and the update entry belong to the computer we leave.
  backupStatus=null;backupSources=new Map();$("backup_code").textContent="";$("backup_code_card").hidden=true;$("backup_join_card").hidden=true;
  for(const id of ["backup_state","backup_status","backup_meta","version_status","version_meta","hub_version"])$(id).replaceChildren();
  $("s_update").style.display="none";
  $("pre").dataset.raw="";$("pre").replaceChildren();$("ver").replaceChildren();
  pendingMetrics();
}
function renderSources(){
  const old=$("n_source").value,win=newRuntime==="windows"&&(windowsOffered()||nativeWindows());
  $("source_row").hidden=!(win?["claude","pi"]:["claude","kimi","pi"]).includes(newAgent);
  const values=[];if(newAgent==="claude")values.push([{kind:"default"},tr("Подписка Claude")]);
  if(!win&&lastAg.kimi_config?.configured&&["claude","kimi"].includes(newAgent))for(const m of ["k3","kimi-for-coding","kimi-for-coding-highspeed"])values.push([{kind:"kimi",model:m},"Kimi · "+m]);
  if(!win&&newAgent==="claude")values.push(...providerSources(savedProviders()));
  if(["claude","pi"].includes(newAgent))for(const p of lmData.profiles||[])for(const m of p.models||[]){
    const source={kind:"lmstudio",profile:p.id,model:m.id},managed=p.managed_release||p.paired_model;
    const offline=managed&&p.status!=="online";
    if(!offline||JSON.stringify(source)===old)values.push([source,offline?tr(p.paired_model?"{0} недоступна":"{0} остановлена",[p.name]):managed?p.name:p.name+" · "+m.name,offline]);
  }
  const options=values.map(([v,label,disabled])=>{const o=el("option","",label);o.value=JSON.stringify(v);o.disabled=Boolean(disabled);return o});
  const picker=$("n_source");
  if(JSON.stringify(options.map(o=>[o.value,o.textContent,o.disabled]))!==JSON.stringify([...picker.options].map(o=>[o.value,o.textContent,o.disabled])))picker.replaceChildren(...options);
if([...$("n_source").options].some(o=>o.value===old))$("n_source").value=old;else if(newAgent==="kimi"&&lastAg.kimi_config?.model)$("n_source").value=JSON.stringify({kind:"kimi",model:lastAg.kimi_config.model});
  renderNewAgentReadiness();
}
function saveLanguage(){
  if(sending||uploading||choosingImages||ctlBusy()){toast(tr("Дождитесь окончания отправки или загрузки"));return}
  try{stashDrafts()}catch(e){toast(tr("Не удалось сохранить черновик. Очистите поле перед обновлением."));return}
  document.cookie="cc_lang="+encodeURIComponent($("ui_language").value)+"; Path=/; Max-Age=31536000; SameSite=Lax"+(location.protocol==="https:"?"; Secure":"");
  location.reload();
}
// Off by default: iOS smart punctuation turns -- into an em dash and straightens nothing back.
function applyAutocorrect(){
  let on=false;try{on=localStore.getItem("cc.autocorrect")==="1"}catch(e){}
  const msg=$("msg");msg.setAttribute("autocorrect",on?"on":"off");msg.setAttribute("autocapitalize",on?"sentences":"none");msg.spellcheck=on;
  $("autocorrect_enabled").checked=on;
}
function saveAutocorrect(){try{localStore.setItem("cc.autocorrect",$("autocorrect_enabled").checked?"1":"0")}catch(e){}applyAutocorrect()}
applyAutocorrect();applyCodeFont();applyContextLimits();
let UI_PANEL_VERSION=null;
async function loadVersion(){
  if(versionLoading===deckEpoch)return;clearTimeout(versionTimer);
  if(document.hidden){versionTimer=setTimeout(loadVersion,60000);return}
  const epoch=versionLoading=deckEpoch;
  try{
    const v=await api("/api/version");if(UI_PANEL_VERSION===null)UI_PANEL_VERSION=v.version;
    renderVersion(v);
  }catch(e){/* The panel is briefly unreachable while its service restarts. */}
  finally{if(versionLoading===epoch)versionLoading=null;versionTimer=setTimeout(loadVersion,panelUpdating?2000:60000)}
}
async function startPanelUpdate(){
  if(panelUpdating||!panelVersion||!panelVersion.can_update)return;
  if(sending||uploading||choosingImages||ctlBusy()){toast(tr("Дождитесь окончания отправки или загрузки"));return}
  sheet(false);
  renderVersion({...panelVersion,job:{phase:"checking",message:tr("Запускаю обновление…")}});
  try{
    const result=await api("/api/update",{});renderVersion({...panelVersion,job:result.job});
  }catch(e){renderVersion({...panelVersion,job:{phase:"error",message:e.message}});toast(e.message)}
  clearTimeout(versionTimer);versionTimer=setTimeout(loadVersion,1000);
}
function updatePanel(){
  if(panelVersion&&panelVersion.job&&panelVersion.job.phase==="done"&&panelVersion.job.version===panelVersion.version&&UI_PANEL_VERSION!==null&&panelVersion.job.version!==UI_PANEL_VERSION)refreshInterface();
  else startPanelUpdate();
}
// The address line never empties: the last known one for this computer shows at once (cached in this
// browser), a skeleton only the very first time, and the fresh answer replaces it in place.
function renderServer(s){
  const box=$("srv"),cc=(s.country||"").toUpperCase();$("srv_flag").replaceChildren();
  if(/^[A-Z]{2}$/.test(cc))$("srv_flag").append(el("span","fl",String.fromCodePoint(...[...cc].map(c=>0x1F1A5+c.charCodeAt(0)))));
  // The address is for the rare look, not for the row: it stays in the hint.
  serverHost=s.hostname||"";if($("srv_count").textContent==="")$("srv_name").textContent=serverHost;
  box.title=[s.city&&`${s.city}, ${cc}`,s.org,s.ip,s.tailscale_ip&&`Tailscale: ${s.tailscale_ip}`].filter(Boolean).join("\n");
}
function showCachedServer(){
  let cached=null;try{cached=JSON.parse(deckLocalStorage.getItem("cc.server")||"null")}catch(e){}
  if(cached&&typeof cached==="object")renderServer(cached);
  else $("srv_flag").replaceChildren(el("span","sk-line srv-skeleton"));
}
async function loadServer(){
  const epoch=deckEpoch;
  try{
    const s=await api("/api/server");if(epoch!==deckEpoch)return;
    const keep={country:s.country,ip:s.ip,tailscale_ip:s.tailscale_ip,hostname:s.hostname,city:s.city,org:s.org};
    renderServer(keep);try{deckLocalStorage.setItem("cc.server",JSON.stringify(keep))}catch(e){}
  }catch(e){if(e.message!==STALE&&$("srv").querySelector(".srv-skeleton"))renderServer({})}
}
async function loadGithub(){
  // A known sign-in and its repositories are shown at once; the check behind them changes them only if needed.
  const known=ghLogin;
  if(known)renderGithub();else{$("gh_body").replaceChildren();$("gh_refresh").style.display="none";$("gh_state").textContent=tr("GitHub: проверяю…")}
  await ghStatus();
  if(!known||ghLogin!==known)renderGithub();
  if(ghLogin)loadRepos(false);
}
function renderGithub(){
  const body=$("gh_body");body.replaceChildren();$("gh_refresh").style.display="none";
  if(!ghLogin){
    $("gh_state").textContent=tr("GitHub не подключён");
    const b=el("button","ghbtn",tr("Подключить GitHub"));b.type="button";b.onclick=ghConnect;body.append(b);return;
  }
  $("gh_state").textContent="GitHub: "+ghLogin;$("gh_refresh").style.display="";
  const q=document.createElement("input");q.type="text";q.id="gh_q";q.className="search";q.placeholder=tr("Поиск репозитория…");q.autocomplete="off";q.setAttribute("autocapitalize","off");
  q.oninput=renderRepos;const list=el("div","");list.id="gh_list";body.append(q,list);
  if(repos.length)renderRepos();
}
async function loadRepos(refresh){
  const list=$("gh_list");if(!list)return;if(refresh||!repos.length)list.textContent=tr("Загружаю…");
  try{repos=(await api("/api/github/repos"+(refresh?"?refresh=1":""),null,false,{timeout:90000})).repos;renderRepos()}catch(e){if(e.message!==STALE)list.textContent=e.message}
}
function renderRepos(){
  const list=$("gh_list"),q=($("gh_q").value||"").toLowerCase();list.replaceChildren();
  const sel=$("n_git").value;
  for(const r of repos.filter(r=>!q||(r.full_name+" "+r.description).toLowerCase().includes(q)).slice(0,100)){
    const url="https://github.com/"+r.full_name+".git";
    const row=el("button","repo"+(sel===url?" sel":""),el("span","rn",r.full_name));row.type="button";
    if(r.private){const lock=el("span","lock",svgIcon("lock"));lock.title=tr("Приватный");row.append(lock)}
    row.append(el("span","rm",(r.pushed_at||"").slice(0,10)));
    row.title=r.description||"";row.onclick=()=>pickRepo(r);list.append(row);
  }
  if(!list.children.length)list.textContent=tr("Ничего не найдено");
}
function pickRepo(r){
  const repo=r.full_name.split("/")[1];
  $("n_git").value="https://github.com/"+r.full_name+".git";$("n_proj").value=repo;renderAdvanced();
  // A Windows session clones into the Windows projects folder (the computer's WSL git does it).
  if($("dlg").classList.contains("windows-run")&&windowsFolder(repo)){$("n_winpath").value=windowsFolder(repo);renderProjectFolders()}
  if(!$("n_name").value||$("n_name").dataset.auto){$("n_name").value=repo.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32);$("n_name").dataset.auto="1"}
  renderRepos();
}
$("n_name").addEventListener("input",e=>{delete e.target.dataset.auto;renderNewRuntime()});

let newAgent="claude";
function pickAgent(a){
  newAgent=a;renderAgentPicker();for(const b of $("agsel").children)b.classList.toggle("on",b.dataset.a===a);
  $("n_skip_row").style.display=["shell","pi"].includes(a)?"none":"";
  if(!["shell","pi"].includes(a))$("n_skip_flag").textContent=AGENTS[a].skip;renderSources();renderNewContainers();renderNewRuntime();
}
// preset: {path, project} from a project heading; the folder is used as is while its name stays in the field.
let newPreset=null;
async function openNew(preset){
  returnToNew=false;if($("settings_dlg").open)$("settings_dlg").close();drawer(false);renderAgentPicker();
  newPreset=typeof preset?.path==="string"?preset:null;resetNewLead();setNewLead(false);
  if(newPreset){
    const winPreset=mntToWindowsPath(newPreset.path);
    if(winPreset){newRuntime="windows";$("n_winpath").value=winPreset}
    else{$("n_proj").value=newPreset.project}
    if(!$("n_name").value||$("n_name").dataset.auto){$("n_name").value=newPreset.project.replace(/[^A-Za-z0-9_-]/g,"-").slice(0,32);$("n_name").dataset.auto="1"}
  }else{
    newRuntime=savedRuntime();
  }
  // The dialog opens at once; the list of folders only feeds the suggestions of its field.
  if(!$("dlg").open){resetNewContainers();$("dlg").showModal()}
  $("n_folders_q").value="";renderProjectFolders();  // The last list of this computer while it is read again.
  loadProjectFolders();
  renderNewContainers();refreshNewContainers();ensureWindows();renderNewRuntime();renderSources();checkGithubFoot();loadGithub();await refreshLMModels();renderSources();
}
async function createSession(){
  if($("n_go").disabled)return;
  if(newLead)return ctlCreate();
  const form=newContainers,epoch=deckEpoch,name=$("n_name").value.trim();
  form.submitting=true;$("n_go").disabled=true;$("n_go").textContent=tr("Создаю…");
  const rawProj=$("n_proj").value.trim();
  const customPath=rawProj==="~"||rawProj.startsWith("~/")||rawProj.startsWith("/")||/^[A-Za-z]:[\\/]/.test(rawProj);
  const project=customPath?undefined:(rawProj||name);
  const path=customPath?rawProj:(newPreset&&project===newPreset.project&&!$("n_git").value.trim()?newPreset.path:undefined);
  const create=customPath?true:undefined;
  const ok=await post("/api/new",{name,path,create,project,git:$("n_git").value.trim(),
    worktree:$("n_wt").checked,branch:$("n_branch").value.trim(),skip:$("n_skip").checked,agent:newAgent,containers:$("n_containers_row").hidden?undefined:$("n_containers").value,source:["claude","kimi","pi"].includes(newAgent)&&$("n_source").value?JSON.parse($("n_source").value):undefined,...newRuntimeFields()});
  form.submitting=false;
  if(form!==newContainers||epoch!==deckEpoch)return;
  renderNewGo();
  if(ok){$("dlg").close();newPreset=null;for(const i of["n_name","n_proj","n_winpath","n_git","n_branch"])$(i).value="";$("n_wt").checked=false;$("n_adv").open=false;renderAdvanced();select(ok.name||name)}
  else refreshNewContainers();
}
function renderAdvanced(){
  $("n_branch_row").hidden=!$("n_wt").checked;
  const git=$("n_git").value.trim().replace(/^https:\/\/github\.com\//,"").replace(/\.git$/,"");
  $("n_adv_hint").textContent=[git,$("n_wt").checked?"worktree":""].filter(Boolean).join(" · ");
}
$("n_git").addEventListener("input",renderAdvanced);

addEventListener("keydown",hotkeys,true);
// Wide layouts can fold the sidebar away for more room; remembered in this browser.
function toggleSidebar(){
  const on=!document.body.classList.contains("side-collapsed");
  document.body.classList.toggle("side-collapsed",on);
  try{localStore.setItem("cc.side-collapsed",on?"1":"")}catch(e){}
}
try{if(localStore.getItem("cc.side-collapsed"))document.body.classList.add("side-collapsed")}catch(e){}
attachResizer($("side_resizer"),"side",()=>document.querySelector("aside"));
attachResizer($("project_resizer"),"project",()=>$("right_pane"));
// Only a change of layout moves the live fields. Switching projects or tabs leaves them in place.
const compactController=matchMedia("(max-width:1000px),(pointer:coarse) and (max-height:500px)");
// Media queries have already changed the geometry when the change event arrives.
const controllerScroll=new WeakMap();
document.querySelector(".ctl-side").addEventListener("scroll",({target})=>{
  if(compactController.matches!==($("ctl_tabs").parentNode===$("ctl_body")))return;
  if(target===$("ctl_talk")){
    if(target.clientHeight)controllerScroll.set(target,target.scrollHeight-target.scrollTop-target.clientHeight<=1?null:target.scrollTop);
  }else if(target.matches(".ctl-watchers,.ctl-watch-form"))controllerScroll.set(target,target.scrollTop);
},true);
function placeControllerPane(){
  const compact=compactController.matches,host=$(compact?"ctl_body":"right_pane");
  const tabs=$("ctl_tabs"),side=document.querySelector(".ctl-side");
  if(tabs.parentNode===host)return;
  // insertBefore detaches the live fields. Capture their state before either move changes layout.
  const active=document.activeElement,field=side.contains(active)||tabs.contains(active)?active:null;
  const selection=field?.selectionStart!=null?[field.selectionStart,field.selectionEnd,field.selectionDirection]:null;
  const talk=$("ctl_talk"),top=ctl.read?controllerScroll.get(talk):null;
  const watch=side.querySelector(".ctl-watchers,.ctl-watch-form"),watchTop=controllerScroll.get(watch);
  const move=(node,before)=>host.moveBefore?host.moveBefore(node,before):host.insertBefore(node,before);
  // Keep the composer visible beside an open question until insertBefore returns focus.
  if(compact&&$("ctl_reply").contains(field))$("ctl_reply").classList.add("held");
  move(tabs,compact?document.querySelector(".ctl-work"):null);
  move(side,null);
  if(field&&field.isConnected&&document.activeElement!==field){
    field.focus({preventScroll:true});
    if(selection)field.setSelectionRange(...selection);
  }
  if(ctl.on)renderController();
  if(ctl.read)talk.scrollTop=top??talk.scrollHeight;
  if(watchTop!=null)watch.scrollTop=watchTop;
}
compactController.addEventListener("change",placeControllerPane);
placeControllerPane();
restorePaneWidths();
// A notification fallback (or a pasted link) can change only the #session part of the address.
addEventListener("hashchange",()=>{
  let name="";try{name=decodeURIComponent(location.hash.slice(1))}catch(e){}
  if(name&&name!==active)select(name);
});
let lastMobile=isMobile();
addEventListener("resize",()=>{
  if(isMobile()!==lastMobile){
    lastMobile=isMobile();
    // Folding, unfolding or rotating switches layouts: an open drawer or menu would be left behind.
    drawer(false);sheet(false);
    try{mode=deckLocalStorage.getItem("cc.mode."+(lastMobile?"m":"d"))}catch(e){mode=null}
    show();
  }
  fitViewport();fitKeyRow();
});

/* Update installed home-screen pages too, without interrupting input. */
let checkingVersion=false;
function stashDrafts(){
  if(active)messageDrafts.set(active,$("msg").value);
  deckSessionStorage.setItem("cc.closed-drafts",JSON.stringify([...closedDrafts]));
  deckSessionStorage.setItem("cc.session-drafts",JSON.stringify([...messageDrafts]));deckSessionStorage.setItem("cc.reload-images",JSON.stringify([...imageAttachments].map(([name,images])=>[name,images.map(x=>({attachment:x.attachment,label:x.label}))])));deckSessionStorage.setItem("cc.reload-draft",JSON.stringify({name:active,text:$("msg").value}));
}
function refreshInterface(){
  if(filesDirty()){toast(tr("Сохраните или закройте файл: он открыт на этом компьютере"));return}
  if(sending||uploading||choosingImages||ctlBusy()){toast(tr("Дождитесь окончания отправки или загрузки"));return}
  try{stashDrafts()}catch(e){
    if($("msg").value||attachmentsFor(active).length){toast(tr("Не удалось сохранить черновик. Очистите поле перед обновлением."));return}
  }
  location.reload();
}
function canAutoRefresh(){
  return !document.hidden&&!panelUpdating&&!sending&&!uploading&&!choosingImages&&!ctlHeld()&&!filesDirty()&&!Array.from(imageAttachments.values()).some(images=>images.length)&&!Array.from(messageDrafts.values()).some(Boolean)&&!$("msg").value&&!document.querySelector("dialog[open]:not(.docked)")&&
    !$("sheet").classList.contains("on")&&!document.body.classList.contains("drawer")&&
    (!cur()||(curMode()==="screen"&&$("pre").scrollTop+$("pre").clientHeight>=$("pre").scrollHeight-40))&&
    !String(window.getSelection())&&
    !["INPUT","TEXTAREA"].includes(document.activeElement&&document.activeElement.tagName);
}
async function checkInterfaceVersion(){
  if(checkingVersion||document.hidden)return;
  checkingVersion=true;
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),10000);
  try{
    const response=await fetch("/api/ui-version",{cache:"no-store",signal:controller.signal});
    if(!response.ok)return;
    const data=await response.json();
    if(typeof data.revision!=="string"||data.revision===UI_REVISION)return;
    if(canAutoRefresh())return refreshInterface();
    // A page in use is not reloaded under the hands (a terminal, a draft, a dialog); it says that it is old
    // instead, or its owner goes on looking at last week's interface and at bugs fixed since.
    if(!$("b_stale").hidden)return;
    $("b_stale").hidden=false;
    // The number in the footer is the panel's: beside an old page it would claim what is not on screen.
    $("ver").replaceChildren(btn(tr("Обновить страницу"),"ver-stale",refreshInterface));
    toast(tr("Вышла новая версия, а страница открыта от прежней"),true,{label:tr("Обновить"),run:refreshInterface});
    clearTimeout($("toast")._h);  // Stays until it is answered.
  }catch(e){/* A temporary disconnect should leave the current interface usable. */}
  finally{clearTimeout(timeout);checkingVersion=false}
}
// Manual reloads and iOS page eviction skip the explicit stash paths.
addEventListener("pagehide",()=>{try{stashDrafts()}catch(e){}});
setInterval(checkInterfaceVersion,30000);
checkInterfaceVersion();

let loadingMetrics=false;
async function loadMetrics(){
  if(document.hidden||loadingMetrics)return;
  loadingMetrics=true;
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),8000);
  const epoch=deckEpoch,render=showMetrics;
  try{
    const response=await fetch(activePath("/api/server-metrics"),{cache:"no-store",signal:controller.signal});
    if(!response.ok)throw new Error("metrics unavailable");
    const data=await response.json();
    if(epoch!==deckEpoch)return;
    const cpu=Number.isFinite(data.cpu_percent)?Math.round(data.cpu_percent)+"%":"—";
    const hasMemory=Number.isFinite(data.memory_used)&&Number.isFinite(data.memory_total)&&data.memory_total>0;
    const ram=hasMemory?Math.round(data.memory_used/data.memory_total*100)+"%":"—";
    const detail=hasMemory?" ("+(data.memory_used/1073741824).toFixed(1)+" / "+(data.memory_total/1073741824).toFixed(1)+tr(" ГиБ)"):"";
    render(cpu,ram,detail);keepShown(deckLocalStorage,selectedDeck,"metrics",{cpu,ram,detail});
  }catch(e){if(epoch===deckEpoch)render("—","—")}
  finally{clearTimeout(timeout);loadingMetrics=false}
}
/* Per-computer browser state: the same code runs on page load and on a computer switch. */
function restoreInstance(){
  active=null;mode=null;$("msg").value="";
  try{active=deckLocalStorage.getItem("cc.active");mode=deckLocalStorage.getItem("cc.mode."+(isMobile()?"m":"d"))}catch(e){}
  if(location.hash.length>1)try{active=decodeURIComponent(location.hash.slice(1))}catch(e){}
  try{
    const draft=JSON.parse(deckSessionStorage.getItem("cc.reload-draft")||"null");
    if(draft&&draft.name===active){$("msg").value=draft.text;deckSessionStorage.removeItem("cc.reload-draft")}
  }catch(e){}
  closedDrafts.clear();messageDrafts.clear();
  try{for(const[name,text]of JSON.parse(deckSessionStorage.getItem("cc.closed-drafts")||"[]"))if(typeof name==="string"&&typeof text==="string")closedDrafts.set(name,text)}catch(e){}
  try{
    for(const [name,text] of JSON.parse(deckSessionStorage.getItem("cc.session-drafts")||"[]"))
      if(typeof name==="string"&&typeof text==="string")messageDrafts.set(name,text);
    deckSessionStorage.removeItem("cc.session-drafts");
    if(active&&!$("msg").value)$("msg").value=messageDrafts.get(active)||"";
  }catch(e){}
  if(active&&$("msg").value)messageDrafts.set(active,$("msg").value);
  for(const images of imageAttachments.values())for(const image of images)if(image.preview)URL.revokeObjectURL(image.preview);
  imageAttachments.clear();
  try{
    const draft=JSON.parse(deckSessionStorage.getItem("cc.reload-images")||"null");
    if(Array.isArray(draft)){
      for(const [name,images] of draft)if(typeof name==="string"&&Array.isArray(images))imageAttachments.set(name,images.slice(0,MAX_ATTACHMENTS));
    }else if(draft&&draft.name===active&&Array.isArray(draft.images))imageAttachments.set(active,draft.images.slice(0,MAX_ATTACHMENTS));
    deckSessionStorage.removeItem("cc.reload-images");
  }catch(e){}
  wrapPreview=true;try{wrapPreview=deckLocalStorage.getItem("cc.wrap")!=="0"}catch(e){}
  applyWrap();saveClosedDrafts();
  $("msg").style.height="";$("msg").dispatchEvent(new Event("input"));
}
restoreInstance();
loadMetrics();setInterval(loadMetrics,5000);
askLocalNow();setInterval(askLocalNow,1000);  // It decides itself when the next question is due.
document.addEventListener("visibilitychange",()=>{if(!document.hidden)loadMetrics()});

checkGithubFoot(true);setInterval(checkGithubFoot,5000);
loadUsage();setInterval(()=>{loadUsage();if(!document.hidden&&!lmData.profiles?.length)loadLM(false).then(renderInteg)},60000);loadLM().then(renderInteg);let lmPolling=false;
// Generation timing needs a fast tick, but only with a configured profile and one request at a time.
setInterval(()=>{if(document.hidden||$("settings_dlg").open||lmPolling||!lmData.profiles?.length)return;lmPolling=true;loadLM(false).then(renderInteg).finally(()=>{lmPolling=false})},1000);
showCachedServer();loadServer();setInterval(loadServer,3600000);
loadVersion();
loadIntegrations();
let hiddenAt=0;
document.addEventListener("visibilitychange",()=>{if(document.hidden){hiddenAt=Date.now();return}if(Date.now()-hiddenAt>5000)setConnection("connecting")});
document.addEventListener("visibilitychange",()=>{if(!document.hidden){checkGithubFoot(true);loadUsage();load();checkInterfaceVersion();loadVersion();loadOtherDecks();if(!$("integrations_dlg").hidden&&!telegramDirty)loadIntegrations()}});
load();setInterval(load,2500);

loadDeckSettings().catch(e=>{if(!e.offline)toast(e.message)});
loadInbox();setInterval(loadInbox,5000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden){loadInbox();loadBoard();askLocalNow();loadController()}});
// Last: everything above is declared. What this browser showed before is on screen before the first answer.
applyTheme();showRemembered();showRememberedDecks();renderTabs();show();renderInteg();
if(boardStored("on",false)===true)setBoard(true);
ctlRestoreDrafts();
const restoredProject=String(boardStored("controller",null)??"");
if(!board.on&&/^(?:[a-f0-9]{24}\/)?[1-9]\d*$/.test(restoredProject))openController(restoredProject,"",true);
loadControllers();  // 3.1 kept a number.
setInterval(()=>{if(!document.hidden)loadControllers()},15000);
addEventListener("pagehide",keepScreens);watchRichPaste();watchScreenCopy();watchQuotes();watchVoice();
// A row that appears above or below the screen (summary, context, a question) makes it shorter: text that
// was being followed stays followed instead of losing its last lines.
{
  const p=$("pre");let following=true;
  p.addEventListener("scroll",()=>{following=atBottom(p)},{passive:true});
  if(window.ResizeObserver)new ResizeObserver(()=>{if(following)p.scrollTop=p.scrollHeight}).observe(p);
}
