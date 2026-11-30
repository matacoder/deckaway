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
  await expect(page.locator('#local_previous')).toContainText('Previous Qwen');
  await page.getByRole('button',{name:'Roll back model'}).click();
  await expect.poll(()=>app.localActions.at(-1)?.path).toBe('/api/local_rollback');
  expect(await page.locator('.hub-content').evaluate(e=>e.scrollWidth<=e.clientWidth)).toBe(true);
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
