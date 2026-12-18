const {test,expect}=require('./fixtures');

const releases=[{id:'a',name:'Qwen3.8 27B Heretic',model:'qwen3.8-27b-heretic-abliterated-uncensored'},
  {id:'b',name:'Qwen3.8 Flash-Next Heretic · 256K',model:'qwen3.8-flash-next'},
  {id:'c',name:'Qwen4 35B-A3B Heretic · Basalt · 256K',model:'qwen4-35b-a3b-heretic-basalt'}];

// Three installed models, three computers without one: the page a person opens to start or stop a model.
test('the local models page fits a phone screen: models, load and closed lines for the rest',async({app,page},info)=>{
  const phone=info.project.name!=='chromium',minute=Math.floor(Date.now()/60000);
  Object.assign(app.localInference,{platform:'windows',harnesses:{claude:{installed:true},pi:{installed:true}},
    search:{state:'offline',docker:{reason:'docker_cli_missing'}}});
  Object.assign(app.localInference.state,{active:'c',previous:'b',running:false,releases,job:{action:'stop',state:'done'}});
  app.lmstudio.profiles=releases.map(r=>({id:r.id,name:r.name,managed_release:r.id,status:'offline',models:[]}));
  await page.route('**/api/remote_models',r=>r.fulfill({json:{computers:['Great Britain','M5 Pro 24 GB'].map((name,i)=>({deck:String(i),name,status:'stopped',models:[]}))}}));
  await page.route('**/api/local_load',r=>r.fulfill({json:{minute,minutes:Array.from({length:40},(_,i)=>[minute-50+i,2,3000+i*90,9000,1+i%4]),
    now:app.localInference.state.running?{requests:2,agents:3,tokens_per_second:187}:{}}}));
  await app.open(phone?{width:393,height:852}:{width:1200,height:850});
  await page.evaluate(()=>openSettings('models'));
  const rows=page.locator('#local_releases .hub-row');
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText('Basalt');
  await expect(page.locator('#remote_models_card')).toBeHidden();
  await expect(page.locator('#local_load_card')).toBeVisible();
  await expect(page.locator('#hub_models')).not.toContainText('qwen3.8-27b-heretic-abliterated-uncensored');
  await expect(page.locator('#tab_models')).not.toHaveClass(/attn/);  // Stopped on purpose is no warning.
  for(const id of ['local_setup','lm_connect','local_search_card'])await expect(page.locator('#'+id)).not.toHaveAttribute('open','');
  expect(await page.locator('.hub-content').evaluate(e=>e.scrollHeight-e.clientHeight)).toBeLessThanOrEqual(0);
  await page.screenshot({path:`test-results/models-${phone?'phone':'desktop'}.png`});
  await rows.nth(2).getByRole('button',{name:'Запустить'}).click();
  await expect.poll(()=>app.localActions.at(-1)).toEqual({path:'/api/local_switch',data:{release:'a'}});
  app.localInference.state.running=true;
  await page.evaluate(()=>refreshLocalSetup());
  await expect(rows.first().locator('.card-status.ok')).toHaveText('Запущена');
  await rows.nth(1).locator('.card-more>summary').click();
  await expect(rows.nth(1).locator('.card-menu button')).toBeInViewport();
  const rights=await rows.locator('.hub-row-actions>button').evaluateAll(list=>list.map(b=>Math.round(b.getBoundingClientRect().right)));
  expect(new Set(rights).size).toBe(1);
  await page.screenshot({path:`test-results/models-${phone?'phone':'desktop'}-menu.png`});
  app.localInventory={supported:true,gpus:[{id:'g',name:'RTX 4090',eligible:true,total_mib:24576,free_mib:24000}],candidates:[],free_disk_bytes:3e11};
  app.localInference.recipes=[{id:'r',name:releases[2].name,version:1,min_vram_mib:24000,source:'https://example.test',model:{size:2.2e10},runtime:{name:'Basalt',version:'1.0'},parameters:{context:262144}}];
  await page.evaluate(()=>{document.querySelector('.card-more[open]').open=false;return refreshLocalSetup().then(scanLocalModels)});
  await page.locator('#local_setup>summary').click();
  await expect(page.locator('#local_install')).toBeVisible();
  await page.locator('#local_install').scrollIntoViewIfNeeded();
  await page.screenshot({path:`test-results/models-${phone?'phone':'desktop'}-install.png`});
});
