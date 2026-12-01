const {test,expect,PNG}=require('./fixtures');
const menu=async(page,name)=>{await page.locator('#b_actions').click();await page.locator('#sheet').getByRole('menuitem',{name,exact:true}).click()};

test('new-session close and cancel, rename cancel and menu cancel preserve message text',async({app,page})=>{
 await app.open();await page.locator('#msg').fill('Stay here');
 await page.locator('#b_actions').click();await page.locator('#sheet > .sheet-cancel').click();await expect(page.locator('#sheet')).not.toHaveClass(/on/);
 await page.getByRole('button',{name:'Сессии',exact:true}).click();await page.locator('aside [aria-label="Новая сессия"]').click();
 await page.locator('#n_name').fill('Keep name');await page.locator('#dlg .hub-heading button').click();await expect(page.locator('#dlg')).toBeHidden();
 await page.evaluate(()=>openNew());await expect(page.locator('#n_name')).toHaveValue('Keep name');await page.locator('#dlg .acts').last().getByRole('button',{name:'Отмена',exact:true}).click();
 await menu(page,'Переименовать сессию');await page.locator('#session_title').fill('Not saved');await page.locator('#rename_dlg').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#title b')).toHaveText('tmux');
 await expect(page.locator('#msg')).toHaveValue('Stay here');
});

test('empty state creates a session and native file picker attaches the selected file',async({app,page})=>{
 await app.open();app.sessions=[];await page.evaluate(()=>load());await page.locator('#empty_new').click();await page.locator('#n_name').fill('from-empty');await page.locator('#n_go').click();await expect(page.locator('#title b')).toHaveText('from-empty');
 const chooser=page.waitForEvent('filechooser');await page.locator('#b_attach').click();await(await chooser).setFiles({name:'picked.png',mimeType:'image/png',buffer:PNG});await expect(page.locator('#attachments')).toContainText('picked.png');
});

test('image previous and next buttons select the exact adjacent picture',async({app,page})=>{
 await app.open();const url='data:image/png;base64,'+PNG.toString('base64');
 await page.evaluate(url=>showViewer([{url,name:'first.png'},{url:url+'#second',name:'second.png'}],0),url);
 await page.locator('#viewer_next').click();await expect(page.locator('#viewer_caption')).toContainText('2 / 2');await expect(page.locator('#viewer_caption')).toContainText('second.png');
 await page.locator('#viewer_prev').click();await expect(page.locator('#viewer_caption')).toContainText('1 / 2');await expect(page.locator('#viewer_caption')).toContainText('first.png');
});

test('session context buttons open conversation, compact, and confirm both restart modes',async({app,page})=>{
 const restarts=[];await page.route('**/api/session_info?*',r=>r.fulfill({json:{supported:true,summary:null,context:{tokens:50000}}}));
 await page.route('**/api/conversation?*',r=>r.fulfill({json:{supported:true,turns:[],messages:[]}}));
 await page.route('**/api/restart',r=>{restarts.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open();await page.locator('#b_talk').click();await expect(page.locator('#talk_view')).toBeVisible();await page.locator('#talk_view .hub-heading button').click();
 await page.locator('#b_compact').click();await expect.poll(()=>app.sends.some(s=>s.text==='/compact')).toBe(true);
 for(const [index,mode] of [[1,'new'],[2,'continue']]){await page.locator(`#session_meta > button:nth-of-type(${index})`).click();await page.locator('#confirm_ok').click();await expect.poll(()=>restarts.at(-1)).toEqual({name:'tmux',mode})}
});

test('menu conversation and paste open and cancel returns to the original message',async({app,page})=>{
 await page.route('**/api/conversation?*',r=>r.fulfill({json:{supported:true,turns:[],messages:[]}}));
 await app.open();await page.locator('#msg').fill('Original');await menu(page,'Разговор');await expect(page.locator('#talk_view')).toBeVisible();await page.locator('#talk_view .hub-heading button').click();
 await page.locator('#b_actions').click();await page.locator('#s_paste').click();await page.locator('#paste_dlg').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#msg')).toHaveValue('Original');
 await menu(page,'Закрыть сессию');await page.locator('#confirm_dlg [value="cancel"]').click();await expect(page.locator('#title b')).toHaveText('tmux');
});

test('later and quick prompt cancel never schedules or sends a draft',async({app,page})=>{
 await app.open();await page.locator('#msg').fill('Cancel me');await menu(page,'Отправить позже');await page.locator('#later_text').fill('Changed only here');
 await page.locator('[name="later_trigger"][value="time"]').check();await page.locator('[name="later_trigger"][value="idle"]').check();
 await page.locator('#later_dlg').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#msg')).toHaveValue('Cancel me');
 await menu(page,'Настроить быстрые сообщения');await page.locator('#quick_dlg').getByRole('button',{name:'Отмена',exact:true}).click();expect(app.sends).toEqual([]);
});

test('jump-to-latest button returns from older output to the new bottom',async({app,page})=>{
 app.sessions[0].preview=Array.from({length:200},(_,i)=>'Line '+i).join('\n');await app.open();await page.locator('#pre').evaluate(e=>{e.scrollTop=0;e.dispatchEvent(new Event('scroll'))});
 app.sessions[0].preview+='\nNew final line';await page.evaluate(()=>load());await expect(page.locator('#jump')).toBeVisible();await page.locator('#jump').click();
 await expect.poll(()=>page.locator('#pre').evaluate(e=>e.scrollHeight-e.scrollTop-e.clientHeight)).toBeLessThanOrEqual(2);
});

test('voice status opens details, expands other computers and closes without recording',async({app,page})=>{
 await app.open();await page.evaluate(()=>{voice.doneAt=Date.now();voice.engine="";voice.engineAt=Date.now();voice.computers=[{id:'',ready:true},{id:'other',ready:false}];renderVoice()});
 await page.locator('#voice_state').click();await expect(page.locator('#voice_dlg')).toBeVisible();await page.locator('#voice_more summary').click();await expect(page.locator('#voice_more')).toHaveAttribute('open','');
 await page.locator('#voice_dlg .hub-heading button').click();await expect(page.locator('#voice_dlg')).toBeHidden();expect(app.sends).toEqual([]);
});

test('GitHub refresh, manual repository URL and permission choice reach session creation',async({app,page})=>{
 let refreshes=0;await page.route('**/api/github/status',r=>r.fulfill({json:{connected:true,login:'owner'}}));await page.route('**/api/github/repos*',r=>{if(new URL(r.request().url()).searchParams.has('refresh'))refreshes++;return r.fulfill({json:{repos:[]}})});
 await app.open();await page.evaluate(()=>openNew());await page.locator('#gh_refresh').click();await expect.poll(()=>refreshes).toBe(1);
 await page.locator('#n_adv summary').click();await page.locator('#n_git').fill('https://github.com/owner/project.git');await page.locator('#n_skip').check();await page.locator('#n_name').fill('manual-git');await page.locator('#n_go').click();await expect.poll(()=>app.newSessions.at(-1)).toMatchObject({name:'manual-git',git:'https://github.com/owner/project.git',skip:true});
});
