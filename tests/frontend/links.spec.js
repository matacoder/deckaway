const {test,expect}=require('./fixtures');
const DECK='a'.repeat(24);

test('a code is made for a new computer, an old one is linked from its menu, this one joins a server',async({app,page})=>{
  const calls=[];
  const record=r=>{calls.push({path:new URL(r.request().url()).pathname,body:r.request().postDataJSON()});};
  let links=[];
  await page.route('**/api/decks',r=>r.fulfill({json:{decks:[{id:DECK,name:'Mac',url:'http://100.64.0.2:8790',urls:['http://100.64.0.2:8790'],route:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]}}}));
  await page.route('**/api/tunnels',r=>r.fulfill({json:{links}}));
  await page.route('**/api/tunnel_invite',r=>{record(r);return r.fulfill({json:{code:'deckaway1.abc',url:'https://cli.example.com'}})});
  await page.route('**/api/decks_link',r=>{record(r);return r.fulfill({json:{links:[]}})});
  await page.route('**/api/tunnel_connect',r=>{record(r);links=[{id:'b'.repeat(16),name:'Great Britain',url:'https://cli.example.com',via:'ru.example.com:443',connected:true,busy:0,refused:false,error:''}];return r.fulfill({json:{links}})});
  await page.route('**/deck/'+DECK+'/api/**',r=>r.fulfill({json:{sessions:app.sessions,version:'2.3.21',job:{phase:'idle'},machines:[],prompts:[],profiles:[],windows:{available:false}}}));
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('computers'));
  const card=page.locator('[data-card=decks]');
  await card.getByRole('button',{name:'Сделать код'}).click();
  await expect(page.locator('#tunnel_code')).toHaveValue('deckaway1.abc');
  expect(calls[0].body.origin).toMatch(/^http/);
  const row=card.locator('[data-card="deck:'+DECK+'"]');
  await row.locator('summary').click();
  await row.getByRole('button',{name:'Связать без Tailscale'}).click();
  await expect.poll(()=>calls.at(-1)?.path).toBe('/api/decks_link');
  expect(calls.at(-1).body.id).toBe(DECK);
  await page.locator('#tunnel_join_code').fill('deckaway1.xyz');
  await page.locator('#tunnel_via').fill('ru.example.com:443');
  await card.getByRole('button',{name:'Подключиться'}).click();
  await expect.poll(()=>calls.at(-1)?.body).toEqual({code:'deckaway1.xyz',via:'ru.example.com:443'});
  await expect(page.locator('#tunnel_links')).toContainText('Great Britain');
  await expect(page.locator('#tunnel_links')).toContainText('На связи');
  if(process.env.SHOT_DIR){await page.locator('#tunnel_join').scrollIntoViewIfNeeded();await page.screenshot({path:process.env.SHOT_DIR+'/tunnel-card.png'})}
});
