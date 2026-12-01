#!/usr/bin/env node
// Actual controls observed in browser tests, not a percentage inferred from file names.
const fs=require('node:fs'),path=require('node:path');
const input=process.argv[2]||'test-results/results.json',out=process.argv[3]||'test-results/ui-audit';
function reportFiles(folder){
 return fs.readdirSync(folder,{withFileTypes:true}).flatMap(entry=>{
  const file=path.join(folder,entry.name);
  return entry.isDirectory()?entry.name==='playwright-report'?[]:reportFiles(file):entry.name==='results.json'?[file]:[];
 });
}
const inputs=input.startsWith('@')?reportFiles(input.slice(1)):input.split(',');
if(!inputs.length)throw new Error('No browser result files found');
const reports=inputs.map(file=>JSON.parse(fs.readFileSync(file,'utf8')));
const smokeAt=process.argv.indexOf('--smoke'),smoke=smokeAt<0?null:JSON.parse(fs.readFileSync(process.argv[smokeAt+1],'utf8')).stats;
const report={stats:{duration:reports.reduce((n,r)=>n+(r.stats?.duration||0),0)},errors:reports.flatMap(r=>r.errors||[]),suites:reports.flatMap(r=>r.suites||[])},source=fs.readFileSync('frontend/index.html','utf8');
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const {JSDOM}=require('jsdom'),{controlSelector}=require('../tests/frontend/audit-controls');
const document=new JSDOM(source).window.document;
const controls=[...document.querySelectorAll('button,input,select,textarea,summary')].filter(node=>node.type!=='hidden').map(node=>({
 tag:node.tagName.toLowerCase(),id:node.id,selector:controlSelector(node),
 name:node.getAttribute('aria-label')||node.title||node.id||node.textContent.trim().slice(0,100),
 handlers:['onclick','oninput','onchange','onsubmit'].map(k=>node.getAttribute(k)).filter(Boolean),tests:new Set()
}));
const testRuns=[],metrics=[],actions=[],functions=new Map();
function attachmentJSON(a){
 try{return JSON.parse(a.body?Buffer.from(a.body,'base64').toString():fs.readFileSync(a.path,'utf8'))}catch{return null}
}
function visit(suite,parents=[]){
 const names=[...parents,suite.title].filter(Boolean);
 for(const spec of suite.specs||[])for(const test of spec.tests){
  const name=[...names,spec.title,test.projectName].join(' / ');
  const result=test.results.at(-1);if(!result)continue;
  testRuns.push({name,status:test.status,duration:result.duration});
  for(const a of result.attachments||[]){
   if(a.name==='javascript-coverage')for(const script of attachmentJSON(a)||[]){
    if(!script.url.startsWith('https://panel.test/')||!script.source)continue;
    const occurrences=new Map();
    for(const fn of script.functions||[]){
     const range=fn.ranges[0];if(!range)continue;
     if(!fn.functionName&&range.startOffset===0&&range.endOffset===script.source.length)continue;
     const hash=require('node:crypto').createHash('sha256').update(script.source.slice(range.startOffset,range.endOffset)).digest('hex');
     const occurrence=occurrences.get(hash)||0;occurrences.set(hash,occurrence+1);
     const key=hash+':'+occurrence;
     const value=functions.get(key)||{name:fn.functionName||'(anonymous)',start:range.startOffset,end:range.endOffset,called:false};
     value.called ||= range.count>0;functions.set(key,value);
    }
   }
   if(a.name==='frontend-metrics'||a.name==='performance-budget'){const data=attachmentJSON(a);if(data)metrics.push({name,kind:a.name,...data})}
   if(a.name==='ui-actions')for(const action of attachmentJSON(a)||[]){
    actions.push(action);
    if(test.status!=='expected')continue;
    for(const c of controls){
     const event=action.event||'click',meaningful=['input','select','textarea'].includes(c.tag)?['input','change'].includes(event):event==='click';
     if(meaningful&&action.selector===c.selector)c.tests.add(name);
    }
   }
  }
 }
 for(const child of suite.suites||[])visit(child,names);
}
for(const suite of report.suites||[])visit(suite);
const tests=[...new Map(testRuns.map(test=>[test.name,test])).values()];
const data={generated:new Date().toISOString(),stats:report.stats,errors:report.errors,smoke,tests,metrics,functions:[...functions.values()],controls:controls.map(c=>({...c,tests:[...c.tests]})),actions:actions.length};
fs.mkdirSync(out,{recursive:true});fs.writeFileSync(path.join(out,'audit.json'),JSON.stringify(data,null,2));
const passed=tests.filter(t=>t.status==='expected').length,visited=controls.filter(c=>c.tests.size).length;
const functionCount=data.functions.length,called=data.functions.filter(f=>f.called).length;
const rows=data.controls.map(c=>`<tr><td>${escape(c.selector)}</td><td>${escape(c.name)}</td><td>${c.tests.length?'✓ '+c.tests.length:'Не проверено нажатием'}</td></tr>`).join('');
const budgets=metrics.filter(m=>m.kind==='performance-budget').map(m=>`<tr><td>${escape(m.name)}</td><td>${m.lcp?.toFixed(0)} ms</td><td>${m.cls?.toFixed(6)}</td><td>${m.interactionP98} ms</td><td>${Math.max(0,...m.longTasks.map(t=>t.duration)).toFixed(0)} ms</td></tr>`).join('');
fs.writeFileSync(path.join(out,'index.html'),`<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DeckAway · UI audit</title><style>body{font:16px system-ui;margin:32px auto;padding:0 20px;max-width:1100px;color:#e9edf5;background:#15191f}h1{font-size:28px}p{line-height:1.6;color:#b9c2d1}table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:10px;text-align:left;border-bottom:1px solid #36404e;overflow-wrap:anywhere}section{overflow:auto}a{color:#81b5ff}strong{color:#e9edf5}</style><h1>DeckAway · проверка интерфейса</h1><p><strong>${passed} / ${tests.length}</strong> успешных сценариев · <strong>${visited} / ${controls.length}</strong> статических элементов с подтверждённым действием в успешных тестах.<br>${smoke?'Быстрый gate: '+smoke.expected+' проверок за '+(smoke.duration/1000).toFixed(1)+' с. Полный аудит запускается отдельно, ночью и вручную.':'Полный аудит и сбор покрытия выполняются отдельно от быстрого gate выкладки.'} Сформировано ${escape(data.generated)}.</p><p>Браузер работает с настоящей собранной страницей и тестовыми HTTP-ответами. Это проверка интерфейса и API-контрактов. Она не подтверждает установку программ, реальную доставку Telegram/Push, GPU или ConPTY. Динамические кнопки проверяются сценариями, но не входят в знаменатель статической разметки. Покрытие функций JavaScript собирается отдельно через UI_COVERAGE=1.</p><h2>Производительность</h2><section><table><tr><th>Сценарий</th><th>LCP ≤ 2500 ms</th><th>CLS ≤ 0.1</th><th>p98 взаимодействия ≤ 200 ms</th><th>Длинная задача ≤ 250 ms</th></tr>${budgets||'<tr><td colspan="5">В этом прогоне нет отдельного измерения производительности.</td></tr>'}</table></section><h2>Функции JavaScript</h2><p>${functionCount?called+' / '+functionCount+' функций выполнялись по данным V8. Это покрытие выполнения, не доказательство корректности каждой ветки.':'Не измерялось. Для измерения запустите npm run test:e2e:coverage.'}</p><h2>Кнопки и поля</h2><p>«Не проверено нажатием» остаётся пробелом, даже если функция вызвана из теста напрямую. Значения полей и текст агента не записываются.</p><section><table><tr><th>ID / обработчик</th><th>Название</th><th>Успешные сценарии</th></tr>${rows}</table></section><p><a href="audit.json">Данные отчёта JSON</a></p></html>`);
console.log(`${passed}/${tests.length} scenarios passed; ${visited}/${controls.length} static controls observed; ${out}/index.html`);

if(process.argv.includes('--check-controls')&&(visited!==controls.length||passed!==tests.length||report.errors?.length)){
 console.error('UI audit failed: unsuccessful scenarios or untested static controls');process.exitCode=1;
}
