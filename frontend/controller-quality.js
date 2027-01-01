// A review's verdict describes the reviewer. Its decision belongs to the attempt it examined.
function ctlReturnEvents(run){
  return (run.outcome?.events||[]).filter(e=>e.kind==="sent_back"||e.kind==="refit");
}
function ctlHistory(runs){
  const stages=new Map(),sources=new Set(runs.flatMap(ctlReturnEvents).map(e=>e.run));
  let total=0,legacy=!runs.length;
  for(const run of runs){
    if(!run.outcome?.events)legacy=true;
    if(!stages.has(run.stage))stages.set(run.stage,{stage:run.stage,makers:[],backs:0,failed:0});
    const group=stages.get(run.stage),backs=ctlReturnEvents(run);
    group.backs+=backs.length;total+=backs.length;
    if(run.state==="failed"&&!sources.has(run.id))group.failed++;
    const key=JSON.stringify([run.agent,run.model,run.local?.name,run.local?.computer]),last=group.makers.at(-1);
    // Keep distinct grades for the same author, but fold repeated returns and repeated checks.
    const kind=run.outcome?.grade||(["changes","ok"].includes(run.state)?"done":run.state);
    const reason=kind==="void"||kind==="failed"?run.outcome?.reason||run.local?.end:"";
    if(last?.key===key&&last.kind===kind&&last.reason===reason)last.runs.push(run);
    else group.makers.push({key,kind,reason,runs:[run]});
  }
  return {stages:[...stages.values()],total,legacy};
}
function ctlPastCount(task,rounds){
  const {legacy,total}=ctlHistory(task.runs);
  if(legacy)return rounds>1?tr("кругов: {0}",[rounds]):"";
  return total?tr("возвратов: {0}",[total]):task.state==="done"&&!task.prepare?tr("с первого раза"):"";
}
function ctlStageLabel(stage){return tr(CTL_STAGES[stage]||CTL_PREPARE[stage]||stage)}
function ctlMaker(run,extra,grade){
  const local=run.agent==="local",info=run.local||run;
  const name=local?info.name||run.model||tr("Локальная модель"):ctlName(run);
  const type=local?[tr("локальная модель"),info.computer].filter(Boolean).join(" · "):run.agent==="code"?"":tr(run.model?"облачная модель":"облачная, модель не указана");
  const detail=[type,...extra].filter(Boolean).join(" · ");
  return el("div","ctl-maker",ctlAgent(run.agent),el("span","ctl-maker-name",el("b","",name),...(detail?[el("span","ctl-dim",detail)]:[])),grade);
}
function ctlVerdict(run,decisions,batch=[run]){
  const outcome=run.outcome||{},backs=batch.flatMap(ctlReturnEvents),grade=outcome.grade;
  const reasons={base:"основная ветка изменилась",addition:"дополнение владельца",empty:"ничего не изменено",commit:"только текст коммита",limit:"лимит",signin:"Агенту нужен вход",failure:"сбой"};
  const reason=CTL_LOCAL_ENDS[run.local?.end]||reasons[outcome.reason];
  const remarks=batch.filter(r=>r.state==="changes").length;
  const decision=decisions.get(run.id);
  let label=tr(CTL_RUN[run.state]),color=run.state==="running"?"running":"",detail="";
  if(grade==="returned"){label=tr("вернули: {0}",[backs.length]);color="changes"}
  else if(grade==="accepted"){label=tr("принято");color="ok"}
  else if(grade==="notes"){label=tr("принято с замечаниями");color="notes"}
  else if(decision==="notes")label=tr("Замечания остались, работа пошла дальше");
  else if(run.state==="failed"&&decision==="sent_back"){label=tr(CTL_RUN.changes);color="changes"}
  else if(run.state==="failed"&&decision==="refit")label=tr("основная ветка изменилась");
  else if(run.state==="failed"&&run.agent==="code"){label=tr("не удалось выполнить операцию");color="failed"}
  else if(grade==="void"||run.state==="failed"){
    label=tr("без оценки");detail=reason?tr(reason):outcome.void||tr("сбой");
  }
  else if(run.state==="ok")label=tr("сделано");
  else if(run.state==="changes")color="changes";
  if(backs.length){
    const sources=backs.map(e=>e.kind==="refit"?tr("основная ветка изменилась"):ctlStageLabel(e.by));
    const count=grade==="returned"?"":tr("возвратов: {0}",[backs.length]);
    detail=[...new Set([detail,count,...sources].filter(Boolean))].join(" · ");
  }
  else if(remarks&&batch.length>1)detail=tr("замечаний: {0}",[remarks]);
  return el("span","ctl-grade",el("span","ctl-verdict "+color,label),...(detail?[el("span","ctl-dim",detail)]:[]));
}
function ctlLocalHint(rows){
  return rows.some(r=>r.agent==="local")?"":tr("Локальные модели пишут только код и только по просьбе в задаче, например «сделай локальной моделью».");
}
function ctlDecisions(runs){
  return new Map(runs.flatMap(run=>(run.outcome?.events||[]).map(e=>[e.run,e.kind])));
}
function ctlWho(task){
  const {legacy,stages}=ctlHistory(task.runs);
  if(!stages.length)return "";
  const table=el("ol","ctl-table"),decisions=ctlDecisions(task.runs);
  for(const {stage,makers,backs,failed} of stages){
    const title=el("div","ctl-stage-name",el("b","",ctlStageLabel(stage)));
    if(backs)title.append(el("span","ctl-back",tr("возвратов: {0}",[backs])));
    if(failed)title.append(el("span","ctl-dim",tr("сбоев: {0}",[failed])));
    table.append(el("li","ctl-stage",title,el("div","ctl-makers",...makers.map(({runs})=>ctlMaker(runs.at(-1),[],ctlVerdict(runs.at(-1),decisions,runs))))));
  }
  const note=legacy?tr("Причины возвратов тогда не записывались."):tr("Оценку получают только «План», «Данные» и «Код». Их работу проверяют следующие этапы.");
  return el("div","ctl-who",ctlHeading(tr("Кто делал и с каким итогом")),table,el("p","ctl-foot",[note,ctlLocalHint(task.runs)].filter(Boolean).join(" ")));
}
function ctlRated(row){return row.accepted+row.notes+row.returned}
function ctlCompare({since,tasks,rows}){
  const open=ctl.open.has("compare"),head=ctlButton("",()=>ctlToggle("compare"),"ctl-past-head");
  const date=new Intl.DateTimeFormat(document.documentElement.lang||undefined,{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"}).format(since*1000);
  head.setAttribute("aria-expanded",String(open));
  head.append(el("span","ctl-task-text",el("b","",tr("Сравнение моделей")),el("span","ctl-dim",tasks?tr("с {0} · задач: {1}",[date,tasks]):tr("Пока нечего сравнивать"))),svgIcon(open?"chevron-down":"chevron-right"));
  const box=el("div","ctl-compare",head);
  if(!open)return box;
  const body=el("div","ctl-compare-body"),few=rows.every(r=>ctlRated(r)<3);
  const rated=rows.some(ctlRated);
  if(!rated)body.append(el("p","",tr("Пока нечего сравнивать")));
  else{
    if(few)body.append(el("p","",tr("Пока мало данных. У каждой модели меньше трёх оценённых работ.")));
    for(const stage of ["architecture","samples","build"]){
      const group=rows.filter(r=>r.stage===stage).sort((a,b)=>Number(!a.model)-Number(!b.model));
      if(!group.length)continue;
      const table=el("div","ctl-table",el("div","ctl-group",ctlStageLabel(stage),el("span","ctl-dim",tr("принято сразу"))));
      for(const row of group){
        const n=ctlRated(row),extra=[];
        for(const [key,text] of Object.entries({returned:"вернули: {0}",notes:"с замечаниями: {0}",void:"без оценки: {0}",unfinished:"не закончено: {0}"}))if(row[key])extra.push(tr(text,[row[key]]));
        const share=el("span","ctl-grade",el("span","ctl-share",n?tr("{0} из {1}",[row.accepted,n]):"—"));
        if(n&&n<3&&!few)share.append(el("span","ctl-dim",tr("мало данных")));
        table.append(el("div","ctl-model",ctlMaker(row,extra,share)));
      }
      body.append(table);
    }
  }
  body.append(el("p","ctl-foot",[rated&&tr("«1 из 2» означает, что одну из двух оценённых работ приняли без возврата и замечаний."),tr("Этапами управляет программа. Модель разговора подписана под ответами и здесь не оценивается."),ctlLocalHint(rows)].filter(Boolean).join(" ")));
  box.append(body);return box;
}
if(typeof module!=="undefined")module.exports={ctlHistory,ctlRated,ctlPastCount,ctlCompare,ctlWho};
