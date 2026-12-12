// Text selected on the screen, in the terminal or in the conversation becomes a button over the message field
// that puts it there as a quote ("> " lines) with room for the owner's comment below. Bundled before app.js;
// nothing runs at load time.
const quote={name:"",text:""};
const QUOTE_MAX=4000;
// The selection as Markdown quote lines followed by an empty line. Pure for tests.
function quoteText(text){
  let body=String(text||"").replace(/\r\n?/g,"\n").replace(/[ \t ]+$/gm,"").replace(/^\n+|\s+$/g,"");
  if(!body)return "";
  if(body.length>QUOTE_MAX)body=body.slice(0,QUOTE_MAX).replace(/\s+\S*$/,"")+" …";
  return body.split("\n").map(line=>line?"> "+line:">").join("\n")+"\n\n";
}
function showQuote(name,text){
  const chip=$("quote_chip");if(!chip)return;
  Object.assign(quote,{name,text:String(text||"").trim()?text:""});
  chip.hidden=!quote.text||name!==active;
}
// The Screen view and the conversation are page text; the selection there is checked as it changes.
function watchQuotes(){
  document.addEventListener("selectionchange",()=>{
    const selection=getSelection(),node=selection?.anchorNode;
    const inScreen=node&&$("pre").contains(node),inTalk=node&&$("talk_list")?.contains(node);
    if(selection&&!selection.isCollapsed&&(inScreen||inTalk)){
      const text=String(selection);
      showQuote(active,inScreen?copiedFromScreen(text):text);
    }else if(quote.text&&!quote.terminal)showQuote(active,"");
  });
}
// ttyd's terminal keeps its own selection, outside the page's.
function hookTerminalQuote(w,name,tries=0){
  const t=w.term;
  if(!t?.onSelectionChange){if(tries<100)setTimeout(()=>hookTerminalQuote(w,name,tries+1),100);return}
  if(t._ccQuote)return;t._ccQuote=true;
  t.onSelectionChange(()=>{
    if(name!==active)return;
    const text=t.hasSelection()?t.getSelection():"";
    quote.terminal=!!text;showQuote(name,text&&copiedFromScreen(text));
  });
}
function useQuote(){
  const {name,text}=quote,box=$("msg"),quoted=quoteText(text);
  if(!quoted||name!==active)return;
  box.value=box.value.trim()?box.value.replace(/\s*$/,"\n\n")+quoted:quoted;
  box.dispatchEvent(new Event("input"));
  box.focus();box.setSelectionRange(box.value.length,box.value.length);
  quote.terminal=false;showQuote(name,"");
}

if(typeof module!=="undefined")module.exports={quoteText};
