const {test,expect}=require('./fixtures');
const DECK='a'.repeat(24);
const BESZEL={name:'beszel',agents:['Claude'],hashes:['h1'],bundled:false,description:'Watch servers',settings:['.config/beszel/env']};

async function twoComputers(app,page){
  const calls=[];let shared=[];
  const record=r=>{const body=r.request().postDataJSON();calls.push({path:new URL(r.request().url()).pathname,body});return body};
  await page.route('**/api/decks',r=>r.fulfill({json:{decks:[{id:DECK,name:'Mac',url:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]}}}));
  await page.route('**/api/skills',r=>r.fulfill({json:{skills:[BESZEL,{name:'deck-local',agents:['Claude'],hashes:[],bundled:true}]}}));
  await page.route('**/api/skills_shared',r=>r.fulfill({json:{skills:shared}}));
  await page.route('**/api/skills_share',r=>{record(r);shared=[{name:'beszel',hash:'h1',description:'Watch servers',settings:['.config/beszel/env'],from:'uk',updated:1}];return r.fulfill({json:{shared}})});
  await page.route('**/api/skills_install',r=>{const body=record(r);return r.fulfill({json:{done:Object.fromEntries(body.decks.map(d=>[d,{agents:['Claude'],settings:[]}]))}})});
  await page.route('**/api/vault_copy',r=>{const body=record(r);return r.fulfill({json:{done:Object.fromEntries(body.decks.map(d=>[d,'ok']))}})});
  await page.route('**/deck/'+DECK+'/api/**',r=>{
    const path=new URL(r.request().url()).pathname;
    if(path.endsWith('/api/skills'))return r.fulfill({json:{skills:[]}});
    if(path.endsWith('/api/vault'))return r.fulfill({json:{names:[]}});
    if(path.endsWith('/screen_stream'))return r.fulfill({status:404,body:'Not found'});
    return r.fulfill({json:{sessions:app.sessions,version:'2.3.17',job:{phase:'idle'},machines:[],prompts:[],profiles:[],windows:{available:false}}});
  });
  return calls;
}

test('a skill is shared from one computer and installed on another with its key files',async({app,page})=>{
  const calls=await twoComputers(app,page);
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('agents'));
  const card=page.locator('[data-card=skills]');
  await expect(card.locator('.skill-row code')).toHaveText(['beszel']);
  await expect(card).toContainText('~/.config/beszel/env');
  await expect(card.locator('.skill-chip')).toHaveText(['Не общий','test-server ✓','Mac —']);
  await expect(card).toContainText('станут общими вместе с ним');
  await card.getByRole('button',{name:/Сделать общим/}).click();
  await expect(page.locator('#confirm_dlg')).toContainText('вместе с ключами');
  await page.locator('#confirm_ok').click();
  await expect.poll(()=>calls.map(c=>c.path)).toEqual(['/api/skills_share']);
  await expect(card.locator('.skill-chip').first()).toHaveText('Общий, с ключами');
  await expect(card.locator('.skill-keys')).toContainText('Ключи тоже общие: ~/.config/beszel/env');
  if(process.env.SHOT_DIR)await card.screenshot({path:process.env.SHOT_DIR+'/skills-card.png'});
  await card.getByRole('button',{name:'Mac —'}).click();
  await expect(page.locator('#confirm_dlg')).toContainText('~/.config/beszel/env');
  await page.locator('#confirm_ok').click();
  await expect.poll(()=>calls.at(-1)).toEqual({path:'/api/skills_install',body:{name:'beszel',decks:[DECK]}});
});

test('a computer with the shared skill but without its key file is marked and offered the install',async({app,page})=>{
  await twoComputers(app,page);
  await page.route('**/api/skills_shared',r=>r.fulfill({json:{skills:[{name:'beszel',hash:'h1',description:'Watch servers',settings:['.config/beszel/env'],from:'uk',updated:1}]}}));
  await page.route('**/deck/'+DECK+'/api/skills',r=>r.fulfill({json:{skills:[{...BESZEL,settings:[]}]}}));
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('agents'));
  const card=page.locator('[data-card=skills]');
  await expect(card.locator('.skill-chip')).toHaveText(['Общий, с ключами','test-server ✓','Mac ✓ без ключей']);
  await expect(card.getByRole('button',{name:'Поставить на все'})).toBeVisible();
});

test('a computer whose Windows profile lacks the shared skill is offered the install',async({app,page})=>{
  await twoComputers(app,page);
  await page.route('**/api/skills_shared',r=>r.fulfill({json:{skills:[{name:'beszel',hash:'h1',description:'Watch servers',settings:['.config/beszel/env'],from:'uk',updated:1}]}}));
  await page.route('**/deck/'+DECK+'/api/skills',r=>r.fulfill({json:{skills:[{...BESZEL,hashes:['h1','']}]}}));
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('agents'));
  await expect(page.locator('[data-card=skills] .skill-chip')).toHaveText(['Общий, с ключами','test-server ✓','Mac ≠']);
});

test('a secret on one computer is copied to the computers that lack it',async({app,page})=>{
  app.vault=['TOKEN'];
  const calls=await twoComputers(app,page);
  await app.open({width:390,height:844});
  await page.evaluate(()=>openSettings('agents'));
  const card=page.locator('[data-card=vault]');
  await expect(card.locator('.vault-item .skill-chip')).toHaveText(['test-server ✓','Mac —']);
  await card.getByRole('button',{name:'На все компьютеры'}).click();
  await expect.poll(()=>calls).toEqual([{path:'/api/vault_copy',body:{name:'TOKEN',source:'',decks:[DECK]}}]);
});
