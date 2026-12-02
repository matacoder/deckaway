const {test,expect}=require('./fixtures');
test.use({hasTouch:false});

test('desktop sidebar, help and manual interface refresh keep the current draft',async({app,page})=>{
 await app.open({width:1280,height:900});await page.locator('#b_side').click();await expect(page.locator('body')).toHaveClass(/side-collapsed/);await page.locator('#b_side').click();await expect(page.locator('body')).not.toHaveClass(/side-collapsed/);
 await page.locator('#b_help').click();await expect(page.locator('#help_dlg')).toBeVisible();await page.locator('#help_dlg .hub-heading button').click();
 await page.locator('#msg').fill('Keep through update');app.revision='next-interface';await page.evaluate(()=>checkInterfaceVersion());await expect(page.locator('#b_stale')).toBeVisible();
 await page.locator('#b_stale').click();await expect(page.locator('#msg')).toHaveValue('Keep through update');await expect.poll(()=>app.navigations).toBe(2);
});

test('sidebar closed drafts open, copy and delete only the closed draft',async({app,page})=>{
 await app.open({width:1280,height:900});await page.locator('#msg').fill('Closed session draft');app.sessions=app.sessions.filter(s=>s.name!=='tmux');await page.evaluate(()=>load());
 await page.locator('#b_drafts').click();await expect(page.locator('#closed_drafts')).toContainText('Closed session draft');
 await page.evaluate(()=>{window.copied=[];copyToClipboard=text=>window.copied.push(text)});
 await page.locator('#closed_drafts').getByRole('button',{name:'Скопировать',exact:true}).click();expect(await page.evaluate(()=>window.copied)).toEqual(['Closed session draft']);
 await page.locator('#closed_drafts').getByRole('button',{name:'Удалить',exact:true}).click();await expect(page.locator('#closed_drafts')).toContainText('Нет сохранённых черновиков');
});

test('local folder actions use the current session and never execute a path as a command',async({app,page})=>{
 const opens=[];await page.route('**/api/sessions*',r=>r.fulfill({json:{sessions:app.sessions,host:{can_open_folder:true}}}));
 await page.route('**/api/session_info?*',r=>r.fulfill({json:{supported:true,context:null,summary:null}}));
 await page.route('**/api/open_folder',r=>{opens.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open({width:1280,height:900});await page.evaluate(()=>{setManualHere('');renderSessionContainers()});
 await page.locator('#session_open_folder').click();await expect.poll(()=>opens.length).toBe(1);expect(opens[0]).toEqual({name:'tmux'});
 await page.locator('#b_actions').click();await page.locator('#s_open_folder').click();await expect.poll(()=>opens.length).toBe(2);expect(opens[1]).toEqual({name:'tmux'});
});

test('direct computer link requests one-use access for the selected computer',async({app,page})=>{
 const id='b'.repeat(24),requests=[];
 await page.route('**/api/decks',r=>r.fulfill({json:{decks:[{id,name:'Other computer',url:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]}}}));
 await page.route('**/deck/'+id+'/api/**',r=>r.request().url().includes('/api/screen_stream')?r.fulfill({status:404,json:{error:'not found'}}):r.fulfill({json:{sessions:app.sessions,machines:[],prompts:[],profiles:[],windows:{available:false}}}));
 await page.route('**/api/decks_direct',r=>{requests.push(r.request().postDataJSON());return r.fulfill({json:{url:'http://100.64.0.2:8790/direct#one-use-test'}})});
 await page.addInitScript(()=>{window.directOpened=[];window.open=()=>({opener:window,location:{replace:url=>window.directOpened.push(url)},close(){}})});
 await app.open({width:1280});await page.locator('#deck_select').selectOption(id);await expect(page.locator('#deck_direct')).toBeVisible();await page.locator('#deck_direct').click();
 await expect.poll(()=>requests).toEqual([{id}]);expect(await page.evaluate(()=>window.directOpened)).toEqual(['http://100.64.0.2:8790/direct#one-use-test']);
});
