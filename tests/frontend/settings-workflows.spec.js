const {test,expect}=require('./fixtures');

for(const width of [320,1280])test(`all settings tabs work by click and keyboard at ${width}px @smoke`,async({app,page})=>{
 await app.open({width,height:900});await page.locator('#b_settings').click();
 for(const section of ['agents','notifications','models','computers','backups','general']){
  await page.locator('#tab_'+section).click();await expect(page.locator('#hub_'+section)).toBeVisible();
  await expect(page.locator('.hub-nav [aria-selected="true"]')).toHaveCount(1);
  await expect(page.locator('#tab_'+section)).toHaveAttribute('aria-selected','true');
  expect(await page.locator('#settings_dlg').evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
 }
 await page.locator('#tab_general').focus();await page.keyboard.press('Home');await expect(page.locator('#tab_agents')).toBeFocused();
 await page.keyboard.press('ArrowRight');await expect(page.locator('#tab_notifications')).toBeFocused();
 await page.keyboard.press('End');await expect(page.locator('#tab_general')).toBeFocused();
 await page.locator('#settings_dlg .hub-heading button').click();await expect(page.locator('#settings_dlg')).toBeHidden();
});

test('project directory saves, reports failure and keeps input for retry',async({app,page})=>{
 let directory='/home/test/dev',fail=false;const saved=[];
 await page.route('**/api/project_directory',r=>{
  if(r.request().method()==='POST'){const data=r.request().postDataJSON();saved.push(data);if(fail)return r.fulfill({status:400,json:{error:'Directory not writable'}});directory=data.directory}
  return r.fulfill({json:{directory}});
 });
 await app.open();await page.locator('#b_settings').click();await page.locator('#tab_general').click();
 await expect(page.locator('#project_directory')).toHaveValue(directory);
 await page.locator('#project_directory').fill('/work/projects');await page.locator('#project_directory_save').click();
 await expect(page.locator('#toast')).toContainText('Папка проектов сохранена');expect(saved).toEqual([{directory:'/work/projects'}]);
 fail=true;await page.locator('#project_directory').fill('/read-only');await page.locator('#project_directory_save').click();
 await expect(page.locator('#toast')).toContainText('Directory not writable');await expect(page.locator('#project_directory')).toHaveValue('/read-only');await expect(page.locator('#project_directory_save')).toBeEnabled();
});

test('general switches persist separately and revert after a failed save',async({app,page})=>{
 let network={name:'computer',public_url:'',show_results:true,auto_titles:true,screen_digests:false,isolate_terminals:false},fail=false;const changes=[];
 await page.route('**/api/network',r=>r.fulfill({json:network}));
 await page.route('**/api/network_save',r=>{const data=r.request().postDataJSON();changes.push(data);if(fail)return r.fulfill({status:400,json:{error:'Save failed'}});network={...network,...data};return r.fulfill({json:{ok:true}})});
 await app.open();await page.locator('#b_settings').click();await page.locator('#tab_general').click();
 for(const [id,value] of [['show_results',false],['auto_titles',false],['screen_digests',true]]){
  await expect(page.locator('#'+id)).toBeEnabled();await page.locator('#'+id).setChecked(value);await expect.poll(()=>network[id]).toBe(value);
 }
 expect(changes).toHaveLength(3);fail=true;await page.locator('#screen_digests').click();await expect(page.locator('#toast')).toContainText('Save failed');await expect(page.locator('#screen_digests')).toBeChecked();
});

test('provider add, edit, cancel removal and confirm removal keep keys private @smoke',async({app,page})=>{
 const providers=[],saves=[];await page.route('**/api/agents',r=>r.fulfill({json:{claude:{installed:true,logged_in:true},codex:{installed:true,logged_in:true},providers}}));
 await page.route('**/api/provider_save',r=>{const data=r.request().postDataJSON();saves.push(data);providers.splice(0,providers.length,{id:'p'.repeat(24),name:data.name,url:data.url,model:data.model,configured:true});return r.fulfill({json:{providers}})});
 await page.route('**/api/provider_remove',r=>{expect(r.request().postDataJSON()).toEqual({id:'p'.repeat(24)});providers.length=0;return r.fulfill({json:{providers}})});
 await app.open();await page.locator('#b_settings').click();await page.getByRole('button',{name:'Добавить GLM',exact:true}).click();
 await expect(page.locator('#provider_url')).toHaveValue('https://api.z.ai/api/anthropic');await page.locator('#provider_key').fill('provider-test-secret');await page.locator('#provider_save').click();
 await expect(page.locator('#provider_dlg')).toBeHidden();expect(saves[0].key).toBe('provider-test-secret');
 await page.getByRole('button',{name:'Изменить: GLM',exact:true}).click();await expect(page.locator('#provider_key')).toHaveValue('');
 await page.locator('#provider_model').fill('glm-other');await page.locator('#provider_save').click();expect(saves[1].key).toBe('');
 await page.getByRole('button',{name:'Изменить: GLM',exact:true}).click();await page.locator('#provider_remove').click();await page.locator('#confirm_dlg [value="cancel"]').click();expect(providers).toHaveLength(1);
 await page.locator('#provider_remove').click();await page.locator('#confirm_ok').click();await expect(page.locator('#provider_dlg')).toBeHidden();expect(providers).toHaveLength(0);
 expect(await page.evaluate(()=>JSON.stringify({...localStorage,...sessionStorage}))).not.toContain('provider-test-secret');
});

test('push event switches and device removal save exact identifiers',async({app,page})=>{
 const state={available:true,events:{questions:true,finished:true},devices:[{id:'device-1',label:'Test phone',created:1700000000}]},changes=[];
 await page.route('**/api/push',r=>r.fulfill({json:state}));
 await page.route('**/api/push_events',r=>{state.events=r.request().postDataJSON();changes.push(state.events);return r.fulfill({json:{events:state.events}})});
 await page.route('**/api/push_unsubscribe',r=>{expect(r.request().postDataJSON()).toEqual({id:'device-1'});state.devices=[];return r.fulfill({json:{ok:true}})});
 await app.open();await page.locator('#b_settings').click();await page.locator('#tab_notifications').click();
 await page.locator('#push_questions').uncheck();await expect.poll(()=>changes.length).toBe(1);expect(changes[0]).toEqual({questions:false,finished:true});
 await page.locator('#push_devices button').click();await page.locator('#confirm_ok').click();await expect(page.locator('#push_devices')).toBeEmpty();
});

test('summary expansion, context thresholds, code font and autocorrection persist across reload',async({app,page})=>{
 await page.route('**/api/session_info?*',r=>r.fulfill({json:{supported:true,context:{tokens:100000,window:200000},summary:{line:'Task summary',text:'Longer summary',at:1700000000,model:'own model'}}}));
 await app.open();await page.locator('#hint_toggle').click();await expect(page.locator('#hint_more')).toBeVisible();await expect(page.locator('#hint_text')).toHaveText('Longer summary');
 await page.locator('#b_settings').click();await page.locator('#tab_general').click();
 await page.locator('#autocorrect_enabled').check();await page.locator('#code_font').selectOption('16');
 await page.locator('#context_heavy').fill('110');await page.locator('#context_heavy').press('Tab');
 await page.locator('#context_full').fill('105');await page.locator('#context_full').press('Tab');
 await expect(page.locator('#toast')).toContainText('Красный порог должен быть больше жёлтого');
 await page.locator('#context_full').fill('180');await page.locator('#context_full').press('Tab');
 await page.locator('#settings_dlg .hub-heading button').click();await expect(page.locator('#ctx')).toHaveAttribute('data-level','fine');
 await expect(page.locator('#msg')).toHaveAttribute('autocorrect','on');
 await page.reload();await expect(page.locator('#hint_more')).toBeVisible();await expect(page.locator('#msg')).toHaveAttribute('autocorrect','on');
 expect(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--code-font'))).toBe('16px');
 await page.locator('#b_settings').click();await page.locator('#tab_general').click();await expect(page.locator('#context_heavy')).toHaveValue('110');await expect(page.locator('#context_full')).toHaveValue('180');
});
