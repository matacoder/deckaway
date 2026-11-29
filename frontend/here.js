// Is this browser on one of the computers it shows? The page of a gateway may be opened from anywhere; a
// panel on the same machine answers one question on 127.0.0.1 (integrations/here.py), and only to the right
// installation id. A phone is never one of these computers, so it does not ask. Bundled before app.js.
const here={found:undefined,asking:null};  // found: a computer's id, "" for the gateway itself, null for none
// Who could be this machine: an installation id and the port its panel listens on. Pure for tests.
function hereCandidates(network,decks){
  const port=url=>{try{return new URL(url).port||"80"}catch(e){return ""}};
  return [{id:"",instance:network?.instance,port:String(network?.bind_port||"")},...(decks||[]).map(d=>({id:d.id,instance:d.instance,port:port(d.url)}))]
    .filter(c=>/^[0-9a-f]{24}$/.test(c.instance||"")&&/^\d{1,5}$/.test(c.port));
}
// A computer's name as lists show it. Pure for tests.
function hereName(name,id,found,translate){return found===id?name+" · "+translate("этот компьютер"):name}
function isLoopbackHost(){
  return typeof location!=="undefined"&&["127.0.0.1","localhost","[::1]"].includes(location.hostname);
}
function isOnSelectedComputer(){
  if(typeof isMobile==="function"&&isMobile())return false;
  if(typeof isTouch==="function"&&isTouch())return false;
  const target=typeof selectedDeck==="string"?selectedDeck:"";
  if(here.found!==undefined&&here.found!==null)return here.found===target;
  return !target&&isLoopbackHost();
}
function canOpenLocalFolder(){
  return isOnSelectedComputer()&&typeof currentHost!=="undefined"&&currentHost?.can_open_folder===true;
}
async function openLocalFolder(path,session){
  try{
    const body=path?{path}:{name:session||active};
    await api("/api/open_folder",body);
  }catch(e){if(e.message!==STALE)toast(e.message)}
}
async function askHere(candidate){
  const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),1500);
  try{
    const answer=await fetch(`http://127.0.0.1:${candidate.port}/api/here?id=${candidate.instance}`,
      {mode:"cors",credentials:"omit",referrerPolicy:"no-referrer",cache:"no-store",signal:stop.signal});
    return answer.ok&&(await answer.json()).same===true;
  }catch(e){return false}  // No panel here, or the browser does not let a public page ask this machine.
  finally{clearTimeout(timer)}
}
// Asked once per page: the answer does not change while it is open. With one computer over HTTPS there is
// nothing to tell apart and no reason for Chrome's "local network" prompt; localhost or plain HTTP still checks.
function findHere(network,decks){
  if(here.found!==undefined||isMobile()||isTouch())return Promise.resolve(here.found??null);
  if(!decks?.length){
    if(isLoopbackHost()){here.found="";return Promise.resolve("")}
    if(typeof location!=="undefined"&&location.protocol!=="http:"){here.found=manualHere();return Promise.resolve(here.found)}
  }
  here.asking=here.asking||(async()=>{
    const candidates=hereCandidates(network,decks),answers=await Promise.all(candidates.map(askHere));
    const index=answers.indexOf(true);
    here.found=index<0?manualHere():candidates[index].id;
    return here.found;
  })();
  return here.asking;
}
// The page of a gateway cannot talk to a computer's own address from inside (https to plain http), but it may
// open it as a page: the gateway asks the computer for a link that signs in once. The tab is opened at the
// click, before the answer, or the browser would block it as a pop-up.
async function openDirect(){
  if(!selectedDeck)return;
  const tab=window.open("about:blank","_blank");
  try{
    const {url}=await gatewayApi("/api/decks_direct",{id:selectedDeck});
    if(tab){tab.opener=null;tab.location.replace(url)}else location.href=url;
  }catch(e){if(tab)tab.close();if(e.message!==STALE)toast(e.message)}
}
// Safari does not let a page ask 127.0.0.1, so there the owner says once which computer this browser is on.
function manualHere(){try{const id=localStore.getItem("cc.here");return id===null?null:id}catch(e){return null}}
function setManualHere(id){
  try{if(id===null)localStore.removeItem("cc.here");else localStore.setItem("cc.here",id)}catch(e){}
  here.found=id;
}

if(typeof module!=="undefined")module.exports={hereCandidates,hereName,isOnSelectedComputer};
