// Screen view: tmux output with ANSI colours, joined wrapped URLs, image paths and TUI rules.
// Bundled before app.js; nothing here runs at load time except constants.
function screenSkeleton(){
  const box=el("div","screen-skeleton");box.setAttribute("role","status");
  for(const width of [72,48,86,64,38,80,56]){const line=el("span","sk-line");line.style.width=width+"%";box.append(line)}
  box.append(el("span","sk-label",tr("Загружаю экран сессии…")));
  return box;
}
const URL_RE=/https?:\/\/[^\s"'<>│]+/g;
/* Claude hard-wraps long URLs: glue a URL at line end with following space-free lines */
// Agents cut a long address into lines themselves (the terminal never sees one wrapped line), some indent the
// pieces and Antigravity even leaves empty lines between them. A piece goes on only after a line that filled
// the width, or after an empty line when it is unmistakably part of an address (`%`, `&` or `=` in a long
// run), so ordinary output under a short link stays apart. `width` is the terminal's; the screen view does
// not know it and joins any piece right under an address, as it always did.
// Returns each joined address with the place of every piece. Pure for tests.
const URL_PIECE=/^[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+$/;
function wrappedUrls(texts,width=0){
  const found=[];
  for(let i=0;i<texts.length;i++){
    const head=texts[i].trimEnd(),m=head.match(/https?:\/\/\S+$/);
    if(!m)continue;
    const parts=[{line:i,start:m.index,end:head.length}];
    let url=m[0],last=head,gap=0;
    for(let j=i+1;j<texts.length&&gap<=2;j++){
      const piece=texts[j].trim();
      if(!piece){gap++;continue}
      const next=URL_PIECE.test(piece)&&!/^https?:/.test(piece)&&(gap?piece.length>=12&&/[%&=]/.test(piece):last.length>=width-2||!width&&piece.length>=2);
      if(!next)break;
      const start=texts[j].indexOf(piece);
      url+=piece;parts.push({line:j,start,end:start+piece.length});last=texts[j].trimEnd();gap=0;i=j;
    }
    if(parts.length>1)found.push({url,parts});
  }
  return found;
}
function unwrapUrls(text){
  const lines=text.split("\n"),drop=new Set();
  for(const {url,parts} of wrappedUrls(lines)){
    const first=parts[0];
    lines[first.line]=lines[first.line].slice(0,first.start)+url;
    for(let k=first.line+1;k<=parts.at(-1).line;k++)drop.add(k);
  }
  return lines.filter((_,k)=>!drop.has(k)).join("\n");
}
let panelOrigins=[location.origin];
const resolvePanelLink=u=>panelLinkTarget(u,{browserOrigin:location.origin,panelOrigins,identity:selectedDeck});
const cleanUrl=u=>u.replace(/[.,;)\]]+$/,"");
const ANSI_PALETTE=["#2e3436","#cc0000","#4e9a06","#c4a000","#3465a4","#75507b","#06989a","#d3d7cf","#555753","#ef2929","#8ae234","#fce94f","#729fcf","#ad7fa8","#34e2e2","#eeeeec"];
// Agents colour their output for a dark terminal. On a light theme a grey keeps its contrast mirrored (light
// grey text and a dark grey box become dark text on a pale box) and a light colour is darkened to stay readable.
const screenTone={light:false};
function screenRgb(rgb,light=screenTone.light){
  if(!light)return `rgb(${rgb.join(",")})`;
  const [r,g,b]=rgb,high=Math.max(r,g,b),low=Math.min(r,g,b);
  if(high-low<40)return `rgb(${rgb.map(v=>Math.round(255-v*0.92)).join(",")})`;
  const luma=(0.299*r+0.587*g+0.114*b)/255,scale=luma>0.45?0.45/luma:1;
  return `rgb(${rgb.map(v=>Math.round(v*scale)).join(",")})`;
}
const hexRgb=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
function ansiColor(n){
  if(!Number.isInteger(n)||n<0||n>255)return null;
  if(n<16)return screenRgb(hexRgb(ANSI_PALETTE[n]));
  if(n>=232){const v=8+(n-232)*10;return screenRgb([v,v,v])}
  n-=16;const level=v=>v===0?0:55+40*v;
  return screenRgb([level(Math.floor(n/36)),level(Math.floor(n/6)%6),level(n%6)]);
}
// Only addresses a page may open on a tap; an empty one ends the link. Pure for tests.
function safeHyperlink(target){
  if(!/^(https?:\/\/|mailto:)/i.test(target||"")||target.length>2048)return false;
  try{new URL(target);return true}catch(e){return false}
}
// [start,end) of each stretch of a line's runs that carries one link. Pure for tests.
function hyperlinkRanges(runs,length){
  const ranges=[];let offset=0;
  for(const run of runs){
    const end=Math.min(offset+run.text.length,length),last=ranges[ranges.length-1];
    if(run.style.link&&end>offset){
      if(last&&last.url===run.style.link&&last.end===offset)last.end=end;
      else ranges.push({index:offset,end,url:run.style.link});
    }
    offset+=run.text.length;if(offset>=length)break;
  }
  return ranges;
}
function ansiLines(text,depth=SCREEN_LINES){
  let style={},line=[],lines=[];
  const write=t=>{
    const parts=t.replace(/\r/g,"").split("\n");
    parts.forEach((part,i)=>{if(i){lines.push(line);line=[]}if(part)line.push({text:part,style:{...style}})});
  };
  const sgr=params=>{
    const codes=params.split(";").flatMap(p=>{
      const c=p.split(":");
      if(c[0]==="4"&&c.length>1)return [c[1]==="0"?24:4];
      if(c.length>=5&&(c[0]==="38"||c[0]==="48")&&c[1]==="2")return [c[0],c[1],...c.slice(-3)].map(Number);
      return c.filter((v,i)=>v!==""||i===0).map(Number);
    });
    for(let i=0;i<codes.length;i++){
      const c=codes[i];
      if(c===0)style={};
      else if(c===1)style.bold=true;
      else if(c===2)style.dim=true;
      else if(c===3)style.italic=true;
      else if(c===4||c===21)style.underline=true;
      else if(c===7)style.inverse=true;
      else if(c===8)style.hidden=true;
      else if(c===9)style.strike=true;
      else if(c===22){delete style.bold;delete style.dim}
      else if(c===23)delete style.italic;
      else if(c===24)delete style.underline;
      else if(c===27)delete style.inverse;
      else if(c===28)delete style.hidden;
      else if(c===29)delete style.strike;
      else if(c===39)delete style.fg;
      else if(c===49)delete style.bg;
      else if(c>=30&&c<=37)style.fg=ansiColor(c-30);
      else if(c>=90&&c<=97)style.fg=ansiColor(c-90+8);
      else if(c>=40&&c<=47)style.bg=ansiColor(c-40);
      else if(c>=100&&c<=107)style.bg=ansiColor(c-100+8);
      else if(c===38||c===48){
        const key=c===38?"fg":"bg",mode=codes[++i];let color=null;
        if(mode===5)color=ansiColor(codes[++i]);
        else if(mode===2){const rgb=codes.slice(i+1,i+4);i+=3;if(rgb.length===3&&rgb.every(v=>Number.isInteger(v)&&v>=0&&v<=255))color=screenRgb(rgb)}
        if(color)style[key]=color;
      }
    }
  };
  // OSC 8 (agents print a link's text and hide its address): kept on the runs, drawn as a link.
  const hyperlink=osc=>{
    const target=osc.replace(/^\x1b\]8;[^;]*;/,"").replace(/(?:\x07|\x1b\\)$/,"");
    if(safeHyperlink(target))style.link=target;else delete style.link;
  };
  const escapes=/\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;
  let start=0;
  for(const m of text.matchAll(escapes)){
    write(text.slice(start,m.index));
    if(m[0].startsWith("\x1b[")&&m[0].endsWith("m"))sgr(m[0].slice(2,-1));
    else if(m[0].startsWith("\x1b]8;"))hyperlink(m[0]);
    start=m.index+m[0].length;
  }
  write(text.slice(start));lines.push(line);
  // Parse before trimming so styles spanning lines remain intact.
  while(lines.length&&!lines[lines.length-1].some(r=>r.text.trim()))lines.pop();
  return lines.slice(-depth);
}
// Spinner and bullet symbols are missing from most monospace fonts: a fallback font draws each at its own width,
// and the text after an animated spinner would move on every frame. Each takes exactly one cell.
const CELL_GLYPHS=/[\u23e9-\u23fa\u2600-\u26ff\u2720-\u274b\u2800-\u28ff]/g;
function cellText(span,text){
  let at=0;
  for(const m of text.matchAll(CELL_GLYPHS)){
    if(m.index>at)span.append(text.slice(at,m.index));
    span.append(el("span","cell",m[0]));at=m.index+1;
  }
  if(at<text.length)span.append(text.slice(at));
}
function styledText(text,s){
  const span=el("span","");
  if(CELL_GLYPHS.test(text)){CELL_GLYPHS.lastIndex=0;cellText(span,text)}else span.textContent=text;
  if(s.inverse){span.style.color=s.bg||"var(--bg)";span.style.backgroundColor=s.fg||"var(--fg)"}
  else{if(s.fg)span.style.color=s.fg;if(s.bg)span.style.backgroundColor=s.bg}
  if(s.bold)span.style.fontWeight="700";
  if(s.dim)span.style.opacity="0.65";
  if(s.italic)span.style.fontStyle="italic";
  const decorations=[];if(s.underline)decorations.push("underline");if(s.strike)decorations.push("line-through");
  if(decorations.length)span.style.textDecoration=decorations.join(" ");
  if(s.hidden)span.style.visibility="hidden";
  return span;
}
function appendStyledRange(node,runs,from,to){
  let offset=0;
  for(const run of runs){
    const end=offset+run.text.length;
    if(end>from&&offset<to)node.append(styledText(run.text.slice(Math.max(0,from-offset),Math.min(run.text.length,to-offset)),run.style));
    offset=end;if(offset>=to)break;
  }
}
// Claude Code draws a Markdown table in box lines as wide as its terminal, a cell going on over several lines of
// its row. A phone would wrap every line into noise; the rows are read back and drawn as a table. A table whose
// end is not on the screen yet (still being written, the agent's status and input box below it) is drawn as far
// as it goes. A line split into another number of cells (a "│" inside a cell) leaves the rest as text. Pure for tests.
const TABLE_TOP=/^\s*[┌╭][─┬]+[┐╮]\s*$/,TABLE_RULE=/^\s*├[─┼]+┤\s*$/,TABLE_END=/^\s*[└╰][─┴]+[┘╯]\s*$/,TABLE_ROW=/^\s*│.*│\s*$/;
function boxTable(texts,start){
  if(!TABLE_TOP.test(texts[start]||""))return null;
  const columns=(texts[start].match(/┬/g)||[]).length+1,rows=[];
  let cells=null,k=start+1,ruled=start;
  for(;k<texts.length;k++){
    const line=texts[k];
    if(TABLE_ROW.test(line)){
      const parts=line.trim().slice(1,-1).split("│").map(c=>c.trim());
      if(parts.length!==columns)return rows.length?{rows,end:ruled}:null;
      cells=cells?cells.map((c,i)=>parts[i]?(c?c+" "+parts[i]:parts[i]):c):parts;
      continue;
    }
    if(!TABLE_RULE.test(line)&&!TABLE_END.test(line))break;
    if(cells)rows.push(cells);
    cells=null;ruled=k;
    if(TABLE_END.test(line))return rows.length?{rows,end:k}:null;
  }
  if(cells)rows.push(cells);
  return rows.length?{rows,end:k-1}:null;
}
function tableNode(rows){
  const table=el("table","screen-table");
  rows.forEach((cells,i)=>table.append(el("tr","",...cells.map(c=>el(i?"td":"th","",c)))));
  return el("div","screen-table-wrap",table);
}
const BOX_CHARS=/[─━═╌┄┈╍▔▁]/g;
const BOX_LINE=/^[\s─━═╌┄┈╍▔▁-]*$/;
// A rule drawn as wide as the terminal before it was narrowed: tmux keeps it wrapped, and joining wrapped lines
// glues it to the next line ("─────> Try …"), its rest left on a line of its own.
const RULE_JOINED=/^[─━═╌┄┈╍▔▁]{8,}(?=[^─━═╌┄┈╍▔▁\s])/;
function dropRuns(runs,count){
  const out=[];
  for(const run of runs){
    if(count>=run.text.length){count-=run.text.length;continue}
    out.push({...run,text:run.text.slice(count)});count=0;
  }
  return out;
}
// An agent redraws its screen when the window is resized and tmux keeps every earlier copy (Claude Code's header
// once per resize). A block repeated right after itself (spacing aside) is drawn once: the last copy. Pure for tests.
function repeatedBlocks(texts){
  const norm=texts.map(t=>t.replace(/\s+/g,"")),skip=new Set();
  for(let i=0;i<norm.length;){
    let found=0;
    if(norm[i])for(let k=Math.min(40,Math.floor((norm.length-i)/2));k>=3;k--){
      if(norm[i]!==norm[i+k])continue;
      let same=true,filled=0;
      for(let j=0;j<k&&same;j++){same=norm[i+j]===norm[i+k+j];if(norm[i+j])filled++}
      if(same&&filled>=2){found=k;break}
    }
    if(found){for(let j=0;j<found;j++)skip.add(i+j);i+=found}else i++;
  }
  return skip;
}
// The same joining on coloured runs: the pieces keep their colours, the lines between them go.
function trimRuns(runs,edge){
  const out=runs.map(r=>({...r}));
  if(edge==="start")for(const r of out){r.text=r.text.trimStart();if(r.text)break}
  else for(let j=out.length-1;j>=0;j--){out[j].text=out[j].text.trimEnd();if(out[j].text)break}
  return out.filter(r=>r.text);
}
function joinUrlLines(lines){
  const groups=wrappedUrls(lines.map(runs=>runs.map(r=>r.text).join("")));
  if(!groups.length)return lines;
  const out=lines.slice(),drop=new Set();
  for(const {parts} of groups){
    const first=parts[0].line;
    out[first]=[...trimRuns(out[first],"end"),...parts.slice(1).flatMap(p=>trimRuns(trimRuns(lines[p.line],"start"),"end"))];
    for(let k=first+1;k<=parts.at(-1).line;k++)drop.add(k);
  }
  return out.filter((_,k)=>!drop.has(k));
}
// The panel sends the last 2000 lines; the newest are drawn, since every change rebuilds them and a phone
// would stall on thousands. Scrolling to the top draws more of the same answer, the reading place kept.
const SCREEN_LINES=200,SCREEN_MORE=600;
const screenView={name:null,depth:SCREEN_LINES,from:0,cut:false,shown:null};
function screenMore(){
  const p=$("pre");
  if(!screenView.cut||!screenView.shown||p.scrollTop>120)return;
  const below=p.scrollHeight-p.scrollTop;
  screenView.depth+=SCREEN_MORE;p.dataset.raw="";updateScreen(screenView.shown);
  p.scrollTop=p.scrollHeight-below;
}
// While older output is read, new lines are added below and none is dropped above, so the text stays put.
// tmux forgets what was above when the agent clears the screen (ESC[3J on a full redraw, often several times
// an answer); the agent's own file still holds the conversation, so what tmux lost is drawn above what it kept.
const screenHistory={key:null,node:null,at:0,loading:false};
const SCREEN_HISTORY_MS=20000;
function screenEarlier(p,name){
  if(refs.key&&refs.key!==sessionInfoKey())clearRefs();
  if(screenView.cut||!p.querySelector(".ln")||active!==name||sessionInfo.session!==sessionInfoKey()||!sessionInfo.data?.supported)return;
  const key=sessionInfoKey();
  if(screenHistory.key===key&&screenHistory.node&&p.firstChild!==screenHistory.node)p.prepend(screenHistory.node);
  if(!screenHistory.loading&&(screenHistory.key!==key||Date.now()-screenHistory.at>SCREEN_HISTORY_MS))loadScreenHistory(key);
}
async function loadScreenHistory(key){
  // Asked at most once a while, also after a failure: the screen is drawn again on every change.
  if(screenHistory.key!==key){screenHistory.node?.remove();screenHistory.node=null;screenHistory.signature=null}
  Object.assign(screenHistory,{key,at:Date.now(),loading:true});
  try{
    const data=await api("/api/conversation?name="+encodeURIComponent(active));
    if(key!==sessionInfoKey())return;
    keepAnswer(conversationKnown,key,data,8);
    if(conversationOpen())renderConversation(data);
    showRefs(key,data?.supported?data.turns:[]);rememberAgentText(key,data?.supported?data.turns:[]);
    const p=$("pre"),stick=atBottom(p),below=p.scrollHeight-p.scrollTop;
    const screen=[...p.childNodes].filter(node=>node!==screenHistory.node).map(node=>node.textContent).join("\n");
    const turns=turnsAboveScreen(data?.supported?data.turns||[]:[],screen);
    const signature=JSON.stringify(turns);
    if(screenHistory.signature===signature)return;
    screenHistory.signature=signature;screenHistory.revision=data.revision;
    screenHistory.node?.remove();
    screenHistory.node=historyNode({supported:true,turns},"");
    if(!screenHistory.node||screenView.cut)return;
    p.prepend(screenHistory.node);p.scrollTop=stick?p.scrollHeight:p.scrollHeight-below;
  }catch(e){}finally{screenHistory.loading=false}
}
// Text as the terminal shows it: no Markdown marks, one space for any run of spaces and line breaks.
const plainWords=text=>String(text||"").replace(/[*_#`>|\[\]()~\-\u2500-\u257f•●⏺]+/g," ").replace(/\s+/g," ").trim();
// The turns before the first one the screen still shows; the screen keeps that one and the rest. Pure for tests.
function turnsAboveScreen(turns,screen){
  const shown=plainWords(screen);
  const first=turns.findIndex(turn=>{const head=plainWords(turn.text).slice(0,40);return head.length>=12&&shown.includes(head)});
  return first<0?turns:turns.slice(0,first);
}
function historyNode(data,screen){
  const turns=turnsAboveScreen(data?.supported?data.turns||[]:[],screen);
  if(!turns.length)return null;
  const box=el("div","screen-history");
  box.append(...turns.map(talkTurn),el("div","screen-history-end",tr("Раньше — из файла разговора; ниже — терминал")));
  return box;
}
function screenLines(raw,name,reading){
  const lines=ansiLines(raw,Infinity);
  if(screenView.name!==name)Object.assign(screenView,{name,depth:SCREEN_LINES,from:0});
  else if(reading)screenView.depth=Math.max(screenView.depth,lines.length-screenView.from);
  const shown=lines.slice(-screenView.depth);
  screenView.from=lines.length-shown.length;screenView.cut=screenView.from>0;
  return joinImageLines(joinUrlLines(shown));
}
const atBottom=p=>p.scrollTop+p.clientHeight>=p.scrollHeight-40;
// Where the reader is: the first line in view, its text, its place among the lines and its distance from the top.
// Rebuilding moves lines (the 2000-line capture slides as output grows, a table or picture changes height above),
// and Safari has no scroll anchoring, so the same text is put back where it was.
function readingAnchor(p){
  const lines=[...p.children],top=p.scrollTop;
  for(let i=0;i<lines.length;i++){
    const node=lines[i];
    if(node.offsetTop+node.offsetHeight>top&&node.textContent.trim())return {text:node.textContent,index:i,shift:node.offsetTop-top};
  }
  return null;
}
function keepReading(p,anchor){
  if(!anchor)return;
  const lines=[...p.children];let best=null;
  for(let i=0;i<lines.length;i++)if(lines[i].textContent===anchor.text&&(!best||Math.abs(i-anchor.index)<Math.abs(best.i-anchor.index)))best={i,node:lines[i]};
  if(best)p.scrollTop=best.node.offsetTop-anchor.shift;
}
function updateJump(fresh){
  const p=$("pre"),j=$("jump"),away=!atBottom(p);
  j.classList.toggle("on",away);
  if(!away)j.classList.remove("fresh");else if(fresh)j.classList.add("fresh");
}
// At once, not smoothly: a smooth scroll over 2000 lines was cut short by the next redraw, which kept the reader's
// place, and Safari showed unpainted blank tiles on the way. Redraws in the next moment stay at the bottom too.
function jumpToLatest(){
  const p=$("pre"),go=()=>{p.scrollTop=p.scrollHeight};
  screenView.stickUntil=Date.now()+1500;
  go();requestAnimationFrame(()=>{go();requestAnimationFrame(go)});
  $("jump").classList.remove("on","fresh");
}
// The live screen changes many times a second: only lines that differ are replaced, so a picture or a line
// being read is not taken out and put back (a picture would blink). Lines that scrolled off the top go first.
function screenReconcile(p,out){
  let cur=p.firstChild;
  const same=(a,b)=>a===b||(a.nodeType===1&&!a.classList.contains("img-strip")&&a.isEqualNode(b));
  if(out.length&&cur&&!same(cur,out[0])){
    let skip=cur.nextSibling,n=0;
    while(skip&&n<400&&!same(skip,out[0])){skip=skip.nextSibling;n++}
    if(skip)while(cur!==skip){const next=cur.nextSibling;cur.remove();cur=next}
  }
  for(const node of out){
    if(cur&&same(cur,node)){cur=cur.nextSibling;continue}
    // A kept picture further down: the lines before it are gone, it is not moved (moving a picture redraws it).
    if(cur&&node.parentNode===p&&cur.compareDocumentPosition(node)&4){while(cur!==node){const next=cur.nextSibling;cur.remove();cur=next}cur=cur.nextSibling;continue}
    if(cur&&!cur.classList?.contains("img-strip")){p.replaceChild(node,cur);cur=node.nextSibling;continue}
    p.insertBefore(node,cur);
  }
  while(cur){const next=cur.nextSibling;cur.remove();cur=next}
}
function updateScreen(s,force){
  renderSuggestion(s);
  const p=$("pre"),stick=force||atBottom(p)||Date.now()<(screenView.stickUntil||0);
  screenView.shown=s;
  // Nothing known about this session's screen yet: keep the skeleton instead of a blank or stale view.
  if(s.preview===undefined&&s.preview_ansi===undefined){
    if(!p.querySelector(".screen-skeleton")){p.dataset.raw="\u0000";p.replaceChildren(screenSkeleton())}
    return;
  }
  const raw=s.preview_ansi??unwrapUrls(s.preview||"");
  // Rebuilding would drop a selection the user is making to copy text; catch up once it is released.
  const selection=getSelection(),selecting=selection&&!selection.isCollapsed&&p.contains(selection.anchorNode);
  const changed=p.dataset.raw!==raw&&!selecting,anchor=changed&&!stick?readingAnchor(p):null;
  if(changed){
    const strips=keptStrips(p),out=[];
    p.dataset.raw=raw;
    const lines=screenLines(raw,s.name,!stick);screenImages=[];
    // A session known only from another computer's list has no preview yet: show nothing, not "empty".
    if(!lines.length&&(s.preview!==undefined||s.preview_ansi!==undefined))out.push(el("div","preview-empty",tr("В tmux пока нет текста. Терминал открывается в меню ⋯.")));
    const texts=lines.map(runs=>runs.map(r=>r.text).join("").trimEnd()),repeated=repeatedBlocks(texts);
    for(let k=0;k<lines.length;k++){
      if(repeated.has(k))continue;
      const table=boxTable(texts,k);
      if(table){out.push(tableNode(table.rows));k=table.end;continue}
      let runs=lines[k],line=texts[k];
      const glued=line.match(RULE_JOINED);
      if(glued){
        if(out.at(-1)?.className!=="hr")out.push(el("div","hr"));
        runs=dropRuns(runs,glued[0].length);line=line.slice(glued[0].length);
      }
      // TUI rules (Claude's input box etc.) would wrap into a stack of lines on a phone: draw them as one rule
      const boxN=(line.match(BOX_CHARS)||[]).length;
      if((line.length>=8||out.at(-1)?.className==="hr")&&boxN&&BOX_LINE.test(line)){if(out.at(-1)?.className!=="hr")out.push(el("div","hr"));continue}
      if(line.length>=20&&boxN/line.length>=0.8){out.push(el("div","hrl",line.replace(BOX_CHARS,"").trim()));continue}
      const d=el("div","ln");let i=0;
      const linked=hyperlinkRanges(runs,line.length),inLink=(from,to)=>linked.some(r=>from<r.end&&to>r.index);
      const urls=[...line.matchAll(URL_RE)].map(m=>({index:m.index,url:cleanUrl(m[0])})).filter(u=>!inLink(u.index,u.index+u.url.length));
      const taken=[...linked.map(r=>[r.index,r.end]),...urls.map(u=>[u.index,u.index+u.url.length])];
      const images=imageMatches(line,taken);
      const paths=fileMatches(line,[...taken,...images.map(m=>[m.index,m.index+m.path.length])]);
      for(const m of [...linked,...urls,...images,...paths].sort((x,y)=>x.index-y.index)){
        appendStyledRange(d,runs,i,m.index);
        if(m.url){
          const end=m.end??m.index+m.url.length;
          const a=document.createElement("a");a.href=m.end?m.url:resolvePanelLink(m.url);a.target="_blank";a.rel="noopener";
          if(m.end)a.title=m.url;
          appendStyledRange(a,runs,m.index,end);d.append(a);i=end;
        }else if(m.file){d.append(fileLink(s.name,m.file,runs,m.index,m.index+m.file.length,m.folder));i=m.index+m.file.length}
        else{d.append(imageLink(s.name,m.path,runs,m.index,m.index+m.path.length));i=m.index+m.path.length}
      }
      appendStyledRange(d,runs,i,line.length);out.push(d);
      if(images.length){
        for(const m of images)if(!screenImages.includes(m.path))screenImages.push(m.path);
        out.push(imageStrip(s.name,images.map(m=>m.path),strips));
      }
    }
    screenReconcile(p,out);
  }
  if(changed)screenEarlier(p,s.name);
  if(stick)p.scrollTop=p.scrollHeight;
  else if(changed)keepReading(p,anchor);
  updateJump(changed&&!stick);
}

if(typeof module!=="undefined")module.exports={wrappedUrls,unwrapUrls,joinUrlLines,boxTable,repeatedBlocks,dropRuns};
