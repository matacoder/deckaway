const {test,expect}=require('./fixtures');

test('output search submits exact text, highlights plain text, copies, clears on session switch @smoke',async({app,page})=>{
 const queries=[];
 await page.route('**/api/scrollback?*',r=>{const q=new URL(r.request().url()).searchParams;queries.push(Object.fromEntries(q));return r.fulfill({json:{query:q.get('q'),total:1,lines:100,matches:[{line:42,before:['before'],text:'Needle <img src=x onerror=alert(1)>',after:['after']}]}})});
 await app.open();await page.locator('#b_search').click();
 await page.locator('#search_q').fill('Needle');await page.locator('#search_q').press('Enter');
 await expect(page.locator('#search_body mark')).toHaveText('Needle');
 await expect(page.locator('#search_body img')).toHaveCount(0);
 expect(queries).toEqual([{name:'tmux',q:'Needle'}]);
 await page.evaluate(()=>{window.__copied=[];copyText=text=>window.__copied.push(text)});
 await page.locator('.search-copy').click();expect(await page.evaluate(()=>window.__copied)).toEqual(['Needle <img src=x onerror=alert(1)>']);
 await page.getByRole('button',{name:'Закрыть поиск',exact:true}).click();
 await page.getByRole('button',{name:'Сессии',exact:true}).click();
 await page.locator('#tabs .tab[data-session="other"]').click();
 await page.locator('#b_search').click();await expect(page.locator('#search_q')).toHaveValue('');
 await expect(page.locator('#search_pop')).toBeHidden();
});

test('output search handles empty results, server failure, retry and stale responses',async({app,page})=>{
 let mode='empty',release;const gate=new Promise(resolve=>release=resolve);
 await page.route('**/api/scrollback?*',async r=>{
  const q=new URL(r.request().url()).searchParams.get('q');
  if(q==='slow')await gate;
  if(mode==='error')return r.fulfill({status:400,json:{error:'Search failed'}});
  return r.fulfill({json:{query:q,total:q==='empty'?0:1,lines:1,matches:q==='empty'?[]:[{line:1,text:q,before:[],after:[]}]}});
 });
 await app.open();await page.locator('#b_search').click();
 const input=page.locator('#search_q');await input.fill('empty');await input.press('Enter');
 await expect(page.locator('#search_body')).toContainText('Ничего не найдено');
 mode='error';await input.fill('retry');await input.press('Enter');await expect(page.locator('#search_body')).toContainText('Search failed');
 mode='ok';await page.locator('#search_body button').click();await expect(page.locator('#search_body .hit')).toHaveText('retry');
 await input.fill('slow');await input.press('Enter');await expect(page.locator('#search_body')).toContainText('Ищу');
 await input.fill('latest');await input.press('Enter');await expect(page.locator('#search_body .hit')).toHaveText('latest');
 release();await expect(page.locator('#search_body .hit')).toHaveText('latest');
});

test('palette searches sessions and actions with keyboard selection and an empty state',async({app,page})=>{
 await app.open();await page.keyboard.press('Alt+k');
 await expect(page.locator('#palette_q')).toBeFocused();await page.locator('#palette_q').fill('missing-session');
 await expect(page.locator('#palette_list')).toContainText('Ничего не найдено');
 await page.locator('#palette_q').fill('other');await page.locator('#palette_q').press('ArrowDown');
 await expect(page.locator('#palette_list [aria-selected="true"]')).toContainText('other');
 await page.locator('#palette_q').press('Enter');await expect(page.locator('#title b')).toHaveText('other');
 await page.keyboard.press('Alt+k');await page.locator('#palette_q').fill('Настройки');
 await page.locator('#palette_list button').click();await expect(page.locator('#settings_dlg')).toBeVisible();
 await page.keyboard.press('Escape');await expect(page.locator('#settings_dlg')).toBeHidden();
});

test('session and folder searches recover from no matches and match case-insensitively',async({app,page})=>{
 await app.open();await page.getByRole('button',{name:'Сессии',exact:true}).click();await page.locator('#b_find').click();
 await page.locator('#q').fill('OTHER');await expect(page.locator('#tabs .tab')).toHaveCount(1);
 await page.locator('#q').fill('does-not-exist');await expect(page.locator('#tabs .tab')).toHaveCount(0);
 await page.locator('#q').fill('');await expect(page.locator('#tabs .tab')).toHaveCount(3);
 await page.locator('aside [aria-label="Новая сессия"]').click();
 await page.locator('#n_folders_q').fill('missing-folder');await expect(page.locator('#n_folders_list .repo')).toHaveCount(0);
 await page.locator('#n_folders_q').fill('PADEL');await expect(page.locator('#n_folders_list .repo')).toHaveCount(1);
 await page.locator('#n_folders_q').fill('');await expect(page.locator('#n_folders_list .repo')).toHaveCount(3);
});

test('GitHub repository search selects a repository and advanced worktree fields',async({app,page})=>{
 await page.route('**/api/github/status',r=>r.fulfill({json:{connected:true,login:'owner'}}));
 await page.route('**/api/github/repos*',r=>r.fulfill({json:{repos:[{name:'alpha',full_name:'owner/alpha',description:'One',clone_url:'https://github.com/owner/alpha.git',private:false},{name:'beta',full_name:'owner/beta',description:'Two',clone_url:'https://github.com/owner/beta.git',private:true}]}}));
 await app.open();await page.evaluate(()=>openNew());
 const input=page.locator('#gh_q');await expect(input).toBeVisible();await input.fill('beta');
 await expect(page.locator('#gh_list .repo')).toHaveCount(1);await page.locator('#gh_list .repo').click();
 await expect(page.locator('#n_name')).toHaveValue('beta');
 await page.locator('#n_adv summary').click();await page.locator('#n_wt').check();await expect(page.locator('#n_branch')).toBeVisible();
 await page.locator('#n_branch').fill('feature/check');await page.locator('#n_go').click();
 await expect.poll(()=>app.newSessions.length).toBe(1);
 expect(app.newSessions[0]).toMatchObject({name:'beta',branch:'feature/check'});
});

for(const width of [320,390])test(`mobile search close remains reachable at ${width}px`,async({app,page,browserName})=>{
 await app.open({width});await page.locator('#b_search').click();
 const close=page.getByRole('button',{name:'Закрыть поиск',exact:true}),box=await close.boundingBox();
 expect(box.x+box.width).toBeLessThanOrEqual(width);
 expect(await close.evaluate(e=>{const b=e.getBoundingClientRect();return e.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2))})).toBe(true);
 if(process.env.SHOT_DIR)await page.screenshot({path:process.env.SHOT_DIR+'/mobile-search-'+width+'-'+browserName+'.png'});
 await close.click();await expect(page.locator('body')).not.toHaveClass(/searching/);await expect(page.locator('#b_board')).toBeVisible();
});
