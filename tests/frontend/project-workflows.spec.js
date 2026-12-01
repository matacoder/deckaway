const {test,expect}=require('./fixtures');
const patch='@@ -1 +1 @@\n-old\n+new\n';
const file={path:'src/app.js',status:'modified',added:1,removed:1,patch};
const sha='a'.repeat(40);
async function gitRoutes(page){
 const calls=[];
 await page.route('**/api/git/*',r=>{
  const url=new URL(r.request().url());calls.push(url.pathname+url.search);
  const common={name:'demo',branch:'main',tree:'/work/demo'};
  const data=url.pathname.endsWith('/changes')?{...common,files:[file]}:url.pathname.endsWith('/log')?{...common,branches:['main','feature'],commits:[{sha,message:'First feature',subject:'First feature',author:'Owner',time:1700000000,short:'aaaaaaa',added:1,removed:1}],more:false}:url.pathname.endsWith('/groups')?{phase:'done',pending:[],now:[],commits:{},groups:[{title:'Feature one',authors:['Owner'],last:1700000000,summary:'Feature summary',commits:[sha]}]}:url.pathname.endsWith('/group_diff')?{files:[file]}:{...common,sha,message:'First feature',subject:'First feature',author:'Owner',time:1700000000,short:'aaaaaaa',added:1,removed:1,files:[file]};
  return r.fulfill({json:data});
 });return calls;
}

test('project tabs show changes, commits, groups, files and questions through actual buttons @smoke',async({app,page})=>{
 await gitRoutes(page);await page.route('**/api/files?*',r=>r.fulfill({json:{path:'/work/demo',home:'/work',entries:[{name:'README.md',dir:false,size:15}]}}));
 await app.open();await page.locator('#b_project').click();
 for(const [tab,body,text] of [['changes','git','src/app.js'],['commits','git','First feature'],['groups','git','Feature one'],['files','files','README.md'],['decisions','decisions','']]){
  await page.locator(`#project_tabs [data-tab="${tab}"]`).click();await expect(page.locator('#'+body+'_body')).toBeVisible();
  if(text)await expect(page.locator('#'+body+'_body')).toContainText(text);
  await expect(page.locator(`#project_tabs [data-tab="${tab}"]`)).toHaveAttribute('aria-selected','true');
 }
 await page.locator('#project_tabs .project-close').click();await expect(page.locator('#project_dlg')).not.toHaveAttribute('open','');
});

test('commits support branch selection, fetch, pagination, diff and back',async({app,page})=>{
 const calls=await gitRoutes(page),fetches=[];
 await page.route('**/api/git_fetch',r=>{fetches.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open();await page.locator('#b_project').click();await page.locator('#project_tabs [data-tab="commits"]').click();
 await page.locator('.git-branch').selectOption('feature');await expect.poll(()=>calls.some(c=>c.includes('ref=feature'))).toBe(true);
 await page.locator('.git-fetch').click();await expect.poll(()=>fetches.length).toBe(1);expect(fetches[0]).toEqual({name:'tmux'});
 await page.locator('.git-row').first().click();await expect(page.locator('#git_body .diff-file')).toContainText('src/app.js');
 await page.locator('#git_body .files-up').first().click();await expect(page.locator('.git-branch')).toBeVisible();
});

test('files navigate, create a folder, edit and save with hash, guard unsaved changes',async({app,page})=>{
 const saves=[],mkdirs=[];let content='Original';
 await page.route('**/api/files?*',r=>{const path=new URL(r.request().url()).searchParams.get('path')||'/work/demo';return r.fulfill({json:{path,home:'/work',entries:[{name:'src',dir:true},{name:'note.txt',dir:false,size:content.length}]}})});
 await page.route('**/api/file?*',r=>r.fulfill({json:{path:'/work/demo/note.txt',content,hash:'original-hash'}}));
 await page.route('**/api/file_save',r=>{const data=r.request().postDataJSON();saves.push(data);content=data.content;return r.fulfill({json:{hash:'new-hash'}})});
 await page.route('**/api/file_mkdir',r=>{mkdirs.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open();await page.locator('#b_project').click();await page.locator('#project_tabs [data-tab="files"]').click();
 await page.locator('.files-add-dir').click();await page.getByRole('textbox',{name:'Новая папка',exact:true}).fill('new-folder');await page.locator('.files-new').getByRole('button',{name:'Создать',exact:true}).click();
 await expect.poll(()=>mkdirs.length).toBe(1);expect(mkdirs[0]).toEqual({path:'/work/demo/new-folder'});
 await page.locator('.files-row').filter({hasText:'note.txt'}).click();await page.locator('#files_body').getByRole('button',{name:'Изменить',exact:true}).click();
 await page.locator('.files-text').fill('Edited');await page.locator('#files_body').getByRole('button',{name:'Сохранить',exact:true}).click();
 await expect.poll(()=>saves.length).toBe(1);expect(saves[0]).toEqual({path:'/work/demo/note.txt',content:'Edited',hash:'original-hash'});
 await page.locator('.files-text').fill('Unsaved');await page.locator('#project_tabs .project-close').click();await expect(page.locator('#confirm_dlg')).toBeVisible();await page.locator('#confirm_dlg [value="cancel"]').click();await expect(page.locator('.files-text')).toHaveValue('Unsaved');
 await page.locator('#files_body').getByRole('button',{name:'К папке',exact:true}).click();await page.locator('#confirm_ok').click();await expect(page.locator('.files-list')).toBeVisible();
 await page.locator('.files-goto').click();await page.getByRole('textbox',{name:'Перейти к папке',exact:true}).fill('/external');await page.locator('.files-new').getByRole('button',{name:'Перейти',exact:true}).click();await expect(page.locator('.files-crumbs')).toContainText('external');
});
