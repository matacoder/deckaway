// Text selected on the screen, in the terminal or in the conversation opens a comment field beside it:
// Enter sends the selection as a quote ("> " lines) with the comment to the agent, a button puts both
// into the message field instead. Bundled before app.js; nothing runs at load time.
const quote={name:"",text:"",terminal:false,dragging:false,timer:0};
const QUOTE_MAX=4000;
// The selection as Markdown quote lines followed by an empty line. Pure for tests.
function quoteText(text){
  let body=String(text||"").replace(/\r\n?/g,"\n").replace(/[ \t ]+$/gm,"").replace(/^\n+|\s+$/g,"");
  if(!body)return "";
  if(body.length>QUOTE_MAX)body=body.slice(0,QUOTE_MAX).replace(/\s+\S*$/,"")+" …";
  return body.split("\n").map(line=>line?"> "+line:">").join("\n")+"\n\n";
}
function quoteMessage(text,comment){return (quoteText(text)+String(comment||"").trim()).trim()}
function quoteOpen(){return !$("quote_pop").hidden}
// A typed comment is kept: focusing its field ends the page's own selection, and a stray tap must not lose it.
function quoteBusy(){
  const pop=$("quote_pop");
  return quoteOpen()&&(pop.contains(document.activeElement)||Boolean($("quote_comment").value.trim()));
}
function closeQuote(){
  clearTimeout(quote.timer);
  Object.assign(quote,{text:"",terminal:false});
  $("quote_pop").hidden=true;$("quote_comment").value="";
}
// Below the selection, or above it near the bottom of the window; never past an edge.
function placeQuote(rect){
  const pop=$("quote_pop"),margin=8,width=Math.min(420,innerWidth-2*margin);
  pop.style.width=width+"px";
  const height=pop.offsetHeight||96;
  const below=rect.bottom+margin,top=below+height<=innerHeight-margin?below:Math.max(margin,rect.top-height-margin);
  pop.style.left=Math.min(Math.max(margin,rect.left),innerWidth-width-margin)+"px";
  pop.style.top=top+"px";
}
function showQuote(name,text,rect){
  if(!$("quote_pop"))return;
  if(!String(text||"").trim()||name!==active||!rect){if(!quoteBusy())closeQuote();return}
  Object.assign(quote,{name,text});
  const first=text.trim().split("\n")[0];
  localText("quote_preview",first.length>80?first.slice(0,80)+"…":first);
  $("quote_pop").hidden=false;
  placeQuote(rect);
}
function pageSelection(){
  const selection=getSelection(),node=selection?.anchorNode;
  if(!selection||selection.isCollapsed||!node||!selection.rangeCount)return null;
  const inScreen=$("pre").contains(node),inTalk=$("talk_list")?.contains(node);
  if(!inScreen&&!inTalk)return null;
  const text=String(selection),rects=[...selection.getRangeAt(0).getClientRects()].filter(r=>r.width||r.height);
  return rects.length?{text:inScreen?copiedFromScreen(text):text,rect:rects[rects.length-1]}:null;
}
function checkPageQuote(){
  if(quote.dragging)return;
  const found=pageSelection();
  if(found){quote.terminal=false;showQuote(active,found.text,found.rect)}
  else if(!quote.terminal&&!quoteBusy())closeQuote();
}
// The Screen view and the conversation are page text; the field opens once the pointer lets go.
function watchQuotes(){
  document.addEventListener("pointerdown",e=>{
    if($("quote_pop").contains(e.target))return;
    quote.dragging=true;
    if(!quoteBusy())closeQuote();
  },true);
  document.addEventListener("pointerup",()=>{quote.dragging=false;setTimeout(checkPageQuote,0)},true);
  // A keyboard selection (Shift+arrows) or a selection set by the page itself.
  document.addEventListener("selectionchange",()=>{clearTimeout(quote.timer);quote.timer=setTimeout(checkPageQuote,250)});
  document.addEventListener("keydown",quoteKey,true);
}
// Typing right after selecting goes into the comment; copying still works, since nothing took the focus.
function quoteKey(e){
  if(!quoteOpen())return;
  const field=$("quote_comment");
  if(e.key==="Escape"){e.preventDefault();closeQuote();return}
  if(document.activeElement===field){
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();sendQuote()}
    return;
  }
  const editing=document.activeElement?.closest?.("input,textarea,select,[contenteditable]");
  if(!editing&&e.key.length===1&&!e.ctrlKey&&!e.metaKey&&!e.altKey)field.focus({preventScroll:true});
}
// Where the end of xterm's selection is on the page: its row and column over the iframe it lives in.
function terminalRect(t,w){
  const position=t.getSelectionPosition?.(),screen=t.element?.querySelector(".xterm-screen"),frame=w.frameElement;
  if(!position||!screen||!frame)return null;
  const box=screen.getBoundingClientRect(),outer=frame.getBoundingClientRect();
  const height=box.height/t.rows,width=box.width/t.cols,row=position.end.y-t.buffer.active.viewportY;
  const top=outer.top+box.top+Math.min(Math.max(row,0),t.rows-1)*height,left=outer.left+box.left+Math.min(position.end.x,t.cols)*width;
  return {top,bottom:top+height,left:Math.max(outer.left,left-160)};
}
// ttyd's terminal keeps its own selection, outside the page's; it settles a moment after the last move.
function hookTerminalQuote(w,name,tries=0){
  const t=w.term;
  if(!t?.onSelectionChange){if(tries<100)setTimeout(()=>hookTerminalQuote(w,name,tries+1),100);return}
  if(t._ccQuote)return;t._ccQuote=true;
  t.onSelectionChange(()=>{
    if(name!==active)return;
    clearTimeout(quote.timer);
    quote.timer=setTimeout(()=>{
      const text=t.hasSelection()?t.getSelection():"";
      if(!text){if(quote.terminal&&!quoteBusy())closeQuote();return}
      quote.terminal=true;showQuote(name,copiedFromScreen(text),terminalRect(t,w));
    },300);
  });
}
function useQuote(){
  const {name,text}=quote,box=$("msg"),comment=$("quote_comment").value.trim();
  const quoted=comment?quoteMessage(text,comment)+"\n":quoteText(text);
  if(!quoted||name!==active)return;
  box.value=box.value.trim()?box.value.replace(/\s*$/,"\n\n")+quoted:quoted;
  box.dispatchEvent(new Event("input"));
  closeQuote();
  box.focus();box.setSelectionRange(box.value.length,box.value.length);
}
// Its own message: the composer may hold another task and its attachments.
async function sendQuote(){
  const {name,text}=quote,comment=$("quote_comment").value;
  if(!comment.trim()||name!==active)return;
  if(isLocal(cur())&&!cur().running){toast(agentLabel(cur())+tr(" не запущен"));return}
  closeQuote();
  await sendQuick({text:quoteMessage(text,comment)});
}

if(typeof module!=="undefined")module.exports={quoteText,quoteMessage};
