const {test,expect}=require('./fixtures');
const frames=page=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
const sameBox=(before,after)=>{for(const key of ['x','y','width','height'])expect(Math.abs(before[key]-after[key]),key).toBeLessThanOrEqual(1)};

test('cold start reserves session rows and metrics before slow API answers @smoke',async({app,page})=>{
 let release;const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/sessions*',async r=>{await gate;return r.fallback()});
 await page.route('**/api/server-metrics',async r=>{await gate;return r.fallback()});
 const opening=app.open({width:1280,height:900});
 await expect(page.locator('#tabs .tab-skeleton')).toHaveCount(4);
 await expect(page.locator('#metric_cpu .sk-line')).toBeVisible();
 const header=await page.locator('main > .bar').boundingBox(),foot=await page.locator('.side-foot').boundingBox();
 release();await opening;await expect(page.locator('#tabs .tab-skeleton')).toHaveCount(0);
 await expect(page.locator('#metric_cpu')).toHaveText('24%');
 sameBox(header,await page.locator('main > .bar').boundingBox());sameBox(foot,await page.locator('.side-foot').boundingBox());
});

test('every project tab has a skeleton while loading; toolbar and close stay fixed',async({app,page})=>{
 const releases=[];
 for(const path of ['git/changes','git/log','git/groups','files','decisions']){
  let release;const gate=new Promise(resolve=>release=resolve);releases.push(release);
  await page.route(`**/api/${path}?*`,async r=>{await gate;return r.fallback()});
 }
 await app.open();await page.locator('#b_project').click();
 await page.locator('#project_tabs [data-tab="changes"]').click();
 await expect(page.locator('#git_body .list-skeleton')).toBeVisible();
 await frames(page);const toolbar=await page.locator('#project_tabs').boundingBox();
 for(const [tab,body] of [['commits','git'],['groups','git'],['files','files'],['decisions','decisions']]){
  await page.locator(`#project_tabs [data-tab="${tab}"]`).click();
  await expect(page.locator(`#${body}_body .list-skeleton`)).toBeVisible();
  sameBox(toolbar,await page.locator('#project_tabs').boundingBox());
 }
 for(const release of releases)release();
 await page.locator('#project_tabs [aria-label="Закрыть"]').click();await expect(page.locator('#project_dlg')).not.toHaveAttribute('open','');
});

test('slow folder discovery reserves its list without moving the name field or actions',async({app,page,browserName})=>{
 let release;const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/projects',async r=>{await gate;return r.fallback()});
 await app.open();await page.evaluate(()=>{openNew()});
 await expect(page.locator('#n_folders .list-skeleton')).toBeVisible();
 if(process.env.SHOT_DIR){
  const body=page.locator('#dlg .dlg-body'),top=await body.evaluate(e=>e.scrollTop);
  await page.locator('#n_folders').scrollIntoViewIfNeeded();
  await page.screenshot({path:process.env.SHOT_DIR+'/folder-loading-'+browserName+'.png'});
  await body.evaluate((e,top)=>{e.scrollTop=top},top);
 }
 const advanced=await page.locator('#n_adv').boundingBox(),name=await page.locator('#n_name').boundingBox(),actions=await page.locator('#dlg .acts').last().boundingBox();
 await page.locator('#n_name').fill('typing-while-loading');
 release();await expect(page.locator('#n_folders_list .repo')).toHaveCount(3);
 await expect(page.locator('#n_name')).toBeFocused();await expect(page.locator('#n_name')).toHaveValue('typing-while-loading');
 sameBox(advanced,await page.locator('#n_adv').boundingBox());sameBox(name,await page.locator('#n_name').boundingBox());sameBox(actions,await page.locator('#dlg .acts').last().boundingBox());
 if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/mobile-form.png'});
});

test('frontend performance budgets on a populated desktop and repeated navigation @performance',async({app,page,browserName},testInfo)=>{
 await app.open({width:1280,height:900});
 await page.locator('#msg').fill('Keep focus across refresh');
 const before=await page.locator('#msg').boundingBox();
 for(let i=0;i<3;i++){
  await page.evaluate(()=>load());await expect(page.locator('#msg')).toBeFocused();sameBox(before,await page.locator('#msg').boundingBox());
 }
 const started=await page.evaluate(()=>performance.now());await page.locator('#b_settings').click();await expect(page.locator('#hub_agents')).toBeVisible();
 const duration=await page.evaluate(at=>performance.now()-at,started);expect(duration).toBeLessThan(1500);
 for(const section of ['notifications','models','computers','backups','general','agents']){
  await page.locator('#tab_'+section).click();await expect(page.locator('#hub_'+section)).toBeVisible();
  expect(await page.locator('.hub-content').evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
 }
 await page.locator('#settings_dlg .hub-heading button').click();await frames(page);
 const metrics=await page.evaluate(()=>window.__frontendMetrics());
 await testInfo.attach('performance-budget',{body:JSON.stringify({duration,...metrics}),contentType:'application/json'});
 if(browserName==='chromium'){
  expect(metrics.supported).toContain('layout-shift');expect(metrics.cls).toBeLessThanOrEqual(0.1);
  expect(metrics.lcp).toBeGreaterThan(0);expect(metrics.lcp).toBeLessThanOrEqual(2500);
  expect(metrics.interactionP98).toBeLessThanOrEqual(200);
  expect(Math.max(0,...metrics.longTasks.map(e=>e.duration))).toBeLessThanOrEqual(250);
 }
});

test('failed folder loading offers a retry without clearing the new-session draft',async({app,page})=>{
 let fail=true;await page.route('**/api/projects',r=>fail?r.fulfill({status:400,json:{error:'Folder listing failed'}}):r.fallback());
 await app.open();await page.evaluate(()=>openNew());await page.locator('#n_name').fill('Keep-new-name');
 await expect(page.locator('#n_folders_list')).toContainText('Folder listing failed');fail=false;
 await page.locator('#n_folders_list').getByRole('button',{name:'Повторить',exact:true}).click();
 await expect(page.locator('#n_folders_list .repo')).toHaveCount(3);await expect(page.locator('#n_name')).toHaveValue('Keep-new-name');
});

test('network switches stay disabled until the saved state has arrived',async({app,page})=>{
 let release;const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/network',async r=>{await gate;return r.fallback()});
 await app.open();await page.locator('#b_settings').click();await page.locator('#tab_general').click();
 for(const id of ['show_results','auto_titles','screen_digests'])await expect(page.locator('#'+id)).toBeDisabled();
 release();for(const id of ['show_results','auto_titles','screen_digests'])await expect(page.locator('#'+id)).toBeEnabled();
});

for(const width of [320,1280])test(`folder search keeps its viewport for one, zero and all matches at ${width}px`,async({app,page})=>{
 await app.open({width});await page.evaluate(()=>openNew());await expect(page.locator('#n_folders_list .repo')).toHaveCount(3);
 // The field may lie under the fold of a small phone: reaching it scrolls the dialog once, before the measuring.
 await page.locator('#n_folders_q').click();await page.waitForTimeout(300);
 const before=await page.locator('#n_folders_list').boundingBox(),advanced=await page.locator('#n_adv').boundingBox();
 for(const [query,count] of [['pad',1],['no-such-folder',0],['',3]]){
  await page.locator('#n_folders_q').fill(query);await expect(page.locator('#n_folders_list .repo')).toHaveCount(count);
  sameBox(before,await page.locator('#n_folders_list').boundingBox());sameBox(advanced,await page.locator('#n_adv').boundingBox());
 }
});

const loadingProject={id:1,name:'Club',settings:{hours:[0,24]},repos:[],messages:[],watchers:[],
 tasks:[{id:1,title:'Booking',state:'running',stage:'build',runs:[],shots:[],started:Math.floor(Date.now()/1000)}]};

test('project shows feedback before a slow response @performance',async({app,page},testInfo)=>{
 app.controllers=[loadingProject];
 await page.route('**/api/controller?*',async route=>{
  await new Promise(resolve=>setTimeout(resolve,1500));
  await route.fallback();
 });
 await app.open({width:1280,height:900});
 const row=page.locator('.ctl-row');
 await row.evaluate(node=>node.addEventListener('click',()=>{
  const start=performance.now();
  window.projectTimes={};
  function measure(){
   for(const [name,selector] of [['placeholder','#ctl_now .sk-line'],['data','#ctl_now h3']]){
    if(window.projectTimes[name]==null&&document.querySelector(selector)?.getBoundingClientRect().height)
     window.projectTimes[name]=Math.round(performance.now()-start);
   }
   if(!window.projectTimes.data)requestAnimationFrame(measure);
  }
  requestAnimationFrame(measure);
 },{capture:true,once:true}));
 await row.click();
 await expect(page.locator('#ctl_talk .ctl-sk')).toBeVisible();
 await page.waitForFunction(()=>window.projectTimes.data);
 const times=await page.evaluate(()=>window.projectTimes);
 console.log('Project opening (ms)',times);
 await testInfo.attach('Project opening (ms)',{body:JSON.stringify(times),contentType:'application/json'});
 expect(times.placeholder).toBeLessThanOrEqual(300);
 expect(times.data).toBeGreaterThanOrEqual(1500);
 await expect(page.locator(':is(#controller,.ctl-side) .sk-line')).toHaveCount(0);
});

test('project placeholders follow the phone tabs and leave the draft intact',async({app,page})=>{
 app.controllers=[loadingProject];
 let release;
 const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/controller?*',async r=>{await gate;await r.fallback()});
 await app.open({width:390,height:844});
 await page.evaluate(()=>setBoard(true));
 await page.locator('.ctl-tile').click();
 await page.locator('#ctl_reply textarea').fill('draft');
 for(const tab of ['work','talk','watch']){
  await page.locator('#ctl_tabs [data-tab='+tab+']').click();
  await expect(page.locator('.ctl-sk.'+tab)).toBeVisible();
 }
 release();
 await expect(page.locator(':is(#controller,.ctl-side) .sk-line')).toHaveCount(0);
 await page.locator('#ctl_tabs [data-tab=talk]').click();
 await expect(page.locator('#ctl_reply textarea')).toHaveValue('draft');
});

test('phone loading notices keep their spacing and round retry indicator',async({app,page})=>{
 app.controllers=[loadingProject];
 let release;
 const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/controller?*',async r=>{await gate;await r.fulfill({status:500,json:{error:'offline'}})});
 await app.open({width:390,height:844});
 await page.evaluate(()=>{openController('1');ctl.slow=true;renderController()});
 for(const state of ['slow','failed']){
  if(state==='failed')release();
  for(const tab of ['work','talk','watch']){
   await page.locator('#ctl_tabs [data-tab='+tab+']').click();
   const notice=page.locator('.ctl-'+state+':visible');
   await expect(notice).toBeVisible();
   await expect(notice).toHaveCSS('margin-top','16px');
   if(state==='slow'){
    await expect(page.locator('.ctl-sk-limits')).toHaveCSS('margin-top','0px');
   }else{
    await expect(notice.locator('.spinner')).toHaveCSS('width','14px');
    await expect(notice.locator('.spinner')).toHaveCSS('height','14px');
   }
  }
 }
});
