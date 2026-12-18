const {test,expect,session}=require('./fixtures');
async function openModels(app,page){await app.open();await page.locator('#b_settings').click();await page.locator('#tab_models').click()}
function installed(app){Object.assign(app.localInference.state,{active:'release',running:false,releases:[{id:'release',name:'Test model'}]})}

test('managed model start and stop use lifecycle endpoints and update visible state',async({app,page})=>{
 installed(app);const actions=[];
 for(const action of ['start','stop'])await page.route('**/api/local_'+action,r=>{actions.push({action,data:r.request().postDataJSON()});app.localInference.state.running=action==='start';return r.fulfill({json:app.localInference})});
 await openModels(app,page);const row=page.locator('#local_releases');await row.getByRole('button',{name:'Запустить: Test model'}).click();await row.getByRole('button',{name:'Остановить: Test model'}).click();await expect(row.getByRole('button',{name:'Запустить: Test model'})).toBeVisible();
 expect(actions).toEqual([{action:'start',data:{}},{action:'stop',data:{}}]);
});

test('recipe, device, cache and agent-install choices reach the model installer exactly',async({app,page})=>{
 const recipe={id:'r1',name:'First recipe',version:1,min_vram_mib:24000,source:'https://example.test/recipe',model:{size:100},runtime:{version:'test'},parameters:{context:32768}};
 app.localInference.recipes=[recipe,{...recipe,id:'r2',name:'Second recipe',model:{size:200}}];
 const gpu={id:'gpu1',name:'GPU one',eligible:true,total_mib:24576,free_mib:24576};
 app.localInventory={supported:true,gpus:[gpu,{...gpu,id:'gpu2',name:'GPU two'}],candidates:[{id:'cache1',path:'/models/one.gguf',size:100},{id:'cache2',path:'/models/two.gguf',size:200}],free_disk_bytes:1e12};
 await openModels(app,page);await page.locator('#local_params>summary').click();await page.locator('#local_recipe').selectOption('r2');await page.locator('#local_gpu').selectOption('gpu2');await page.locator('#local_candidate').selectOption('');await page.locator('#local_candidate').selectOption('cache2');await page.locator('#local_install_agents').uncheck();
 await page.locator('#local_install').click();await expect.poll(()=>app.localActions.at(-1)).toMatchObject({path:'/api/local_install',data:{recipe_id:'r2',gpu_id:'gpu2',candidate_id:'cache2',roots:[],harnesses:false}});
});

test('missing agents can be installed and both installation terminals reopen',async({app,page})=>{
 installed(app);app.sessions.push(session('install-claude',{agent:'shell'}),session('install-pi',{agent:'shell'}));const calls=[];
 await page.route('**/api/local_harnesses',r=>{calls.push(r.request().postDataJSON());app.localInference.harnesses={claude:{session:'install-claude'},pi:{session:'install-pi'}};return r.fulfill({json:app.localInference})});
 await openModels(app,page);await page.locator('#local_harnesses').click();await expect(page.locator('#local_open_claude')).toBeVisible();expect(calls).toEqual([{}]);
 await page.locator('#local_open_claude').click();await expect(page.locator('#title b')).toHaveText('install-claude');
 await page.locator('#b_settings').click();await page.locator('#tab_models').click();await page.locator('#local_open_pi').click();await expect(page.locator('#title b')).toHaveText('install-pi');
});

test('local search probe, install and stop use separate endpoints and reflect readiness',async({app,page})=>{
 const search={state:'not_configured',owned:false,docker:{installed:true,available:true}},actions=[];app.localInference.search=search;
 for(const action of ['probe','install','stop'])await page.route('**/api/local_search_'+action,r=>{actions.push({action,data:r.request().postDataJSON()});if(action==='install')Object.assign(search,{state:'ready',owned:true,url:'http://127.0.0.1:8888'});if(action==='stop')search.state='stopped';return r.fulfill({json:{search}})});
 await openModels(app,page);await page.locator('#local_search_card>summary').click();await page.locator('#local_search_probe').click();await expect.poll(()=>actions.length).toBe(1);
 await page.locator('#local_search_install').click();await expect(page.locator('#local_search_status')).toContainText('Поиск готов');await page.locator('#local_search_stop').click();await expect(page.locator('#local_search_status')).toContainText('Поиск остановлен');
 expect(actions).toEqual([{action:'probe',data:{}},{action:'install',data:{}},{action:'stop',data:{}}]);
});

test('native Docker installer exposes its terminal without claiming Docker is already running',async({app,page})=>{
 app.localInference.native=true;app.localInference.platform='windows';app.localInference.search={state:'not_configured',owned:false,docker:{installed:false,available:false,hyper_v:true}};app.sessions.push(session('install-docker',{agent:'shell'}));const calls=[];
 await page.route('**/api/local_search_docker',r=>{calls.push(r.request().postDataJSON());return r.fulfill({json:{session:'install-docker',search:app.localInference.search}})});
 await openModels(app,page);await page.locator('#local_search_card>summary').click();await page.locator('#local_search_docker').click();await expect(page.locator('#local_search_docker_terminal')).toBeVisible();expect(calls).toEqual([{}]);await page.locator('#local_search_docker_terminal').click();await expect(page.locator('#title b')).toHaveText('install-docker');
});

test('LM discovery accepts chosen ports; existing profiles can clear their key or cancel editing',async({app,page})=>{
 const profile={id:'a'.repeat(24),name:'Local server',url:'http://100.64.0.2:1234',status:'online',key_saved:true,models:[]};app.lmstudio.profiles=[profile];
 await openModels(app,page);await page.locator('#lm_connect>summary').click();await page.locator('#lm_ports').fill('1234, 8080');await page.locator('#lm_find').click();await expect.poll(()=>app.lmActions.find(a=>a.path==='/api/lm_discover')).toMatchObject({data:{ports:[1234,8080]}});
 await page.locator('#model_cards .card-more summary').click();await page.locator('#model_cards').getByRole('button',{name:'Изменить',exact:true}).click();await page.locator('#lm_clear_key').check();await page.locator('#lm_save').click();await expect.poll(()=>app.lmActions.find(a=>a.path==='/api/lm_save')).toMatchObject({data:{id:profile.id,clear_key:true,key:''}});
 await page.locator('#model_cards .card-more summary').click();await page.locator('#model_cards').getByRole('button',{name:'Изменить',exact:true}).click();await page.locator('#lm_editor').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#lm_editor')).toBeHidden();
});
