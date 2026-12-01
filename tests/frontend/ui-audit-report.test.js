/** @jest-environment node */
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {execFileSync}=require('node:child_process');
test('audit counts actual successful clicks, rejects failed-test evidence, escapes markup and keeps raw metrics',()=>{
 const folder=fs.mkdtempSync(path.join(os.tmpdir(),'deck-ui-report-'));
 const attachment=(name,value)=>({name,body:Buffer.from(JSON.stringify(value)).toString('base64')});
 try{
  const input=path.join(folder,'results.json'),output=path.join(folder,'report');
  fs.writeFileSync(input,JSON.stringify({stats:{duration:123},suites:[{title:'<img src=x>',specs:[{title:'test',tests:[
   {projectName:'chromium',status:'expected',results:[{duration:40,attachments:[attachment('ui-actions',[{id:'b_settings',selector:'#b_settings',event:'click'}]),attachment('frontend-metrics',{cls:0.02}),attachment('performance-budget',{lcp:500,cls:0.02,interactionP98:24,longTasks:[]}),attachment('javascript-coverage',[{url:'https://panel.test/',source:'function f(){}',functions:[{functionName:'f',ranges:[{startOffset:0,endOffset:14,count:1}]}]}])]}]},
   {projectName:'webkit',status:'unexpected',results:[{duration:10,attachments:[attachment('ui-actions',[{id:'b_board',selector:'#b_board',event:'click'}])]}]}
  ]}]}]}));
  const smoke=path.join(folder,'smoke.json');fs.writeFileSync(smoke,JSON.stringify({stats:{expected:4,unexpected:0,duration:1200}}));
  execFileSync(process.execPath,['scripts/ui-audit-report.js',input,output,'--smoke',smoke],{cwd:path.resolve(__dirname,'../..')});
  const data=JSON.parse(fs.readFileSync(path.join(output,'audit.json')));
  expect(data.controls.find(c=>c.id==='b_settings').tests).toHaveLength(1);
  expect(data.controls.find(c=>c.id==='b_board').tests).toHaveLength(0);
  expect(data.metrics[0].cls).toBe(0.02);expect(data.smoke.expected).toBe(4);expect(data.functions).toEqual([{name:'f',start:0,end:14,called:true}]);
  const html=fs.readFileSync(path.join(output,'index.html'),'utf8');expect(html).not.toContain('<img src=x>');expect(html).toContain('&lt;img src=x&gt;');expect(html).toContain('1 / 2');
  expect(()=>execFileSync(process.execPath,['scripts/ui-audit-report.js','@'+folder,output,'--check-controls'],{cwd:path.resolve(__dirname,'../..'),stdio:'pipe'})).toThrow();
 }finally{fs.rmSync(folder,{recursive:true,force:true})}
});
