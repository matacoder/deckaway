const {test,expect}=require('./fixtures');
function backupState(){return {configured:false,key_id:null,instance:'c'.repeat(24),name:'test',last:null,stored:[],report:null}}
const open=async(page)=>{await page.locator('#b_settings').click();await page.locator('#tab_backups').click()};

test('enable backups shows a recovery code once, then creates and downloads an archive @smoke',async({app,page})=>{
 const state=backupState(),runs=[];
 await page.route('**/api/backups',r=>r.fulfill({json:state}));
 await page.route('**/api/backup_setup',r=>{state.configured=true;state.key_id='key-1234';return r.fulfill({json:{code:'AD1-TEST-RECOVERY-CODE'}})});
 await page.route('**/api/backup_run',r=>{runs.push(r.request().postDataJSON());state.last=1700000000;state.stored=[{origin:state.instance,name:'test',created:state.last,size:1024}];return r.fulfill({json:{ok:true}})});
 await page.route('**/api/backup_blob?*',r=>r.fulfill({json:{blob:Buffer.from('encrypted-fixture').toString('base64')}}));
 await app.open();await open(page);await page.locator('#backup_state').getByRole('button',{name:'Включить бэкапы',exact:true}).click();
 await expect(page.locator('#backup_code')).toHaveText('AD1-TEST-RECOVERY-CODE');
 await page.getByRole('button',{name:'Я сохранил код',exact:true}).click();await expect(page.locator('#backup_code')).toBeEmpty();
 await expect(page.locator('#backup_status')).toHaveText('Включены');await expect.poll(()=>runs.length).toBe(1);
 const download=page.waitForEvent('download');await page.getByRole('button',{name:'Скачать файл',exact:true}).click();expect((await download).suggestedFilename()).toMatch(/\.adbk$/);
 expect(await page.evaluate(()=>JSON.stringify({...localStorage,...sessionStorage}))).not.toContain('AD1-TEST-RECOVERY-CODE');
});

test('join existing backups validates and clears recovery code after saving',async({app,page})=>{
 const state=backupState(),codes=[];
 await page.route('**/api/backups',r=>r.fulfill({json:state}));
 await page.route('**/api/backup_setup',r=>{codes.push(r.request().postDataJSON());state.configured=true;return r.fulfill({json:{ok:true}})});
 await page.route('**/api/backup_run',r=>r.fulfill({json:{ok:true}}));
 await app.open();await open(page);await page.getByRole('button',{name:'Уже включены на другом компьютере',exact:true}).click();
 await page.locator('#backup_join_code').fill('AD1-EXISTING');await page.locator('#backup_join_card').getByRole('button',{name:'Присоединиться',exact:true}).click();
 await expect(page.locator('#backup_join_card')).toBeHidden();expect(codes).toEqual([{code:'AD1-EXISTING'}]);await expect(page.locator('#backup_join_code')).toHaveValue('');
});

test('restore requires a code, supports cancel, then sends the selected backup once',async({app,page})=>{
 const state=backupState(),restores=[];state.stored=[{origin:'a'.repeat(24),created:1700000000,size:4096,name:'Other machine'}];
 await page.route('**/api/backups',r=>r.fulfill({json:state}));
 await page.route('**/api/backup_restore',r=>{restores.push(r.request().postDataJSON());return r.fulfill({json:{restored:{warnings:[]}}})});
 await app.open();await open(page);await page.locator('#backup_list button').click();await expect(page.locator('#backup_restore_code')).toBeFocused();expect(restores).toEqual([]);
 await page.locator('#backup_restore_code').fill('AD1-RESTORE');await page.locator('#backup_list button').click();
 await page.locator('#confirm_dlg [value="cancel"]').click();expect(restores).toEqual([]);
 await page.locator('#backup_list button').click();await page.locator('#confirm_ok').click();await expect.poll(()=>restores.length).toBe(1);
 expect(restores[0]).toEqual({origin:'a'.repeat(24),created:1700000000,code:'AD1-RESTORE'});
});

test('restore from a file reports a server failure without reloading or losing the code',async({app,page})=>{
 await page.route('**/api/backup_restore',r=>r.fulfill({status:400,json:{error:'Archive cannot be decrypted'}}));
 await app.open();await open(page);await page.locator('#backup_restore_open').click();await page.locator('#backup_restore_code').fill('AD1-RETRY');
 await page.locator('#backup_file').setInputFiles({name:'test.adbk',mimeType:'application/octet-stream',buffer:Buffer.from('encrypted fixture')});
 await page.locator('#confirm_ok').click();await expect(page.locator('#toast')).toContainText('Archive cannot be decrypted');await expect(page.locator('#backup_restore_code')).toHaveValue('AD1-RETRY');
});
