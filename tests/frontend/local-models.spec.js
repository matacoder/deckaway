const {test,expect}=require('./fixtures');

const recipe={id:'qwen38-official-v1',name:'Qwen3.8 27B',version:1,min_vram_mib:24000,
  source:'https://example.test/recipe',model:{size:16810714336},runtime:{version:'b12847'},parameters:{context:131072}};
const gpu={id:'GPU-demo',name:'NVIDIA GeForce RTX 3090',eligible:true,total_mib:24576,free_mib:24162};
const candidate={id:'cache',path:'/mnt/models/qwen.gguf',size:recipe.model.size,source:'custom'};

test('managed model setup reuses a matching cache and shows install and rollback state',async({app,page})=>{
  app.language='en';
  app.localInference.recipes=[recipe];
  app.localInventory={supported:true,reason:'',gpus:[gpu],candidates:[candidate],free_disk_bytes:4e10};
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('models'));
  await expect(page.locator('#local_candidate')).toHaveValue(candidate.id);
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
  await expect(page.locator('#local_running')).toHaveText('Qwen3.8 27B is running');
  await expect(page.locator('#local_releases')).toContainText('Previous Qwen');
  await page.getByRole('button',{name:'Roll back model'}).click();
  await expect.poll(()=>app.localActions.at(-1)?.path).toBe('/api/local_rollback');
  expect(await page.locator('.hub-content').evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true);
});

test('removing an installed copy requires confirmation and identifies the rollback copy exactly',async({app,page})=>{
  app.language='en';
  Object.assign(app.localInference.state,{active:'active',previous:'previous',running:true,
    releases:[{id:'active',name:'Qwen Heretic'},{id:'previous',name:'Qwen Official'}]});
  await app.open();
  await page.evaluate(()=>openSettings('models'));
  await expect(page.getByRole('button',{name:'Delete: Qwen Heretic'})).toHaveCount(0);
  await page.getByRole('button',{name:'Delete: Qwen Official'}).click();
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
