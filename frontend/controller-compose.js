// Where the owner writes to a controller: one part for a project's conversation and for the answer to a task's
// question, with the paperclip and the microphone of a session. A draft belongs to its computer, project and field:
// nothing typed, attached or spoken moves to another one. Bundled after controller.js; nothing runs at load.
const CTL_FILE_MAX=200*1024*1024;
const ctlDrafts={all:new Map(),choosing:"",serial:0};

/* ---------- pure: tests require these ---------- */
// A field is "<project key>:say" or "<project key>:answer:<task>"; the key names the computer too (ctlKey).
function ctlPlace(field){
  const [key,kind,task]=field.split(":"),[deck,id]=key.includes("/")?key.split("/"):["",key];
  return {key,deck,id:Number(id),kind,task:task?Number(task):null};
}
// The end of a long name stays in sight: it has the extension.
function ctlNameParts(name){
  const letters=[...name],at=Math.max(0,letters.length-9);
  return [letters.slice(0,at).join(""),letters.slice(at).join("")];
}
// What is left of a draft once its message has gone: only what was added meanwhile.
function ctlRest(now,sent){return now.startsWith(sent)?now.slice(sent.length).replace(/^\s+/,""):now}

/* ---------- drafts ---------- */
function ctlSayField(){return ctl.key+":say"}
function ctlAnswerField(task){return ctl.key+":answer:"+task.id}
function ctlDraft(field){
  if(!ctlDrafts.all.has(field))ctlDrafts.all.set(field,{text:"",files:[],sending:false,loading:false});
  return ctlDrafts.all.get(field);
}
// Written at every change: a phone may drop the page at any moment.
function ctlKeep(){
  const kept=[...ctlDrafts.all].map(([field,draft])=>[field,{text:draft.text,files:draft.files.map(({attachment,name,size,image})=>({attachment,name,size,image}))}]);
  try{sessionStore.setItem("cc.ctl-drafts",JSON.stringify(kept.filter(([,draft])=>draft.text||draft.files.length)))}catch(e){}
}
function ctlRestoreDrafts(){
  try{
    for(const [field,kept] of JSON.parse(sessionStore.getItem("cc.ctl-drafts")||"[]"))
      if(typeof field==="string"&&typeof kept.text==="string"&&Array.isArray(kept.files))
        Object.assign(ctlDraft(field),{text:kept.text,files:kept.files.map(entry=>({...entry,error:entry.attachment?"":tr("Не приложен: {0}",[ctlInvalid(entry)||tr("выберите файл заново")]),id:++ctlDrafts.serial}))});
  }catch(e){}
}
function ctlBusy(){return [...ctlDrafts.all.values()].some(draft=>draft.sending||draft.loading)}
// The page does not reload itself over what is being written, sent or spoken.
function ctlHeld(){
  return ctlBusy()||Boolean(voice.rec||voice.starting)||[...document.querySelectorAll(".ctl-compose")].some(root=>{
    const draft=ctlDraft(root.dataset.field);return draft.text||draft.files.length;
  });
}

/* ---------- view ---------- */
function ctlNode(field){return document.querySelector(`.ctl-compose[data-field="${field}"]`)}
function ctlTool(cls,icon,label,title,run){
  const button=el("button",cls,svgIcon(icon));button.type="button";button.setAttribute("aria-label",label);button.title=title;button.onclick=run;return button;
}
function ctlComposer(field,label,run){
  const root=el("div","ctl-compose"),input=el("textarea"),files=el("ul","ctl-files"),state=el("button","voice-state",el("i"),el("span"));
  root.dataset.field=field;
  input.rows=1;input.placeholder=label;input.setAttribute("aria-label",label);
  input.oninput=()=>{ctlDraft(field).text=input.value;ctlFit(input);ctlKeep()};
  files.setAttribute("aria-label",tr("Приложенные файлы"));
  state.type="button";state.onclick=()=>openVoice(field);
  const attach=ctlTool("attachbtn ctl-attach","paperclip",tr("Приложить файл"),tr("Приложить файл до 200 МБ · хранится 7 дней"),()=>ctlChoose(field));
  const mic=ctlTool("attachbtn micbtn","mic",tr("Диктовать"),tr("Диктовать: нажмите, чтобы начать и закончить; удерживайте — компьютеры и последние записи"),()=>toggleVoice({project:field}));
  watchMic(mic,field);
  const send=ctlTool("sendbtn","arrow-up",tr("Отправить"),tr("Enter — отправить, Shift+Enter — новая строка"),run);
  // The cursor stays in the field until the message has gone: after a refusal the owner types on.
  send.onmousedown=e=>e.preventDefault();
  input.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing&&!isTouch()){e.preventDefault();run()}};
  if(ctlPlace(field).kind==="say")input.id="ctl_say";
  root.append(files,state,el("div","ctl-compose-row",attach,input,mic,send));ctlRenderField(field,root);
  return root;
}
// Hidden (an answer behind a phone's other tab, any field behind the settings) it has no height yet; it is fitted when it is shown (ctlSettle).
// Empty, it is as high as its buttons: a browser counts a wrapped hint as text, and the field would shrink at the first letter.
function ctlFit(input){
  input.style.height="auto";
  input.style.height=input.value&&input.scrollHeight?Math.min(input.scrollHeight+2,160)+"px":"";
}
function ctlSettle(){
  for(const input of document.querySelectorAll(".ctl-compose textarea"))if(!input.style.height)ctlFit(input);
  // The question was answered elsewhere, its task is over, or a question took the conversation's place on a narrow
  // screen: the microphone has no field on the page any more.
  const spoken=(voice.rec||voice.starting)?.target?.project;
  if(spoken&&(!ctlNode(spoken)||spoken===ctlSayField()&&ctlCovered()))stopVoice();
}
// On a narrow screen an open question has the only field under "Work" (style.css); the conversation's is behind its tab.
function ctlCovered(){return ctl.tab==="work"&&Boolean($("ctl_tabs").offsetParent)&&!$("ctl_reply").offsetParent}
// A question that comes while the owner writes to the conversation does not take the field from under their fingers.
function ctlHoldSay(){
  const reply=$("ctl_reply"),stays=$("controller").dataset.tab===ctl.tab&&Boolean(reply.offsetParent);
  reply.classList.toggle("held",stays&&reply.contains(document.activeElement));
}
function ctlLocked(field){
  const draft=ctlDraft(field),{task,key}=ctlPlace(field);
  return draft.sending||draft.loading||Boolean(task&&key===ctl.key&&ctl.data?.tasks.find(t=>t.id===task)?.state!=="asks");
}
// In place: neither the text being typed nor a button under the finger is replaced by an upload's progress.
function ctlRenderField(field,root=ctlNode(field)){
  if(!root)return;
  const draft=ctlDraft(field),input=root.querySelector("textarea"),list=root.querySelector(".ctl-files");
  if(input.value!==draft.text){input.value=draft.text;ctlFit(input)}
  ctlStayLow(()=>{
    const rows=draft.files.map(entry=>list.querySelector(`[data-file="${entry.id}"]`)||ctlFileRow(field,entry));
    for(const row of [...list.children])if(!rows.includes(row))row.remove();
    rows.forEach((row,i)=>{if(list.children[i]!==row)list.insertBefore(row,list.children[i]||null);ctlMarkFile(row,draft.files[i],draft.sending)});
  });
  root.querySelector(".ctl-attach").disabled=draft.sending;
  root.querySelector(".sendbtn").disabled=ctlLocked(field);
  paintVoice(root.querySelector(".micbtn"),root.querySelector(".voice-state"),field);
}
// A conversation read at its end stays at its end when something under it grows.
function ctlStayLow(change,always=false){
  const talk=$("ctl_talk"),low=always||talk.scrollHeight-talk.scrollTop-talk.clientHeight<60;
  change();
  if(low)talk.scrollTop=talk.scrollHeight;
}
function ctlFileName(name){const [start,end]=ctlNameParts(name),box=el("span","ctl-name",el("span","",start),el("span","",end));box.title=name;return box}
function ctlSize(bytes){
  const unit=bytes<1048576?"kilobyte":"megabyte",value=bytes/(bytes<1048576?1024:1048576);
  return new Intl.NumberFormat(DATE_LOCALE,{style:"unit",unit,unitDisplay:"short",maximumFractionDigits:value<10?1:0}).format(value);
}
function ctlFileRow(field,entry){
  const picture=el("span","ctl-file-pic",svgIcon(entry.image?"image":"file")),remove=ctlTool("","x",tr("Убрать ")+entry.name,tr("Убрать ")+entry.name,()=>ctlDetach(field,entry));
  if(entry.preview){
    const image=el("img");image.alt="";image.src=entry.preview;
    // Not every browser draws every photo format.
    image.onerror=()=>image.replaceWith(svgIcon("image"));
    picture.replaceChildren(image);
  }
  const row=el("li","ctl-file",picture,el("span","ctl-file-text",ctlFileName(entry.name),el("small")),remove);
  row.dataset.file=entry.id;return row;
}
function ctlMarkFile(row,entry,sending){
  const note=row.querySelector("small"),loading=!entry.attachment&&!entry.error;
  const text=entry.error||(loading?tr("Загружается: {0}% из {1}",[entry.percent,ctlSize(entry.size)]):ctlSize(entry.size));
  row.classList.toggle("error",Boolean(entry.error));
  if(entry.error)note.setAttribute("role","alert");else note.removeAttribute("role");
  if(note.textContent!==text)note.textContent=text;
  let bar=row.querySelector("progress");
  if(loading&&!bar){bar=el("progress");bar.max=100;bar.setAttribute("aria-label",entry.name);row.append(bar)}
  if(loading)bar.value=entry.percent;else bar?.remove();
  const remove=row.querySelector("button:not(.ctl-again)");
  let again=row.querySelector(".ctl-again");
  if(entry.error&&entry.size&&entry.size<=CTL_FILE_MAX){
    if(!again){
      again=el("button","ctl-again",entry.retry?tr("Повторить"):tr("Выбрать"));again.type="button";
      again.onclick=()=>{
        const field=row.closest(".ctl-compose").dataset.field;
        if(ctlDraft(field).files.filter(item=>!item.error).length>=MAX_ATTACHMENTS)return toast(tr("Можно приложить до 10 файлов"));
        if(entry.retry){
          entry.file=entry.retry;entry.error="";entry.percent=0;entry.stop=null;
          ctlUpload(field);
        }else ctlChoose(field,entry);
      };
      row.insertBefore(again,remove);
    }
    again.disabled=sending;
  }else again?.remove();
  remove.disabled=sending;
}
// Under a message of the owner: what went with it, by the owner's own names.
function ctlSent(names){
  return el("ul","ctl-sent",...names.map(name=>el("li","",svgIcon("paperclip"),ctlFileName(name))));
}

function ctlKept(message){
  if(!message.kept?.length)return [ctlSent(message.files)];
  const pictures=el("ul","ctl-pics"),others=el("ul","ctl-sent ctl-kept"),items=[];
  others.hidden=true;
  message.kept.forEach(({name,image,size,there},n)=>{
    const url=instancePath(ctl.deck,"/api/controller_file?id="+message.id+"&n="+n);
    function download(){
      const note=there?ctlSize(size):tr("Файла уже нет на компьютере");
      const row=el(there?"a":"span",there?"ctl-got":"ctl-got gone",svgIcon("file"),el("span","ctl-got-text",ctlFileName(name),el("small","",note)));
      if(there){row.href=url+"&download=1";row.download=name;row.append(svgIcon("download"))}
      others.append(el("li","",row));others.hidden=false;
    }
    if(!image||!there)return download();
    const img=el("img"),button=el("button","ctl-pic",img),li=el("li","",button);
    const index=items.push({url,title:name,name})-1;
    button.type="button";button.title=name;button.onclick=()=>showViewer(items,index);
    img.alt=name;img.loading="lazy";img.onerror=()=>{li.remove();pictures.hidden=!pictures.children.length;download()};
    pictures.append(li);img.src=url;
  });
  return items.length?[pictures,others]:[others];
}

/* ---------- files ---------- */
// Why nothing can be attached now, "" when it can.
function ctlRefusal(field){
  if(ctl.form)return "Закройте настройки проекта, чтобы приложить файл";
  if(panelUpdating||ctlDraft(field).sending)return "Дождитесь окончания отправки или загрузки";
  return ctl.data&&!ctl.data.attaches?"Обновите DeckAway на компьютере проекта, чтобы прикладывать файлы":"";
}
function ctlChoose(field,replace=null){
  const refusal=ctlRefusal(field);
  if(refusal)return toast(tr(refusal));
  ctlDrafts.replace=replace;ctlDrafts.choosing=field;choosingImages=true;$("ctl_files").click();
}
function ctlChosen(input){
  choosingImages=false;
  const files=Array.from(input.files||[]);input.value="";
  if(files.length&&ctlDrafts.replace)ctlDetach(ctlDrafts.choosing,ctlDrafts.replace);
  ctlAttach(ctlDrafts.choosing,files);
}
function ctlInvalid(file){return file.size>CTL_FILE_MAX?tr("больше 200 МБ"):!file.size?tr("файл пустой"):""}
function ctlFail(entry,reason){entry.error=tr("Не приложен: {0}",[reason]);entry.file=null}
function ctlAttach(field,files){
  const draft=ctlDraft(field),room=pictureRoom(draft.files.filter(entry=>!entry.error).length,files.length);
  if(room<files.length)toast(tr("Можно приложить до 10 файлов"));
  for(const file of files.slice(0,room)){
    const image=file.type.startsWith("image/"),entry={id:++ctlDrafts.serial,name:file.name||tr("Файл"),size:file.size,image,file,percent:0,preview:image?URL.createObjectURL(file):null};
    const invalid=ctlInvalid(file);if(invalid)ctlFail(entry,invalid);
    draft.files.push(entry);
  }
  ctlKeep();ctlRenderField(field);
  return ctlUpload(field);
}
// One by one, to the project's own computer, wherever the owner goes meanwhile.
async function ctlUpload(field){
  const draft=ctlDraft(field),{deck,id}=ctlPlace(field),next=()=>draft.files.find(entry=>entry.file);
  if(draft.loading||!next())return;
  draft.loading=true;
  for(let entry=next();entry;entry=next()){
    ctlRenderField(field);
    try{
      const name=entry.file.name||"file",photo=["image/heic","image/heif"].includes(entry.file.type);
      const body=await uploadBody(photo?await prepareImage(entry.file).catch(()=>entry.file):entry.file);
      if(!draft.files.includes(entry))continue;
      const path=instancePath(deck,"/api/upload_raw?project="+id+"&filename="+encodeURIComponent(name));
      const stored=await uploadRequest(path,"application/octet-stream",body,percent=>{entry.percent=percent;ctlRenderField(field)},stop=>{entry.stop=stop});
      entry.retry=null;entry.attachment=stored.attachment;entry.image=stored.kind==="image";
    }catch(e){entry.retry=entry.file;ctlFail(entry,e.message===tr("Не удалось загрузить файл: нет соединения")?tr("нет соединения"):e.message)}
    entry.file=null;
    if(!draft.files.includes(entry))ctlForget(field,entry);  // Taken away just as it arrived.
    ctlKeep();
  }
  draft.loading=false;ctlRenderField(field);
}
// A file that cannot be removed now leaves the computer with the week's cleaning.
function ctlForget(field,{attachment,name}){
  const {deck,id}=ctlPlace(field);
  if(attachment)api(instancePath(deck,"/api/controller_discard"),{project:id,attachments:[{attachment,name}]},true).catch(()=>{});
}
function ctlDetach(field,entry){
  const draft=ctlDraft(field);
  if(draft.sending)return;
  draft.files=draft.files.filter(item=>item!==entry);
  if(entry.file)entry.stop?.();
  if(entry.preview)URL.revokeObjectURL(entry.preview);
  ctlForget(field,entry);ctlKeep();ctlRenderField(field);
}
// Files dropped or pasted on the page: the answer under the pointer or the cursor, otherwise the conversation,
// or the answer in sight where the conversation's field gave way to it.
function ctlFieldAt(e){
  // The drop zone covers the page, so the card is looked for beneath it.
  const under=Number.isFinite(e.clientX)&&document.elementsFromPoint?document.elementsFromPoint(e.clientX,e.clientY):[e.target];
  const card=under.map(node=>node?.closest?.(".ctl-question")).find(Boolean);
  const answer=card?.querySelector(".ctl-compose")||ctlCovered()&&document.querySelector(".ctl-question .ctl-compose");
  return answer?answer.dataset.field:ctl.tab==="watch"?null:ctlSayField();
}
function ctlFileGoal(e){
  const field=ctlFieldAt(e);
  if(!field)return {ok:false,text:"Откройте разговор, чтобы приложить файл"};
  const {task}=ctlPlace(field);
  const refusal=ctlRefusal(field)||(document.querySelector("dialog[open]:not(.docked)")?"Дождитесь окончания отправки или загрузки":"");
  const name=(task?ctl.data?.tasks.find(item=>item.id===task)?.title:ctlProjectName(field))||tr("Проект");
  return {...(refusal?{ok:false,text:refusal}:{ok:true,text:"Отпустите, чтобы приложить к «{0}»",args:[name]}),
    attached:()=>ctlDraft(field).files.filter(entry=>!entry.error).length,here:()=>true,
    take:files=>ctlAttach(field,files)};
}
function ctlProjectName(field){return ctl.projects.find(project=>project.key===ctlPlace(field).key)?.name||""}

/* ---------- speech and sending ---------- */
// Dictation spoken to this field ends up here (voice.js), whatever is open by then.
function ctlDictation(field,text){
  const draft=ctlDraft(field),input=ctlNode(field)?.querySelector("textarea"),next=joinDictation(draft.text,text);
  if(input){const end=input.value.length;input.setRangeText(next.slice(draft.text.length),end,end,"preserve");ctlFit(input)}
  draft.text=next;ctlKeep();
}
// The draft goes only after the computer has confirmed the message, and only what the message carried.
async function ctlSubmit(field,action,body,failed){
  const draft=ctlDraft(field),typed=draft.text,shown=draft.files.slice(),files=shown.filter(entry=>entry.attachment);
  if(ctlLocked(field))return;
  if(!typed.trim()&&!files.length)return ctlNode(field)?.querySelector("textarea").focus();
  draft.sending=true;ctlRenderField(field);
  try{
    const missing=shown.filter(entry=>entry.error);
    if(missing.length&&!await confirmAction(tr("Отправить без файла?"),{text:missing.map(entry=>entry.name).join("\n"),confirm:tr("Отправить без файла")}))return;
    const attachments=files.map(({attachment,name})=>({attachment,name}));
    await api(instancePath(ctlPlace(field).deck,"/api/"+action),{...body,text:typed.trim(),...(files.length?{attachments}:{})},true);
    draft.text=ctlRest(draft.text,typed);draft.files=draft.files.filter(entry=>!shown.includes(entry));
    for(const entry of shown)if(entry.preview)URL.revokeObjectURL(entry.preview);
    ctlFollow(field);
  }catch(e){if(e.message!==STALE)toast(tr(failed)+": "+e.message)}
  finally{draft.sending=false;ctlKeep();ctlRenderField(field)}
  await loadController();loadControllers();
}
// On a phone the message and its answer are behind the other tab: without them the field would only look emptied.
// An answered card is not drawn again under the cursor, so an answer's field lets it go.
function ctlFollow(field){
  if(ctlPlace(field).kind==="answer")ctlNode(field)?.querySelector("textarea").blur();
  else if(ctl.on&&field===ctlSayField()&&ctl.tab==="work"&&$("ctl_tabs").firstElementChild.offsetParent)ctlTab("talk");
}
function ctlSay(){return ctlSubmit(ctlSayField(),"controller_say",{project:ctl.id},"Не отправлено")}

if(typeof module!=="undefined")module.exports={ctlPlace,ctlNameParts,ctlRest};
