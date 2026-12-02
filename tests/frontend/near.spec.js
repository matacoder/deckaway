const {test,expect}=require('./fixtures');
const DECK='a'.repeat(24),ORIGIN='https://mac.tail1.ts.net:8791';
const LINK=ORIGIN+'/n/tmux/1800000000.origin.signature/t/?arg=%3Dcc-tmux';
async function computer(app,page,{reachable=true,initiallyEnabled=true}={}){
 const saves=[],links=[];let enabled=initiallyEnabled;
 await page.route('**/api/decks',r=>r.fulfill({json:{decks:[{id:DECK,name:'Mac',url:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]}}}));
 await page.route('**/deck/'+DECK+'/api/**',r=>{
  const path=new URL(r.request().url()).pathname;
  if(path.endsWith('/screen_stream'))return r.fulfill({status:404,body:'Not found'});
  if(path.endsWith('/near'))return r.fulfill({json:{near:enabled,address:enabled?ORIGIN:''}});
  if(path.endsWith('/near_save')){const data=r.request().postDataJSON();saves.push(data);enabled=data.enabled;return r.fulfill({json:{ok:true}})}
  if(path.endsWith('/near_link')){links.push(r.request().postDataJSON());return r.fulfill({json:{url:LINK}})}
  return r.fulfill({json:{sessions:app.sessions,version:'2.3.2',job:{phase:'idle'},machines:[],prompts:[],profiles:[],windows:{available:false}}});
 });
 await page.route(ORIGIN+'/**',r=>new URL(r.request().url()).pathname==='/n/ping'
  ?reachable?r.fulfill({body:'ok'}):r.abort('failed')
  :r.fulfill({contentType:'text/html',body:'<p>Direct terminal</p>'}));
 await page.route('**/deck/'+DECK+'/t/**',r=>r.fulfill({contentType:'text/html',body:'<p>Gateway terminal</p>'}));
 return {saves,links};
}

test('direct terminal switch confirms enabling, supports cancel and can be disabled @smoke',async({app,page})=>{
 const {saves}=await computer(app,page,{initiallyEnabled:false});await app.open();await page.locator('#b_settings').click();await page.locator('#tab_computers').click();
 const toggle=page.locator('#near_machines input');await expect(toggle).toBeEnabled();
 await toggle.check();await page.locator('#confirm_dlg [value="cancel"]').click();await expect(toggle).not.toBeChecked();expect(saves).toEqual([]);
 await toggle.check();await page.locator('#confirm_ok').click();await expect.poll(()=>saves).toEqual([{enabled:true}]);await expect(page.locator('#near_machines')).toContainText(ORIGIN);
 await toggle.uncheck();await expect.poll(()=>saves).toEqual([{enabled:true},{enabled:false}]);
});

for(const reachable of [true,false])test(`remote terminal uses ${reachable?'its signed direct address':'the gateway when direct access fails'}`,async({app,page})=>{
 app.sessions=app.sessions.filter(s=>s.name==='tmux');
 const {links}=await computer(app,page,{reachable});await app.open();await page.locator('#deck_select').selectOption(DECK);await page.evaluate(()=>setMode('term'));
 await expect(page.locator('#stage iframe.on')).toHaveAttribute('src',reachable?LINK:'/deck/'+DECK+'/t/?arg=%3Dcc-tmux');
 await expect.poll(()=>links.length).toBe(1);expect(links[0]).toEqual({name:'tmux',origin:'https://panel.test'});
 await expect(page.frameLocator('#stage iframe.on').locator('p')).toHaveText(reachable?'Direct terminal':'Gateway terminal');
});

test.describe('desktop direct terminal',()=>{
 test.use({hasTouch:false});
 test('focuses an opaque direct frame without reading its terminal object',async({app,page})=>{
  app.sessions=app.sessions.filter(s=>s.name==='tmux');await computer(app,page);await app.open({width:1280,height:900});
  await page.locator('#deck_select').selectOption(DECK);await page.evaluate(()=>setMode('term'));
  const frame=page.locator('#stage iframe.on');await expect(frame).toHaveAttribute('src',LINK);
  await expect(page.frameLocator('#stage iframe.on').locator('p')).toHaveText('Direct terminal');
  await page.evaluate(()=>show());await expect(frame).toBeFocused();
 });
});
