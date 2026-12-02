// The open session's screen as it changes (server-sent events from /api/screen_stream), instead of once
// per session list. The computer sends the whole text once, then "drop the last n lines, add these".
// A computer without the stream (an earlier version) answers 404 and the list carries the screen as before.
const LIVE_LINES=2000,LIVE_RETRY=5*60*1000;
const live={source:null,key:"",name:"",up:false,draw:0,without:new Map()};

function applyScreenPatch(text,drop,ins){
  const lines=String(text).split("\n");
  return lines.slice(0,Math.max(0,lines.length-drop)).concat(ins).slice(-LIVE_LINES).join("\n");
}
function liveWanted(){
  const s=cur();
  if(document.hidden||!s||curMode()!=="screen"||(isLocal(s)&&!s.running))return "";
  if(Date.now()-(live.without.get(selectedDeck)||0)<LIVE_RETRY)return "";
  return selectedDeck+"\n"+s.name;
}
function closeLive(){
  if(live.source)live.source.close();
  Object.assign(live,{source:null,key:"",name:"",up:false});
}
// Called whenever what is shown may have changed: session, view, computer, tab visibility.
function watchLive(){
  const key=liveWanted();
  if(key===live.key)return;
  closeLive();
  if(!key||typeof EventSource==="undefined")return;
  const name=cur().name,source=new EventSource(activePath("/api/screen_stream?name="+encodeURIComponent(name)));
  Object.assign(live,{source,key,name});
  const mine=handler=>e=>{if(live.source===source)handler(e)};
  source.addEventListener("full",mine(e=>{liveText(name,JSON.parse(e.data).text);live.up=true}));
  source.addEventListener("patch",mine(e=>{
    const base=previewCache.get(name)?.preview_ansi,data=JSON.parse(e.data);
    // Without the text the patch was made against, start over: the next connection begins with all of it.
    if(base===undefined){closeLive();watchLive();return}
    liveText(name,applyScreenPatch(base,data.drop,data.ins));
  }));
  source.addEventListener("gone",mine(()=>{closeLive();load()}));
  source.onerror=mine(()=>{
    live.up=false;  // Until it is back, the list carries the screen again.
    if(source.readyState===EventSource.CLOSED){live.without.set(selectedDeck,Date.now());closeLive()}
  });
}
function liveText(name,text){
  const kept=previewCache.get(name)||{};
  previewCache.set(name,{...kept,preview:undefined,preview_ansi:text,preview_revision:undefined});
  const s=sessions.find(x=>x.name===name);
  if(s)Object.assign(s,{preview:undefined,preview_ansi:text});
  // Many frames between two paints are drawn once.
  if(!live.draw)live.draw=requestAnimationFrame(()=>{
    live.draw=0;
    const now=cur();
    if(now&&now.name===live.name&&curMode()==="screen")updateScreen(now)
  });
}
// The list leaves the screen out while the stream brings it.
function liveCarries(name){return live.up&&live.name===name}
document.addEventListener("visibilitychange",()=>watchLive());

if(typeof module!=="undefined")module.exports={applyScreenPatch};
