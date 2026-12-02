const {test,expect}=require('./fixtures');
const ID='b'.repeat(24);
async function computerRoutes(page){
 const state={decks:[],discovery:{phase:'idle',results:[]}},saves=[];
 await page.route('**/api/decks',r=>r.fulfill({json:state}));
 await page.route('**/api/decks_save',r=>{const data=r.request().postDataJSON();saves.push(data);state.decks=[{id:ID,name:data.name,url:data.url,username:data.username}];return r.fulfill({json:{ok:true}})});
 await page.route('**/api/decks_remove',r=>{expect(r.request().postDataJSON()).toEqual({id:ID});state.decks=[];return r.fulfill({json:{ok:true}})});
 await page.route('**/api/decks_discover',r=>{expect(r.request().postDataJSON()).toEqual({port:8791});state.discovery={phase:'done',results:[{name:'Found PC',url:'http://100.64.0.2:8791'}]};return r.fulfill({json:state})});
 await page.route('**/deck/'+ID+'/api/**',r=>r.fulfill({json:{sessions:[],windows:{available:false},version:'2.2.0',job:{phase:'idle'},stored:[]}}));
 return {state,saves};
}

test('computer discovery, manual editing and removal keep credentials out of browser storage @smoke',async({app,page})=>{
 const {state,saves}=await computerRoutes(page);
 await app.open();await page.locator('#b_settings').click();await page.locator('#tab_computers').click();
 await page.locator('#deck_port').fill('8791');await page.locator('#deck_discover').click();await expect(page.locator('#deck_discovery_status')).toContainText('Поиск завершён');
 await page.locator('#deck_discovery_results button').click();await expect(page.locator('#deck_url')).toHaveValue('http://100.64.0.2:8791');
 await page.locator('#deck_username').fill('test-user');await page.locator('#deck_password').fill('computer-test-secret');await page.locator('#deck_save').click();
 await expect(page.locator('#deck_editor')).toBeHidden();expect(saves[0]).toMatchObject({name:'Found PC',username:'test-user',password:'computer-test-secret'});
 await page.locator('#deck_connections .card-more summary').click();await page.locator('#deck_connections').getByRole('button',{name:'Изменить',exact:true}).click();
 await expect(page.locator('#deck_password')).toHaveValue('');await page.locator('#deck_name').fill('Renamed PC');await page.locator('#deck_save').click();await expect.poll(()=>saves.length).toBe(2);expect(saves[1]).toMatchObject({id:ID,name:'Renamed PC',password:''});
 await page.locator('#deck_connections .card-more summary').click();await page.locator('#deck_connections').getByRole('button',{name:'Отключить',exact:true}).click();
 await page.locator('#confirm_dlg [value="cancel"]').click();expect(state.decks).toHaveLength(1);
 await page.locator('#deck_connections .card-more summary').click();await page.locator('#deck_connections').getByRole('button',{name:'Отключить',exact:true}).click();await page.locator('#confirm_ok').click();await expect(page.locator('#deck_summary')).toHaveText('Пока не подключены');
 expect(await page.evaluate(()=>JSON.stringify({...localStorage,...sessionStorage}))).not.toContain('computer-test-secret');
});

test('public address saves and local-network and upkeep switches reflect server state',async({app,page})=>{
 const network={name:'test',public_url:'',bind_host:'100.64.0.1',bind_port:8790},saved=[];
 const upkeep={daily_restart:true,sleep_days:3};let enabled=false;
 await page.route('**/api/network',r=>r.fulfill({json:network}));
 await page.route('**/api/network_save',r=>{Object.assign(network,r.request().postDataJSON());saved.push({...network});return r.fulfill({json:{ok:true}})});
 await page.route('**/api/upkeep',r=>r.fulfill({json:upkeep}));
 await page.route('**/api/upkeep_save',r=>{Object.assign(upkeep,r.request().postDataJSON());return r.fulfill({json:upkeep})});
 await page.route('**/api/lan',r=>r.fulfill({json:{lan:enabled,lan_found:'192.168.1.2',lan_address:enabled?'192.168.1.2':'',port:8790}}));
 await page.route('**/api/lan_save',r=>{enabled=r.request().postDataJSON().enabled;return r.fulfill({json:{lan:enabled,lan_found:'192.168.1.2',lan_address:enabled?'192.168.1.2':'',port:8790}})});
 await app.open();await page.locator('#b_settings').click();await page.locator('#tab_computers').click();
 await page.locator('#network_name').fill('New name');await page.locator('#network_public_url').fill('https://deck.example.com');await page.locator('#network_save').click();
 await expect.poll(()=>saved.length).toBe(1);expect(saved[0]).toMatchObject({name:'New name',public_url:'https://deck.example.com'});
 await page.locator('#tab_agents').click();
 await page.locator('#upkeep_daily').uncheck();await expect.poll(()=>upkeep.daily_restart).toBe(false);
 await page.locator('#upkeep_days').fill('7');await page.locator('#upkeep_days').press('Tab');await expect.poll(()=>upkeep.sleep_days).toBe(7);
 await page.locator('#tab_computers').click();
 await page.locator('#lan_machines input').check();await page.locator('#confirm_ok').click();await expect.poll(()=>enabled).toBe(true);
});

test('the server tab comes first and the heading switches the computer the other tabs show',async({app,page})=>{
 const {state}=await computerRoutes(page);state.decks=[{id:ID,name:'RED',url:'http://100.64.0.9:8790',username:'demo'}];
 const asked=[];
 await page.route('**/api/upkeep',r=>{const red=r.request().url().includes('/deck/'+ID+'/');asked.push(red?'red':'here');
  return r.fulfill({json:red?{daily_restart:false,sleep_days:9}:{daily_restart:true,sleep_days:3}})});
 await app.open();await page.locator('#b_settings').click();
 await expect(page.locator('.hub-nav [role=tab]').first()).toHaveId('tab_computers');
 await expect(page.locator('#tab_computers')).toHaveText('Сервер');
 await page.locator('#tab_computers').click();
 await expect(page.locator('#hub_deck')).toBeHidden();await expect(page.locator('#hub_title')).toHaveText('Настройки · Сервер');
 if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/settings-server.png'});
 await page.locator('#tab_agents').click();
 await expect(page.locator('#hub_deck')).toBeVisible();await expect(page.locator('#hub_deck option')).toHaveCount(2);
 await expect(page.locator('#upkeep_days')).toHaveValue('3');
 await page.locator('#hub_deck').selectOption(ID);
 await expect(page.locator('#settings_dlg')).toBeVisible();await expect(page.locator('#tab_agents')).toHaveAttribute('aria-selected','true');
 await expect(page.locator('#upkeep_days')).toHaveValue('9');await expect(page.locator('#deck_select')).toHaveValue(ID);
 await expect(page.locator('#hub_deck')).toHaveValue(ID);expect(asked[0]).toBe('here');expect(asked.at(-1)).toBe('red');
 if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/settings-computer.png'});
});
