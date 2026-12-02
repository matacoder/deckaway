const {test,expect}=require('./fixtures');

const RED='1'.repeat(24),DESK='2'.repeat(24);
const catalog=(use,machines=[])=>({host:false,can_start:false,docker:null,use,machines});
const unavailable='The selected Docker computer is unavailable; reconnect it or select local Docker';

async function openAntigravity(app,page){
  await app.open({width:390,height:844});
  await page.evaluate(()=>openNew());
  await page.locator('#agsel [data-a="antigravity"]').click();
  await page.locator('#n_name').fill('keep-name');
  await page.locator('#n_proj').fill('keep-project');
}

test('an unavailable default Docker computer can be overridden directly in the new session form',async({app,page})=>{
  app.language='en';
  await page.route('https://panel.test/api/containers',route=>route.fulfill({json:catalog(RED)}));
  await page.route('https://panel.test/api/agents',route=>route.fulfill({json:{antigravity:{installed:true,logged_in:true}}}));
  await openAntigravity(app,page);
  const input=page.locator('#n_containers');
  await expect(page.locator('#n_agent_status')).toHaveText('Ready to start');
  await expect(input).toBeVisible();
  await expect(input).toHaveValue(RED);
  await expect(input.locator('option:checked')).toHaveText('Docker computer · unavailable');
  await expect(page.locator('#n_containers_hint')).toBeVisible();
  await expect(page.locator('#n_go')).toBeDisabled();
  expect(app.newSessions).toEqual([]);
  await input.selectOption({label:'On this computer'});
  await expect(page.locator('#n_go')).toBeEnabled();
  await page.locator('#n_go').click();
  await expect.poll(()=>app.newSessions.at(-1)).toMatchObject({
    agent:'antigravity',name:'keep-name',project:'keep-project',containers:'',
  });
});

test('a creation error refreshes Docker availability and keeps the selected ID and both form fields',async({app,page})=>{
  app.language='en';
  let data=catalog('',[{id:RED,name:'RED',host:true,available:true}]);
  const creates=[];
  await page.route('https://panel.test/api/containers',route=>route.fulfill({json:data}));
  await page.route('https://panel.test/api/new',route=>{
    creates.push(route.request().postDataJSON());
    if(creates.length===1){
      data=catalog('');
      return route.fulfill({status:400,json:{error:unavailable}});
    }
    return route.fulfill({json:{name:'keep-name'}});
  });
  await openAntigravity(app,page);
  const input=page.locator('#n_containers');
  await input.selectOption({label:'RED'});
  await page.locator('#n_go').click();
  await expect(page.locator('#n_containers_hint')).toBeVisible();
  await expect(input).toHaveValue(RED);
  await expect(input.locator('option:checked')).toHaveText('RED · unavailable');
  await expect(page.locator('#n_name')).toHaveValue('keep-name');
  await expect(page.locator('#n_proj')).toHaveValue('keep-project');
  await expect(page.locator('#n_go')).toBeDisabled();
  expect(creates.map(d=>d.containers)).toEqual([RED]);
  await input.selectOption({label:'On this computer'});
  await page.locator('#n_go').click();
  await expect.poll(()=>creates.map(d=>d.containers)).toEqual([RED,'']);
});

test('a remote session uses the Docker settings of its execution computer',async({app,page})=>{
  app.language='en';
  const creates=[];
  const routePrefix='/deck/'+DESK;
  await page.route('https://panel.test/api/decks',route=>route.fulfill({json:{
    decks:[{id:DESK,name:'Workstation',url:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]},
  }}));
  await page.route('https://panel.test/api/network',route=>route.fulfill({json:{name:'Browser computer',bind_port:8790}}));
  await page.route('https://panel.test/api/containers',route=>route.fulfill({json:catalog('')}));
  await page.route('https://panel.test'+routePrefix+'/api/**',route=>{
    const path=new URL(route.request().url()).pathname.slice(routePrefix.length);
    if(path==='/api/screen_stream')return route.fulfill({status:404,json:{error:'not found'}});
    if(path==='/api/containers')return route.fulfill({json:catalog(RED,[{id:RED,name:'Remote Docker',host:true,available:false}])});
    if(path==='/api/sessions')return route.fulfill({json:{sessions:app.sessions}});
    if(path==='/api/lmstudio')return route.fulfill({json:app.lmstudio});
    if(path==='/api/new'){creates.push(route.request().postDataJSON());return route.fulfill({json:{name:'remote-session'}})}
    return route.fulfill({json:{}});
  });
  await app.open({width:1280,height:800});
  await page.locator('#deck_select').selectOption(DESK);
  await page.evaluate(()=>openNew());
  await page.locator('#n_name').fill('remote-session');
  const input=page.locator('#n_containers');
  await expect(input.locator('option:checked')).toHaveText('Remote Docker · unavailable');
  await input.selectOption({label:'On this computer'});
  await page.locator('#n_go').click();
  await expect.poll(()=>creates.at(-1)).toMatchObject({name:'remote-session',containers:''});
});
