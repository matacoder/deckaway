// HTML files open as pages in a window of the panel, with their pictures, styles and scripts. The address is signed
// for this one page (integrations/pages.py) and sandboxed: a page cannot reach the panel. Bundled before app.js.
const pageView={seq:0,path:"",deck:"",session:""};
function isPage(path){return /\.html?$/i.test(path)}
// An address for a tap: a fresh one each time, since a signed address stops working after a while.
function pageLinkPath(deck,session,path){
  return "/api/page_link?"+new URLSearchParams({deck:deck||"",name:session||"",path});
}
const PAGE_SANDBOX="allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads";
// A new frame each time, not a new address in the old one: "back" leaves the panel's history alone.
function pageFrame(url,loaded){
  const frame=el("iframe","");frame.id="page_frame";frame.title=tr("Просмотр");
  frame.setAttribute("sandbox",PAGE_SANDBOX);frame.referrerPolicy="no-referrer";frame.onload=loaded;frame.src=url;
  return frame;
}
async function openPage(path,session){
  Object.assign(pageView,{path,session:session||"",deck:selectedDeck});
  $("page_title").textContent=fileBasename(path);$("page_title").title=path;
  if(!$("page_dlg").open)$("page_dlg").showModal();
  await loadPage();
}
async function loadPage(){
  const seq=++pageView.seq;
  $("page_frame")?.remove();$("page_error").hidden=true;$("page_wait").hidden=false;$("page_open").hidden=true;
  try{
    const data=await gatewayApi(pageLinkPath(pageView.deck,pageView.session,pageView.path),null);
    if(seq!==pageView.seq)return;
    $("page_title").title=data.path;pageView.path=data.path;
    $("page_open").href=data.url;$("page_open").hidden=false;
    $("page_body").append(pageFrame(data.url,()=>{if(seq===pageView.seq)$("page_wait").hidden=true}));
  }catch(e){
    if(seq!==pageView.seq)return;
    $("page_wait").hidden=true;
    if(e.message===STALE){$("page_dlg").close();return}
    $("page_error").textContent=e.message;$("page_error").hidden=false;
  }
}
// Closing stops the page: its sound, timers and requests end with the frame's document.
function pageClosed(){pageView.seq++;$("page_frame")?.remove()}
async function pageSource(){
  const {path}=pageView;
  if(pageView.deck!==selectedDeck)return;
  $("page_dlg").close();await openScreenFile(path);
}

if(typeof module!=="undefined")module.exports={isPage,pageLinkPath};
