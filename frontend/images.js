// Screenshots and previews that agents mention by path: clickable, with thumbnails and a viewer.
const IMAGE_PATH_RE=/(?<![\w/.~@+-])(?:~?\/)?(?:[\w.@+-]+\/)*[\w.@+-]+\.(?:png|jpe?g|webp|gif)(?![\w-]|\.\w)/gi;
const IMAGE_HEAD_RE=/^[\w./@+-]+\.(?:png|jpe?g|webp|gif)(?![\w-]|\.\w)/i;
let screenImages=[],viewerIndex=0;

function imageMatches(text,taken=[]){
  // taken: [start,end) ranges already used by URLs, so https://x/a.png stays a web link.
  const result=[];
  for(const m of text.matchAll(IMAGE_PATH_RE)){
    const start=m.index,end=start+m[0].length;
    if(!taken.some(([a,b])=>start<b&&end>a))result.push({index:start,path:m[0]});
  }
  return result;
}
// Agents hard-wrap long paths ("…/padel-w1-cashier-" + "preview/shot.png"); glue such lines back.
function joinImageLines(lines){
  const text=lines.map(runs=>runs.map(r=>r.text).join("")),out=[];
  for(let i=0;i<lines.length;i++){
    const runs=lines[i].slice();
    // Only a path at the end can wrap; scanning long base64 output would block the page.
    let tail=text[i].trimEnd().slice(-300);
    while(i+1<lines.length){
      const path=tail.match(/[\w.~@+-]*\/[\w./@+-]*$/);
      if(!path||/\.(?:png|jpe?g|webp|gif)$/i.test(path[0])||!IMAGE_HEAD_RE.test(text[i+1]))break;
      for(let j=runs.length-1;j>=0&&/\s$/.test(runs[j].text);j--)runs[j]={...runs[j],text:runs[j].text.trimEnd()};
      runs.push(...lines[++i]);
      tail=(tail+text[i]).trimEnd().slice(-300);
    }
    out.push(runs);
  }
  return out;
}

function imageUrl(session,path,thumb){return activePath("/api/image?name="+encodeURIComponent(session)+"&path="+encodeURIComponent(path)+(thumb?"&thumb=1":""))}
function imageLink(session,path,runs,from,to){
  const link=el("a","img-link");link.href=imageUrl(session,path);
  appendStyledRange(link,runs,from,to);
  link.onclick=event=>{event.preventDefault();openViewer(path)};
  return link;
}
// A path that did not load is not tried again for a while: the screen redraws often, and each new
// attempt would show an empty thumbnail that then disappears (a blink).
const missingImages=new Map(),MISSING_FOR=60*1000;
function imageMissing(session,path,now=Date.now()){
  const key=selectedDeck+"\n"+session+"\n"+path,at=missingImages.get(key);
  if(at&&now-at<MISSING_FOR)return true;
  missingImages.delete(key);return false;
}
// The screen is rebuilt on every change of its text (a running timer): a strip already drawn for the same
// pictures is moved into the new screen as it is, so loaded thumbnails do not blink. The same pictures may be on
// the screen more than once (a path the agent read, then named in its answer): every copy is kept, in order.
function stripKey(deck,session,paths){return JSON.stringify([deck,session,[...new Set(paths)]])}
function keptStrips(box){
  const kept=new Map();
  for(const strip of box.querySelectorAll(".img-strip[data-key]")){
    if(!kept.has(strip.dataset.key))kept.set(strip.dataset.key,[]);
    kept.get(strip.dataset.key).push(strip);
  }
  return kept;
}
function imageStrip(session,paths,kept){
  // The pictures left out are part of the key: when one may be tried again, the strip is built anew for it.
  const skipped=new Set([...new Set(paths)].filter(path=>imageMissing(session,path)));
  const key=stripKey(selectedDeck,session,paths)+JSON.stringify([...skipped]),old=kept?.get(key)?.shift();
  if(old)return old;
  const strip=el("div","img-strip");strip.dataset.key=key;
  for(const path of new Set(paths)){
    if(skipped.has(path))continue;
    const thumb=el("button","img-thumb"),img=document.createElement("img");
    thumb.type="button";thumb.title=path;thumb.setAttribute("aria-label",tr("Открыть картинку {0}",[path.split("/").pop()]));
    img.loading="lazy";img.decoding="async";img.alt="";img.src=imageUrl(session,path,true);
    // Missing files, or paths no longer on screen, simply leave the text without a preview.
    // Offline or a restarting panel is no reason to stop trying this picture. The strip is then built anew.
    img.onerror=()=>{if(connection==="online")missingImages.set(selectedDeck+"\n"+session+"\n"+path,Date.now());thumb.remove();delete strip.dataset.key};
    thumb.append(img);thumb.onclick=()=>openViewer(path);strip.append(thumb);
  }
  return strip;
}

// The viewer walks a list of pictures: the screenshots on the screen, or the session's gallery.
// An item: url, name, title (the full name) and, for a picture of a kind, its group.
let viewerItems=[],viewerWide=false;
function openViewer(path){
  if(!screenImages.includes(path))screenImages=[path];
  showViewer(screenImages.map(p=>({url:imageUrl(active,p),name:p.split("/").pop(),title:p})),screenImages.indexOf(path));
}
function showViewer(items,index){
  viewerItems=items;viewerIndex=Math.max(0,index);
  viewerReturn=document.activeElement;
  // A modal dialog (the project panel on a phone) covers everything outside it: the viewer opens inside.
  const modal=[...document.querySelectorAll("dialog[open]")].find(d=>{try{return d.matches(":modal")}catch(e){return false}});
  (modal||document.body).append($("viewer"));
  renderViewer();$("viewer").hidden=false;fitViewerChrome();$("viewer_close").focus();
}
// Whole or by width, never larger than the picture is. A strip much taller than wide is unreadable whole.
function viewerFit(width,height,areaWidth,areaHeight){
  const wide=Math.min(1,areaWidth/width),whole=Math.min(wide,areaHeight/height);
  return {long:height>2.5*width,same:!(whole<wide)};
}
function setViewerWide(wide){
  const scroll=$("viewer_scroll"),img=$("viewer_img"),{same}=viewerFit(img.naturalWidth,img.naturalHeight,scroll.clientWidth,scroll.clientHeight);
  viewerWide=wide;scroll.classList.toggle("wide",wide&&!same);scroll.classList.toggle("same",same);
  $("viewer_fit").hidden=same;$("viewer_fit").textContent=tr(wide?"Целиком":"По ширине");
}
function toggleViewerFit(){if(!$("viewer_scroll").classList.contains("same"))setViewerWide(!viewerWide)}
function viewerLoaded(){
  const img=$("viewer_img");
  img.classList.remove("loading");setViewerWide(viewerFit(img.naturalWidth,img.naturalHeight,1,1).long);
}
function viewerFailed(){$("viewer_img").hidden=true;$("viewer_error").hidden=false}
// A pinch on the picture zooms the whole page on an iPhone: the controls are kept over the part still on screen.
function viewerChromeStyle(vv){
  const scale=vv?.scale||1;
  if(scale<=1.01)return {left:"",top:"",width:"",height:"",transform:""};
  return {left:vv.offsetLeft+"px",top:vv.offsetTop+"px",width:vv.width*scale+"px",height:vv.height*scale+"px",transform:"scale("+1/scale+")"};
}
function fitViewerChrome(){Object.assign($("viewer_chrome").style,viewerChromeStyle(window.visualViewport))}
// Briefly capping the zoom is the only way a page can return Safari to its normal size.
function resetPageZoom(){
  const meta=document.querySelector("meta[name=viewport]");
  if(!meta||(window.visualViewport?.scale||1)<=1.01)return;
  const was=meta.content;meta.content=was+",maximum-scale=1";
  setTimeout(()=>{meta.content=was},300);
}
function renderViewer(){
  const item=viewerItems[viewerIndex],img=$("viewer_img"),scroll=$("viewer_scroll");
  // The address already in the picture may bring no second "load": what came of the first one is shown.
  const same=img.getAttribute("src")===item.url;
  img.classList.add("loading");img.hidden=false;$("viewer_error").hidden=$("viewer_fit").hidden=true;
  scroll.classList.remove("wide");scroll.scrollTop=0;
  if(!same)img.src=item.url;else if(img.complete){if(img.naturalWidth)viewerLoaded();else viewerFailed()}
  $("viewer_open").href=item.url;
  $("viewer_caption").replaceChildren(viewerItems.length>1?(viewerIndex+1)+" / "+viewerItems.length+" · ":"",...(item.group?[el("b","",item.group),item.name?" · ":""]:[]),item.name);
  $("viewer_caption").title=item.title;
  $("viewer_prev").hidden=$("viewer_next").hidden=viewerItems.length<2;
}
function stepViewer(delta){
  if(viewerItems.length<2)return;
  viewerIndex=(viewerIndex+delta+viewerItems.length)%viewerItems.length;renderViewer();
}
let viewerReturn=null,viewerBarPressed=false;
// A press on the scroll bar reports the area itself, like one on the empty field. A bar drawn over the content
// (macOS) takes no width of its own, so the edge it stands on counts as the bar.
function onScrollBar(box,x){
  return box.scrollHeight>box.clientHeight&&x>=box.getBoundingClientRect().left+Math.min(box.clientWidth,box.offsetWidth-16);
}
// Judged by where the press began: a dragged bar is often let go beside it.
function viewerFieldClick(event){
  if(!viewerBarPressed&&(event.target===$("viewer")||event.target===$("viewer_scroll")))closeViewer();
}
function closeViewer(){
  if($("viewer").hidden)return;
  $("viewer").hidden=true;$("viewer_img").removeAttribute("src");resetPageZoom();
  if(viewerReturn?.isConnected)viewerReturn.focus({preventScroll:true});viewerReturn=null;
}
if(typeof document!=="undefined"&&document.getElementById("viewer")){
  addEventListener("keydown",e=>{
    if($("viewer").hidden)return;
    if(e.key==="Tab"){
      // A modal viewer keeps keyboard focus inside until it is closed.
      const items=[...$("viewer").querySelectorAll("button,a[href]")].filter(x=>!x.hidden&&x.offsetParent!==null);
      const index=items.indexOf(document.activeElement),next=items[(index+(e.shiftKey?-1:1)+items.length)%items.length];
      if(next){e.preventDefault();next.focus()}return;
    }
    if(e.key==="Escape")closeViewer();else if(e.key==="ArrowRight")stepViewer(1);else if(e.key==="ArrowLeft")stepViewer(-1);
    else if(e.key==="ArrowDown"||e.key==="ArrowUp")$("viewer_scroll").scrollBy(0,e.key==="ArrowDown"?80:-80);else return;
    e.preventDefault();e.stopPropagation();
  },true);
  // Horizontal swipe flips between screenshots on a phone, a swipe down from the top of the picture closes the viewer;
  // not while zoomed in, where a finger moves the page. Runs before app.js defines $, so elements are looked up directly.
  const viewer=document.getElementById("viewer"),scroll=document.getElementById("viewer_scroll"),img=document.getElementById("viewer_img");let touch=null;
  viewer.addEventListener("pointerdown",e=>{viewerBarPressed=e.target===scroll&&onScrollBar(scroll,e.clientX)});
  img.addEventListener("load",viewerLoaded);img.addEventListener("error",viewerFailed);
  viewer.addEventListener("touchstart",e=>{touch=e.touches.length===1?{x:e.touches[0].clientX,y:e.touches[0].clientY,top:scroll.scrollTop<=0}:null},{passive:true});
  // A browser that begins to scroll says nothing more of the finger, and at the top there is nothing to scroll to.
  viewer.addEventListener("touchmove",e=>{
    if(!touch?.top||e.touches.length!==1||!e.cancelable||(window.visualViewport?.scale||1)>1.01)return;
    const dx=e.touches[0].clientX-touch.x,dy=e.touches[0].clientY-touch.y;
    if(dy>Math.abs(dx))e.preventDefault();
  },{passive:false});
  viewer.addEventListener("touchcancel",()=>{touch=null},{passive:true});
  viewer.addEventListener("touchend",e=>{
    if(!touch||(window.visualViewport?.scale||1)>1.01){touch=null;return}
    const dx=e.changedTouches[0].clientX-touch.x,dy=e.changedTouches[0].clientY-touch.y,top=touch.top;touch=null;
    if(top&&dy>90&&Math.abs(dx)<60)closeViewer();
    else if(Math.abs(dx)>60&&Math.abs(dx)>Math.abs(dy)&&viewerItems.length>1)stepViewer(dx<0?1:-1);
  },{passive:true});
  // Another window size: whether there is anything to enlarge is asked again.
  addEventListener("resize",()=>{if(!viewer.hidden&&!img.hidden&&!img.classList.contains("loading"))setViewerWide(viewerWide)});
  for(const event of ["resize","scroll"])window.visualViewport?.addEventListener(event,()=>{if(!viewer.hidden)fitViewerChrome()});
}

if(typeof module!=="undefined")module.exports={viewerFit,onScrollBar,viewerChromeStyle,stripKey,imageMatches,joinImageLines,IMAGE_PATH_RE,imageMissing,missingImages};
