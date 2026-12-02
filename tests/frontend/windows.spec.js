const { test, expect, session } = require('./fixtures');

const READY = {
  available: true,
  ready: true,
  version: '5.1.22621',
  home: '/mnt/c/Users/me',
  windows_home: 'C:\\Users\\me',
  projects_dir: 'C:\\Users\\me\\dev',
  agents: ['claude', 'codex'],
  signed_in: { claude: true, codex: true },
};

async function windowsComputer(page, status = READY, folders = [
  { name: 'win-api', changed: 1790000000, path: 'C:\\Users\\me\\dev\\win-api' },
  { name: 'legacy', changed: 1789990000, path: 'C:\\Users\\me\\legacy', outside: true },
]) {
  const moves = [];
  const installs = [];
  await page.route('https://panel.test/api/windows_status', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ windows: status }) }));
  await page.route('https://panel.test/api/projects?runtime=windows', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ projects: folders.map(f => f.name), folders, root: status.projects_dir || 'C:\\Users\\me\\dev' }),
  }));
  await page.route('https://panel.test/api/agent_install', route => {
    installs.push(route.request().postDataJSON());
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ name: 'install-win-' + route.request().postDataJSON().agent }) });
  });
  await page.route('https://panel.test/api/session_move', route => {
    moves.push(route.request().postDataJSON());
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ name: 'audit-win', summary: true }) });
  });
  await page.route('https://panel.test/api/session_info*', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ supported: true, context: null, summary: null, started: null }) }));
  return { moves, installs };
}

test('a new session can run its agent in Windows, in dev folder with recent projects @smoke', async ({ app, page }) => {
  await windowsComputer(page);
  await app.open();
  await page.evaluate(() => openNew());
  await expect(page.locator('#n_runtime_row')).toBeVisible();
  await expect(page.locator('#n_runtime [data-runtime="windows"]')).toHaveAttribute('aria-pressed','true');
  await page.locator('#n_runtime [data-runtime="wsl"]').click();
  await expect(page.locator('#n_proj')).toBeVisible();
  await page.locator('#n_runtime [data-runtime="windows"]').click();
  // The git field and the WSL project input stay hidden; Windows gets its own folder field and recent projects list.
  await expect(page.locator('#n_proj')).toBeHidden();
  await expect(page.locator('#n_adv')).toBeHidden();
  await expect(page.locator('#n_folders')).toBeVisible();
  await expect(page.locator('#n_folders_state')).toContainText('C:\\Users\\me\\dev');
  await expect(page.locator('#n_folders_list .repo')).toHaveCount(2);
  await page.locator('#n_name').fill('audit');
  await expect(page.locator('#n_winpath')).toHaveAttribute('placeholder', 'C:\\Users\\me\\dev\\audit');
  await expect(page.locator('#n_win_hint')).toContainText('PowerShell 5.1.22621');
  await expect(page.locator('#n_win_hint')).toContainText('без прав администратора');
  // Picking a recent Windows project fills the Windows path and session name.
  await page.locator('#n_folders_list .repo').first().click();
  await expect(page.locator('#n_winpath')).toHaveValue('C:\\Users\\me\\dev\\win-api');
  await page.locator('#n_winpath').fill('');
  // A Claude account or model left picked for WSL is hidden here and not sent.
  await page.evaluate(() => { const s = $('n_source'); s.add(new Option('GLM', '{"kind":"provider","provider":"glm"}')); s.value = s.options[s.options.length - 1].value; });
  await page.locator('#n_go').click();
  await expect.poll(() => app.newSessions.at(-1)).toMatchObject({ name: 'audit', agent: 'claude', runtime: 'windows', windows_path: 'C:\\Users\\me\\dev\\audit' });
  expect(app.newSessions.at(-1).source).toBeUndefined();
  expect(app.newSessions.at(-1).containers).toBeUndefined();
});

test('antigravity can be installed directly in Windows from the new session dialog', async ({ app, page }) => {
  const { installs } = await windowsComputer(page);
  await app.open();
  await page.evaluate(() => openNew());
  await page.locator('#n_runtime [data-runtime="windows"]').click();
  await page.locator('#agsel [data-a="antigravity"]').click();
  await expect(page.locator('#n_readiness')).toBeVisible();
  await expect(page.locator('#n_agent_status')).toContainText('не установлен в Windows');
  await page.locator('#n_agent_step').click();
  await expect.poll(() => installs.at(-1)).toEqual({ agent: 'antigravity', runtime: 'windows' });
});

test('a computer whose WSL runs elevated says the agent runs as administrator', async ({ app, page }) => {
  await windowsComputer(page, { ...READY, admin: true });
  await app.open();
  await page.evaluate(() => openNew());
  await page.locator('#n_runtime [data-runtime="windows"]').click();
  await expect(page.locator('#n_win_hint')).toContainText('от имени администратора');
});

test('a computer without Windows offers no choice and sends none', async ({ app, page }) => {
  await windowsComputer(page, { available: false });
  await page.route('**/api/sessions*',r=>r.fulfill({json:{sessions:app.sessions,host:{wsl:true}}}));
  await app.open();
  await page.evaluate(() => openNew());
  await page.locator('#n_name').fill('plain');
  await page.waitForTimeout(300);
  await expect(page.locator('#n_runtime_row')).toBeHidden();
  await expect(page.locator('#n_folders_list .repo')).toHaveCount(3);
  await page.locator('#n_go').click();
  await expect.poll(() => app.newSessions.at(-1)?.name).toBe('plain');
  expect(app.newSessions.at(-1).runtime).toBeUndefined();
});

test('a session moves to Windows in a new one and the Windows one is marked', async ({ app, page }) => {
  const { moves } = await windowsComputer(page);
  app.sessions = [session('audit', { agent: 'claude', path: '/mnt/c/Users/me/win11' }), session('audit-win', { agent: 'claude', path: '/mnt/c/Users/me/win11', runtime: 'windows' })];
  await app.open({ active: 'audit' });
  await page.evaluate(() => sheet(true));
  await expect(page.locator('#s_move')).toBeVisible();
  await expect(page.locator('#s_move')).toContainText('Перенести в Windows');
  await page.locator('#s_move').click();
  await expect(page.locator('#move_dlg')).toBeVisible();
  await expect(page.locator('#move_path')).toHaveValue('C:\\Users\\me\\win11');
  await expect(page.locator('#move_dlg')).toContainText('История не переносится');
  await page.locator('#move_dlg .pri').click();
  await expect.poll(() => moves.at(-1)).toEqual({ name: 'audit', runtime: 'windows', windows_path: 'C:\\Users\\me\\win11' });
  await expect(page.locator('#title b')).toContainText('audit-win');
  await expect(page.locator('#session_runtime_box')).toBeVisible();
  await page.evaluate(() => sheet(true));
  await expect(page.locator('#s_move')).toContainText('Перенести в Linux (WSL)');
});


test('unavailable Windows explains the failure without an endless folder skeleton',async({app,page})=>{
 await windowsComputer(page,{...READY,ready:false,error:'PowerShell unavailable'});
 await app.open();await page.evaluate(()=>openNew());
 await expect(page.locator('#n_win_hint')).toContainText('PowerShell unavailable');
 await expect(page.locator('#n_folders')).toBeHidden();
});

test('a Windows session shows an empty projects folder and clones a GitHub repository into it', async ({ app, page }) => {
  await windowsComputer(page, READY, []);
  await page.route('https://panel.test/api/github/status', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ connected: true, login: 'me' }) }));
  await page.route('https://panel.test/api/github/repos*', route => route.fulfill({ contentType: 'application/json',
    body: JSON.stringify({ repos: [{ full_name: 'me/deckaway', description: '', private: false, pushed_at: '2026-12-01T00:00:00Z' }] }) }));
  const sent = [];
  await page.route('https://panel.test/api/new', route => { sent.push(route.request().postDataJSON()); return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ name: 'deckaway' }) }) });
  await app.open({ width: 390, height: 844 });
  await page.evaluate(() => openNew());
  await expect(page.locator('#n_runtime [data-runtime="windows"]')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#n_folders')).toBeVisible();
  await expect(page.locator('#n_folders_list')).toContainText('Здесь пока нет папок');
  if (process.env.SHOT_DIR) await page.screenshot({ path: process.env.SHOT_DIR + '/windows-new-session.png', fullPage: true });
  await expect(page.locator('#gh')).toBeVisible();
  await page.locator('#gh_list .repo').first().click();
  await expect(page.locator('#n_winpath')).toHaveValue('C:\\Users\\me\\dev\\deckaway');
  await expect(page.locator('#n_name')).toHaveValue('deckaway');
  await page.locator('#n_go').click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toMatchObject({ runtime: 'windows', windows_path: 'C:\\Users\\me\\dev\\deckaway', git: 'https://github.com/me/deckaway.git' });
});
