// Paths and commands of the agent's last answer, taken from its conversation file: there they are whole, while
// the terminal wraps a long path or command across lines where neither a tap nor a selection gets it. Each one
// is a chip under the screen: copied, opened or downloaded, or run in a terminal of its own. Bundled before app.js.
const refs={key:"",sig:"",items:[],item:null};
const SHELL_FENCE=/^(bash|sh|zsh|shell|console|terminal|powershell|ps1)?$/i;
const COMMANDS=/^(\.\/\S+|npm|npx|pnpm|yarn|bun|node|deno|python3?|pip3?|uv|uvx|poetry|git|gh|docker|make|cargo|go|rustc|brew|apt|sudo|curl|wget|ssh|scp|rsync|tmux|cd|ls|cat|tail|less|open|bash|sh|zsh|claude|codex|kubectl|terraform|psql|sqlite3|tar|unzip|chmod|mkdir|rm|cp|mv|ffmpeg)\s/;
const FILE_EXT="md|markdown|pdf|png|jpe?g|gif|webp|svg|html?|txt|json|jsonl|csv|tsv|xlsx?|docx?|pptx?|zip|gz|tgz|log|py|js|mjs|cjs|ts|tsx|jsx|css|scss|sh|ya?ml|toml|ini|env|sql|go|rs|java|kt|swift|rb|php|c|h|cpp|hpp|lock|xml|mp4|mov|mp3|wav";
const HAS_EXT=new RegExp("\\.("+FILE_EXT+")$","i");
// An absolute or home path; a relative one only with a slash or a known extension, so "e.g." or "v1.2" stay text.
const BARE_PATH=new RegExp("(?:^|[\\s(«\"'])((?:~|\\.{1,2})?/[^\\s`\"'<>|()«»]+|[\\w.-]+/[^\\s`\"'<>|()«»]*|[\\w-][\\w.-]*\\.(?:"+FILE_EXT+"))(?=$|[\\s)»\"',;:!?]|\\.(?:\\s|$))","gi");
// A path that goes on past a space up to its extension: "…/Коэффициенты 1,22 и 1,55 сверка.pdf".
const SPACED_TAIL=new RegExp("^((?: [^\\s/`\"'<>|()«»]+){1,6}?\\.(?:"+FILE_EXT+"))(?=$|[\\s)»\"',;:!?]|\\.(?:\\s|$))","i");
const looksLikePath=value=>/^(~|\.{1,2})?\//.test(value)||(/^[\w.-]+\/\S*$/.test(value)&&!/^\w+:\/\//.test(value))||HAS_EXT.test(value)&&!/\s/.test(value);
function commandOf(line){
  const value=line.trim().replace(/^(\$|!|>)\s*/,"");
  return value&&!value.startsWith("#")?value:"";
}
const TEXT_FENCE=/^(text|txt|plain|plaintext|markdown|md|message|email)$/i;
const looksLikeCommand=line=>{const v=line.trim();return /^[$!]\s*\S/.test(v)||v.startsWith("#")||COMMANDS.test(v+" ")};
// "!" is Claude Code's own shell mode: such a command can be run in the session itself, its output then part of
// the conversation. "!=" and "!!" are not commands.
const bangOf=line=>/^\s*![^!=\s]/.test(line)||/^\s*!\s+\S/.test(line);
// Text the agent offers for pasting, without the Markdown marks around words: bold, italics, code, links.
// Pure for tests.
function plainText(text){
  return String(text||"").split("\n").map(line=>line
    .replace(/\*\*(.+?)\*\*|__(.+?)__/g,(_,a,b)=>a??b)
    .replace(/(^|[^\w*])\*(?!\s)([^*\n]+?)\*(?!\w)/g,"$1$2")
    .replace(/(^|[^\w])_(?!\s)([^_\n]+?)_(?!\w)/g,"$1$2")
    .replace(/`([^`\n]+)`/g,"$1")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,"$1 ($2)")).join("\n").trim();
}
// What a text names, in order and each once: {kind:"command"|"path", value}. Pure for tests.
function answerRefs(text,limit=12){
  const found=[],seen=new Set();
  const add=(kind,value,bang=false)=>{
    value=value.trim();
    const max=kind==="text"?4000:1000,known=found.find(item=>item.kind===kind&&item.value===value);
    if(known){if(bang)known.bang=true;return}
    if(value&&value.length<=max&&!seen.has(kind+value)){seen.add(kind+value);found.push(bang?{kind,value,bang}:{kind,value})}
  };
  let rest=String(text||"").replace(/```([^\n`]*)\n([\s\S]*?)```/g,(block,lang,body)=>{
    lang=lang.trim();
    const lines=body.split("\n").filter(line=>line.trim());
    // A block without a language is a command only when every line looks like one; otherwise it is text to paste.
    if(SHELL_FENCE.test(lang)&&(lang||lines.every(looksLikeCommand)))for(const line of lines)add("command",commandOf(line),bangOf(line));
    else if(!lang||TEXT_FENCE.test(lang))add("text",/^(markdown|md)$/i.test(lang)?plainText(body):body.replace(/^\n+|\s+$/g,""));
    return "\n";
  });
  // A quoted block is text offered as it stands; a line that starts with "!" is a command for Claude's shell mode.
  rest=rest.replace(/(?:^[ \t]*>[^\n]*(?:\n|$))+/gm,block=>{
    add("text",plainText(block.split("\n").map(line=>line.replace(/^\s*>\s?/,"")).join("\n")));
    return "\n";
  }).replace(/^[ \t]*!(?![!=])[ \t]*([^\n]+)$/gm,(line,value)=>{add("command",value.replace(/^`|`$/g,""),true);return ""});
  rest=rest.replace(/`([^`\n]+)`/g,(code,value)=>{
    value=value.trim();
    if(value.startsWith("!"))add("command",value.slice(1),true);
    else if(looksLikePath(value))add("path",value.replace(/[.,;:]$/,""));
    else if(COMMANDS.test(value+" "))add("command",value);
    return " ";
  }).replace(/\b[a-z][a-z0-9+.-]*:\/\/\S+/gi," ");
  for(const line of rest.split("\n"))for(const match of line.matchAll(BARE_PATH)){
    let value=match[1];
    if(!HAS_EXT.test(value)&&!value.endsWith("/")){
      const tail=line.slice(match.index+match[0].length).match(SPACED_TAIL);
      if(tail)value+=tail[1];
    }
    add("path",value.replace(/[.,;:]$/,""));
  }
  return found.slice(0,limit);
}
const isFolder=value=>value.endsWith("/")||!HAS_EXT.test(value.split("/").pop());
const refLabel=item=>item.kind==="text"?item.value.split("\n")[0].slice(0,40)+(item.value.length>40?"…":""):item.kind==="command"?item.value:(isFolder(item.value)?item.value.replace(/\/+$/,"").split("/").pop()+"/":item.value.split("/").pop());
// The agent's turns after the person's last message: the answer now on screen.
function lastAnswer(turns){
  const list=Array.isArray(turns)?turns:[];
  let i=list.length;
  while(i>0&&list[i-1]?.role!=="user")i--;
  return list.slice(i).map(turn=>turn.text||"").join("\n\n");
}
function showRefs(key,turns){
  const box=$("answer_refs");if(!box)return;
  const items=key===sessionInfoKey()?answerRefs(lastAnswer(turns)):[];
  const sig=key+"\n"+items.map(item=>item.kind+item.value).join("\n");
  if(sig===refs.sig&&!box.hidden===Boolean(items.length))return;
  Object.assign(refs,{key,sig,items});
  box.replaceChildren(...items.map(item=>{
    const icon=item.kind==="text"?"copy":item.kind==="command"?"terminal":isFolder(item.value)?"folder":"file";
    const chip=el("button","ref-chip",svgIcon(icon),el("span","",refLabel(item)));
    chip.type="button";chip.title=item.value;chip.onclick=()=>openRef(item);
    return chip;
  }));
  box.hidden=!items.length;
}
function clearRefs(){refs.sig="";refs.items=[];const box=$("answer_refs");if(box){box.hidden=true;box.replaceChildren()}}
function openRef(item){
  refs.item=item;
  const s=cur(),windows=s?.runtime==="windows",folder=item.kind==="path"&&isFolder(item.value);
  $("ref_value").textContent=item.value;
  $("ref_title").textContent=tr(item.kind==="text"?"Текст":item.kind==="command"?"Команда":folder?"Папка":"Файл");
  const actions=[btn(tr("Копировать"),item.kind==="text"?"pri":"",()=>{copyText(item.value);$("ref_dlg").close()})];
  // Claude's shell mode runs it in the session itself, in Windows too; the person sees it as their own message.
  if(item.kind==="command"&&item.bang&&s?.agent==="claude")actions.push(btn(tr("Выполнить в Claude"),"pri",()=>{$("ref_dlg").close();post("/api/send",{name:s.name,text:"!"+item.value})}));
  if(item.kind==="command"&&!windows)actions.push(btn(tr("Запустить в новом терминале"),"pri",()=>{$("ref_dlg").close();runInTerminal(item.value)}));
  if(item.kind==="path"&&!windows)actions.push(folder?btn(tr("Открыть папку"),"pri",()=>{$("ref_dlg").close();openRefFolder(item.value)})
    :btn(tr(isMarkdown(item.value)?"Открыть":"Скачать"),"pri",()=>{$("ref_dlg").close();isMarkdown(item.value)?openScreenFile(item.value):downloadFile(active,item.value)}));
  $("ref_actions").replaceChildren(...actions);
  $("ref_dlg").showModal();
}
function sessionRelative(path){
  const base=cur()?.path||"";
  return /^[~/]/.test(path)||!base?path:base.replace(/\/+$/,"")+"/"+path.replace(/^\.\//,"");
}
async function openRefFolder(path){
  if(filesDirty()&&!await confirmAction(tr("Изменения не сохранены. Закрыть без сохранения?"),{confirm:tr("Закрыть без сохранения"),danger:true}))return;
  dropPreview();files.file=null;
  openProject("files");
  files.session=active;files.key=sessionInfoKey();
  await loadFolder(sessionRelative(path).replace(/(.)\/+$/,"$1"));
}
// The terminal itself (ttyd's xterm) gets the paths the Screen view links, and an agent's own links (OSC 8)
// open in a new tab, a file:// one in the file browser. Retried until ttyd has made its terminal.
function hookTerminalLinks(w,name,tries=0){
  const t=w.term;
  if(!t?.registerLinkProvider||!t.buffer){if(tries<100)setTimeout(()=>hookTerminalLinks(w,name,tries+1),100);return}
  if(t._ccLinks)return;t._ccLinks=true;
  const open=(path,folder)=>{
    if(name!==active)return;
    if(folder===true)openRefFolder(path);else if(folder)openScreenPath(path);
    else if(isMarkdown(path))openScreenFile(path);else downloadFile(name,path);
  };
  t.registerLinkProvider({provideLinks(y,callback){
    const line=t.buffer.active.getLine(y-1),text=line?line.translateToString(true):"";
    callback(fileMatches(text).map(m=>({range:{start:{x:m.index+1,y},end:{x:m.index+m.file.length,y}},text:m.file,
      decorations:{pointerCursor:true,underline:true},activate:()=>open(m.file,m.folder)})));
  }});
  t.registerLinkProvider({provideLinks(y,callback){callback(cutLinks(t,y))}});
  firstLinkProvider(t);
  try{t.options.linkHandler={allowNonHttpProtocols:true,activate:(event,uri)=>terminalLink(uri,open)}}catch(e){}
}
// An address an agent cut into lines (wrappedUrls): every piece opens the whole address.
function cutLinks(t,y){
  const buffer=t.buffer.active,from=Math.max(0,y-1-40),texts=[];
  for(let k=from;k<Math.min(buffer.length,y+40);k++)texts.push(buffer.getLine(k)?.translateToString(true)||"");
  return wrappedUrls(texts,t.cols).flatMap(({url,parts})=>parts.filter(p=>p.line+from===y-1).map(p=>({
    range:{start:{x:p.start+1,y},end:{x:p.end,y}},text:url,decorations:{pointerCursor:true,underline:true},
    activate:()=>{if(safeHyperlink(url))window.open(url,"_blank","noopener")}})));
}
// xterm asks its link providers in order and the first answer wins; ttyd's own web links come first and would
// open only the piece under the pointer. The list is private, so an xterm without it keeps ttyd's order.
function firstLinkProvider(t){
  try{
    const list=(t._core?.linkifier2||t._core?._linkifier2)?._linkProviders;
    if(Array.isArray(list)&&list.length>1)list.unshift(list.pop());
  }catch(e){}
}
// An address behind an OSC 8 link. Pure apart from what it calls.
function terminalLink(uri,open){
  if(/^file:\/\//i.test(uri)){
    let path;try{path=decodeURIComponent(new URL(uri).pathname)}catch(e){return}
    open(path,path.endsWith("/")?true:/\.(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{1,10}$/.test(path)?false:"maybe");return;
  }
  if(safeHyperlink(uri))window.open(uri,"_blank","noopener");
}
// A terminal of its own in the session's folder: the agent's session keeps its screen and its input.
async function runInTerminal(command){
  const s=cur();if(!s)return;
  if(panelUpdating){toast(tr("Панель обновляется. Дождитесь завершения."));return}
  const deck=selectedDeck,epoch=deckEpoch,asked=s.name.slice(0,28)+"-run";
  try{
    const made=await gatewayApi(instancePath(deck,"/api/new"),{name:asked,agent:"shell",path:s.path});
    const name=made.name||asked;
    await gatewayApi(instancePath(deck,"/api/send"),{name,text:command});
    if(epoch!==deckEpoch)return;
    await load();
    if(epoch===deckEpoch)select(name);
  }catch(e){toast(e.message)}
}

if(typeof module!=="undefined")module.exports={answerRefs,lastAnswer,plainText,cutLinks,firstLinkProvider};
