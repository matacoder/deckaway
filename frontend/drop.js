// Files dragged onto the window (desktop, iPad Split View) are attached to the open session or project, the
// same way as the paperclip and paste. The terminal is a frame with its own document, so it is watched too.
// Bundled before app.js; nothing here runs at load time.
let dropHideTimer=null,dragFromPage=false;
// A picture dragged from the page itself (a thumbnail) is not a file from outside.
function dragHasFiles(e){return !dragFromPage&&Array.from(e.dataTransfer?.types||[]).includes("Files")}
// Where a drop would land, or why it cannot; pure for tests.
function dropTarget(session,blocked){
  if(blocked)return {ok:false,text:"Дождитесь окончания отправки или загрузки"};
  if(!session)return {ok:false,text:"Сначала откройте сессию"};
  if(agentOf(session)==="shell")return {ok:false,text:"Откройте сессию агента: в терминал файлы не прикладываются"};
  return {ok:true,text:"Отпустите, чтобы приложить к «{0}»",args:[sessionTitle(session)]};
}
function showDropZone(target){
  const zone=$("drop_zone");
  $("drop_title").textContent=tr(target.text,target.args||[]);
  zone.classList.toggle("blocked",!target.ok);zone.hidden=false;
  // A held-still drag repeats dragover rarely; leaving the window is caught by dragleave.
  clearTimeout(dropHideTimer);dropHideTimer=setTimeout(hideDropZone,1000);
}
function hideDropZone(){clearTimeout(dropHideTimer);$("drop_zone").hidden=true}
function dropBlocked(){return sending||uploading||panelUpdating||Boolean(document.querySelector("dialog[open]:not(.docked)"))}
// Files go to what is on the screen: the project's page has its own fields, and a session hidden behind it gets
// nothing. `take` attaches them, `attached` counts what is there, `here`: is it still what the owner looks at.
function fileGoal(e){
  if(ctl.on)return ctlFileGoal(e);
  const name=active,deck=selectedDeck;
  return {...dropTarget(cur(),dropBlocked()),attached:()=>attachmentsFor(name).length,here:()=>name===active&&deck===selectedDeck,take:files=>uploadImages(files)};
}
function onFileDrag(e){
  if(!dragHasFiles(e))return;
  e.preventDefault();
  const goal=fileGoal(e);
  e.dataTransfer.dropEffect=goal.ok?"copy":"none";
  showDropZone(goal);
}
function onFileDrop(e){
  if(!dragHasFiles(e))return;
  e.preventDefault();hideDropZone();
  const goal=fileGoal(e),files=Array.from(e.dataTransfer.files||[]);
  if(!goal.ok){toast(tr(goal.text));return}
  goal.take(files);
}
// Files in a paste: a screenshot or a copied picture. Text with a picture beside it (a copied table, a
// document fragment) stays text. Pure for tests.
function pastedFiles(data){
  const files=Array.from(data?.files||[]);
  return files.length&&!(data.getData&&data.getData("text/plain"))?files:[];
}
// Pictures inside copied rich text (a chat message, a page fragment): the sources of its <img> tags, each
// once. A copied table has none, so its rendering stays out. Pure for tests.
function pastedPictures(data){
  const html=data?.getData?data.getData("text/html"):"";
  if(!html||!/<img/i.test(html))return [];
  const page=new DOMParser().parseFromString(html,"text/html");  // Inert: nothing is loaded while parsing.
  const sources=Array.from(page.querySelectorAll("img[src]"),img=>img.getAttribute("src"));
  return [...new Set(sources.filter(src=>/^(data:image\/|https?:\/\/|blob:)/i.test(src)))];
}
// How many of the pictures fit, given what is already attached. Pure for tests.
// What one message may carry; the computer refuses more (attachment_paths in panel.py).
const MAX_ATTACHMENTS=10;
function pictureRoom(attached,wanted){return Math.max(0,Math.min(wanted,MAX_ATTACHMENTS-attached))}
const SMALL_PICTURE=48,PICTURE_TRIES=12,PICTURE_BYTES=25*1024*1024,PICTURE_WAIT=10000;
// Copied text names its pictures by address. One that points into this network (a router, this machine)
// is not a picture from a chat, and the page is not made to ask for it. Pure for tests.
function pictureAllowed(src){
  if(/^(data:image\/|blob:)/i.test(src))return true;
  let host;
  try{host=new URL(src).hostname.toLowerCase()}catch(e){return false}
  if(host==="localhost"||host.endsWith(".local")||host.endsWith(".internal")||host.includes(":")||host.startsWith("["))return false;
  const ip=/^(\d+)\.(\d+)\.\d+\.\d+$/.exec(host);
  if(!ip)return true;
  const [a,b]=[Number(ip[1]),Number(ip[2])];
  return !(a===0||a===10||a===127||a===169&&b===254||a===172&&b>=16&&b<=31||a===192&&b===168||a===100&&b>=64&&b<=127);
}
// Chats draw emoji and avatars as pictures too; those are not what was copied.
async function isSmallPicture(blob){
  try{const bitmap=await createImageBitmap(blob),small=Math.max(bitmap.width,bitmap.height)<SMALL_PICTURE;bitmap.close();return small}
  catch(e){return false}
}
// A site that lets other pages read its pictures, the clipboard's own data, or this page's blob. The
// address of this panel stays out of the request.
async function readPicture(src){
  const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),PICTURE_WAIT);
  try{
    const response=await fetch(src,{credentials:"omit",referrerPolicy:"no-referrer",signal:stop.signal});
    if(!response.ok)throw new Error("HTTP "+response.status);
    if(Number(response.headers.get("Content-Length"))>PICTURE_BYTES)throw new Error("too large");
    return await response.blob();
  }finally{clearTimeout(timer)}
}
// Most sites do not let another page read their pictures. The panel may: it fetches a public https address
// itself (integrations/pictures.py), always on the gateway, which is the machine this page talks to.
async function panelPicture(src){
  const answer=await gatewayApi("/api/fetch_picture",{url:src});
  const bytes=Uint8Array.from(atob(answer.data),c=>c.charCodeAt(0));
  return new Blob([bytes],{type:answer.type});
}
async function fetchPicture(src,index){
  let blob;
  try{blob=await readPicture(src)}
  catch(e){if(!/^https:/i.test(src))throw e;blob=await panelPicture(src)}
  if(blob.size>PICTURE_BYTES)throw new Error("too large");
  if(!blob.type.startsWith("image/"))throw new Error("not a picture");
  if(await isSmallPicture(blob))return null;
  return new File([blob],"pasted-"+index+"."+blob.type.slice(6).split(/[+;]/)[0],{type:blob.type});
}
async function attachPastedPictures(sources,ready,goal){
  const files=ready.slice();
  let wanted=ready.length;
  const room=pictureRoom(goal.attached(),MAX_ATTACHMENTS);
  for(const [index,src] of sources.entries()){
    // A copied page may name dozens: only what can still be attached is asked for, the rest is counted.
    if(files.length>=room||index>=PICTURE_TRIES||!pictureAllowed(src)){wanted++;continue}
    try{const file=await fetchPicture(src,index+1);if(file){files.push(file);wanted++}}
    catch(e){wanted++}
  }
  if(!goal.here()||!wanted)return;
  const fit=files.slice(0,pictureRoom(goal.attached(),files.length));
  if(fit.length<wanted)toast(tr("Картинок приложено: {0} из {1}. Остальные сохраните и приложите файлами",[fit.length,wanted]));
  if(fit.length)await goal.take(fit);
}
// A paste anywhere on the page or in the live terminal attaches the picture, not only in the message field.
function onFilePaste(e){
  // A paste caught for its pictures (richpaste.js) reads them from what the browser inserts; only bare files
  // are handled here, so nothing is attached twice.
  const caught=Boolean(e.target?.closest?.("#paste_catch,#paste_box"));
  const data=e.clipboardData,files=pastedFiles(data),sources=files.length||caught?[]:pastedPictures(data);
  if(!files.length&&!sources.length)return;
  const goal=fileGoal(e);
  if(sources.length){
    // The text goes where a paste always goes; its pictures are attached beside it.
    const ready=Array.from(data.files||[]).filter(file=>file.type.startsWith("image/"));
    if(goal.ok)attachPastedPictures(ready.length?[]:sources,ready,goal);
    return;
  }
  // Otherwise the terminal would receive an empty paste, and a field of an open dialog the file's name.
  e.preventDefault();e.stopPropagation();
  if(!goal.ok){toast(tr(goal.text));return}
  goal.take(files);
}
function watchFileDrops(win){
  win.addEventListener("paste",onFilePaste,true);
  win.addEventListener("dragenter",onFileDrag);win.addEventListener("dragover",onFileDrag);
  win.addEventListener("drop",onFileDrop);
  win.addEventListener("dragleave",e=>{if(!e.relatedTarget)hideDropZone()});
  win.addEventListener("dragstart",()=>{dragFromPage=true});
  win.addEventListener("dragend",()=>{dragFromPage=false;hideDropZone()});
}

if(typeof module!=="undefined")module.exports={dropTarget,dragHasFiles,pastedFiles,pastedPictures,pictureRoom,pictureAllowed};
