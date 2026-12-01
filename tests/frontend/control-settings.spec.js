const {test,expect}=require('./fixtures');
const open=async(page,section)=>{await page.locator('#b_settings').click();await page.locator('#tab_'+section).click()};

test('custom provider fields save exact values and cancel leaves the saved provider unchanged',async({app,page})=>{
 const providers=[],saves=[];
 await page.route('**/api/agents',r=>r.fulfill({json:{claude:{installed:true,logged_in:true},codex:{installed:true,logged_in:true},providers}}));
 await page.route('**/api/provider_save',r=>{const data=r.request().postDataJSON();saves.push(data);providers.push({...data,id:'p'.repeat(24),configured:true,key:undefined});return r.fulfill({json:{providers}})});
 await app.open();await open(page,'agents');await page.getByRole('button',{name:'Добавить другой сервис',exact:true}).click();
 await page.locator('#provider_name').fill('Custom service');await page.locator('#provider_url').fill('https://models.example.test/anthropic');await page.locator('#provider_model').fill('custom-model');await page.locator('#provider_key').fill('custom-test-key');await page.locator('#provider_save').click();
 await expect.poll(()=>saves.length).toBe(1);expect(saves[0]).toEqual({name:'Custom service',url:'https://models.example.test/anthropic',model:'custom-model',key:'custom-test-key'});
 await page.getByRole('button',{name:'Изменить: Custom service',exact:true}).click();await page.locator('#provider_dlg').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#provider_dlg')).toBeHidden();expect(saves).toHaveLength(1);
});

test('Kimi key removal can be cancelled and then confirmed',async({app,page})=>{
 app.kimiConfig={configured:true,model:'k3'};await app.open();await open(page,'agents');await page.locator('[data-card="kimi"] .card-more summary').click();await page.getByRole('button',{name:'Изменить ключ и модель',exact:true}).click();
 await page.locator('#kimi_clear').click();await page.locator('#confirm_dlg [value="cancel"]').click();expect(app.kimiConfig.configured).toBe(true);
 await page.locator('#kimi_clear').click();await page.locator('#confirm_ok').click();await expect.poll(()=>app.kimiConfig.configured).toBe(false);expect(app.kimiSaves.at(-1)).toMatchObject({clear:true,key:''});
});

test('Telegram can refresh pairing, change finished notifications and remove its token',async({app,page})=>{
 app.telegramConfig={available:true,configured:true,paired:true,enabled:true,finished:true,bot:'test_bot',account:'test'};
 await app.open();await open(page,'notifications');await page.locator('#telegram_cards').getByRole('button',{name:'Настроить',exact:true}).click();
 await page.locator('#telegram_pair').click();await expect(page.locator('#telegram_pairing a')).toHaveAttribute('href',/https:\/\/t.me\//);
 await page.locator('#telegram_finished').uncheck();await page.locator('#telegram_save').click();await expect.poll(()=>app.telegramSaves.at(-1)?.finished).toBe(false);
 await page.locator('#telegram_clear').click();await page.locator('#confirm_ok').click();await expect.poll(()=>app.telegramSaves.at(-1)?.clear).toBe(true);
});

test('finished push events and automatic updates can be switched independently',async({app,page})=>{
 const events={questions:true,finished:true},saved=[];app.version.auto_update={enabled:true};
 await page.route('**/api/push',r=>r.fulfill({json:{available:true,devices:[],events}}));
 await page.route('**/api/push_events',r=>{Object.assign(events,r.request().postDataJSON());return r.fulfill({json:{events}})});
 await page.route('**/api/auto_update',r=>{const data=r.request().postDataJSON();saved.push(data);app.version.auto_update=data;return r.fulfill({json:{auto_update:data}})});
 await app.open();await open(page,'notifications');await page.locator('#push_finished').uncheck();await expect.poll(()=>events.finished).toBe(false);
 await page.locator('#tab_general').click();await page.locator('#auto_update_enabled').uncheck();await expect.poll(()=>saved).toEqual([{enabled:false}]);
});

test('manual computer editor cancels without saving and terminal isolation persists',async({app,page})=>{
 const id='b'.repeat(24),network={name:'test',bind_host:'100.64.0.1',bind_port:8790,public_url:'',isolate_terminals:false},saved=[];
 await page.route('**/api/decks',r=>r.fulfill({json:{decks:[{id,name:'Other',url:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]}}}));
 await page.route('**/deck/'+id+'/api/**',r=>r.fulfill({json:{sessions:[],stored:[],version:'2.2.0',job:{phase:'idle'}}}));
 await page.route('**/api/network',r=>r.fulfill({json:network}));await page.route('**/api/network_save',r=>{const data=r.request().postDataJSON();saved.push(data);Object.assign(network,data);return r.fulfill({json:{ok:true}})});
 await app.open();await open(page,'computers');await page.locator('#network_isolate').check();await expect.poll(()=>network.isolate_terminals).toBe(true);expect(saved[0]).toMatchObject({isolate_terminals:true});
 await page.locator('#hub_computers').getByRole('button',{name:'Добавить вручную',exact:true}).click();await page.locator('#deck_name').fill('Cancelled');await page.locator('#deck_url').fill('http://192.168.1.50:8790');await expect(page.locator('#deck_lan_hint')).toBeVisible();await page.locator('#deck_editor').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#deck_password')).toHaveValue('');await expect(page.locator('#deck_editor')).toBeHidden();
});

test('Docker default and session-specific host save separately and offer a restart',async({app,page})=>{
 const id='b'.repeat(24),data={use:'',host:false,machines:[{id,name:'Docker PC',state:'ok',host:true,docker:{version:'test',cpus:8,memory:16*2**30}}]},defaults=[],sessions=[];
 await page.route('**/api/containers?*',r=>r.fulfill({json:data}));await page.route('**/api/containers',r=>r.fulfill({json:data}));
 await page.route('**/api/containers_save',r=>{const body=r.request().postDataJSON();defaults.push(body);Object.assign(data,body);return r.fulfill({json:{containers:data}})});
 await page.route('**/api/session_containers',r=>{sessions.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await page.route('**/api/session_info?*',r=>r.fulfill({json:{supported:true,summary:null,context:null}}));
 await app.open();await open(page,'computers');await page.locator('#containers_use').selectOption(id);await expect.poll(()=>defaults).toEqual([{use:id}]);await page.locator('#settings_dlg .hub-heading button').click();
 await page.locator('#session_containers').selectOption(id);await expect.poll(()=>sessions).toEqual([{name:'tmux',containers:id}]);await expect(page.locator('#confirm_dlg')).toBeVisible();await page.locator('#confirm_dlg [value="cancel"]').click();
});

test('Windows project directory saves and move-dialog cancellation never creates a session',async({app,page})=>{
 const saved=[],moves=[];const windows={available:true,ready:true,windows_home:'C:\\Users\\test',projects_dir:'C:\\Users\\test\\dev',agents:['codex'],signed_in:{codex:true}};
 await page.route('**/api/windows_status',r=>r.fulfill({json:{windows}}));await page.route('**/api/projects?runtime=windows',r=>r.fulfill({json:{root:windows.projects_dir,folders:[]}}));
 await page.route('**/api/windows_project_directory',r=>{const data=r.request().postDataJSON();saved.push(data);windows.projects_dir=data.directory;return r.fulfill({json:data})});await page.route('**/api/session_move',r=>{moves.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open();await open(page,'general');await page.locator('#win_project_directory').fill('D:\\projects');await page.locator('#win_project_directory_save').click();await expect.poll(()=>saved).toEqual([{directory:'D:\\projects'}]);await page.locator('#settings_dlg .hub-heading button').click();
 await page.locator('#b_actions').click();await page.locator('#s_move').click();await page.locator('#move_path').fill('D:\\projects\\custom');await page.locator('#move_dlg').getByRole('button',{name:'Отмена',exact:true}).click();expect(moves).toEqual([]);await expect(page.locator('#title b')).toHaveText('tmux');
});

test('backup recovery code copies and join cancellation clears the unsaved code',async({app,page})=>{
 await app.open();await open(page,'backups');await page.getByRole('button',{name:'Уже включены на другом компьютере',exact:true}).click();await page.locator('#backup_join_code').fill('AD1-CANCELLED');await page.locator('#backup_join_card').getByRole('button',{name:'Отмена',exact:true}).click();await expect(page.locator('#backup_join_code')).toHaveValue('');
 await page.route('**/api/backup_setup',r=>r.fulfill({json:{code:'AD1-COPY-TEST'}}));await page.evaluate(()=>{window.copied=[];copyToClipboard=text=>window.copied.push(text)});await page.getByRole('button',{name:'Включить бэкапы',exact:true}).click();await page.locator('#backup_code_card').getByRole('button',{name:'Скопировать',exact:true}).click();expect(await page.evaluate(()=>window.copied)).toEqual(['AD1-COPY-TEST']);
});

test('backup source and destination select the correct remote restore target; file button opens a picker',async({app,page})=>{
 const id='b'.repeat(24),origin='c'.repeat(24),meta={origin,created:1700000000,name:'Backup machine',size:1024},restores=[];
 await page.route('**/api/decks',r=>r.fulfill({json:{decks:[{id,name:'Other',url:'http://100.64.0.2:8790'}],discovery:{phase:'idle',results:[]}}}));
 await page.route('**/deck/'+id+'/api/**',r=>r.fulfill({json:{sessions:[],stored:[meta],version:'2.2.0',job:{phase:'idle'}}}));
 await page.route('**/api/backups',r=>r.fulfill({json:{configured:true,key_id:'test',instance:origin,stored:[meta],last:1700000000}}));
 await page.route('**/api/backup_restore_remote',r=>{restores.push(r.request().postDataJSON());return r.fulfill({json:{ok:true}})});
 await app.open();await open(page,'backups');await page.locator('#backup_source').selectOption(id);await expect(page.locator('#backup_target option')).toHaveCount(1);await page.locator('#backup_source').selectOption('');await page.locator('#backup_target').selectOption(id);await page.locator('#backup_list button').click();await page.locator('#confirm_ok').click();await expect.poll(()=>restores).toEqual([{deck:id,origin,created:1700000000}]);
 const chooser=page.waitForEvent('filechooser');await page.locator('#backup_restore_body').getByRole('button',{name:'Восстановить из файла',exact:true}).click();expect((await chooser).isMultiple()).toBe(false);
});
