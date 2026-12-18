const {test,expect}=require('./fixtures');

const recipe={id:'qwen38-official-v1',name:'Qwen3.8 27B',version:1,min_vram_mib:24000,
  source:'https://example.test/recipe',model:{size:16810714336},runtime:{version:'b12847'},parameters:{context:131072}};
const gpu={id:'GPU-demo',name:'NVIDIA GeForce RTX 3090',eligible:true,total_mib:24576,free_mib:24162};
const candidate={id:'cache',path:'/mnt/models/qwen.gguf',size:recipe.model.size,source:'custom'};
const macRecipe={id:'qwen35-9b-q4-k-m-32k-macos-v1',name:'Qwen3.5 9B Q4_K_M · 32K',version:1,
  min_memory_mib:16384,memory_kind:'unified',source:'https://example.test/mac-recipe',model:{size:5680522464,alias:'qwen35-9b'},
  runtime:{version:'b12852',min_macos_version:'13.3'},parameters:{context:32768,parallel:1,kv_cache:'q8_0'}};
const metal={id:'metal-default',name:'Apple M1',eligible:true,total_mib:16384,free_mib:null,memory_kind:'unified'};

test('Apple Silicon setup shows unified memory and uses the matching GGUF and Metal device @smoke',async({app,page})=>{
  app.language='en';
  app.localInference.platform='macos';
  app.localInference.recipes=[macRecipe];
  const root='/Users/demo/bench/weights';
  const file={id:'mac-cache',path:root+'/Qwen3.5-9B-Q4_K_M.gguf',size:macRecipe.model.size,source:'custom'};
  app.localInventory={platform:'macos',memory_kind:'unified',supported:true,gpus:[metal],candidates:[],free_disk_bytes:4e10};
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('models'));
  const hint=page.locator('#local_platform_hint');
  await expect(hint).toContainText('16 GiB of unified memory');
  await expect(hint).toContainText('Metal shares memory with macOS and other apps');
  await expect(hint).toContainText('macOS 13.3');
  await expect(hint).not.toContainText('NVIDIA');
  await expect(page.locator('#local_recipe option:checked')).toHaveText(macRecipe.name);
  await expect(page.locator('#local_recipe_meta')).toContainText('context 32768 · Slots: 1 · KV q8_0');
  const device=page.getByLabel('Metal device');
  await expect(device).toHaveValue(metal.id);
  await expect(device.locator('option:checked')).toHaveText('Apple M1 · 16 GiB unified memory');
  await page.getByText('Options',{exact:true}).click();
  await expect(page.locator('#local_root')).toHaveAttribute('placeholder','/Users/you/Models');
  await page.locator('#local_root').fill(root);
  app.localInventory.candidates=[file];
  await page.getByRole('button',{name:'Scan Metal and caches'}).click();
  await expect(page.locator('#local_candidate')).toHaveValue(file.id);
  app.localInference.state.job={action:'install',state:'running',phase:'preflight'};
  await page.getByRole('button',{name:'Install model',exact:true}).click();
  await expect.poll(()=>app.localActions.at(-1)).toMatchObject({path:'/api/local_install',data:{
    recipe_id:macRecipe.id,gpu_id:metal.id,candidate_id:file.id,roots:[root],harnesses:true,
  }});
  await expect(page.locator('#local_progress_label')).toHaveText('Checking Metal…');
  const pressureError='macOS reports high memory pressure. Close other apps and try again';
  app.localInference.state.job={action:'install',state:'error',phase:'preflight',error:pressureError};
  await page.evaluate(()=>refreshLocalSetup());
  await expect(page.locator('#local_install_error')).toHaveText('Installing Qwen3.5 9B Q4_K_M · 32K: '+pressureError);
  await expect(page.locator('#local_progress_label')).toBeHidden();
  expect(await page.locator('.hub-content').evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true);
});

test('a Mac below the memory minimum can still connect another compatible model server',async({app,page})=>{
  app.language='en';
  app.localInference.platform='macos';
  app.localInference.recipes=[macRecipe];
  const url='http://127.0.0.1:8080',profile={id:'manual-mac',name:'Qwen server',url,status:'online',models:[]};
  app.localInventory={platform:'macos',supported:false,reason:'insufficient_unified_memory',
    gpus:[{...metal,total_mib:8192,eligible:false}],candidates:[]};
  await app.open();
  await page.evaluate(()=>openSettings('models'));
  await expect(page.locator('#local_inventory_status')).toContainText('at least 16 GiB of unified memory');
  await expect(page.locator('#local_inventory_status')).toContainText('Apple M1 · 8 GiB unified memory');
  await expect(page.locator('#local_install')).toBeHidden();
  await page.getByText('Connect a server',{exact:true}).click();
  await page.getByRole('button',{name:'Add manually',exact:true}).click();
  await expect(page.locator('#lm_url')).toHaveValue('');
  await page.locator('#lm_name').fill(profile.name);
  await page.locator('#lm_url').fill(url);
  await page.locator('#lm_key').fill('fixture-key');
  app.lmstudio.profiles=[profile];
  await page.locator('#lm_save').click();
  await expect.poll(()=>app.lmActions.filter(({path})=>path==='/api/lm_save').at(-1)?.data)
    .toMatchObject({name:profile.name,url,key:'fixture-key'});
  await expect(page.locator('#lm_editor')).toBeHidden();
  expect(app.localActions).toEqual([]);
});

test('managed model setup reuses a matching cache and shows install and rollback state',async({app,page})=>{
  app.language='en';
  app.localInference.recipes=[recipe];
  app.localInventory={supported:true,reason:'',gpus:[gpu],candidates:[candidate],free_disk_bytes:4e10};
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('models'));
  await expect(page.locator('#local_candidate')).toHaveValue(candidate.id);
  await page.getByText('Options',{exact:true}).click();
  await expect(page.getByRole('link',{name:'Recipe source'})).toHaveAttribute('href',recipe.source);
  const input=page.getByLabel('Additional model directory');
  await input.fill('/mnt/models');
  await expect(page.getByRole('button',{name:'Install model',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Scan GPUs and caches'}).click();
  const state=app.localInference.state;
  state.job={action:'install',state:'running',phase:'download',done:50,total:100};
  await page.getByRole('button',{name:'Install model',exact:true}).click();
  await expect.poll(()=>app.localActions.at(-1)).toMatchObject({path:'/api/local_install',data:{
    recipe_id:recipe.id,gpu_id:gpu.id,candidate_id:candidate.id,roots:['/mnt/models'],harnesses:true
  }});
  await expect(page.locator('#local_progress_label')).toContainText('50%');
  Object.assign(state,{active:'new',previous:'old',running:true,job:{action:'install',state:'done'},
    releases:[{id:'new',name:recipe.name},{id:'old',name:'Previous Qwen'}]});
  await page.evaluate(()=>refreshLocalSetup());
  await expect(page.locator('#local_releases .hub-row').first()).toContainText('Qwen3.8 27BRunning');
  await expect(page.locator('#local_releases')).toContainText('Previous Qwen');
  await page.getByRole('button',{name:'Start: Previous Qwen'}).click();
  await expect(page.locator('#confirm_dlg')).toContainText('Qwen3.8 27B');
  await page.locator('#confirm_ok').click();
  await expect.poll(()=>app.localActions.at(-1)).toEqual({path:'/api/local_switch',data:{release:'old'}});
  expect(await page.locator('.hub-content').evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true);
});

test('removing an installed copy requires confirmation and identifies the rollback copy exactly',async({app,page})=>{
  app.language='en';
  Object.assign(app.localInference.state,{active:'active',previous:'previous',running:true,
    releases:[{id:'active',name:'Qwen Heretic'},{id:'previous',name:'Qwen Official'}]});
  await app.open();
  await page.evaluate(()=>openSettings('models'));
  await expect(page.locator('#local_releases .card-more')).toHaveCount(1);
  await page.locator('#local_releases .card-more>summary').click();
  await page.locator('#local_releases .card-menu button').click();
  await expect(page.getByText('Rollback to this copy will be unavailable.',{exact:false})).toBeVisible();
  await page.getByRole('button',{name:'Delete',exact:true}).click();
  await expect.poll(()=>app.localActions.at(-1)).toEqual({path:'/api/local_remove',data:{
    release:'previous',lose_rollback:true
  }});
});

test('native Windows picks a saved model and can reuse detected model and search services',async({app,page})=>{
  app.language='en';
  const model='qwen/qwen3.8-27b',profile='a'.repeat(24);
  app.lmstudio.profiles=[{id:profile,name:'Qwen3.8 27B',managed_release:'b'.repeat(24),status:'online',models:[{id:model,name:model}]}];
  app.localInference.platform='windows';
  app.localInference.native=true;
  app.localInference.search={state:'ready',owned:false,url:'http://127.0.0.1:8888',
    docker:{installed:false,available:false,reason:'docker_cli_missing',hyper_v:true}};
  const endpoint='http://127.0.0.1:1234';
  app.localInventory={supported:false,reason:'nvidia_unavailable',gpus:[],candidates:[],
    existing_servers:[{url:endpoint,models:['another-model'],authentication_required:true}]};
  await page.route('https://panel.test/api/windows_status',route=>route.fulfill({json:{windows:{
    native:true,available:true,ready:true,version:'5.1',windows_home:'C:\\Users\\me',
    projects_dir:'D:\\work',agents:['claude','pi'],signed_in:{claude:false,pi:false}
  }}}));
  await page.route('https://panel.test/api/projects?runtime=windows',route=>route.fulfill({json:{root:'D:\\work',projects:[],folders:[]}}));
  await app.open();
  await page.evaluate(()=>openSettings('models'));
  await expect(page.locator('#local_root')).toHaveAttribute('placeholder','D:\\models');
  await expect(page.locator('#local_search_status')).toContainText('Web search ready');
  await expect(page.locator('#local_search_stop')).toBeHidden();
  await page.locator('#lm_connect>summary').click();
  await page.getByRole('button',{name:'Use server: '+endpoint}).click();
  await expect(page.locator('#lm_url')).toHaveValue(endpoint);
  await expect(page.locator('#lm_key')).toBeVisible();
  await page.evaluate(()=>{resetLM();$('settings_dlg').close();openNew()});
  await expect(page.locator('#n_winpath')).toBeVisible();
  await expect(page.locator('#n_runtime')).toBeHidden();
  const source={kind:'lmstudio',profile,model};
  await page.locator('#n_source').selectOption(JSON.stringify(source));
  await expect(page.locator('#n_agent_status')).toHaveText('Ready to start');
  await page.locator('#n_name').fill('native-model');
  await page.locator('#n_go').click();
  await expect.poll(()=>app.newSessions.at(-1)).toMatchObject({
    name:'native-model',agent:'claude',runtime:'windows',windows_path:'D:\\work\\native-model',source
  });
});

test('a paired model is chosen explicitly and returns to the same new-session draft',async({app,page})=>{
  app.language='en';
  const model='qwen/qwen3.8-27b-heretic',name='Qwen3.8 27B Heretic';
  const binding={deck:'a'.repeat(24),instance:'b'.repeat(24),profile:'c'.repeat(24),model};
  const id='d'.repeat(24),legacy={id:'legacy',name:'RED',url:'http://100.64.0.22:1234',status:'offline',models:[{id:'old-model',name:'Old model'}]};
  app.lmstudio.profiles=[legacy];
  const originalSource={kind:'lmstudio',profile:legacy.id,model:'old-model'};
  app.sessions[0].source=originalSource;
  const attached={id,name:name+' · RED',paired_model:binding,status:'online',models:[{id:model,name}]};
  const actions=[],direct=[];
  page.on('request',request=>{if(new URL(request.url()).hostname==='100.64.0.22')direct.push(request.url())});
  await page.route('https://panel.test/api/remote_models',route=>route.fulfill({json:{computers:[
    {deck:binding.deck,instance:binding.instance,name:'RED',status:'online',models:[{profile:binding.profile,model,name}]},
    {deck:'e'.repeat(24),instance:'f'.repeat(24),name:'Sleeping computer',status:'offline',models:[]},
  ]}}));
  await page.route('https://panel.test/api/remote_model_attach',route=>{
    actions.push(route.request().postDataJSON());
    app.lmstudio.profiles.push(attached);
    return route.fulfill({json:{profile:attached,lmstudio:app.lmstudio}});
  });
  await app.open({width:390,height:844});
  await page.evaluate(()=>openNew());
  await page.locator('#n_name').fill('mac-agent');
  await page.locator('#n_proj').fill('keep-project');
  await page.locator('#source_row button').click();
  const rows=page.locator('#remote_model_rows');
  await expect(rows.getByText('Not responding')).toBeVisible();
  const use=rows.getByRole('button',{name:'Use model: '+name+' · RED'});
  await expect(use).toBeVisible();
  await expect(rows.getByRole('button')).toHaveCount(1);
  expect(actions).toEqual([]);
  await use.click();
  const source={kind:'lmstudio',profile:id,model};
  await expect(page.locator('#dlg')).toBeVisible();
  await expect(page.locator('#n_name')).toHaveValue('mac-agent');
  await expect(page.locator('#n_proj')).toHaveValue('keep-project');
  await expect(page.locator('#n_source')).toHaveValue(JSON.stringify(source));
  await expect(page.locator('#n_source option:checked')).toHaveText(name+' · RED');
  await page.evaluate(()=>refreshLMModels());
  await page.locator('#n_go').click();
  await expect.poll(()=>app.newSessions.at(-1)).toMatchObject({name:'mac-agent',project:'keep-project',source});
  expect(actions).toEqual([binding]);
  expect(app.lmActions.every(({path,data})=>path==='/api/lm_probe'&&data.id===legacy.id)).toBe(true);
  expect(app.sessions[0].source).toEqual(originalSource);
  expect(app.lmstudio.profiles[0]).toEqual(legacy);
  expect(direct).toEqual([]);
});

test('an empty paired model catalog links to computer settings',async({app,page})=>{
  app.language='en';
  let computers=[];
  await page.route('https://panel.test/api/remote_models',route=>route.fulfill({json:{computers}}));
  await app.open();
  await page.evaluate(()=>openSettings('models'));
  const card=page.locator('#remote_models_card');
  await expect(page.locator('#local_setup')).toBeVisible();
  await expect(card).toBeHidden();  // Only someone choosing a model for a new session is told where none is.
  await page.evaluate(()=>{$('settings_dlg').close();configureSource()});
  await expect(card).toContainText('Connect a computer running a DeckAway model.');
  await card.getByRole('button',{name:'Computer settings'}).click();
  await expect(page.locator('#tab_computers')).toHaveAttribute('aria-selected','true');
  computers=[{deck:'a'.repeat(24),instance:'b'.repeat(24),name:'RED',status:'stopped',models:[]}];
  await page.locator('#tab_models').click();
  await expect(card).toContainText('RED');
  await expect(card).toContainText('No model running');
  await expect(card.getByRole('button')).toHaveCount(0);
});

test('an unavailable paired model can be disconnected without acting on its computer',async({app,page})=>{
  app.language='en';
  const paired={id:'a'.repeat(24),name:'Qwen · RED',url:'',status:'offline',
    paired_model:{deck:'b'.repeat(24),instance:'c'.repeat(24),profile:'d'.repeat(24),model:'qwen'}};
  app.lmstudio.profiles=[paired];
  const actions=[];
  await page.route('https://panel.test/api/lm_remove',route=>{
    actions.push(route.request().postDataJSON());
    app.lmstudio.profiles=[];
    return route.fulfill({json:{ok:true,lmstudio:app.lmstudio}});
  });
  await app.open();
  await page.evaluate(()=>openSettings('models'));
  await page.getByRole('button',{name:'Disconnect model: Qwen · RED'}).click();
  await page.getByRole('button',{name:'Disconnect',exact:true}).click();
  await expect(page.getByRole('button',{name:'Disconnect model: Qwen · RED'})).toHaveCount(0);
  expect(actions).toEqual([{id:paired.id}]);
});

test('a Strata recipe names its engine and the heretic patch phase',async({app,page})=>{
  app.language='en';
  const flash={id:'qwen38-flash-next-heretic-256k-v1',name:'Qwen3.8 Flash-Next Heretic · 256K',version:1,engine:'strata',
    min_vram_mib:24000,min_ram_mib:122880,source:'https://example.test/flash',model:{size:111334654778,
      files:[{name:'Q-00001-of-00004.gguf',size:10946618},{name:'Q-00002-of-00004.gguf',size:49720539552},
             {name:'Q-00003-of-00004.gguf',size:32803030176},{name:'Q-00004-of-00004.gguf',size:28800138432}],
      patch:{file:{name:'patch-all.gguf',size:3561572544}}},
    runtime:{name:'Strata',version:'0.2.24'},parameters:{context:262144,parallel:1}};
  app.localInference.recipes=[recipe,flash];
  const owned=flash.model.files.slice(0,3).map((f,i)=>({id:'own'+i,path:'C:\\Users\\me\\models\\'+f.name,name:f.name,size:f.size,source:'models'}));
  app.localInventory={supported:true,reason:'',gpus:[gpu],candidates:[candidate,...owned],free_disk_bytes:3e11};
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('models'));
  await page.locator('#local_recipe').selectOption(flash.id);
  await expect(page.locator('#local_candidate')).toBeHidden();
  await expect(page.locator('#local_files')).toHaveText('Already on this computer: 3 of 5 model files; they are checked by checksum. To download: 30.1 GiB.');
  await page.locator('#local_files').scrollIntoViewIfNeeded();
  if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/flash-next-files.png'});
  await expect(page.locator('#local_recipe_meta')).toHaveText('Recipe v1 · Strata 0.2.24 · 103.7 GiB · context 262144');
  app.localInference.state.job={action:'install',state:'running',phase:'patch',done:0,total:0};
  await page.evaluate(()=>refreshLocalSetup());
  await expect(page.locator('#local_progress_label')).toHaveText('Applying the heretic patch…');
  if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/flash-next-recipe.png'});
});

test('a failed install names the chosen recipe by the install button, not the installed model',async({app,page})=>{
  app.language='en';
  const release={id:'r'.repeat(32),name:'Qwen3.8 27B Heretic',model:'qwen3.8-27b'};
  app.localInference={...app.localInference,recipes:[recipe],state:{...app.localInference.state,releases:[release],active:release.id,running:false,
    job:{action:'install',state:'error',phase:'preflight',done:0,total:0,name:'Qwen3.8 Flash-Next Heretic · 256K',
      error:'The Windows GPU needs 21,000 MiB free. Stop other GPU workloads or use the model already running'}}};
  app.localInventory={supported:true,reason:'',gpus:[gpu],candidates:[],free_disk_bytes:3e11,
    existing_servers:[{url:'http://127.0.0.1:1234',models:['qwen'],authentication_required:false}]};
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('models'));
  await page.locator('#local_params>summary').click();
  await page.locator('#local_scan').click();
  await expect(page.locator('#local_install_error')).toContainText('Installing Qwen3.8 Flash-Next Heretic · 256K: ');
  await expect(page.locator('#local_install_error')).toContainText('held by the server at http://127.0.0.1:1234');
  await expect(page.locator('#local_progress_label')).toBeHidden();
  await page.locator('#local_install_error').scrollIntoViewIfNeeded();
  if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/local-install-error.png'});
});
