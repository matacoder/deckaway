const {test,expect}=require('./fixtures');
const menu=async(page,name)=>{await page.locator('#b_actions').click();await page.locator('#sheet').getByRole('menuitem',{name,exact:true}).click()};

test('rename preserves the session identity and duplicate preserves agent and folder @smoke',async({app,page})=>{
 const renames=[];
 await page.route('**/api/rename',r=>{const data=r.request().postDataJSON();renames.push(data);app.sessions.find(s=>s.name===data.name).title=data.title;return r.fulfill({json:{ok:true}})});
 await app.open();await menu(page,'Переименовать сессию');
 await page.locator('#session_title').fill('Readable title');await page.locator('#rename_save').click();
 await expect(page.locator('#title b')).toHaveText('Readable title');expect(renames).toEqual([{name:'tmux',title:'Readable title'}]);
 await menu(page,'Дублировать сессию — новый разговор');await expect.poll(()=>app.newSessions.length).toBe(1);
 expect(app.newSessions[0]).toMatchObject({name:'tmux',agent:'codex',path:'/home/test/projects/demo'});
});
for(const [label,mode] of [['Перезапустить — новый разговор','new'],['Перезапустить — продолжить разговор','continue']]){
 test(`${label}: cancel has no effect, confirm sends once`,async({app,page})=>{
  const restarts=[];await page.route('**/api/restart',r=>{restarts.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
  await app.open();await menu(page,label);await page.locator('#confirm_dlg [value="cancel"]').click();expect(restarts).toEqual([]);
  await menu(page,label);await page.locator('#confirm_ok').click();await expect.poll(()=>restarts.length).toBe(1);expect(restarts[0]).toEqual({name:'tmux',mode});
 });
}

test('all terminal key buttons send their exact key, wrapping toggles and terminal reconnects',async({app,page})=>{
 const sent=[];await page.route('**/api/send',r=>{sent.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open();await page.locator('#b_keymore').click();
 const keys={'Предыдущий вопрос':'S-Left','Следующий вопрос':'S-Right','Вариант 1':'1','Вариант 2':'2','Вариант 3':'3','Вариант 4':'4','Влево':'Left','Вправо':'Right','Подтвердить выбор':'Enter','Вариант выше':'Up','Вариант ниже':'Down','Отмена (Esc)':'Escape','Назад по полям (Shift+Tab)':'BTab','Дальше по полям (Tab)':'Tab','Прервать (Ctrl+C)':'C-c'};
 for(const [label,key] of Object.entries(keys)){
  await page.locator('#keys').getByRole('button',{name:label,exact:true}).click();
  await expect.poll(()=>sent.at(-1)).toEqual({name:'tmux',key});
 }
 await page.locator('#b_wrap').click();await expect(page.locator('#b_wrap')).toHaveAttribute('aria-pressed','false');
 await page.locator('#b_wrap').click();await expect(page.locator('#b_wrap')).toHaveAttribute('aria-pressed','true');
 await page.locator('#b_mode').click();await expect(page.locator('#stage iframe')).toBeVisible();
 await page.locator('#b_reconnect').click();await expect(page.locator('#stage iframe')).toBeVisible();
 await page.locator('#b_mode').click();await expect(page.locator('#screen')).toBeVisible();
});

test('quick prompt editor adds, removes and persists rows; sending retains the typed draft',async({app,page})=>{
 let prompts=[];await page.route('**/api/quick_prompts',r=>{if(r.request().method()==='POST')prompts=r.request().postDataJSON().prompts;return r.fulfill({json:{prompts}})});
 await app.open();await menu(page,'Настроить быстрые сообщения');
 await page.locator('#quick_rows input').fill('Check');await page.locator('#quick_rows textarea').fill('Run checks');
 await page.locator('#quick_dlg').getByRole('button',{name:'Добавить',exact:true}).click();
 await page.locator('#quick_rows .quick-row').last().getByRole('button',{name:'Удалить',exact:true}).click();
 await page.locator('#quick_save').click();expect(prompts).toEqual([{label:'Check',text:'Run checks'}]);
 await page.locator('#msg').fill('Keep my draft');await page.locator('#quick_prompts').getByRole('button',{name:'Check',exact:true}).click();
 await expect.poll(()=>app.sends.length).toBe(1);expect(app.sends[0]).toEqual({name:'tmux',text:'Run checks'});
 await expect(page.locator('#msg')).toHaveValue('Keep my draft');
 await menu(page,'Настроить быстрые сообщения');await expect(page.locator('#quick_rows textarea')).toHaveValue('Run checks');
});
for(const trigger of ['idle','limit','time']){
 test(`scheduled prompt ${trigger} can be saved and removed without sending immediately${trigger==='idle'?' @smoke':''}`,async({app,page})=>{
  let prompts=[],auto_resume=false;const adds=[];const state=()=>({prompts,auto_resume});
  await page.route('**/api/schedule?*',r=>r.fulfill({json:state()}));
  await page.route('**/api/schedule_add',r=>{const data=r.request().postDataJSON();adds.push(data);prompts=[{...data,id:'queued'}];return r.fulfill({json:state()})});
  await page.route('**/api/schedule_remove',r=>{expect(r.request().postDataJSON()).toEqual({id:'queued'});prompts=[];return r.fulfill({json:state()})});
  await page.route('**/api/auto_resume',r=>{auto_resume=r.request().postDataJSON().enabled;return r.fulfill({json:state()})});
  await app.open();await page.locator('#msg').fill('Later message');await menu(page,'Отправить позже');
  await page.locator(`[name="later_trigger"][value="${trigger}"]`).check();
  if(trigger==='time'){await expect(page.locator('#later_at')).toBeVisible();await page.locator('#later_at').fill('2030-01-02T12:30')}
  await page.locator('#later_save').click();await expect(page.locator('#later_dlg')).toBeHidden();
  expect(adds).toHaveLength(1);expect(adds[0]).toMatchObject({name:'tmux',text:'Later message',trigger});if(trigger==='time')expect(adds[0].at).toBeGreaterThan(0);
  expect(app.sends).toEqual([]);await expect(page.locator('#msg')).toHaveValue('');
  await page.locator('#b_later').click();await expect(page.locator('#later_list')).toContainText('Later message');
  await page.locator('#later_auto').check();await expect.poll(()=>auto_resume).toBe(true);
  await page.locator('#later_list [aria-label="Удалить"]').click();await expect(page.locator('#later_list')).toBeEmpty();
 });
}

test('failed scheduling keeps the draft and allows retry',async({app,page})=>{
 let fail=true;await page.route('**/api/schedule?*',r=>r.fulfill({json:{prompts:[],auto_resume:false}}));
 await page.route('**/api/schedule_add',r=>r.fulfill(fail?{status:400,json:{error:'Queue unavailable'}}:{json:{prompts:[],auto_resume:false}}));
 await app.open();await page.locator('#msg').fill('Do not lose');await menu(page,'Отправить позже');await page.locator('#later_save').click();
 await expect(page.locator('#toast')).toContainText('Queue unavailable');await expect(page.locator('#later_text')).toHaveValue('Do not lose');await expect(page.locator('#msg')).toHaveValue('Do not lose');
 fail=false;await page.locator('#later_save').click();await expect(page.locator('#later_dlg')).toBeHidden();
});
