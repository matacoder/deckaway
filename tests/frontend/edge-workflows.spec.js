const {test,expect}=require('./fixtures');

test('help opens from the mobile menu and returns to the same draft',async({app,page})=>{
 await app.open();await page.locator('#msg').fill('Keep this');await page.locator('#b_actions').click();await page.locator('#s_help').click();
 await expect(page.locator('#help_dlg')).toBeVisible();await expect(page.locator('#help_dlg')).toContainText('Как это работает');
 await page.locator('#help_dlg .hub-heading button').click();await expect(page.locator('#msg')).toHaveValue('Keep this');
});

test('new file validates its name, saves with no prior hash and keeps edits on conflict',async({app,page})=>{
 const saved=[];let fail=false;
 await page.route('**/api/files?*',r=>r.fulfill({json:{path:'/work/demo',home:'/work',entries:[]}}));
 await page.route('**/api/file_save',r=>{const data=r.request().postDataJSON();saved.push(data);return r.fulfill(fail?{status:409,json:{error:'File changed on disk'}}:{json:{hash:'saved-hash'}})});
 await app.open();await page.locator('#b_project').click();await page.locator('#project_tabs [data-tab="files"]').click();
 await page.locator('.files-add').click();await page.getByRole('textbox',{name:'Новый файл',exact:true}).fill('../bad');await page.locator('.files-new button').click();
 await expect(page.locator('#toast')).toContainText('Введите имя файла без папок');
 await page.getByRole('textbox',{name:'Новый файл',exact:true}).fill('new.txt');await page.locator('.files-new button').click();
 await page.locator('.files-text').fill('First version');await page.locator('#files_body').getByRole('button',{name:'Сохранить',exact:true}).click();
 await expect.poll(()=>saved.length).toBe(1);expect(saved[0]).toEqual({path:'/work/demo/new.txt',content:'First version',hash:null});
 fail=true;await page.locator('.files-text').fill('Keep on conflict');await page.locator('#files_body').getByRole('button',{name:'Сохранить',exact:true}).click();
 await expect(page.locator('#toast')).toContainText('File changed on disk');await expect(page.locator('.files-text')).toHaveValue('Keep on conflict');
});

test('commit pagination, worktree selection and group diff work',async({app,page})=>{
 const sha='a'.repeat(40),second='b'.repeat(40),requests=[],groupRequests=[];
 const commit={sha,subject:'First page',message:'First page',author:'Owner',time:1700000000,short:'aaaaaaa',added:1,removed:0};
 const files=[{path:'app.js',status:'added',added:1,removed:0,patch:'@@ -0,0 +1 @@\n+const ok=true;'}];
 const trees=[{name:'demo',path:'/work/demo',branch:'main'},{name:'feature',path:'/work/feature',branch:'feature'}];
 await page.route('**/api/git/**',r=>{
  const url=new URL(r.request().url());requests.push(url.pathname+url.search);const skip=Number(url.searchParams.get('skip'));
  const common={name:'demo',branch:'main',tree:url.searchParams.get('tree')||'/work/demo',trees};
  const result=url.pathname.endsWith('/changes')?{...common,files}:url.pathname.endsWith('/log')?{...common,branches:['main'],commits:[skip?{...commit,sha:second,subject:'Second page'}:commit],more:skip===0}:url.pathname.endsWith('/groups')?{phase:'done',now:[],pending:[],commits:{[sha]:commit},groups:[{id:'feature',title:'Feature group',summary:'Summary',authors:['Owner'],last:1700000000,commits:[sha]}]}:{...common,...commit,files};
  return r.fulfill({json:result});
 });
 await page.route('**/api/git/group_diff?*',r=>{groupRequests.push(new URL(r.request().url()).searchParams.get('shas'));return r.fulfill({json:{files:files.map(f=>({...f,changes:[{...f,short:'aaaaaaa',subject:'First page'}]}))}})});
 await app.open({width:1280,height:900});await page.locator('#b_project').click();
 await expect(page.locator('#project_tabs [data-tab="decisions"]')).toHaveAttribute('aria-selected','true');  // Questions open first.
 await page.locator('#project_tabs [data-tab="changes"]').click();
 await page.locator('.git-tree').selectOption('/work/feature');await expect.poll(()=>requests.some(p=>p.includes('tree=%2Fwork%2Ffeature'))).toBe(true);
 await page.locator('#project_tabs [data-tab="commits"]').click();await page.locator('.git-more').click();await expect(page.locator('#git_body')).toContainText('Second page');await expect(page.locator('.git-row')).toHaveCount(2);
 await page.locator('#project_tabs [data-tab="groups"]').click();await page.locator('.git-group').click();await expect(page.locator('#git_body .diff-file')).toContainText('app.js');expect(groupRequests).toEqual([sha]);

});

test('sign-out clears remembered screens but keeps the draft for the next sign-in',async({app,page})=>{
 await page.route('**/logout',r=>r.fulfill({json:{ok:true}}));
 await app.open();await page.locator('#msg').fill('Return after sign-in');
 await page.locator('#b_settings').click();await page.locator('#tab_general').click();await page.getByRole('button',{name:'Выйти',exact:true}).click();
 await expect(page).toHaveURL('https://panel.test/login');
 expect(await page.evaluate(()=>Object.keys(localStorage).filter(k=>k.includes('cc.shown.')))).toEqual([]);
 await page.locator('#u').fill('test-user');await page.locator('#p').fill('test-password');await page.getByRole('button',{name:'Войти',exact:true}).click();await expect(page.locator('#msg')).toHaveValue('Return after sign-in');
});

test('failed sign-out stays in the panel and retains the draft for retry @smoke',async({app,page})=>{
 await page.route('**/logout',r=>r.fulfill({status:503,json:{error:'Sign-out unavailable'}}));
 await app.open();await page.locator('#msg').fill('Keep on failed sign-out');await page.locator('#b_settings').click();await page.locator('#tab_general').click();
 await page.getByRole('button',{name:'Выйти',exact:true}).click();await expect(page.locator('#toast')).toContainText('Не удалось выйти');
 await expect(page).toHaveURL('https://panel.test/');
 await page.locator('#settings_dlg .hub-heading button').click();await expect(page.locator('#msg')).toHaveValue('Keep on failed sign-out');
});

test('project font buttons change the persisted code size',async({app,page})=>{
 await app.open({width:1280,height:900});await page.locator('#b_project').click();
 await page.locator('#project_tabs [aria-label="Увеличить шрифт"]').click();expect(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--code-font'))).toBe('13px');
 await page.locator('#project_tabs [aria-label="Уменьшить шрифт"]').click();expect(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--code-font'))).toBe('12px');
});
